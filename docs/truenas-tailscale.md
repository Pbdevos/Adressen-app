# TrueNAS SCALE en Tailscale

> **Custom app via TrueNAS Apps:** volg voor de nieuwe installatie en migratie [Adressen-app als TrueNAS custom app](truenas-custom-app.md). Onderstaande handleiding beschrijft de eerdere Docker Compose-installatie en blijft beschikbaar als terugvaloptie.

## Architectuur

De bedoelde route is:

```text
Browser van jou of je partner
  → Tailscale Serve (HTTPS binnen jullie tailnet)
  → 127.0.0.1:8765 op TrueNAS
  → Adressen-app
  → /data/adressen.db op een TrueNAS-dataset
```

Tailscale Serve geeft de app de identiteitsheaders van de aangemelde Tailscale-gebruiker. Daarom moet de app in deze modus uitsluitend via loopback bereikbaar zijn. Wie de poort rechtstreeks op het LAN of via een andere proxy openzet, kan die headers namaken.

## 1. Dataset en rechten

Maak in TrueNAS een dataset, bijvoorbeeld `tank/adressen`, en gebruik het echte pad bijvoorbeeld `/mnt/tank/adressen`. Geef de apps-gebruiker schrijfrecht op deze dataset. De meegeleverde image draait als UID/GID `568:568`; zet de dataset-eigenaar en groep daarom op `568:568` of gebruik de TrueNAS Apps-rechteninterface om dezelfde rechten te geven.

De database staat in de container op `/data/adressen.db`. Koppel de dataset dus aan `/data`, niet aan een tijdelijke containerlaag.

## 2. Code en image op de NAS

Zet deze repository op de TrueNAS-machine of op een machine waarmee je de image naar de NAS kopieert. Maak een `.env` op basis van `.env.example`:

```bash
cp .env.example .env
```

Vul minimaal in:

```text
DATA_PATH=/mnt/tank/adressen
ALLOWED_USERS=jij@example.com,partner@example.com
VAPID_SUBJECT=mailto:jij@example.com
```

Gebruik de exacte Tailscale-login-e-mails van jullie accounts. `ALLOWED_USERS` is een extra controle bovenop de Tailscale ACL's. Laat `IMPORT_TOKEN` leeg tenzij een externe agent echt alleen importtoegang nodig heeft; bewaar een eventuele token in een secretmanager en niet in Git of in een chatbericht. `VAPID_SUBJECT` is het contactadres voor de pushdiensten; de bijbehorende sleutels maakt de app zelf in de database, dus neem de datamap op in de back-up.

Bouw en start via Docker op de NAS:

```bash
docker compose up --build -d
```

De compose-file gebruikt `network_mode: host`, `HOST=127.0.0.1` en poort `8765`. Controleer de status met:

```bash
docker compose ps
docker compose logs adressen
```

De TrueNAS UI onder **Apps → Install via YAML** verwacht voor een custom app doorgaans een kant-en-klare containerimage en bouwt niet zelf uit een `build:`-sectie. Bouw in dat geval eerst de image en publiceer die naar een privée registry, of gebruik bovenstaand Docker Compose-proces via SSH. Vervang daarna `build:` door de juiste `image:`-referentie in de YAML. Gebruik geen publieke registry voor privé-adresgegevens; de image bevat geen adresdata, maar de dataset wel.

## 3. Tailscale installeren

Volg de officiële instructies voor [Tailscale op TrueNAS SCALE](https://tailscale.com/kb/1483/truenas). Installeer de officiële Tailscale-app via **Apps**, gebruik een auth key uit je tailnet en kies een herkenbare hostname. Controleer dat de NAS verschijnt onder **Machines** in de Tailscale-adminconsole en beperk de tailnet-ACL's tot de twee bedoelde gebruikers en hun apparaten.

Voor deze specifieke koppeling met de meegeleverde `network_mode: host`-compose zijn er twee mogelijkheden:

- **Tailscale rechtstreeks op de TrueNAS Linux-host:** gebruik de host-CLI in stap 4.
- **De officiële Tailscale-app in Docker:** zet in de Tailscale-app **Userspace uit** en **Host Network aan**. De Tailscale-container deelt dan de netwerkstack van de NAS en kan Serve naar `127.0.0.1:8765` laten wijzen. Voer de Serve-opdracht in stap 4 uit binnen die container. Als je Userspace wilt behouden, gebruik dan een aparte Tailscale-sidecar in hetzelfde Docker-netwerk als de app; de host-networkcompose is daar niet ongewijzigd voor bedoeld.

Zorg dat HTTPS-certificaten voor je tailnet zijn ingeschakeld. Raadpleeg ook de documentatie over [Tailscale Serve](https://tailscale.com/kb/1312/serve) en de officiële handleiding voor [een privé-webserver met Docker](https://tailscale.com/docs/solutions/host-private-server-docker).

## 4. Alleen privé serveren

Bij een directe Tailscale-installatie op de Linux-host start je Serve op de lokale app-poort:

```bash
sudo tailscale serve --bg 8765
```

Bij de officiële Tailscale-app met **Host Network** zoek je eerst de containernaam en voer je dezelfde opdracht daarin uit:

```bash
docker ps --format '{{.Names}}' | grep -i tailscale
docker exec <tailscale-container> tailscale serve --bg 8765
```

Vervang `<tailscale-container>` door de gevonden naam. Op oudere versies zonder `--bg` gebruik je bijvoorbeeld `sudo tailscale serve --https=443 8765` op de host; raadpleeg `tailscale serve --help` voor de ondersteunde vorm. De resulterende URL heeft de vorm `https://<nas-hostname>.<tailnet>.ts.net`.

**Gebruik uitsluitend Serve, niet Funnel.** Zet Funnel uit voor deze poort en maak geen publieke firewall- of routerpoort open. Serve is bedoeld voor je tailnet; Funnel zou de adressen publiek op internet zetten. Controleer met `tailscale serve status` (of via `docker exec` in de Tailscale-container) de Serve-status en test de URL vanaf beide Tailscale-apparaten.

De app controleert bij `AUTH_MODE=tailscale` op `Tailscale-User-Login` en optioneel op `ALLOWED_USERS`. Als je de app tijdelijk lokaal zonder Tailscale test, gebruik dan `AUTH_MODE=none` alleen met `HOST=127.0.0.1`.

## 5. PWA installeren en beheren

Open de Serve-URL op je telefoon of computer en kies in de browser **Installeren** of **Aan startscherm toevoegen**. De service worker cachet alleen de applicatieschil; API-verzoeken en adresgegevens worden niet offline gecachet.

Voor updates:

```bash
docker compose up --build -d
```

Maak regelmatig een JSON-export via **Import / export**. Gebruik daarnaast TrueNAS-snapshots van de dataset. Voor een consistente bestandsback-up stop je de app kort of gebruik je een SQLite-back-up; bij het kopiëren van een levende database moeten ook eventuele `-wal`- en `-shm`-bestanden worden meegenomen.

## Beveiligingscontrole

- Geen `0.0.0.0`-binding in de productie-compose.
- Geen Funnel, publieke ingress of open routerpoort.
- Geen identiteitsheaders vertrouwen wanneer de app niet via loopback en Tailscale Serve wordt bereikt.
- Geen echte namen, adressen, auth keys of import-tokens in Git committen.
- Tailscale ACL's en `ALLOWED_USERS` beide beperken tot jou en je partner.
