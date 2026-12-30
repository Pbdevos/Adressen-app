#!/usr/bin/env bash
set -Eeuo pipefail

APP_NAME="${ADRESSEN_APP_NAME:-adressen}"
IMAGE_REPOSITORY="${ADRESSEN_IMAGE_REPOSITORY:-pbdevos/adressen-app}"
IMAGE_TAG="${ADRESSEN_IMAGE_TAG:-latest}"
IMAGE="ghcr.io/${IMAGE_REPOSITORY}:${IMAGE_TAG}"
BACKUP_SCRIPT="${ADRESSEN_BACKUP_SCRIPT:-/mnt/FamilyMedia/apps/adressen/config/daily-backup.py}"
HEALTH_URL="${ADRESSEN_HEALTH_URL:-http://127.0.0.1:8765/api/health}"
HEALTH_ATTEMPTS="${ADRESSEN_HEALTH_ATTEMPTS:-12}"
HEALTH_SLEEP="${ADRESSEN_HEALTH_SLEEP:-5}"
LOCK_FILE="${ADRESSEN_LOCK_FILE:-/tmp/adressen-truenas-update.lock}"

log() {
  printf '%s %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*"
}

for command_name in midclt python3 curl flock docker; do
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

wait_for_image() {
  local attempt new_image_id
  for ((attempt = 1; attempt <= HEALTH_ATTEMPTS; attempt++)); do
    if new_image_id=$(get_running_image_id) && [ "$new_image_id" = "$remote_image_id" ]; then
      return 0
    fi
    if [ "$attempt" -lt "$HEALTH_ATTEMPTS" ]; then
      sleep "$HEALTH_SLEEP"
    fi
  done
  return 1
}

get_app_state() {
  local query_filter apps_json
  query_filter=$(APP_NAME="$APP_NAME" python3 -c 'import json, os; print(json.dumps([["name", "=", os.environ["APP_NAME"]]]))') || return 1
  apps_json=$(midclt call app.query "$query_filter") || return 1
  printf '%s' "$apps_json" | APP_NAME="$APP_NAME" python3 -c '
import json
import os
import sys

apps = json.load(sys.stdin)
matches = [app for app in apps if app.get("name") == os.environ["APP_NAME"]]
if len(matches) != 1:
    raise SystemExit("Verwacht precies één TrueNAS-app met deze naam")
print(matches[0].get("state", ""))
'
}

get_registry_token() {
  local token_json
  token_json=$(curl -fsS --max-time 20 "https://ghcr.io/token?service=ghcr.io&scope=repository:${IMAGE_REPOSITORY}:pull") || return 1
  printf '%s' "$token_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["token"])'
}

get_remote_image_id() {
  local token index_json manifest_digest manifest_json
  token=$(get_registry_token) || return 1
  index_json=$(curl -fsS --max-time 20 \
    -H "Authorization: Bearer $token" \
    -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json' \
    "https://ghcr.io/v2/${IMAGE_REPOSITORY}/manifests/${IMAGE_TAG}") || return 1
  manifest_digest=$(printf '%s' "$index_json" | python3 -c '
import json
import platform
import sys

machine = platform.machine().lower()
architecture = {"x86_64": "amd64", "aarch64": "arm64", "armv7l": "arm"}.get(machine, machine)
data = json.load(sys.stdin)
matches = [
    manifest for manifest in data.get("manifests", [])
    if manifest.get("platform", {}).get("os") == "linux"
    and manifest.get("platform", {}).get("architecture") == architecture
]
if len(matches) != 1:
    raise SystemExit(f"Geen unieke Linux/{architecture}-manifest gevonden")
print(matches[0]["digest"])
') || return 1
  manifest_json=$(curl -fsS --max-time 20 \
    -H "Authorization: Bearer $token" \
    -H 'Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json' \
    "https://ghcr.io/v2/${IMAGE_REPOSITORY}/manifests/${manifest_digest}") || return 1
  printf '%s' "$manifest_json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["config"]["digest"])'
}

get_running_image_id() {
  local container_count container_id
  container_count=$(docker ps --filter name="$APP_NAME" --format '{{.ID}}' | wc -l) || return 1
  if [ "$container_count" -ne 1 ]; then
    log "Verwacht precies één draaiende container voor $APP_NAME, gevonden: $container_count" >&2
    return 1
  fi
  container_id=$(docker ps --filter name="$APP_NAME" --format '{{.ID}}') || return 1
  docker inspect --format '{{.Image}}' "$container_id"
}

log "Controleren op een nieuwe image voor $APP_NAME"
if ! app_state=$(get_app_state); then
  log "De TrueNAS-appstatus kon niet worden gelezen"
  exit 1
fi
if [ "$app_state" != "RUNNING" ]; then
  log "App $APP_NAME staat op $app_state; update overgeslagen"
  exit 0
fi

if ! current_image_id=$(get_running_image_id); then
  log "De image van de draaiende container kon niet worden gelezen"
  exit 1
fi
if ! remote_image_id=$(get_remote_image_id); then
  log "De remote image-ID kon niet worden opgehaald"
  exit 1
fi

if [ "$current_image_id" = "$remote_image_id" ]; then
  log "Geen update nodig"
  exit 0
fi

log "Update gevonden: draaiend $current_image_id, remote $remote_image_id"
if [ ! -f "$BACKUP_SCRIPT" ]; then
  log "Back-upscript ontbreekt: $BACKUP_SCRIPT"
  exit 1
fi

log "Back-up maken vóór de update"
if ! python3 "$BACKUP_SCRIPT"; then
  log "Back-up mislukt; update niet gestart"
  exit 1
fi

log "Nieuwe image ophalen: $IMAGE"
if ! docker pull "$IMAGE"; then
  log "Image ophalen mislukt; redeploy niet gestart"
  exit 1
fi

log "$APP_NAME via TrueNAS herstarten"
if ! midclt call --job app.redeploy "$APP_NAME" >/dev/null; then
  log "Redeploy mislukt; controleer TrueNAS Apps en de containerlogs"
  exit 1
fi

log "Wachten op een geslaagde health check"
if ! wait_for_health; then
  log "Health check mislukt na de update; controleer TrueNAS Apps en de containerlogs"
  exit 1
fi

log "Wachten tot de nieuwe image draait"
if ! wait_for_image; then
  log "De draaiende image komt na de redeploy niet overeen met remote $remote_image_id"
  exit 1
fi

log "Update succesvol afgerond"
