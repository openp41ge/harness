#!/bin/sh
# Pushes the demo to a harness through its config API, with the demo set's own token, as a
# business's CI or administrator would. Usage:
#
#   HARNESS_URL=https://<panel>:8443 HARNESS_TOKEN=hst_... HARNESS_PIN=sha256//<key hash> demo/push.sh [--check]
#
# HARNESS_PIN is the hash of the key the panel's certificate holds (it makes its own), checked
# instead of a certificate authority. The tool server's image is named by the digest
# ghcr.io/openp41ge/harness-demo:latest has now (or HARNESS_DEMO_IMAGE, given as name@sha256:...),
# so what runs is exactly what was pushed. --check says what would change, and changes nothing.
set -eu
: "${HARNESS_URL:?}" "${HARNESS_TOKEN:?}" "${HARNESS_PIN:?}"
dry=false
[ "${1:-}" = --check ] && dry=true
here=$(cd "$(dirname "$0")" && pwd)
repo=openp41ge/harness-demo
if [ -z "${HARNESS_DEMO_IMAGE:-}" ]; then
  pull=$(curl -fsS "https://ghcr.io/token?scope=repository:$repo:pull" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')
  digest=$(curl -fsSI -H "Authorization: Bearer $pull" \
    -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json' \
    "https://ghcr.io/v2/$repo/manifests/latest" | tr -d '\r' | sed -n 's/^[Dd]ocker-[Cc]ontent-[Dd]igest: *//p')
  [ -n "$digest" ] || { echo "Couldn't find ghcr.io/$repo:latest's digest." >&2; exit 1; }
  HARNESS_DEMO_IMAGE=ghcr.io/$repo@$digest
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
umask 077
printf 'Authorization: Bearer %s\n' "$HARNESS_TOKEN" > "$work/auth"
sed "s|image: ghcr.io/$repo:latest|image: $HARNESS_DEMO_IMAGE|" "$here/manifests.yaml" > "$work/manifests.yaml"
status=$(curl -sS -k --pinnedpubkey "$HARNESS_PIN" -H "@$work/auth" -H 'Content-Type: application/yaml' -X PUT \
  --data-binary "@$work/manifests.yaml" -o "$work/answer" -w '%{http_code}' \
  "$HARNESS_URL/apis/harness.openp41ge.dev/v1/sets/demo?dryRun=$dry&prune=true")
echo "demo ($status, $HARNESS_DEMO_IMAGE): $(cat "$work/answer")"
[ "$status" = 200 ]
