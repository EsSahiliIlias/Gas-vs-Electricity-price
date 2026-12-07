#!/usr/bin/env python3
"""
Haalt de Belgische day-ahead stroomprijs (EPEX, prijszone BE) en de day-ahead gasprijs op
en werkt de JSON-bestanden in data/ bij. Draait dagelijks via GitHub Actions
(.github/workflows/update.yml), maar kan ook lokaal:

    python fetch.py             # bijwerken (eerste keer: 2 jaar historie)
    python fetch.py --days 365  # andere lengte historie bij eerste run

Bronnen (gratis, geen API-sleutel):
- Stroom BE: Energy-Charts API van Fraunhofer ISE (EPEX day-ahead, per kwartier of uur)
- Gas: TTF day-ahead via de EnergyZero API. Voor de Belgische ZTP bestaat geen vrij
  beschikbare dagprijs; de ZTP volgt de TTF bijna één op één.

Alleen standaardbibliotheek, geen pip install nodig.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API_BE = "https://api.energy-charts.info/price"
API_GAS = "https://api.energyzero.nl/v1/energyprices"
KWH_PER_M3_TTF = 9.769     # EnergyZero geeft gas in €/m³ (Groningen-kwaliteit) -> omrekenen naar €/MWh
CHUNK_DAYS = 31
DATA = Path(__file__).resolve().parent / "data"


# ------------------------------------------------------------ tijdzone België (= NL)
def _last_sunday(year, month):
    d = date(year, month, 31)
    while d.weekday() != 6:
        d -= timedelta(days=1)
    return d


def be_offset_hours(utc_dt):
    """Europe/Brussels: CEST (+2) tussen laatste zondag maart en oktober 01:00 UTC, anders CET (+1)."""
    y = utc_dt.year
    start = datetime.combine(_last_sunday(y, 3), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    end = datetime.combine(_last_sunday(y, 10), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    return 2 if start <= utc_dt < end else 1


def local_midnight_utc(d):
    base = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    for off in (1, 2):
        cand = base - timedelta(hours=off)
        if be_offset_hours(cand) == off:
            return cand
    return base - timedelta(hours=1)


def to_local(utc_dt):
    return utc_dt + timedelta(hours=be_offset_hours(utc_dt))


def today_be():
    return to_local(datetime.now(timezone.utc)).date()


# ------------------------------------------------------------ ophalen
def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "energie-app/2.0"})
    last = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:  # te veel verzoeken: wachten (Retry-After als die er is)
                wait = int(e.headers.get("Retry-After") or 0) or 20 * (attempt + 1)
                time.sleep(min(wait, 120))
            else:
                time.sleep(3 * (attempt + 1))
        except Exception as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise last


def fetch_elec_be(start, end):
    """Day-ahead prijzen BE voor lokale datums start..end. [(ts_utc, €/MWh)]."""
    q = urllib.parse.urlencode({"bzn": "BE", "start": start.isoformat(), "end": end.isoformat()})
    data = http_json(API_BE + "?" + q)
    return [(datetime.fromtimestamp(ts, timezone.utc), float(v))
            for ts, v in zip(data.get("unix_seconds", []), data.get("price", [])) if v is not None]


def fetch_gas(start, end):
    """Gas day-ahead (TTF) per uur voor lokale datums start..end. [(ts_utc, €/MWh excl. btw)]."""
    frm = local_midnight_utc(start)
    till = local_midnight_utc(end + timedelta(days=1)) - timedelta(milliseconds=1)
    q = urllib.parse.urlencode({
        "fromDate": frm.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "tillDate": till.strftime("%Y-%m-%dT%H:%M:%S.999Z"),
        "interval": 4, "usageType": 2, "inclBtw": "false",
    })
    data = http_json(API_GAS + "?" + q)
    out = []
    for p in data.get("Prices", []):
        ts = datetime.strptime(p["readingDate"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        out.append((ts, float(p["price"]) / KWH_PER_M3_TTF * 1000))
    return out


def collect(fetch, ranges, errors, label, pause=0.3):
    """Haal de datumbereiken op in blokken en groepeer per lokale datum: {datum: [("HH:MM", prijs), ...]}."""
    per_day = defaultdict(dict)
    for start, end in ranges:
        cur = start
        while cur <= end:
            chunk_end = min(cur + timedelta(days=CHUNK_DAYS - 1), end)
            try:
                for ts, v in fetch(cur, chunk_end):
                    loc = to_local(ts)
                    per_day[loc.date().isoformat()][loc.strftime("%H:%M")] = v  # dubbel 02:xx in oktober: laatste telt
            except Exception as e:
                errors.append(f"{label} {cur}..{chunk_end}: {e}")
            time.sleep(pause)
            cur = chunk_end + timedelta(days=1)
    return {d: sorted(slots.items()) for d, slots in per_day.items()}


# ------------------------------------------------------------ opslag
def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n")


def missing_ranges(daily, field, today, days, end):
    """Datumbereiken zonder data (gaten worden zo vanzelf opgevuld). Gisteren t/m morgen altijd opnieuw."""
    first = today - timedelta(days=days)
    todo, d = [], first
    while d <= end:
        if d >= today - timedelta(days=1) or daily.get(d.isoformat(), {}).get(field) is None:
            todo.append(d)
        d += timedelta(days=1)
    ranges = []
    for d in todo:
        if ranges and ranges[-1][1] + timedelta(days=1) == d:
            ranges[-1][1] = d
        else:
            ranges.append([d, d])
    return [tuple(r) for r in ranges]


# ------------------------------------------------------------ productiemix (Elia)
ELIA = "https://opendata.elia.be/api/explore/v2.1/catalog/datasets"
ELIA_DATASET = "ods176"      # day-ahead productieplanning per brandstof (zoals de grafiek op elia.be)
MIX_DAYS = 60                # zoveel dagen terug bij de eerste run
_ELIA_FIELDS = {}


def elia_fields():
    """Zoek de veldnamen (tijd, brandstof, vermogen) op in de dataset-beschrijving van Elia."""
    if not _ELIA_FIELDS:
        meta = http_json(f"{ELIA}/{ELIA_DATASET}")
        fields = meta.get("fields") or meta.get("dataset", {}).get("fields", [])
        time_f = next(f["name"] for f in fields if f.get("type") == "datetime")
        fuel_f = next((f["name"] for f in fields if "fuel" in f["name"].lower() and f.get("type") == "text"),
                      next(f["name"] for f in fields if f.get("type") == "text"))
        nums = [f["name"] for f in fields if f.get("type") in ("double", "int", "decimal")]
        value_f = next((n for n in nums if "schedule" in n.lower() or "generation" in n.lower()), nums[0])
        _ELIA_FIELDS.update(time=time_f, fuel=fuel_f, value=value_f)
        print("Elia-velden:", _ELIA_FIELDS)
    return _ELIA_FIELDS


def fetch_mix(start, end):
    """Geplande productie per brandstof (MW) per kwartier voor lokale datums start..end."""
    f = elia_fields()
    frm = local_midnight_utc(start).strftime("%Y-%m-%dT%H:%M:%SZ")
    till = local_midnight_utc(end + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    q = urllib.parse.urlencode({
        "where": f"{f['time']} >= date'{frm}' AND {f['time']} < date'{till}'",
        "select": f"{f['time']},{f['fuel']},{f['value']}",
        "timezone": "UTC",
    })
    rows = http_json(f"{ELIA}/{ELIA_DATASET}/exports/json?{q}")
    per_day = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        if r.get(f["value"]) is None or not r.get(f["fuel"]):
            continue
        ts = datetime.fromisoformat(str(r[f["time"]]).replace("Z", "+00:00")).astimezone(timezone.utc)
        loc = to_local(ts)
        per_day[loc.date().isoformat()][str(r[f["fuel"]])][loc.strftime("%H:%M")] = float(r[f["value"]])
    return per_day


def update_mix(today, end, errors):
    """Bewaar de productiemix per maand in data/mix/JJJJ-MM.json als {datum: {"t": [...], "fuels": {naam: [...]}}}."""
    have = set()
    for f in (DATA / "mix").glob("*.json"):
        have |= set(load(f, {}).keys())
    todo = [today - timedelta(days=i) for i in range(MIX_DAYS, -2, -1)]
    todo = [d for d in todo if d.isoformat() not in have or d >= today - timedelta(days=1)]
    if not todo:
        return
    months = defaultdict(dict)
    cur, last = todo[0], todo[-1]
    while cur <= last:
        chunk_end = min(cur + timedelta(days=6), last)
        try:
            for d, fuels in fetch_mix(cur, chunk_end).items():
                times = sorted({t for v in fuels.values() for t in v})
                if len(times) < 20:
                    continue
                months[d[:7]][d] = {
                    "t": times,
                    "fuels": {fu: [round(v.get(t, 0), 1) for t in times]
                              for fu, v in sorted(fuels.items()) if any(abs(x) > 0.05 for x in v.values())},
                }
        except Exception as e:
            errors.append(f"productiemix {cur}..{chunk_end}: {e}")
            if not _ELIA_FIELDS:
                break  # dataset onbereikbaar: niet blijven proberen
        time.sleep(1)
        cur = chunk_end + timedelta(days=1)
    for m, days_in_month in months.items():
        f = DATA / "mix" / f"{m}.json"
        existing = load(f, {})
        existing.update(days_in_month)
        save(f, dict(sorted(existing.items())))
    print(f"productiemix: {sum(len(v) for v in months.values())} dagen bijgewerkt")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730, help="historie bij eerste run")
    args = ap.parse_args()

    daily_file = DATA / "daily.json"
    meta = load(DATA / "meta.json", {})
    # versie 2 = alleen België. Oude (Nederlandse) data wordt bij de eerste run vervangen.
    daily = {r["date"]: r for r in load(daily_file, [])} if meta.get("version") == 2 else {}
    today = today_be()
    end = today + timedelta(days=1)   # morgen komt rond 13:00 binnen
    errors = []

    elec = collect(fetch_elec_be, missing_ranges(daily, "elec", today, args.days, end), errors, "stroom BE", pause=2)
    gas = collect(fetch_gas, missing_ranges(daily, "gas", today, args.days, end), errors, "gas")

    changed = set()
    months = defaultdict(dict)  # 'YYYY-MM' -> {datum: [[HH:MM, prijs], ...]}

    def update(d, fields):
        row = dict(daily.get(d, {"date": d, "elec": None, "elec_min": None, "elec_max": None, "gas": None}))
        row.update(fields)
        if daily.get(d) != row:
            daily[d] = row
            changed.add(d)

    for d, slots in elec.items():
        vals = [v for _, v in slots]
        if len(vals) < 20:   # onvolledige dag
            continue
        update(d, {"elec": round(sum(vals) / len(vals), 2),
                   "elec_min": round(min(vals), 2), "elec_max": round(max(vals), 2)})
        months[d[:7]][d] = [[t, round(v, 2)] for t, v in slots]
    for d, slots in gas.items():
        vals = [v for _, v in slots]
        update(d, {"gas": round(sum(vals) / len(vals), 2)})

    # dagprijzen per maand bewaren (alle dagen, zodat je elke vorige dag kunt bekijken)
    for m, days_in_month in months.items():
        f = DATA / "day" / f"{m}.json"
        existing = load(f, {})
        existing.update(days_in_month)
        save(f, dict(sorted(existing.items())))

    update_mix(today, end, errors)

    save(daily_file, [daily[d] for d in sorted(daily)])
    save(DATA / "meta.json", {
        "version": 2,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": len(daily),
        "first": min(daily) if daily else None,
        "last_elec": max((d for d, r in daily.items() if r.get("elec") is not None), default=None),
        "errors": errors[-5:],
    })
    print(f"{len(changed)} dagen bijgewerkt, {len(daily)} dagen totaal, {len(errors)} fouten")
    for e in errors:
        print("  fout:", e)
    if errors and not daily:
        sys.exit(1)


if __name__ == "__main__":
    main()
