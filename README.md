# Day-ahead Belgium: electricity and gas

A dashboard that tracks the **Belgian day-ahead electricity price** (EPEX, BE bidding zone), the **day-ahead gas price** and **Elia's generation schedule by fuel**, every day. You can look back at any previous day, per quarter hour (or per hour before October 2025).

**Live:** https://essahiliilias.github.io/Gas-vs-Electricity-price/

It needs no server and no laptop that stays on:
- **GitHub Actions** runs `fetch.py` every day and commits the new prices to `data/`.
- **GitHub Pages** hosts `index.html`, which reads the JSON files.

**Sources** (free, no API key):
- Electricity BE: the Energy-Charts API by Fraunhofer ISE (EPEX day-ahead).
- Gas: TTF day-ahead via EnergyZero. There is no free daily price for the Belgian ZTP hub, only a monthly index. ZTP tracks TTF almost one-to-one.
- Generation schedule by fuel: Elia Open Data, dataset `ods176`.

## How often is it updated?

Twice a day, at about 07:07 (morning) and 14:03 Brussels time (one hour later in summer). Tomorrow's prices are published around 13:00. GitHub cron sometimes runs 10 to 30 minutes late, which is normal. You can also start a run by hand: **Actions → Update prices → Run workflow**. The workflow also runs automatically when `fetch.py` or the workflow file changes.

If a source returns an error (for example "Too Many Requests"), the script waits and retries. Days that are still missing are filled in automatically on the next run.

GitHub disables scheduled workflows in a repository with no activity for 60 days. The daily data commits normally keep the repo active. If you still get an email that the workflow was disabled, click **Enable workflow** in the Actions tab.

## On your phone

Open the link and choose **Share → Add to Home Screen** (iPhone) or **⋮ → Add to Home screen** (Android).

## Files

| File | What |
|---|---|
| `fetch.py` | Fetches the data (standard Python only). Also works locally: `python fetch.py` |
| `.github/workflows/update.yml` | Daily schedule (cron) and commit of new data |
| `index.html` | Dashboard (Chart.js): day picker, generation mix (day/week), trend chart, cards |
| `data/daily.json` | Per day: electricity BE avg/min/max and gas, in €/MWh excl. VAT |
| `data/day/YYYY-MM.json` | All day-ahead prices per day (quarter hour, or hour before October 2025), per month. About 0.5 MB per year |
| `data/mix/YYYY-MM.json` | Elia generation schedule by fuel per quarter hour, per month (last 60 days at the first run, then growing). About 1.7 MB per year |
| `data/meta.json` | Time of the last update and any errors |

The dashed line "gas ÷ 50%" is the fuel cost of a gas plant with 50% efficiency. When gas plants set the price, electricity sits around that line.
