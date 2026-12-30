# Adressen-app

Een eenvoudige, Nederlandstalige PWA voor twee gebruikers om adressen van familie en vrienden gedeeld bij te houden. De applicatie gebruikt Python en SQLite, zonder JavaScript-buildstap. De optionele pushmeldingen gebruiken de pushdienst van de browser. De database kan op een TrueNAS SCALE-dataset staan en de app is bedoeld om privé via Tailscale Serve te gebruiken.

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
- Installeerbare fullscreen-PWA met een offline shell. Adresgegevens zelf zijn alleen online beschikbaar omdat ze centraal op de NAS staan.
- Optionele Web Push voor adreswijzigingen naar alle geregistreerde apparaten, met één samenvattende importmelding.
- Kerstkaartmarkeringen worden een uur na de eerste openstaande markering gebundeld in één bericht met het aantal unieke adressen.
- Aparte debug-Web Push met direct een test en daarna elke vijf minuten een bericht met de lokale tijd, ook als de app gesloten is.
- Versie **v1.5.0** onderin de app.

De thema's gebruiken CSS-variabelen en zijn daarom eenvoudig aan te passen. De sneeuwanimatie wordt uitgeschakeld wanneer de gebruiker verminderde beweging heeft ingesteld.

## Lokaal starten

Vereist: Python 3.12 of nieuwer.

```bash
python3 -m pip install -r requirements.txt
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

Zie [Adressen-app als TrueNAS custom app](docs/truenas-custom-app.md) voor installatie via **Apps → Install via YAML**, migratie van de bestaande Compose-installatie en behoud van de dataset en Tailscale-URL. De custom app verschijnt tussen de andere apps in TrueNAS en gebruikt dezelfde beveiliging:

- de app luistert op `127.0.0.1:8765`;
- Tailscale Serve maakt de HTTPS-verbinding binnen je tailnet;
- `AUTH_MODE=tailscale` controleert de identiteitsheaders en `ALLOWED_USERS`;
- Tailscale Funnel, publieke ingress en gepubliceerde containerpoorten blijven uit.

De [oorspronkelijke Compose- en Tailscale-handleiding](docs/truenas-tailscale.md) blijft beschikbaar als terugvaloptie.

## Pushmeldingen

Schakel **Instellingen → Pushmeldingen → Meldingen bij wijzigingen** in en geef de browser toestemming voor meldingen. Adres toevoegen, wijzigen en verwijderen levert via de pushplanner een bericht op voor alle geregistreerde apparaten, doorgaans binnen 15 seconden. Een import geeft één samenvattende melding in plaats van een bericht per adres.

Nieuwe kerstkaartmarkeringen worden verzameld. Een uur na de eerste openstaande markering volgt één bericht met het aantal unieke adressen; er komt dus geen melding per vinkje. Markeringen die vóór verzending weer worden verwijderd, tellen niet mee. Het verwijderen van een adres annuleert ook zijn openstaande kaartmarkering.

Onder **Debug: test pushberichten** volgt optioneel direct een test en daarna elke vijf minuten een bericht met de tijd in de tijdzone van het apparaat. Debug uitschakelen laat het algemene abonnement intact; algemene pushmeldingen uitschakelen verwijdert het abonnement op de server en stopt alle berichten voor dat apparaat.

De opties gelden per browser en apparaat, dus herhaal het inschakelen op beide telefoons. Web Push vereist HTTPS via Tailscale Serve en een browser met pushondersteuning. Op iOS moet de PWA eerst aan het beginscherm zijn toegevoegd.

De VAPID-sleutels worden automatisch gegenereerd en in de SQLite-database bewaard. Neem de volledige `/data`-map daarom op in de back-up. Met `VAPID_SUBJECT` stel je een contactadres zoals `mailto:sam@example.com` in voor de pushdiensten.

## Updates op TrueNAS

Na een applicatie-wijziging op `main` test en publiceert GitHub automatisch een nieuwe Docker-image. Het script `scripts/update-truenas-app.sh` vergelijkt elke vijf minuten de remote GHCR config-ID met de draaiende container. Alleen bij een verschil maakt het een back-up, haalt het de image expliciet op, redeployt het de custom app en wacht het op een geslaagde health check en het nieuwe image-ID. Zie de [custom-apphandleiding](docs/truenas-custom-app.md) voor de eenmalige installatie en de vereiste cron-outputinstellingen.

De eerdere Compose-installatie kan nog [Automatische updates op TrueNAS](docs/auto-updates.md) gebruiken. Gebruik dat oude script niet naast de custom app.

## Import vanuit een agent

Er is in deze sessie geen directe TrueNAS-koppeling. Daarom kan een chatbericht niet automatisch naar jouw NAS worden geschreven. De app heeft wel een afgeschermd `POST /api/import`-eindpunt. Een later gekoppelde agent kan hiermee adressen aanleveren via een optionele import-token. Zie [API en agent-import](docs/api.md). Deel nooit een echte token in de chat of in Git.

## Tests

```bash
python3 -m pip install -r requirements.txt
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
bash -n scripts/update-adressen.sh
bash -n scripts/update-truenas-app.sh
node --check public/app.js
node --check public/sw.js
docker compose -f compose.yaml config --quiet
docker compose -f truenas/compose.yaml config --quiet
docker build --tag adressen-app:ci .
```

## Belangrijke bestanden

- `server/app.py`: HTTP-API, statische PWA en authenticatie.
- `server/db.py`: SQLite-opslag en activiteitenlog.
- `server/formats.py`: import- en exportformaten.
- `server/push.py`: Web Push-abonnementen, VAPID-sleutels, outbox en debug- en kerstkaartplanning.
- `public/`: PWA, thema's en gebruikersinterface.
- `compose.yaml`: eerdere Compose-deployment met hostnetwerk en een `/data`-volume, ook bruikbaar voor rollback.
- `truenas/compose.yaml`: custom-appdeployment voor TrueNAS Apps met dezelfde datamap en Tailscale-beveiliging.
- `.github/workflows/publish-docker.yml`: automatische publicatie na tests vanaf `main` naar GHCR, met een handmatige optie.
- `scripts/update-truenas-app.sh`: automatische custom-appupdates via de lokale TrueNAS API.
- `scripts/update-adressen.sh`: gecontroleerde updates voor de eerdere Compose-installatie.
