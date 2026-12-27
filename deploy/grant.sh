#!/bin/sh
# Runs a project's own push to the harness with a token of its set's, made for that one push and
# revoked after it, so nothing is placed by hand (the user's rule, 2026-12-25). Makes the set first
# if the harness hasn't one. Usage:
#
#   deploy/grant.sh <settings file> <set> <command> [<argument>...]
#
# The command is given HARNESS_URL, HARNESS_TOKEN (the set's) and HARNESS_PIN (the panel's key, for
# curl's --pinnedpubkey), as demo/push.sh takes them. The admin token is read from the host over ssh,
# into a file only this user can read, gone after; it never reaches the command.
set -eu
settings=$(cd "$(dirname "${1:?usage: deploy/grant.sh <settings file> <set> <command>...}")" && pwd)/$(basename "$1")
set_name=${2:?usage: deploy/grant.sh <settings file> <set> <command>...}
shift 2
[ $# -gt 0 ] || { echo "Give the command to run." >&2; exit 64; }
. "$settings"
: "${HARNESS_SSH_HOST:?}" "${HARNESS_HOME:?}" "${PANEL_ADDRESS:?}"
work=$(mktemp -d)
umask 077
printf 'Authorization: Bearer %s\n' "$(ssh "$HARNESS_SSH_HOST" "cat '$HARNESS_HOME/api/admin-token'")" > "$work/auth"
pin=sha256//$(ssh "$HARNESS_SSH_HOST" "cat '$HARNESS_HOME/panel/cert.pem'" | openssl x509 -pubkey -noout \
  | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | openssl base64)
url=https://$PANEL_ADDRESS:8443
api=$url/apis/harness.openp41ge.dev/v1
admin() { # <method> <path> [<json>]: the status, with the answer in $work/answer.
  curl -sS -k --pinnedpubkey "$pin" -H "@$work/auth" -X "$1" -o "$work/answer" -w '%{http_code}' \
    ${3:+-H 'Content-Type: application/json'} ${3:+--data-binary "$3"} "$api$2"
}
token_id=
finish() {
  [ -n "$token_id" ] && admin DELETE "/sets/$set_name/tokens/$token_id" >/dev/null
  rm -rf "$work"
}
trap finish EXIT
status=$(admin POST /sets "{\"name\": \"$set_name\"}")
case $status in
  201) echo "$set_name: made." ;;
  409) ;;
  *) echo "$set_name: not made ($status): $(cat "$work/answer")" >&2; exit 1 ;;
esac
status=$(admin POST "/sets/$set_name/tokens" '{"label": "deploy/grant.sh, for one push", "hours": 1}')
[ "$status" = 201 ] || { echo "No token for $set_name ($status): $(cat "$work/answer")" >&2; exit 1; }
token_id=$(sed -n 's/.*"id": *"\([^"]*\)".*/\1/p' "$work/answer")
token=$(sed -n 's/.*"token": *"\([^"]*\)".*/\1/p' "$work/answer")
rm -f "$work/answer"
HARNESS_URL=$url HARNESS_TOKEN=$token HARNESS_PIN=$pin "$@"
