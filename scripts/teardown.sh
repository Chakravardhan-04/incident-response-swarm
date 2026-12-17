#!/usr/bin/env bash
# Delete every AWS resource of P03 and log the result.
# Run: bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt
# The profile is fixed on purpose: a shell AWS_PROFILE must never point this at another account.
set -u
export AWS_PROFILE="${IR_AWS_PROFILE:-team-a-705}"
export AWS_DEFAULT_REGION="${IR_AWS_REGION:-ap-south-1}"
ACCOUNT=705229834629
NAME=IR_Swarm_incident
ROLE=IR_Swarm_RuntimeRole
BUCKET=ir-swarm-artifacts-$ACCOUNT
LOG_PREFIX=/aws/bedrock-agentcore/runtimes/$NAME-
FAILED=0
step() { echo; echo "== $(date -u +%FT%TZ) $*"; }
# run: execute an AWS call; "not found" counts as already deleted, any other error is a failure.
run() {
  local out
  if out=$("$@" 2>&1); then echo "${out:-ok}"; return 0; fi
  if grep -qE "NotFound|NoSuchEntity|NoSuchBucket|does not exist|cannot be found" <<<"$out"; then echo "already gone"; return 0; fi
  echo "FAILED: $out"; FAILED=1; return 1
}

step "check account"
command -v aws >/dev/null || { echo "missing tool: aws"; exit 1; }
CALLER=$(aws sts get-caller-identity --query Account --output text) || { echo "cannot get caller identity"; exit 1; }
echo "profile $AWS_PROFILE -> account $CALLER"
[ "$CALLER" = "$ACCOUNT" ] || { echo "ABORT: expected account $ACCOUNT"; exit 1; }

step "delete runtime $NAME"
RUNTIME_ID=$(aws bedrock-agentcore-control list-agent-runtimes --query "agentRuntimes[?agentRuntimeName=='$NAME'].agentRuntimeId | [0]" --output text)
if [ "$RUNTIME_ID" = "None" ] || [ -z "$RUNTIME_ID" ]; then
  echo "no runtime named $NAME (already gone)"
elif run aws bedrock-agentcore-control delete-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query status --output text; then
  for _ in $(seq 1 40); do
    out=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query status --output text 2>&1)
    if grep -q "ResourceNotFound" <<<"$out"; then echo "runtime gone"; break; fi
    echo "status: $out"; sleep 15
  done
fi

step "delete role policy and role $ROLE"
run aws iam delete-role-policy --role-name "$ROLE" --policy-name IR_Swarm_RuntimePolicy
run aws iam delete-role --role-name "$ROLE"

step "empty and delete bucket $BUCKET"
run aws s3 rm "s3://$BUCKET" --recursive
run aws s3api delete-bucket --bucket "$BUCKET"

step "delete runtime log groups $LOG_PREFIX* (export audit lines first if you need them)"
GROUPS_LEFT=$(aws logs describe-log-groups --log-group-name-prefix "$LOG_PREFIX" --query 'logGroups[].logGroupName' --output text)
if [ -z "$GROUPS_LEFT" ]; then echo "none"; fi
for g in $GROUPS_LEFT; do run aws logs delete-log-group --log-group-name "$g"; done

step "revert Transaction Search (account-level; KEEP_TRANSACTION_SEARCH=1 skips)"
if [ "${KEEP_TRANSACTION_SEARCH:-0}" != "1" ]; then
  out=$(aws xray update-trace-segment-destination --destination XRay 2>&1) && echo "${out:-ok}" ||
    { grep -q "already set to XRay" <<<"$out" && echo "already XRay" || { echo "FAILED: $out"; FAILED=1; }; }
  run aws logs delete-resource-policy --policy-name IR_Swarm_TransactionSearch
  # Created by enabling Transaction Search for this project (2026-12-15); traces are exported to evidence/trace-*.txt.
  run aws logs delete-log-group --log-group-name aws/spans
  run aws logs delete-log-group --log-group-name /aws/application-signals/data
fi

step "verify: nothing left"
aws bedrock-agentcore-control list-agent-runtimes --query "agentRuntimes[?starts_with(agentRuntimeName,'IR_Swarm')].agentRuntimeName" --output json
aws iam get-role --role-name "$ROLE" >/dev/null 2>&1 && { echo "role still exists"; FAILED=1; } || echo "role: none"
aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1 && { echo "bucket still exists"; FAILED=1; } || echo "bucket: none"
aws logs describe-log-groups --log-group-name-prefix "$LOG_PREFIX" --query 'logGroups[].logGroupName' --output json
echo "tagged or named resources left:"
aws resourcegroupstaggingapi get-resources --query "ResourceTagMappingList[?contains(ResourceARN,'IR_Swarm') || contains(ResourceARN,'ir-swarm')].ResourceARN" --output json

echo
if [ "$FAILED" = 0 ]; then echo "TEARDOWN COMPLETE"; else echo "TEARDOWN INCOMPLETE: see FAILED lines"; exit 1; fi
