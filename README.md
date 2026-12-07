# Day-ahead België: stroom en gas

Een dashboard dat elke dag de **Belgische day-ahead stroomprijs** (EPEX, prijszone BE) en de **day-ahead gasprijs** bijhoudt. Je kunt elke vorige dag terugkijken, per kwartier of per uur.

Je hebt geen server en geen laptop nodig die aan blijft staan:
- **GitHub Actions** draait elke dag `fetch.py` en commit de nieuwe prijzen naar `data/`.
- **GitHub Pages** host `index.html`, en dat leest de JSON-bestanden in.

**Bronnen** (gratis, je hebt geen API-sleutel nodig):
- Stroom BE: de Energy-Charts API van Fraunhofer ISE (EPEX day-ahead).
- Gas: TTF day-ahead via EnergyZero. Voor de Belgische ZTP bestaat geen gratis dagprijs, alleen een maandindex. De ZTP volgt de TTF bijna één op één.

## Installeren (eenmalig, ongeveer 5 minuten)

1. Maak op GitHub een **nieuwe repository** aan, bijvoorbeeld `energie-app`. Kies **Public**: GitHub Pages is gratis voor publieke repos.
2. Upload alle bestanden uit deze map. Gebruik **Add file → Upload files** en sleep de inhoud van de map erin, inclusief de map `.github`.
   - Tip: verborgen mappen als `.github` worden soms niet meegesleept. Controleer na het uploaden of `.github/workflows/update.yml` bestaat. Ontbreekt hij? Maak hem dan aan via **Add file → Create new file** met precies die naam en plak de inhoud erin.
3. Ga naar **Settings → Actions → General**. Kies onder *Workflow permissions* de optie **Read and write permissions** en klik op Save.
4. Ga naar **Actions → Prijzen bijwerken → Run workflow**. De eerste run haalt 2 jaar historie op, dat duurt ongeveer een minuut.
5. Ga naar **Settings → Pages**. Kies bij *Source* **Deploy from a branch**, met branch **main** en map **/ (root)**. Klik op Save.
6. Na ongeveer een minuut staat je dashboard op `https://<jouw-gebruikersnaam>.github.io/energie-app/`.

## Op je telefoon

Open de link en kies **Delen → Zet op beginscherm** (iPhone) of **⋮ → Toevoegen aan startscherm** (Android).

## Hoe vaak wordt het bijgewerkt?

Twee keer per dag, rond 13:15 en 16:45 NL-tijd (in de zomer een uur later). De prijzen van morgen komen rond 13:00 binnen. GitHub-cron loopt soms 10 tot 30 minuten achter, dat is normaal. Je kunt een update ook handmatig starten via **Actions → Run workflow**.

Let op: GitHub zet geplande workflows uit als er 60 dagen geen activiteit in de repository is geweest. De dagelijkse commits houden de repo normaal gesproken actief. Krijg je toch een mail dat de workflow is uitgezet? Klik dan op **Enable workflow** in het tabblad Actions.

## Bestanden

| Bestand | Wat |
|---|---|
| `fetch.py` | Haalt de prijzen op (alleen standaard-Python). Werkt ook lokaal: `python fetch.py` |
| `.github/workflows/update.yml` | Dagelijkse planning (cron) en commit van nieuwe data |
| `index.html` | Dashboard (Chart.js): dagkiezer, trendgrafiek, kaarten |
| `data/daily.json` | Per dag: stroom BE gem/min/max en gas, in €/MWh excl. btw |
| `data/day/JJJJ-MM.json` | Alle day-ahead prijzen per dag (kwartier, of uur vóór oktober 2025), per maand. Ongeveer 0,5 MB per jaar |
| `data/meta.json` | Tijdstip van de laatste update en eventuele fouten |

De stippellijn "gas ÷ 50%" staat voor de brandstofkosten van een gascentrale met 50% rendement.
