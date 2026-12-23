#!/usr/bin/env bash
# Scores luwak and Vault Cortex on the node where luwak runs. Changes nothing in luwak.
#   sudo bash on-node.sh             search only
#   sudo bash on-node.sh --answers   also asks Claude the 20 questions, on your plan and within luwak's daily limit
# Vault Cortex runs in a temporary container, without a published port, on a copy of the public repos.
# The first run downloads its two models (about 60 MB).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
image="aliasunder/vault-cortex@sha256:86e317434717a7459c9455a13bbe82cb1990391070e3b249bf63fa2841592ae0"
work="$(mktemp -d)"
token="$(od -An -tx1 -N24 /dev/urandom | tr -d ' \n')"
trap 'docker rm -f luwak-baseline >/dev/null 2>&1 || true; rm -rf "$work"' EXIT

put() { docker exec -i luwak sh -c "cat > /tmp/$1" < "$here/$1"; }
put public.yaml
put baseline.py

echo "== luwak"
docker exec luwak python -m luwak.evaluate /tmp/public.yaml --no-index "$@"

echo "== Vault Cortex"
mkdir "$work/vault" "$work/data"
docker cp -q luwak:/data/sources/public/. "$work/vault"
find "$work/vault" -name .git -prune -exec rm -rf {} +
rm -rf "$work/vault/purrbrews-containers/deprecated" "$work/vault/pourOver/docs/later"   # luwak leaves these out too
chmod -R a+rwX "$work"
docker run -d --name luwak-baseline --network proxy -v "$work/vault:/vault" -v "$work/data:/data" \
  -e VAULT_PATH=/vault -e INDEX_DB_PATH=/data/index.db -e MCP_AUTH_TOKEN="$token" -e PUBLIC_URL=http://localhost:8000 \
  -e MEMORY_ENABLED=false -e READONLY_MODE=true -e EMBEDDING_ENABLED="${EMBEDDING_ENABLED:-true}" "$image" >/dev/null
# Search by meaning is ready later than the server, once every note has been embedded.
ready='"embedding pass \(complete\|failed\)"'
[ "${EMBEDDING_ENABLED:-true}" = true ] || ready='"server started"'
for _ in $(seq 180); do
  sleep 5
  log="$(docker logs luwak-baseline 2>&1)"        # kept in a variable: grep -q would break a pipe under pipefail
  if grep -q "$ready" <<< "$log" || [ "$(docker inspect -f '{{.State.Running}}' luwak-baseline)" != true ]; then break; fi
done
grep -q "$ready" <<< "$log" || { echo "Vault Cortex didn't get ready:"; tail -5 <<< "$log"; exit 1; }
if grep -q '"embedding pass failed"\|"embedErrors"' <<< "$log"; then echo "Vault Cortex couldn't search by meaning, so this isn't its best score."; fi
docker exec luwak python /tmp/baseline.py http://luwak-baseline:8000/mcp "$token" /tmp/public.yaml
