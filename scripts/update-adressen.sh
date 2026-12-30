#!/usr/bin/env bash
set -Eeuo pipefail

APP_ROOT="${ADRESSEN_APP_ROOT:-/mnt/FamilyMedia/apps/adressen}"
SOURCE_DIR="${ADRESSEN_SOURCE_DIR:-$APP_ROOT/src}"
CONFIG_DIR="${ADRESSEN_CONFIG_DIR:-$APP_ROOT/config}"
DATA_DIR="${ADRESSEN_DATA_DIR:-$APP_ROOT/data}"
ENV_FILE="${ADRESSEN_ENV_FILE:-$CONFIG_DIR/adressen.env}"
BACKUP_SCRIPT="${ADRESSEN_BACKUP_SCRIPT:-$CONFIG_DIR/daily-backup.py}"
REMOTE="${ADRESSEN_REMOTE:-origin}"
BRANCH="${ADRESSEN_BRANCH:-main}"
HEALTH_URL="${ADRESSEN_HEALTH_URL:-http://127.0.0.1:8765/api/health}"
HEALTH_ATTEMPTS="${ADRESSEN_HEALTH_ATTEMPTS:-12}"
HEALTH_SLEEP="${ADRESSEN_HEALTH_SLEEP:-5}"
LOCK_FILE="${ADRESSEN_LOCK_FILE:-/tmp/adressen-update.lock}"
SCRIPT_SOURCE="$SOURCE_DIR/scripts/update-adressen.sh"
SCRIPT_TARGET="$CONFIG_DIR/update-adressen.sh"

log() {
  printf '%s %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*"
}

for command_name in git docker curl python3 flock install; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    log "Vereist opdracht ontbreekt: $command_name"
    exit 1
  fi
done

if [ ! -d "$SOURCE_DIR/.git" ]; then
  log "Geen Git-repository gevonden op $SOURCE_DIR"
  exit 1
fi

if [ ! -f "$ENV_FILE" ]; then
  log "Compose-omgevingsbestand ontbreekt: $ENV_FILE"
  exit 1
fi

mkdir -p "$DATA_DIR" "$CONFIG_DIR"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log "Een andere update is al bezig"
  exit 0
fi

compose=(docker compose --env-file "$ENV_FILE" --project-directory "$SOURCE_DIR" -f "$SOURCE_DIR/compose.yaml")
previous_commit=""
update_started=0
success=0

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

rollback() {
  log "Update mislukt; terugrollen naar $previous_commit"
  if ! git -C "$SOURCE_DIR" reset --hard "$previous_commit"; then
    log "De vorige Git-commit kon niet worden hersteld"
    return 1
  fi
  if ! "${compose[@]}" up -d --build; then
    log "De vorige container kon niet worden herbouwd"
    return 1
  fi
  if ! wait_for_health; then
    log "De teruggezette versie is ook niet healthy"
    return 1
  fi
  log "Rollback voltooid"
}

on_exit() {
  status=$?
  trap - EXIT
  if [ "$update_started" -eq 1 ] && [ "$success" -eq 0 ]; then
    rollback || log "Rollback is niet volledig gelukt; controleer de app handmatig"
  fi
  exit "$status"
}

trap on_exit EXIT
trap 'exit 1' INT TERM

current_branch=$(git -C "$SOURCE_DIR" branch --show-current)
if [ "$current_branch" != "$BRANCH" ]; then
  log "Verwachte branch $BRANCH, maar gevonden: $current_branch"
  exit 1
fi

previous_commit=$(git -C "$SOURCE_DIR" rev-parse HEAD)
log "Controleren op updates van $REMOTE/$BRANCH"
git -C "$SOURCE_DIR" fetch "$REMOTE" "$BRANCH"
remote_commit=$(git -C "$SOURCE_DIR" rev-parse FETCH_HEAD)

if [ "$previous_commit" = "$remote_commit" ]; then
  log "Geen update nodig"
  exit 0
fi

if ! git -C "$SOURCE_DIR" merge-base --is-ancestor "$previous_commit" "$remote_commit"; then
  log "De update is geen fast-forward; automatische update gestopt"
  exit 1
fi

if [ -n "$(git -C "$SOURCE_DIR" status --porcelain)" ]; then
  log "De bronmap heeft lokale wijzigingen; automatische update gestopt"
  exit 1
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

update_started=1
log "Update installeren van $previous_commit naar $remote_commit"
if ! git -C "$SOURCE_DIR" pull --ff-only "$REMOTE" "$BRANCH"; then
  log "Git pull mislukt"
  exit 1
fi

if ! "${compose[@]}" up -d --build; then
  log "Containerbuild of -start mislukt"
  exit 1
fi

log "Wachten op een geslaagde health check"
if ! wait_for_health; then
  log "Health check mislukt"
  exit 1
fi

if [ -f "$SCRIPT_SOURCE" ] && [ "$SCRIPT_SOURCE" != "$SCRIPT_TARGET" ]; then
  if install -m 700 "$SCRIPT_SOURCE" "$CONFIG_DIR/.update-adressen.sh.new" && mv "$CONFIG_DIR/.update-adressen.sh.new" "$SCRIPT_TARGET"; then
    log "Updatescript voor de volgende run bijgewerkt"
  else
    log "Waarschuwing: updatescript kon niet worden gekopieerd"
    rm -f "$CONFIG_DIR/.update-adressen.sh.new"
  fi
fi

success=1
log "Update succesvol afgerond"
