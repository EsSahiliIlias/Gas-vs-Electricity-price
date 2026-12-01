#!/usr/bin/env python3
"""
Haalt de Nederlandse day-ahead stroomprijs (EPEX) en gasprijs (TTF) op via de
publieke EnergyZero API en werkt de JSON-bestanden in data/ bij.
Draait dagelijks via GitHub Actions (.github/workflows/update.yml), maar kan ook lokaal:

    python fetch.py            # bijwerken (eerste keer: 2 jaar historie)
    python fetch.py --days 365 # andere lengte historie bij eerste run

Alleen standaardbibliotheek, geen pip install nodig.
"""

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API = "https://api.energyzero.nl/v1/energyprices"
KWH_PER_M3_GAS = 9.769
CHUNK_DAYS = 31
HOURLY_KEEP_DAYS = 14
DATA = Path(__file__).resolve().parent / "data"


# ------------------------------------------------------------ tijdzone NL
def _last_sunday(year, month):
    d = date(year, month, 31)
    while d.weekday() != 6:
        d -= timedelta(days=1)
    return d


def nl_offset_hours(utc_dt):
    y = utc_dt.year
    start = datetime.combine(_last_sunday(y, 3), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    end = datetime.combine(_last_sunday(y, 10), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    return 2 if start <= utc_dt < end else 1


def local_midnight_utc(d):
    base = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    for off in (1, 2):
        cand = base - timedelta(hours=off)
        if nl_offset_hours(cand) == off:
            return cand
    return base - timedelta(hours=1)


def to_local(utc_dt):
    return utc_dt + timedelta(hours=nl_offset_hours(utc_dt))


def today_nl():
    return to_local(datetime.now(timezone.utc)).date()


# ------------------------------------------------------------ ophalen
def fetch_range(kind, start, end):
    """Uurprijzen voor lokale datums start..end. Geeft [(ts_utc, €/MWh excl. btw)]."""
    frm = local_midnight_utc(start)
    till = local_midnight_utc(end + timedelta(days=1)) - timedelta(milliseconds=1)
    params = {
        "fromDate": frm.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "tillDate": till.strftime("%Y-%m-%dT%H:%M:%S.999Z"),
        "interval": 4,
        "usageType": 1 if kind == "elec" else 2,
        "inclBtw": "false",
    }
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "energie-app/1.0"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            break
        except Exception as e:
            last = e
            time.sleep(3 * (attempt + 1))
    else:
        raise last
    out = []
    for p in data.get("Prices", []):
        ts = datetime.strptime(p["readingDate"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        price = float(p["price"])
        out.append((ts, price * 1000 if kind == "elec" else price / KWH_PER_M3_GAS * 1000))
    return out


def load(name, default):
    f = DATA / name
    return json.loads(f.read_text()) if f.exists() else default


def save(name, obj):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730, help="historie bij eerste run")
    args = ap.parse_args()

    daily = {r["date"]: r for r in load("daily.json", [])}
    hourly = load("hourly.json", {})
    today = today_nl()
    end = today + timedelta(days=1)
    start = (max(date.fromisoformat(max(daily)) - timedelta(days=2), today - timedelta(days=args.days))
             if daily else today - timedelta(days=args.days))

    elec, gas, errors = defaultdict(list), defaultdict(list), []
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=CHUNK_DAYS - 1), end)
        for kind in ("elec", "gas"):
            try:
                for ts, v in fetch_range(kind, cur, chunk_end):
                    loc = to_local(ts)
                    if kind == "elec":
                        elec[loc.date().isoformat()].append((loc.hour, v))
                    else:
                        gas[loc.date().isoformat()].append(v)
            except Exception as e:
                errors.append(f"{kind} {cur}..{chunk_end}: {e}")
            time.sleep(0.3)
        cur = chunk_end + timedelta(days=1)

    changed = 0
    for d, hours in elec.items():
        vals = [v for _, v in hours]
        if len(vals) < 20:  # onvolledige dag (bv. morgen nog niet gepubliceerd)
            continue
        g = gas.get(d)
        row = {
            "date": d,
            "elec": round(sum(vals) / len(vals), 2),
            "elec_min": round(min(vals), 2),
            "elec_max": round(max(vals), 2),
            "gas": round(sum(g) / len(g), 2) if g else daily.get(d, {}).get("gas"),
        }
        if daily.get(d) != row:
            daily[d] = row
            changed += 1
        hourly[d] = [[h, round(v, 2)] for h, v in hours]
    for d, g in gas.items():  # gas bekend maar stroom nog niet
        if d not in daily:
            daily[d] = {"date": d, "elec": None, "elec_min": None, "elec_max": None, "gas": round(sum(g) / len(g), 2)}
            changed += 1

    cutoff = (today - timedelta(days=HOURLY_KEEP_DAYS)).isoformat()
    hourly = {d: v for d, v in sorted(hourly.items()) if d >= cutoff}

    save("daily.json", [daily[d] for d in sorted(daily)])
    save("hourly.json", hourly)
    save("meta.json", {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": len(daily),
        "errors": errors[-5:],
    })
    print(f"{changed} dagen bijgewerkt, {len(daily)} dagen totaal, {len(errors)} fouten")
    for e in errors:
        print("  fout:", e)
    if errors and not changed and not daily:
        sys.exit(1)


if __name__ == "__main__":
    main()
