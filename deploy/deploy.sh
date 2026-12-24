#!/bin/sh
# Deploys the harness to its host: copies the code, builds the image, runs the tests in it, starts
# the manager and panel, builds the images of its sources' tool servers, and submits the
# deployment's config (deploy/submit.sh). Safe to run again. Usage: deploy/deploy.sh <settings file>, the
# install's settings (deploy/settings.example.env says what they are).
set -eu
settings=$(cd "$(dirname "${1:?usage: deploy/deploy.sh <settings file>}")" && pwd)/$(basename "$1")
. "$settings"
: "${HARNESS_SSH_HOST:?}" "${HARNESS_HOME:?}" "${HARNESS_MODEL_URL:?}" "${HARNESS_MODEL:?}"
: "${HARNESS_REVIEWER_CONTAINER:?}" "${HARNESS_REVIEWER_URL:?}" "${HARNESS_REVIEWER_MODEL:?}"
HOST=$HARNESS_SSH_HOST
cd "$(dirname "$0")/.."

ssh "$HOST" "mkdir -p '$HARNESS_HOME/app'"
rsync -a --delete --exclude .git --exclude __pycache__ --exclude .pytest_cache --exclude node_modules --exclude dist ./ "$HOST:$HARNESS_HOME/app/"
rsync -a "$settings" "$HOST:$HARNESS_HOME/settings.env"

ssh "$HOST" "HARNESS_HOME='$HARNESS_HOME' REVIEWER='$HARNESS_REVIEWER_CONTAINER' sh -s" <<'REMOTE'
set -eu
cd "$HARNESS_HOME"
# Made here first, as the harness's user, so Docker never creates them as root.
mkdir -p config data run secrets panel
chmod 700 secrets panel data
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
docker compose --env-file ../settings.env -f deploy/compose.yaml up -d --force-recreate
REMOTE

# The images businesses' tool servers run, built on the host from their own repos, at the commits
# the sources file pins (harness/sources.py), each one's tests run in it with no network.
if [ -n "${HARNESS_SOURCES:-}" ]; then
  python3 -I harness/sources.py build "$(dirname "$settings")/$HARNESS_SOURCES" "$HOST" "$HARNESS_HOME"
fi

# Without --remove: a deploy never takes an agent away unseen (deploy/submit.sh says how).
deploy/submit.sh "$settings"
