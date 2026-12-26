#!/bin/sh
# Deploys the harness to its host: copies the code, builds the image, runs the tests in it, starts
# the manager and panel, builds the images of its sources' tool servers, and submits the
# deployment's config (deploy/submit.sh). Safe to run again. Usage: deploy/deploy.sh <settings file> [--force],
# the install's settings (deploy/settings.example.env says what they are).
#
# Before the manager is replaced it's drained (harness/drain.py; the user's choice, 2026-12-26): it
# starts nothing new and its live runs finish, for up to HARNESS_DRAIN_SECONDS (30 minutes unless
# set). If they don't, the deploy stops and the harness carries on, unless --force, when they're cut
# off and started again once it's back.
set -eu
settings=$(cd "$(dirname "${1:?usage: deploy/deploy.sh <settings file> [--force]}")" && pwd)/$(basename "$1")
force=0
[ "${2:-}" = --force ] && force=1
. "$settings"
: "${HARNESS_SSH_HOST:?}" "${HARNESS_HOME:?}" "${HARNESS_MODEL_URL:?}" "${HARNESS_MODEL:?}"
: "${HARNESS_REVIEWER_CONTAINER:?}" "${HARNESS_REVIEWER_URL:?}" "${HARNESS_REVIEWER_MODEL:?}"
HOST=$HARNESS_SSH_HOST
cd "$(dirname "$0")/.."

ssh "$HOST" "mkdir -p '$HARNESS_HOME/app'"
rsync -a --delete --exclude .git --exclude __pycache__ --exclude .pytest_cache --exclude node_modules --exclude dist ./ "$HOST:$HARNESS_HOME/app/"
rsync -a "$settings" "$HOST:$HARNESS_HOME/settings.env"

ssh "$HOST" "HARNESS_HOME='$HARNESS_HOME' REVIEWER='$HARNESS_REVIEWER_CONTAINER' DRAIN='${HARNESS_DRAIN_SECONDS:-1800}' FORCE='$force' sh -s" <<'REMOTE'
set -eu
cd "$HARNESS_HOME"
# Made here first, as the harness's user, so Docker never creates them as root.
mkdir -p config run run/egress secrets panel api state
chmod 700 secrets panel api state
if [ ! -f manager.env ]; then
  umask 077
  echo "HARNESS_MANAGER_TOKEN=$(head -c 32 /dev/urandom | base64 | tr -d "/+=")" > manager.env
fi
[ -d config/.git ] || git -C config init -q -b main
cd app
docker build -q -t harness:dev . >/dev/null
docker run --rm --network none harness:dev python -m pytest -q -p no:cacheprovider
# The reviewer joins the manager on the review network (its own port stays on localhost only).
docker network inspect harness-review >/dev/null 2>&1 || docker network create --internal harness-review >/dev/null
docker network inspect harness-review -f "{{range .Containers}}{{.Name}} {{end}}" | grep -q "$REVIEWER" \
  || docker network connect harness-review "$REVIEWER"
# Drained first, so nothing's cut off (a manager from before draining existed is replaced as it is).
if docker ps --format '{{.Names}}' | grep -qx harness-manager && docker exec harness-manager python -c 'import harness.drain' 2>/dev/null; then
  if ! docker exec harness-manager python -m harness.drain --wait "$DRAIN"; then
    if [ "$FORCE" != 1 ]; then echo "Not deployed: runs are still going (above). Deploy again later, or with --force." >&2; exit 1; fi
    echo "Deploying anyway (--force): the runs cut off start again once the manager's back."
  fi
fi
if ! docker compose --env-file ../settings.env -f deploy/compose.yaml up -d --force-recreate; then
  docker exec harness-manager python -m harness.drain --off 2>/dev/null || true
  exit 1
fi
# (The manager's old network, with a way out, from before it went behind a relay: gone once unused.)
docker network rm harness-models >/dev/null 2>&1 || true
# Tool servers' old ways out, the open internet, before the egress relay (2026-12-26): each goes once
# nothing's on it (a tool server with egress is restarted onto its new network on its next run).
for old in $(docker network ls --format '{{.Name}}' | grep '^harness-egress-' || true); do
  docker network rm "$old" >/dev/null 2>&1 || true
done
REMOTE

# The images businesses' tool servers run, built on the host from their own repos, at the commits
# the sources file pins (harness/sources.py), each one's tests run in it with no network.
if [ -n "${HARNESS_SOURCES:-}" ]; then
  python3 -I harness/sources.py build "$(dirname "$settings")/$HARNESS_SOURCES" "$HOST" "$HARNESS_HOME"
fi

# Without --remove: a deploy never takes an agent away unseen (deploy/submit.sh says how).
deploy/submit.sh "$settings"
