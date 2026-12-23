#!/usr/bin/env bash
# Delete every AWS resource of P03 and log the result.
# Run: bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt
# The profile comes from scripts/aws.env (IR_AWS_PROFILE): a shell AWS_PROFILE must never point this at another account.
set -u
# shellcheck source=scripts/aws_env.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/aws_env.sh"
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

step "delete alarms, alert topic and approver-key secret"
ALARMS=$(aws cloudwatch describe-alarms --alarm-name-prefix IR_Swarm_ --query 'MetricAlarms[].AlarmName' --output text)
# shellcheck disable=SC2086
if [ -n "$ALARMS" ]; then run aws cloudwatch delete-alarms --alarm-names $ALARMS; else echo "no alarms"; fi
run aws sns delete-topic --topic-arn "arn:aws:sns:$AWS_DEFAULT_REGION:$ACCOUNT:IR_Swarm_Alerts"
run aws secretsmanager delete-secret --secret-id IR_Swarm/approver-key --force-delete-without-recovery

step "empty and delete bucket $BUCKET (all object versions and delete markers: the bucket is versioned)"
if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
  for KIND in Versions DeleteMarkers; do  # list-object-versions returns the two lists separately
    while :; do
      BATCH=$(aws s3api list-object-versions --bucket "$BUCKET" --max-items 500 \
        --query "{Objects: $KIND[].{Key:Key,VersionId:VersionId}}" --output json 2>/dev/null || echo '{"Objects":null}')
      [ "$(python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d.get("Objects") or []))' <<<"$BATCH")" = 0 ] && break
      BATCH_FILE=$(mktemp); echo "$BATCH" > "$BATCH_FILE"
      run aws s3api delete-objects --bucket "$BUCKET" --delete "file://$BATCH_FILE" --query 'length(Deleted)' || { rm -f "$BATCH_FILE"; break; }
      rm -f "$BATCH_FILE"
    done
  done
fi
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
ALARMS_LEFT=$(aws cloudwatch describe-alarms --alarm-name-prefix IR_Swarm_ --query 'MetricAlarms[].AlarmName' --output text)
[ -z "$ALARMS_LEFT" ] && echo "alarms: none" || { echo "alarms still exist: $ALARMS_LEFT"; FAILED=1; }
aws secretsmanager describe-secret --secret-id IR_Swarm/approver-key >/dev/null 2>&1 && { echo "secret still exists"; FAILED=1; } || echo "secret: none"
echo "tagged or named resources left:"
aws resourcegroupstaggingapi get-resources --query "ResourceTagMappingList[?contains(ResourceARN,'IR_Swarm') || contains(ResourceARN,'ir-swarm')].ResourceARN" --output json

echo
if [ "$FAILED" = 0 ]; then echo "TEARDOWN COMPLETE"; else echo "TEARDOWN INCOMPLETE: see FAILED lines"; exit 1; fi
