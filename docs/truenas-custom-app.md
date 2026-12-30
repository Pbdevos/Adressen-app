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

- TrueNAS SCALE 24.10 of nieuwer voor de custom app; TrueNAS SCALE 25.04 of nieuwer voor automatische updates via `midclt`.
- De bestaande installatie op `/mnt/FamilyMedia/apps/adressen`.
- Een werkende Tailscale Serve-route naar `127.0.0.1:8765`.
- Toegang tot GitHub Actions en een door TrueNAS bereikbare containerregistry.

De meegeleverde YAML gebruikt `ghcr.io/pbdevos/adressen-app:latest`. Als het GHCR-package privé is, stel dan eerst registry-toegang in TrueNAS in. Zet geen registry-wachtwoorden, Tailscale-keys of import-tokens in de YAML of in Git.

## 1. Publiceer de Docker-image

Bij een push naar `main` die de applicatie of Docker-image wijzigt, start **Publish Docker image** automatisch. De workflow voert eerst alle tests uit en publiceert pas bij succes:

- `ghcr.io/pbdevos/adressen-app:latest` voor de automatische updates;
- een aparte `sha-<commit>`-tag om een eerdere versie terug te zetten.

Voor een eerste installatie of een incidentele handmatige publicatie kun je nog steeds **Actions → Publish Docker image → Run workflow** kiezen met branch `main`. Publicatie vanaf een andere branch is geblokkeerd.

De image bevat alleen de applicatecode en statische bestanden. Door `.dockerignore` horen `data`, `.env`, tests en documentatie niet in de image; adresgegevens worden dus niet gepubliceerd.

## 2. Maak een back-up en stop de oude installatie

Zet in **TrueNAS → Data Protection → Periodic Tasks → Cron Jobs** de oude vijfminuten-taak voor `update-adressen.sh` uit. Vervang die taak na de migratie door de nieuwe TrueNAS-updatetaak uit stap 5. Laat de dagelijkse back-uptaak actief. Zo kan het oude updatescript de Compose-container niet naast de custom app starten.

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
6. Vervang bij `VAPID_SUBJECT` het voorbeeldadres door jouw e-mailadres voor de pushdiensten.
7. Laat `IMPORT_TOKEN` leeg tenzij je bewust een aparte importtoken wilt gebruiken.
8. Voeg geen poorten toe en wijzig `HOST` niet naar `0.0.0.0`.
9. Installeer en start de app.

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

## 5. Automatische updates instellen

De updateketen is:

```text
Push naar main
  → tests op GitHub
  → nieuwe Docker-image op GHCR
  → controle op de NAS elke vijf minuten
  → remote config-ID vergelijken met de draaiende container
  → SQLite-back-up bij een nieuwe image
  → expliciet `docker pull` van de nieuwe image
  → TrueNAS app.redeploy: stoppen en starten
  → wachten op een geslaagde health check en het nieuwe image-ID
```

Het NAS-script gebruikt lokale `midclt`- en Docker-opdrachten en haalt via uitgaande HTTPS de publieke image-metadata op bij GHCR. Het vergelijkt de remote config-digest voor jouw CPU-architectuur rechtstreeks met de image-ID van de draaiende container, niet met de soms verouderde TrueNAS-vlag `image_updates_available`. Vóór de redeploy haalt het script de image expliciet op met `docker pull`; daarna wacht het tot de health check slaagt én de draaiende container het remote image-ID heeft.

GitHub heeft geen toegang tot je NAS nodig en er is geen self-hosted runner, door jou beheerde API-sleutel of inkomende firewallpoort nodig. Bij een privé-GHCR-package moet je ook voor deze metadata-opvraging registry-authenticatie configureren.

### Eenmalig installeren op de NAS

Werk de bronmap bij en installeer het nieuwe script als root:

```bash
git -C /mnt/FamilyMedia/apps/adressen/src pull --ff-only origin main
install -m 700 /mnt/FamilyMedia/apps/adressen/src/scripts/update-truenas-app.sh /mnt/FamilyMedia/apps/adressen/config/update-truenas-app.sh
```

Test het script handmatig:

```bash
/mnt/FamilyMedia/apps/adressen/config/update-truenas-app.sh
```

Zonder nieuwe image meldt het `Geen update nodig`. Als er wel een nieuwe image is, maakt de test direct een back-up en voert hij de redeploy uit.

Bewerk daarna in **TrueNAS → Data Protection → Periodic Tasks → Cron Jobs** de uitgeschakelde oude updatettaak:

- **User:** `root`;
- **Schedule:** `*/5 * * * *`;
- **Command:**

```bash
/mnt/FamilyMedia/apps/adressen/config/update-truenas-app.sh >> /mnt/FamilyMedia/apps/adressen/data/truenas-update.log 2>&1
```

Zet in dezelfde taak **Hide Standard Output** en **Hide Standard Error** **uit**. TrueNAS voegt anders zelf `> /dev/null` en `2> /dev/null` achter jouw commando toe. Die latere omleitungen overschrijven jouw logomleiding, waardoor het script wel kan draaien maar het logbestand leeg blijft.

Schakel deze **nieuwe** taak in. Gebruik niet meer het oude `update-adressen.sh`. Controleer de uitvoer met:

```bash
tail -n 50 /mnt/FamilyMedia/apps/adressen/data/truenas-update.log
```

De NAS installeert de update tijdens de eerste vijfminutencontrole nadat de GitHub-workflow klaar is. Bij een ongewijzigde image maakt het script geen back-up en herstart het niets. Een mislukte back-up of `docker pull` blokkeert de redeploy; een mislukte redeploy, health check of image-ID-controle na de redeploy wordt als fout gelogd. De dagelijkse SQLite-back-up en TrueNAS-snapshots blijven nodig.

## Terug naar een eerdere image

Zet eerst de automatische TrueNAS-updatetaak uit. Open daarna de custom app via **Edit**, vervang `latest` door de gewenste eerdere `sha-<commit>`-tag en sla de configuratie opnieuw op. Laat de updatetaak uit totdat je weer automatisch naar `latest` wilt bijwerken.

## Terug naar de oude installatie

Zet eerst de automatische TrueNAS-updatetaak uit en stop daarna de custom app via **TrueNAS → Apps**. Start daarna de oude Compose-installatie met dezelfde datamap:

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
- Het oude `update-adressen.sh` wordt niet naast de custom app gebruikt.
- Het nieuwe updatescript draait als root via de lokale TrueNAS API en heeft geen door jou beheerde API-sleutel of inkomende netwerkpoort nodig; uitgaande HTTPS naar GHCR is wel vereist.
- Er staan geen echte adressen, e-mailadressen of tokens in Git.
