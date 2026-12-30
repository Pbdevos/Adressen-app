# Automatische updates op TrueNAS

> Dit script is alleen voor de eerdere Docker Compose-installatie. Gebruik het niet naast een [TrueNAS custom app](truenas-custom-app.md). Voor die app is er een apart `update-truenas-app.sh` dat via de TrueNAS API alleen bij een nieuwe image een back-up en redeploy uitvoert.

De updateworkflow is:

1. Een wijziging wordt getest en na goedkeuring naar `main` op GitHub gebracht.
2. De cronjob op de NAS haalt elke vijf minuten de nieuwste `main` op.
3. Als er niets nieuw is, stopt het script onmiddellijk.
4. Bij een nieuwe commit maakt het script een SQLite-back-up, werkt de broncode bij en bouwt de container opnieuw.
5. Het script controleert `http://127.0.0.1:8765/api/health`.
6. Als de build of health check mislukt, zet het script de vorige commit terug en bouwt die versie opnieuw.

De adressen en configuratie staan buiten de Git-repository en worden niet naar GitHub verzonden.

## Vereisten

De bestaande installatie gebruikt deze mappen:

```text
/mnt/FamilyMedia/apps/adressen/src
/mnt/FamilyMedia/apps/adressen/config/adressen.env
/mnt/FamilyMedia/apps/adressen/data/adressen.db
```

Controleer in de root-shell of de vereiste opdrachten beschikbaar zijn:

```bash
command -v git docker curl python3 flock install
```

De app moet al lokaal werken en `curl -s http://127.0.0.1:8765/api/health` moet `{"status": "ok"}` teruggeven.

## 1. Installeer het back-upscript

Het updatescript weigert te updaten als er geen werkende back-up kan worden gemaakt. Maak daarom eerst dit bestand:

```bash
nano /mnt/FamilyMedia/apps/adressen/config/daily-backup.py
```

Plak erin:

```python
from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3

data_dir = Path("/mnt/FamilyMedia/apps/adressen/data")
source_path = data_dir / "adressen.db"
backup_dir = data_dir / "backups"

if not source_path.exists():
    raise SystemExit(0)

backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
target_path = backup_dir / f"adressen-{stamp}.db"

source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
target = sqlite3.connect(target_path)

try:
    source.backup(target)
finally:
    target.close()
    source.close()

os.chown(target_path, 568, 568)
os.chmod(target_path, 0o660)

backups = sorted(backup_dir.glob("adressen-*.db"))
for old_backup in backups[:-30]:
    old_backup.unlink()
```

Sla op met **Ctrl+O**, **Enter**, en sluit af met **Ctrl+X**. Test het script:

```bash
chmod 700 /mnt/FamilyMedia/apps/adressen/config/daily-backup.py
python3 /mnt/FamilyMedia/apps/adressen/config/daily-backup.py
ls -la /mnt/FamilyMedia/apps/adressen/data/backups
```

## 2. Installeer het updatescript

Kopieer het script vanuit de repository naar de configuratiemap:

```bash
install -m 700 /mnt/FamilyMedia/apps/adressen/src/scripts/update-adressen.sh /mnt/FamilyMedia/apps/adressen/config/update-adressen.sh
```

Voer het daarna éénmalig handmatig uit:

```bash
/mnt/FamilyMedia/apps/adressen/config/update-adressen.sh
```

Bij een gelijke commit is de melding `Geen update nodig`. Bij een nieuwe commit zie je de back-up, build, health check en het eindresultaat in de uitvoer.

## 3. Plan de updatecontrole

Maak via **TrueNAS → Data Protection → Periodic Tasks → Cron Jobs** een nieuwe taak:

- **User:** `root`
- **Schedule:** `*/5 * * * *`
- **Command:**

```bash
/mnt/FamilyMedia/apps/adressen/config/update-adressen.sh >> /mnt/FamilyMedia/apps/adressen/data/update.log 2>&1
```

De controle zelf is licht: zonder nieuwe commit wordt niet gebouwd en wordt geen back-up gemaakt.

Plan optioneel ook een dagelijkse back-up om 03:00:

```bash
/usr/bin/python3 /mnt/FamilyMedia/apps/adressen/config/daily-backup.py >> /mnt/FamilyMedia/apps/adressen/data/backup.log 2>&1
```

Gebruik het pad dat `command -v python3` op jouw systeem teruggeeft als dat afwijkt van `/usr/bin/python3`.

## 4. Controleer updates en logs

Bekijk de nieuwste regels van het updatelog:

```bash
tail -n 50 /mnt/FamilyMedia/apps/adressen/data/update.log
```

Je kunt een update ook onmiddellijk starten in plaats van op de cronjob te wachten:

```bash
/mnt/FamilyMedia/apps/adressen/config/update-adressen.sh
```

Na een geslaagde update werkt het script zichzelf bij vanuit `src/scripts/update-adressen.sh`, zodat toekomstige verbeteringen van het script automatisch voor de volgende run worden gekopieerd.

## Beveiligingen en beperkingen

- `flock` voorkomt overlappende updates.
- Alleen fast-forward updates naar `main` worden geaccepteerd.
- Lokale wijzigingen in `src` blokkeren de update in plaats van overschreven te worden.
- Een mislukte back-up blokkeert de update.
- Een mislukte build of health check start een rollback.
- Het script werkt alleen de container en broncode bij; `config/adressen.env` en `data/` blijven ongemoeid.
- Databasemigraties moeten afzonderlijk worden gepland. Automatische rollback is niet altijd veilig wanneer een nieuwe versie de databasestructuur onomkeerbaar heeft gewijzigd.

## Tests

```bash
bash -n scripts/update-adressen.sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_update_script -v
```

De tests gebruiken tijdelijke Git-repositories en nepcommando's voor Docker, curl en Python. Ze voeren geen echte deployment uit.
