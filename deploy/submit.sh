#!/bin/sh
# Applies the deployment's sets (each set's set.yaml, tool servers and agents) to the harness
# through its config API (harness/api.py), the one way config comes in. deploy.sh runs it after
# each deploy; run it by hand after changing an agent. Usage:
#
#   deploy/submit.sh <settings file> [--check] [--remove]
#
# Each set is applied whole, as manifests, once all of it is checked; a set the harness doesn't
# have yet is made first. --check says what would change and changes nothing. An apply that would
# remove a tool server or an agent lists it and changes nothing, unless --remove is given. Sets on
# the harness that aren't the deployment's (applied by their own projects) are left as they are.
#
# It calls the panel's HTTPS port (PANEL_ADDRESS) with the admin token, both read from the host over
# ssh, so nothing is placed by hand: the token goes in a file only this user can read, gone after,
# and the panel's certificate is pinned by its key.
set -eu
settings=$(cd "$(dirname "${1:?usage: deploy/submit.sh <settings file> [--check] [--remove]}")" && pwd)/$(basename "$1")
shift
. "$settings"
: "${HARNESS_SSH_HOST:?}" "${HARNESS_HOME:?}" "${PANEL_ADDRESS:?}"
dry=false
prune=false
for option in "$@"; do
  case $option in
    --check) dry=true ;;
    --remove) prune=true ;;
    *) echo "Unknown option $option." >&2; exit 64 ;;
  esac
done
here=$(cd "$(dirname "$0")/.." && pwd)
if [ -n "${HARNESS_CONFIG_DIR:-}" ]; then
  config=$(cd "$(dirname "$settings")/$HARNESS_CONFIG_DIR" && pwd)
elif [ -z "${HARNESS_SOURCES:-}" ]; then
  echo "No sets of the deployment's own to apply (HARNESS_CONFIG_DIR, HARNESS_SOURCES)."
  exit 0
else
  config=-
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
chmod 700 "$work"
# The sets kept in businesses' own repos (harness/sources.py), beside the deployment's own.
if [ -n "${HARNESS_SOURCES:-}" ]; then
  python3 -I "$here/harness/sources.py" config "$(dirname "$settings")/$HARNESS_SOURCES" "$config" "$work/config"
  config=$work/config
fi

# The admin token, as a header file, and the key the panel's certificate holds.
umask 077
printf 'Authorization: Bearer %s\n' "$(ssh "$HARNESS_SSH_HOST" "cat '$HARNESS_HOME/api/admin-token'")" > "$work/auth"
pin=$(ssh "$HARNESS_SSH_HOST" "cat '$HARNESS_HOME/panel/cert.pem'" | openssl x509 -pubkey -noout \
  | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | openssl base64)
api="https://$PANEL_ADDRESS:8443/apis/harness.openp41ge.dev/v1"
# call <method> <path> [<file to send>]: the status, with the answer in $work/answer.
call() {
  curl -sS -k --pinnedpubkey "sha256//$pin" -H "@$work/auth" -X "$1" -o "$work/answer" -w '%{http_code}' \
    ${3:+--data-binary "@$3"} ${3:+-H 'Content-Type: application/yaml'} "$api$2"
}

# The manager may still be starting, just after a deploy.
tries=0
until status=$(call GET /sets 2>/dev/null) && [ "$status" = 200 ]; do
  tries=$((tries + 1))
  if [ $tries -ge 30 ]; then echo "The harness's config API isn't answering (last: ${status:-no answer})." >&2; exit 1; fi
  sleep 2
done
cp "$work/answer" "$work/sets"

# A set's files as manifests: each file's settings, indented, as its spec.
manifest() { # <kind> <name> <set or empty> <file>
  printf 'apiVersion: harness.openp41ge.dev/v1\nkind: %s\nmetadata: {name: %s%s}\nspec:\n' "$1" "$2" "${3:+, set: $3}"
  grep -v '^---[[:space:]]*$' "$4" | sed 's/^/  /'
  printf '\n---\n'
}

failed=0
for folder in "$config"/sets/*/; do
  [ -d "$folder" ] || continue
  set_name=$(basename "$folder")
  out=$work/$set_name.yaml
  manifest Set "$set_name" "" "$folder/set.yaml" > "$out"
  for file in "$folder"tools/*.yaml; do [ -f "$file" ] && manifest ToolServer "$(basename "$file" .yaml)" "$set_name" "$file" >> "$out"; done
  for file in "$folder"agents/*.yaml; do [ -f "$file" ] && manifest Agent "$(basename "$file" .yaml)" "$set_name" "$file" >> "$out"; done
  if ! grep -q "\"$set_name\"" "$work/sets"; then
    if [ "$dry" = true ]; then
      echo "$set_name: would be made, then applied (a check can't check a set the harness doesn't have yet)."
      continue
    fi
    printf '{"name": "%s"}' "$set_name" > "$work/new"
    status=$(curl -sS -k --pinnedpubkey "sha256//$pin" -H "@$work/auth" -H 'Content-Type: application/json' \
      -X POST --data-binary "@$work/new" -o "$work/answer" -w '%{http_code}' "$api/sets")
    if [ "$status" != 201 ]; then echo "$set_name: not made ($status): $(cat "$work/answer")"; failed=1; continue; fi
    echo "$set_name: made."
  fi
  status=$(call PUT "/sets/$set_name?dryRun=$dry&prune=$prune" "$out")
  echo "$set_name ($status): $(cat "$work/answer")"
  [ "$status" = 200 ] || failed=1
done
exit $failed
