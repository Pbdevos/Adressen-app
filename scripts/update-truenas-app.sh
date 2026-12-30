#!/usr/bin/env bash
set -Eeuo pipefail

APP_NAME="${ADRESSEN_APP_NAME:-adressen}"
BACKUP_SCRIPT="${ADRESSEN_BACKUP_SCRIPT:-/mnt/FamilyMedia/apps/adressen/config/daily-backup.py}"
HEALTH_URL="${ADRESSEN_HEALTH_URL:-http://127.0.0.1:8765/api/health}"
HEALTH_ATTEMPTS="${ADRESSEN_HEALTH_ATTEMPTS:-12}"
HEALTH_SLEEP="${ADRESSEN_HEALTH_SLEEP:-5}"
LOCK_FILE="${ADRESSEN_LOCK_FILE:-/tmp/adressen-truenas-update.lock}"

log() {
  printf '%s %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*"
}

for command_name in midclt python3 curl flock; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    log "Vereist opdracht ontbreekt: $command_name"
    exit 1
  fi
done

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log "Een andere update is al bezig"
  exit 0
fi

wait_for_health() {
  local attempt
  for ((attempt = 1; attempt <= HEALTH_ATTEMPTS; attempt++)); do
    if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
      return 0
    fi
    if [ "$attempt" -lt "$HEALTH_ATTEMPTS" ]; then
      sleep "$HEALTH_SLEEP"
    fi
  done
  return 1
}

log "Controleren op een nieuwe image voor $APP_NAME"
if ! midclt call app.outdated_docker_images "$APP_NAME" >/dev/null; then
  log "TrueNAS kon de imagestatus niet controleren"
  exit 1
fi

query_filter=$(APP_NAME="$APP_NAME" python3 -c 'import json, os; print(json.dumps([["name", "=", os.environ["APP_NAME"]]]))')
if ! apps_json=$(midclt call app.query "$query_filter"); then
  log "De TrueNAS-app kon niet worden opgezocht"
  exit 1
fi

if ! update_available=$(printf '%s' "$apps_json" | APP_NAME="$APP_NAME" python3 -c '
import json
import os
import sys

apps = json.load(sys.stdin)
matches = [app for app in apps if app.get("name") == os.environ["APP_NAME"]]
if len(matches) != 1:
    raise SystemExit("Verwacht precies één TrueNAS-app met deze naam")
value = matches[0].get("image_updates_available")
if not isinstance(value, bool):
    raise SystemExit("TrueNAS heeft geen geldige image_updates_available-waarde teruggegeven")
print("true" if value else "false")
'); then
  log "De update-status kon niet worden gelezen"
  exit 1
fi

if [ "$update_available" != "true" ]; then
  log "Geen update nodig"
  exit 0
fi

if [ ! -f "$BACKUP_SCRIPT" ]; then
  log "Back-upscript ontbreekt: $BACKUP_SCRIPT"
  exit 1
fi

log "Back-up maken vóór de update"
if ! python3 "$BACKUP_SCRIPT"; then
  log "Back-up mislukt; update niet gestart"
  exit 1
fi

log "Nieuwe image ophalen en $APP_NAME via TrueNAS herstarten"
if ! midclt call -job app.redeploy "$APP_NAME"; then
  log "Redeploy mislukt; controleer TrueNAS Apps en de containerlogs"
  exit 1
fi

log "Wachten op een geslaagde health check"
if ! wait_for_health; then
  log "Health check mislukt na de update; controleer TrueNAS Apps en de containerlogs"
  exit 1
fi

log "Update succesvol afgerond"
