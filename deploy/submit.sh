#!/bin/sh
# Submits the deployment's config (its sets, their tool servers and agents) to the harness, where
# it replaces the config, once all of it is checked (harness/submit.py). deploy.sh runs it after
# each deploy; run it by hand after changing an agent. Usage:
#
#   deploy/submit.sh <settings file> [--check] [--remove]
#
# --check says what would change and changes nothing. A submission that would remove a set, a
# tool server or an agent lists them and changes nothing, unless --remove is given.
set -eu
settings=$(cd "$(dirname "${1:?usage: deploy/submit.sh <settings file> [--check] [--remove]}")" && pwd)/$(basename "$1")
shift
. "$settings"
: "${HARNESS_SSH_HOST:?}"
apply=--apply
remove=
for option in "$@"; do
  case $option in
    --check) apply= ;;
    --remove) remove=--remove ;;
    *) echo "Unknown option $option." >&2; exit 64 ;;
  esac
done
here=$(cd "$(dirname "$0")/.." && pwd)
if [ -n "${HARNESS_CONFIG_DIR:-}" ]; then
  config=$(cd "$(dirname "$settings")/$HARNESS_CONFIG_DIR" && pwd)
elif [ -z "${HARNESS_SOURCES:-}" ]; then
  config=$here/examples/config
else
  config=-
fi
# The sets kept in businesses' own repos (harness/sources.py), beside the deployment's own: all of
# them are submitted at once, as a submission replaces every set.
if [ -n "${HARNESS_SOURCES:-}" ]; then
  combined=$(mktemp -d)
  trap 'rm -rf "$combined"' EXIT
  python3 -I "$here/harness/sources.py" config "$(dirname "$settings")/$HARNESS_SOURCES" "$config" "$combined/config"
  config=$combined/config
fi
# Only sets/, and no hidden files or macOS's extended attributes.
COPYFILE_DISABLE=1 tar -C "$config" --exclude '.*' -cf - sets \
  | ssh "$HARNESS_SSH_HOST" "docker exec -i harness-manager python -m harness.submit $apply $remove"
