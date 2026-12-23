#!/usr/bin/env bash
# List stored releases, or redeploy an earlier one (its code zip and its runtime settings, including the model pin).
#
#   bash scripts/rollback.sh                     # table of releases (newest last)
#   bash scripts/rollback.sh <release id>        # redeploy that release (about 5 minutes), then run: make eval
#
# Releases live in s3://ir-swarm-artifacts-<account>/releases/<id>/ (bucket versioning is on). Teardown deletes them.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/aws_env.sh
. "$SCRIPT_DIR/aws_env.sh"
BUCKET=ir-swarm-artifacts-$ACCOUNT
[ "$(aws sts get-caller-identity --query Account --output text)" = "$ACCOUNT" ] || { echo "ABORT: expected account $ACCOUNT"; exit 1; }

if [ $# -ge 1 ]; then
  IR_ROLLBACK_TO="$1" exec bash "$SCRIPT_DIR/deploy.sh"
fi

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
KEYS=$(aws s3api list-objects-v2 --bucket "$BUCKET" --prefix releases/ --query "Contents[?ends_with(Key,'manifest.json')].Key" --output text)
[ -n "$KEYS" ] && [ "$KEYS" != "None" ] || { echo "no releases stored in s3://$BUCKET/releases/"; exit 0; }
for k in $KEYS; do aws s3 cp "s3://$BUCKET/$k" "$TMP/$(echo "$k" | tr / _)" --only-show-errors; done
python3 - "$TMP" <<'PY'
import json, pathlib, sys
rows = [json.loads(p.read_text()) for p in pathlib.Path(sys.argv[1]).glob("*manifest.json")]
rows.sort(key=lambda r: r["created_at"])
print(f"{'release id':<42} {'prompt':<13} {'runtime v':<10} model")
for r in rows:
    print(f"{r['release_id']:<42} {r['prompt_version']:<13} {r['runtime_version']:<10} {r['model_id']}")
PY
