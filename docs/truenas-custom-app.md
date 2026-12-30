# Adressen-app als TrueNAS custom app

Deze handleiding migreert de bestaande Docker Compose-installatie naar **TrueNAS → Apps → Install via YAML**. De app verschijnt daarna net als Finhub tussen de geïnstalleerde apps. De bestaande database, Tailscale Serve-configuratie en privée URL blijven behouden.

## Architectuur

```text
Browser van jou of je partner
  → bestaande Tailscale Serve op de TrueNAS-host
  → 127.0.0.1:8765 op de TrueNAS-host
  → Adressen-app in de custom app
  → /data/adressen.db op de bestaande TrueNAS-dataset
```

De custom app gebruikt `network_mode: host` en luistert uitsluitend op `127.0.0.1:8765`. Er wordt geen poort op het LAN of internet gepubliceerd. Tailscale Serve blijft de identiteitsheaders toevoegen en de app controleert nog steeds `ALLOWED_USERS`.

Omdat er bewust geen publieke containerpoort is, kan TrueNAS geen normale Portal-knop voor de app tonen. Beheer gebeurt wel via **Apps**; openen doe je via de bestaande Tailscale-bookmark.

## Vereisten

- TrueNAS SCALE 24.10 of nieuwer met de Docker-gebaseerde Apps-omgeving.
- De bestaande installatie op `/mnt/FamilyMedia/apps/adressen`.
- Een werkende Tailscale Serve-route naar `127.0.0.1:8765`.
- Toegang tot GitHub Actions en een door TrueNAS bereikbare containerregistry.

De meegeleverde YAML gebruikt `ghcr.io/pbdevos/adressen-app:latest`. Als het GHCR-package privé is, stel dan eerst registry-toegang in TrueNAS in. Zet geen registry-wachtwoorden, Tailscale-keys of import-tokens in de YAML of in Git.

## 1. Publiceer de Docker-image

Publicatie is een handmatige actie en gebeurt niet automatisch bij elke commit:

1. Zorg dat de gewenste versie op `main` staat.
2. Open in GitHub **Actions → Publish Docker image → Run workflow** en kies `main`.
3. Wacht tot de workflow klaar is.
4. Controleer dat `ghcr.io/pbdevos/adressen-app:latest` door TrueNAS opgehaald kan worden.

De image bevat alleen de applicatecode en statische bestanden. Door `.dockerignore` horen `data`, `.env`, tests en documentatie niet in de image; adresgegevens worden dus niet gepubliceerd.

## 2. Maak een back-up en stop de oude installatie

Zet in **TrueNAS → Data Protection → Periodic Tasks → Cron Jobs** alleen de vijfminuten-taak voor `update-adressen.sh` tijdelijk uit. Laat de dagelijkse back-uptaak actief. Zo kan het oude updatescript de Compose-container niet naast de custom app starten.

Maak vervolgens vanuit de root-shell een consistente SQLite-back-up:

```bash
python3 /mnt/FamilyMedia/apps/adressen/config/daily-backup.py
```

Stop de oude container zonder volumes te verwijderen:

```bash
docker compose \
  --env-file /mnt/FamilyMedia/apps/adressen/config/adressen.env \
  --project-directory /mnt/FamilyMedia/apps/adressen/src \
  -f /mnt/FamilyMedia/apps/adressen/src/compose.yaml \
  down
```

Gebruik hier geen `down -v`. Controleer daarna dat de bestaande database nog staat:

```bash
ls -l /mnt/FamilyMedia/apps/adressen/data/adressen.db
```

De dataset moet schrijfbaar zijn voor UID/GID `568:568`, zoals bij de bestaande installatie.

## 3. Installeer de custom app

1. Open **TrueNAS → Apps → ⋮ → Install via YAML**.
2. Geef de app de naam `adressen`.
3. Kopieer de inhoud van [`truenas/compose.yaml`](../truenas/compose.yaml) naar de YAML-editor.
4. Vervang `jij@example.com,partner@example.com` door de exacte Tailscale-login-e-mailadressen van jou en je partner.
5. Controleer dat het hostpad `/mnt/FamilyMedia/apps/adressen/data` overeenkomt met jouw bestaande datamap.
6. Laat `IMPORT_TOKEN` leeg tenzij je bewust een aparte importtoken wilt gebruiken.
7. Voeg geen poorten toe en wijzig `HOST` niet naar `0.0.0.0`.
8. Installeer en start de app.

De YAML mount dezelfde datamap als de oude installatie. Er hoeft geen database gekopieerd of geïmporteerd te worden.

## 4. Controleer Tailscale en de gegevens

Controleer op de TrueNAS-host:

```bash
curl -fsS http://127.0.0.1:8765/api/health
sudo tailscale serve status
```

De health check moet `{"status": "ok"}` teruggeven en Serve moet nog naar poort `8765` wijzen. Als de bestaande Serve-configuratie ontbreekt, herstel die dan zoals in de [oorspronkelijke Tailscale-handleiding](truenas-tailscale.md):

```bash
sudo tailscale serve --bg 8765
```

Open daarna de bestaande HTTPS-tailnet-URL en controleer:

- je ziet de bestaande adressen en kerstkaartmarkeringen;
- jij en je partner kunnen allebei inloggen via Tailscale;
- een andere Tailscale-gebruiker wordt geweigerd;
- wijzigen en exporteren werken.

Gebruik uitsluitend **Serve**, nooit **Funnel**. Zet geen firewall- of routerpoort open.

## 5. Updates na de migratie

1. Test en merge een wijziging naar `main`.
2. Start handmatig **Actions → Publish Docker image → Run workflow**.
3. Werk in TrueNAS de image van de custom app bij via de updateactie van jouw TrueNAS-versie. Als die actie ontbreekt, open **Edit** en sla de configuratie opnieuw op om de container te vervangen.
4. Controleer de health check en de app via Tailscale.

Houd de vijfminuten-cronjob voor `update-adressen.sh` na de migratie uit. Die hoort alleen bij de oude Compose-installatie. De dagelijkse SQLite-back-up en TrueNAS-snapshots blijven wel nodig.

## Terug naar de oude installatie

Stop eerst de custom app via **TrueNAS → Apps**. Start daarna de oude Compose-installatie met dezelfde datamap:

```bash
docker compose \
  --env-file /mnt/FamilyMedia/apps/adressen/config/adressen.env \
  --project-directory /mnt/FamilyMedia/apps/adressen/src \
  -f /mnt/FamilyMedia/apps/adressen/src/compose.yaml \
  up -d --build
```

Controleer opnieuw de health check en Tailscale-URL. Deze migratie wijzigt zelf het databaseschema niet. Bij een latere applicatie-update met een onomkeerbare databasemigratie is terugrollen niet altijd veilig; maak daarom altijd eerst een back-up.

## Beveiligingscontrole

- De app blijft op `127.0.0.1` luisteren.
- Er is geen `ports:`-sectie en geen publieke ingress.
- `AUTH_MODE=tailscale` en `ALLOWED_USERS` blijven actief.
- Tailscale Funnel blijft uit.
- De oude update-cronjob wordt niet naast de custom app gebruikt.
- Er staan geen echte adressen, e-mailadressen of tokens in Git.
