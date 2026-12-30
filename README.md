# Adressen-app

Een eenvoudige, Nederlandstalige PWA voor twee gebruikers om adressen van familie en vrienden gedeeld bij te houden. De applicatie gebruikt Python en SQLite, zonder JavaScript-buildstap of externe runtime-services. De database kan op een TrueNAS SCALE-dataset staan en de app is bedoeld om privé via Tailscale Serve te gebruiken.

## Functionaliteit

- Adressen met voornaam, achternaam, straat, huisnummer, postcode en plaats.
- Categorieën Familie (blauw), Vrienden/collega's (groen) en Overig (grijs), herkenbaar aan een stip bij de naam.
- Verstuurde kerstkaarten per adres, getoond als een klein 🎄 met jaar. Vink in het tabblad Kerstkaarten aan welke kaarten je hebt verstuurd; het adresboek heeft filters voor verstuurd/niet verstuurd.
- Zoeken en sorteren op naam en plaats.
- Een subtiel, inklapbaar activiteitenkader met de drie meest recente updates en een teller voor overige activiteiten. Updates van dezelfde gebruiker en hetzelfde actietype binnen 24 uur worden gegroepeerd, met een profielicoon en de namen van de betrokken adressen.
- Een compacte tabbalk die op mobiel zonder scrollen past.
- Thema en import/export onder het instellingen-tandwiel.
- Vijf aanpasbare thema's: Licht, Donker, Ocean, Warm en Kerst. Licht en Donker gebruiken neutrale grijstinten; Kerst heeft een blauwe sterrenhemel en vallende sneeuw.
- Kopiëren van één adres of alle adressen als tekst.
- Import van JSON, CSV, TSV en gelabelde tekst; export als Excel (.xlsx) en tekst.
- Installeerbare PWA met een offline shell. Adresgegevens zelf zijn alleen online beschikbaar omdat ze centraal op de NAS staan.
- Versie **v1.1.0** onderin de app.

De thema's gebruiken CSS-variabelen en zijn daarom eenvoudig aan te passen. De sneeuwanimatie wordt uitgeschakeld wanneer de gebruiker verminderde beweging heeft ingesteld.

## Lokaal starten

Vereist: Python 3.12 of nieuwer.

```bash
python3 run.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Standaard luistert de app alleen op loopback en is `AUTH_MODE=none` voor lokaal gebruik. De database wordt aangemaakt op `data/adressen.db`.

Voor een gedeelde installatie gebruik je de Tailscale-modus uit de deploymentdocumentatie; zet de app nooit zonder aanvullende beveiliging open op het lokale netwerk of internet.

## Import en export

De import accepteert onder andere dit formaat:

```text
Voornaam: Jan
Achternaam: Jansen
Straat: Dorpsstraat
Huisnummer: 12
Postcode: 1234 AB
Plaats: Amsterdam
Categorie: familie
Kerstkaartjaren: 2024, 2025
```

Meerdere adressen scheid je met een lege regel. CSV/TSV kan Nederlandse of Engelse kolommen hebben, zoals `voornaam`, `achternaam`, `straat`, `huisnummer`, `postcode`, `plaats`, `categorie` en `kerstkaartjaren`, of de camelCase-velden uit de JSON-import.

Bij import wordt een bestaand adres herkend aan de combinatie van naam en adresgegevens. Een JSON-import kan ook via het adres-ID bijwerken. Bestaande kerstkaartjaren blijven behouden en nieuwe jaren worden samengevoegd. Import verwijdert geen adressen. Alle regels worden eerst gevalideerd; bij een fout wordt niets geïmporteerd.

De Excel-export downloadt een `.xlsx`-bestand met één regel per adres en de kolommen Voornaam, Achternaam, Straat, Huisnummer, Postcode, Plaats, Categorie en Kerstkaartjaren. Het bestand opent direct in Excel of LibreOffice.

De categorie is optioneel en kan `familie`, `vrienden` of `overig` zijn. Zonder categorie wordt `overig` gebruikt.

De kerstkaartjaren geven aan in welke jaren je een kaart hebt verstuurd. Je wijzigt deze markeringen in het tabblad Kerstkaarten, niet in het adresformulier.

## TrueNAS SCALE en Tailscale

Zie [TrueNAS en Tailscale installeren](docs/truenas-tailscale.md) voor de dataset, Docker-image, loopback-binding, Tailscale Serve en toegangsbeperking voor jou en je partner. De belangrijkste beveiliging is:

- de app luistert op `127.0.0.1:8765`;
- Tailscale Serve maakt de HTTPS-verbinding binnen je tailnet;
- `AUTH_MODE=tailscale` controleert de identiteitsheaders en `ALLOWED_USERS`;
- Tailscale Funnel en publieke ingress blijven uit.

## Automatische updates

Zie [Automatische updates op TrueNAS](docs/auto-updates.md) voor het updatescript, de vijfminuten-cronjob, back-ups, health checks en rollback. De workflow is: wijzig en test hier, keur de push naar `main` goed, en laat de NAS de nieuwe versie vervolgens automatisch installeren.

## Import vanuit een agent

Er is in deze sessie geen directe TrueNAS-koppeling. Daarom kan een chatbericht niet automatisch naar jouw NAS worden geschreven. De app heeft wel een afgeschermd `POST /api/import`-eindpunt. Een later gekoppelde agent kan hiermee adressen aanleveren via een optionele import-token. Zie [API en agent-import](docs/api.md). Deel nooit een echte token in de chat of in Git.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
bash -n scripts/update-adressen.sh
node --check public/app.js
node --check public/sw.js
```

## Belangrijke bestanden

- `server/app.py`: HTTP-API, statische PWA en authenticatie.
- `server/db.py`: SQLite-opslag en activiteitenlog.
- `server/formats.py`: import- en exportformaten.
- `public/`: PWA, thema's en gebruikersinterface.
- `compose.yaml`: productiedeployment met hostnetwerk en een `/data`-volume.
- `scripts/update-adressen.sh`: gecontroleerde updates met back-up, health check en rollback.
