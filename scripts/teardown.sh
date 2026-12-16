#!/usr/bin/env bash
# Delete every AWS resource of P03 and log the result. Run: bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt
set -u
export AWS_PROFILE="${AWS_PROFILE:-team-a-705}" AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-ap-south-1}"
ACCOUNT=705229834629
RUNTIME_ID=IR_Swarm_incident-F7RIRR7PBI
ROLE=IR_Swarm_RuntimeRole
BUCKET=ir-swarm-artifacts-$ACCOUNT
LOG_GROUP=/aws/bedrock-agentcore/runtimes/$RUNTIME_ID-DEFAULT
step() { echo; echo "== $(date -u +%FT%TZ) $*"; }

step "delete runtime $RUNTIME_ID"
aws bedrock-agentcore-control delete-agent-runtime --agent-runtime-id "$RUNTIME_ID"
for _ in $(seq 1 40); do
  aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" >/dev/null 2>&1 || { echo "runtime gone"; break; }
  sleep 15
done

step "delete role policy and role $ROLE"
aws iam delete-role-policy --role-name "$ROLE" --policy-name IR_Swarm_RuntimePolicy
aws iam delete-role --role-name "$ROLE"

step "empty and delete bucket $BUCKET"
aws s3 rm "s3://$BUCKET" --recursive
aws s3api delete-bucket --bucket "$BUCKET"

step "delete runtime log group (holds audit lines and pre-v7 prompt logs; export first if you need them)"
aws logs delete-log-group --log-group-name "$LOG_GROUP"

step "revert Transaction Search (account-level; skip if another project uses it)"
if [ "${KEEP_TRANSACTION_SEARCH:-0}" != "1" ]; then
  aws xray update-trace-segment-destination --destination XRay
  aws logs delete-resource-policy --policy-name IR_Swarm_TransactionSearch
fi

step "verify: nothing left"
aws bedrock-agentcore-control list-agent-runtimes --query "agentRuntimes[?starts_with(agentRuntimeName,'IR_Swarm')]"
aws iam get-role --role-name "$ROLE" 2>&1 | tail -1
aws s3api head-bucket --bucket "$BUCKET" 2>&1 | tail -1
aws logs describe-log-groups --log-group-name-prefix "$LOG_GROUP" --query 'logGroups[].logGroupName'
aws resourcegroupstaggingapi get-resources --query "ResourceTagMappingList[?contains(ResourceARN,'IR_Swarm') || contains(ResourceARN,'ir-swarm')].ResourceARN"
