#!/usr/bin/env bash
# One check of the running coordinator, fired every minute by
# aca-gx10-coordinator-watch.timer.
#
# From 2026-11-16 to 2026-12-26 the coordinator ran without its database. The
# container had used up its restart budget; systemd still called the unit active
# (oneshot + RemainAfterExit), and the API's healthcheck only reads the status
# code of /health, which is 200 with "db":"unreachable" in the body.
#
# Exit status is the alert channel: non-zero makes systemd fire the analyzer's
# maintenance alert. A repair always alerts; a fault that persists alerts once
# an hour, not once a minute.
set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-aca-gx10-coord}"
UNIT="${COORD_UNIT:-aca-gx10-coordinator.service}"
PODMAN="${COORD_PODMAN_BIN:-/usr/bin/podman}"
SYSTEMCTL="${COORD_SYSTEMCTL_BIN:-/usr/bin/systemctl}"
CURL="${COORD_CURL_BIN:-/usr/bin/curl}"
# Counters live in /run and reset at boot; evidence must outlive the journal.
RUN_DIR="${COORD_WATCH_RUN_DIR:-/run/aca-gx10-coordinator-watch}"
EVIDENCE_DIR="${COORD_WATCH_EVIDENCE_DIR:-/var/lib/aca-gx10-coordinator-watch}"

REPAIR_AFTER="${COORD_WATCH_REPAIR_AFTER:-3}"              # consecutive bad checks
NOT_UP_ALERT_AFTER="${COORD_WATCH_NOT_UP_ALERT_AFTER:-10}" # same, unit not active
MAX_REPAIRS="${COORD_WATCH_MAX_REPAIRS:-3}"                # per window
REPAIR_WINDOW="${COORD_WATCH_REPAIR_WINDOW_SECONDS:-21600}"
ALERT_EVERY="${COORD_WATCH_ALERT_EVERY_SECONDS:-3600}"

SERVICES=(coordinator-postgres coordinator-api cloudflared)

now="$(date +%s)"
mkdir -p "$RUN_DIR"

read_number() { cat "$RUN_DIR/$1" 2>/dev/null || echo 0; }

# Running first: podman keeps the last health result after a container exits,
# so a dead database can still inspect as "healthy".
container_state() {
  "$PODMAN" inspect --format \
    '{{if not .State.Running}}{{.State.Status}}{{else if .State.Health.Status}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
    "${PROJECT}_$1_1" 2>/dev/null || echo missing
}

# Ask the API itself, so its name lookup and credentials are covered and not
# just the database process. The body, not the status code, has the answer.
api_reaches_database() {
  local ip
  ip="$("$PODMAN" inspect --format \
    "{{(index .NetworkSettings.Networks \"${PROJECT}_coord\").IPAddress}}" \
    "${PROJECT}_coordinator-api_1" 2>/dev/null)" || return 1
  "$CURL" --silent --noproxy '*' --max-time 10 "http://$ip:8081/health" 2>/dev/null \
    | grep -q '"db": *"connected"'
}

find_problems() {
  local svc state
  problems=()
  for svc in "${SERVICES[@]}"; do
    state="$(container_state "$svc")"
    case "$state" in
      healthy|running) ;;
      *) problems+=("$svc is $state") ;;
    esac
  done
  if ((${#problems[@]} == 0)) && ! api_reaches_database; then
    problems+=("coordinator-api cannot reach its database")
  fi
}

# A repair removes the containers, and their exit codes and logs with them.
# .State only: the full inspect output carries the environment's secrets.
save_evidence() {
  local dir svc name
  dir="$EVIDENCE_DIR/$(date +%Y%m%dT%H%M%S)"
  mkdir -p "$dir"
  for svc in "${SERVICES[@]}"; do
    name="${PROJECT}_${svc}_1"
    "$PODMAN" inspect --format '{{json .State}}' "$name" >"$dir/$svc.state.json" 2>&1 || true
    "$PODMAN" logs --timestamps --tail 200 "$name" >"$dir/$svc.log" 2>&1 || true
  done
  echo "evidence saved in $dir" >&2
}

repairs_in_window() {
  local at count=0
  while read -r at; do
    ((now - at >= REPAIR_WINDOW)) || count=$((count + 1))
  done < <(cat "$RUN_DIR/repairs" 2>/dev/null)
  echo "$count"
}

alert() {
  echo "$now" >"$RUN_DIR/last_alert"
  exit 1
}

alert_at_most_hourly() {
  ((now - $(read_number last_alert) < ALERT_EVERY)) || alert
  exit 0
}

unit_state="$("$SYSTEMCTL" show "$UNIT" -p ActiveState --value)"
case "$unit_state" in
  active) find_problems ;;
  inactive|deactivating)
    # Stopped on purpose. Leave it stopped.
    rm -f "$RUN_DIR/bad" "$RUN_DIR/last_alert"
    exit 0
    ;;
  *) problems=("$UNIT is $unit_state") ;;
esac

bad="$(read_number bad)"
if ((${#problems[@]} == 0)); then
  ((bad == 0)) || echo "coordinator recovered after $bad failed checks"
  rm -f "$RUN_DIR/bad" "$RUN_DIR/last_alert"
  exit 0
fi

bad=$((bad + 1))
echo "$bad" >"$RUN_DIR/bad"
printf -v summary '%s; ' "${problems[@]}"
echo "failed check $bad: ${summary%; }" >&2

# Starting, or failed to start: systemd retries that itself. Only report it.
if [[ "$unit_state" != active ]]; then
  ((bad >= NOT_UP_ALERT_AFTER)) || exit 0
  alert_at_most_hourly
fi

((bad >= REPAIR_AFTER)) || exit 0

if (($(repairs_in_window) >= MAX_REPAIRS)); then
  echo "error: $MAX_REPAIRS repairs in ${REPAIR_WINDOW}s did not hold; not repairing again" >&2
  alert_at_most_hourly
fi

save_evidence
echo "$now" >>"$RUN_DIR/repairs"
rm -f "$RUN_DIR/bad"
# reload, not restart. Both recreate this project's containers, but a restart
# also starts whatever the unit Wants= -- including an analyzer the operator
# stopped. A reload is refused if the coordinator was stopped since the check.
if "$SYSTEMCTL" reload "$UNIT"; then
  echo "repaired: recreated the coordinator containers" >&2
else
  echo "error: reloading $UNIT failed" >&2
fi
alert
