# API en agent-import

Alle API-paden zijn relatief aan de app-URL. Mutaties gebruiken JSON en dezelfde origin als de PWA. Er is geen CORS-toestemming voor willekeurige websites.

## Authenticatie

| Modus | Werking |
| --- | --- |
| `AUTH_MODE=none` | Alleen voor lokale tests op loopback. De UI stuurt een zelfgekozen weergavenaam in `X-User-Name`; dit is geen authenticatie. |
| `AUTH_MODE=tailscale` | Vereist `Tailscale-User-Login`, controleert optioneel `ALLOWED_USERS` en gebruikt `Tailscale-User-Name` voor het activiteitenlog. Gebruik dit alleen achter Tailscale Serve met een loopback-binding. |
| Import-token | Als `IMPORT_TOKEN` is gezet, accepteert alleen `POST /api/import` ook `Authorization: Bearer <token>`. De token geeft geen lees- of andere schrijftoegang. |

## Eindpunten

| Methode | Pad | Doel |
| --- | --- | --- |
| `GET` | `/api/health` | Statuscontrole zonder authenticatie. |
| `GET` | `/api/session` | Huidige gebruiker en authenticatiemodus. |
| `GET` | `/api/push/config` | Publieke VAPID-sleutel en pushstatus; optioneel met `endpoint` voor de status van dat abonnement. `enabled` geeft aan of het abonnement bestaat en `debugEnabled` of de automatische vijfminutentest aanstaat. |
| `PUT` | `/api/push/subscription` | Pushabonnement, tijdzone en status van de automatische test (`debug`) registreren of bijwerken. |
| `DELETE` | `/api/push/subscription` | Pushabonnement met de opgegeven `endpoint` verwijderen. |
| `POST` | `/api/push/test` | Een directe test sturen naar een geregistreerd abonnement via body `{"endpoint": "https://..."}`. Dit wijzigt het automatische testritme niet. |
| `GET` | `/api/addresses` | Alle adressen; optioneel `search`, `year` en `card_status=all|with|without`. |
| `POST` | `/api/addresses` | Nieuw adres aanmaken. |
| `GET` | `/api/addresses/{id}` | Eén adres ophalen. |
| `PUT` | `/api/addresses/{id}` | Adres en jaren vervangen. |
| `DELETE` | `/api/addresses/{id}` | Adres verwijderen. |
| `POST` | `/api/addresses/{id}/christmas-cards` | Body `{"year": 2026}`; jaar als verstuurde kerstkaart markeren. |
| `DELETE` | `/api/addresses/{id}/christmas-cards/{year}` | Markering voor verstuurde kerstkaart verwijderen. |
| `GET` | `/api/activities?limit=40` | Nieuwste activiteitengroepen, maximaal 100, plus `total` voor het totale aantal groepen. Activiteiten van dezelfde gebruiker met hetzelfde actietype binnen een venster van 24 uur worden samengevoegd; `count` vermeldt het aantal onderliggende activiteiten. |
| `GET` | `/api/export?format=xlsx|txt` | Alle adressen downloaden als Excel (.xlsx) of tekst. |
| `POST` | `/api/import` | Adressen valideren en in één transactie importeren. |

## Adresobject

```json
{
  "firstName": "Jan",
  "lastName": "Jansen",
  "street": "Dorpsstraat",
  "houseNumber": "12",
  "postalCode": "1234 AB",
  "city": "Amsterdam",
  "category": "familie",
  "christmasYears": [2025, 2026]
}
```

Minimaal `firstName` of `lastName` is verplicht. `category` kan `familie`, `vrienden` (Vrienden/collega's) of `overig` zijn; zonder categorie wordt `overig` gebruikt. De jaren in `christmasYears` markeren verstuurde kerstkaarten. Jaren moeten vier cijfers hebben en tussen 1900 en 2200 liggen. Nederlandse veldnamen, waaronder `categorie`, en een gecombineerd veld zoals `straat_huisnummer` worden ook geaccepteerd.

## Import vanuit een gekoppelde agent

Zet `IMPORT_TOKEN` alleen via een geheime omgevingsvariabele op de NAS. Gebruik daarna bijvoorbeeld vanaf een vertrouwde machine binnen de tailnet:

```bash
curl --fail-with-body -X POST "https://<nas-hostname>.<tailnet>.ts.net/api/import" \
  -H "Authorization: Bearer $IMPORT_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @adressen.json
```

`adressen.json` kan een lijst zijn of een object met een `addresses`-lijst. Ook kan de body `{"text": "Voornaam: Jan\nAchternaam: Jansen\n..."}` bevatten. Voor platte tekst gebruik je `Content-Type: text/plain` of `text/csv`.

De token wordt niet gelogd en wordt niet door de PWA gebruikt. Deel de echte waarde niet in een chat, issue, PR of repository. Zonder een TrueNAS- of andere geschikte connector kan een chat-agent niet zelf naar de NAS schrijven; de API is het aansluitpunt voor zo'n latere koppeling.

## Importgedrag

- Alle regels worden vóór de transactie gevalideerd.
- Een meegegeven bestaand `id` heeft voorrang.
- Zonder ID wordt gezocht op voornaam, achternaam, straat, huisnummer, postcode en plaats, hoofdletterongevoelig.
- Bij een match worden adresvelden bijgewerkt en kerstkaartjaren samengevoegd.
- Zonder match wordt een nieuw adres aangemaakt.
- Er worden geen adressen verwijderd door een import.
- De activiteit `imported` vermeldt het aantal ontvangen, nieuwe en bijgewerkte adressen.
