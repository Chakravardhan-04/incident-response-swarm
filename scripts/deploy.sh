#!/usr/bin/env bash
# Deploy (or update) the P03 incident swarm on Amazon Bedrock AgentCore. Safe to run again: it creates what is
# missing and updates the rest. Remove everything with scripts/teardown.sh.
#
#   bash scripts/deploy.sh 2>&1 | tee evidence/deploy-run.txt
#
# Needs: aws CLI v2, uv, zip, python3, make, and scripts/aws.env (copy scripts/aws.env.example) for the profile and account.
# The shell's AWS_PROFILE is ignored on purpose so this can never deploy into another account.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/aws_env.sh
. "$SCRIPT_DIR/aws_env.sh"
cd "$SCRIPT_DIR/.."

REGION=$AWS_DEFAULT_REGION
NAME=IR_Swarm_incident
ROLE=IR_Swarm_RuntimeRole
POLICY=IR_Swarm_RuntimePolicy
BUCKET=ir-swarm-artifacts-$ACCOUNT
KEY_FILE="${IR_APPROVER_KEY_FILE:-$HOME/.ir_swarm_approver_key}"
MODEL_ID="${INCIDENT_MODEL_ID:-in.anthropic.claude-haiku-4-5-20251001-v1:0}"
TAG_KEY=Project
TAG_VALUE=P03-incident-response-swarm
step() { echo; echo "== $(date -u +%FT%TZ) $*"; }
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

step "check tools and account"
for t in aws uv zip python3 make; do command -v "$t" >/dev/null || { echo "missing tool: $t"; exit 1; }; done
CALLER=$(aws sts get-caller-identity --query Account --output text)
echo "profile $AWS_PROFILE -> account $CALLER, region $REGION"
[ "$CALLER" = "$ACCOUNT" ] || { echo "ABORT: expected account $ACCOUNT"; exit 1; }

step "approver key ($KEY_FILE)"
if [ -s "$KEY_FILE" ]; then echo "exists, reusing"; else
  (umask 077; python3 -c "import secrets; print(secrets.token_hex(32))" > "$KEY_FILE"); echo "created (mode 600)"; fi

step "artifact bucket s3://$BUCKET"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then echo "exists"; else
  aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration "LocationConstraint=$REGION" >/dev/null
  aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging "TagSet=[{Key=$TAG_KEY,Value=$TAG_VALUE}]"
  echo "created (public access blocked, tagged)"
fi

step "execution role $ROLE (permissions explained in docs/decisions.md D16)"
cat > "$TMP/trust.json" <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"bedrock-agentcore.amazonaws.com"},"Action":"sts:AssumeRole",
 "Condition":{"StringEquals":{"aws:SourceAccount":"$ACCOUNT"},"ArnLike":{"aws:SourceArn":"arn:aws:bedrock-agentcore:$REGION:$ACCOUNT:*"}}}]}
EOF
MODEL_BASE=${MODEL_ID#*.}   # in.anthropic.claude-... -> anthropic.claude-...
cat > "$TMP/policy.json" <<EOF
{"Version":"2012-10-17","Statement":[
 {"Sid":"InvokeHaiku","Effect":"Allow","Action":["bedrock:InvokeModel","bedrock:InvokeModelWithResponseStream"],
  "Resource":["arn:aws:bedrock:$REGION:$ACCOUNT:inference-profile/$MODEL_ID",
              "arn:aws:bedrock:ap-south-1::foundation-model/$MODEL_BASE","arn:aws:bedrock:ap-south-2::foundation-model/$MODEL_BASE"]},
 {"Sid":"Logs","Effect":"Allow","Action":["logs:CreateLogGroup","logs:CreateLogStream","logs:PutLogEvents","logs:DescribeLogStreams"],
  "Resource":"arn:aws:logs:$REGION:$ACCOUNT:log-group:/aws/bedrock-agentcore/runtimes/*"},
 {"Sid":"Tracing","Effect":"Allow","Action":["xray:PutTraceSegments","xray:PutTelemetryRecords","xray:GetSamplingRules","xray:GetSamplingTargets"],"Resource":"*"},
 {"Sid":"Metrics","Effect":"Allow","Action":"cloudwatch:PutMetricData","Resource":"*","Condition":{"StringEquals":{"cloudwatch:namespace":"bedrock-agentcore"}}}]}
EOF
NEW_ROLE=0
if aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then echo "exists"; else
  aws iam create-role --role-name "$ROLE" --description "Execution role for IR_Swarm AgentCore runtime" \
    --assume-role-policy-document "file://$TMP/trust.json" --tags "Key=$TAG_KEY,Value=$TAG_VALUE" >/dev/null
  NEW_ROLE=1; echo "created"
fi
aws iam put-role-policy --role-name "$ROLE" --policy-name "$POLICY" --policy-document "file://$TMP/policy.json"
echo "policy $POLICY set"
ROLE_ARN="arn:aws:iam::$ACCOUNT:role/$ROLE"

step "build and upload the code package"
make -s package
aws s3 cp build/ir_swarm.zip "s3://$BUCKET/ir_swarm.zip" --only-show-errors
echo "uploaded s3://$BUCKET/ir_swarm.zip"

step "runtime environment (written to a private temp file, never to the repo)"
(umask 077; MODEL_ID="$MODEL_ID" REGION="$REGION" KEY_FILE="$KEY_FILE" python3 - > "$TMP/env.json" <<'EOF'
import json, os
print(json.dumps({
    "INCIDENT_MODEL_ID": os.environ["MODEL_ID"], "INCIDENT_REGION": os.environ["REGION"],
    "INCIDENT_APPROVER_KEY": open(os.environ["KEY_FILE"]).read().strip(), "INCIDENT_APPROVERS": "alice",
    "INCIDENT_REQUIRE_SIGNED_APPROVALS": "1",
    "INCIDENT_AUDIT_STDOUT": "1", "INCIDENT_AUDIT_PATH": "/tmp/audit.jsonl", "INCIDENT_BEDROCK_MAX_ATTEMPTS": "8",
    "INCIDENT_NODE_TIMEOUT_S": "120", "INCIDENT_EXECUTION_TIMEOUT_S": "600",
    "AGENT_OBSERVABILITY_ENABLED": "true", "OTEL_PYTHON_DISTRO": "aws_distro", "OTEL_PYTHON_CONFIGURATOR": "aws_configurator",
    "OTEL_SERVICE_NAME": "IR_Swarm_incident", "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf", "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "none",
}))
EOF
)
echo "INCIDENT_* and OTEL_* variables prepared (see decisions D3, D12, D14, D15, D17)"

step "create or update runtime $NAME"
ARTIFACT="{\"codeConfiguration\":{\"code\":{\"s3\":{\"bucket\":\"$BUCKET\",\"prefix\":\"ir_swarm.zip\"}},\"runtime\":\"PYTHON_3_12\",\"entryPoint\":[\"opentelemetry-instrument\",\"entrypoint.py\"]}}"
COMMON=(--agent-runtime-artifact "$ARTIFACT" --role-arn "$ROLE_ARN" --network-configuration networkMode=PUBLIC
        --lifecycle-configuration idleRuntimeSessionTimeout=900,maxLifetime=28800 --environment-variables "file://$TMP/env.json")
RUNTIME_ID=$(aws bedrock-agentcore-control list-agent-runtimes --query "agentRuntimes[?agentRuntimeName=='$NAME'].agentRuntimeId | [0]" --output text)
if [ "$RUNTIME_ID" = "None" ] || [ -z "$RUNTIME_ID" ]; then
  [ "$NEW_ROLE" = 1 ] && { echo "waiting 15 s for the new role to propagate"; sleep 15; }
  for attempt in 1 2 3 4; do
    if RUNTIME_ID=$(aws bedrock-agentcore-control create-agent-runtime --agent-runtime-name "$NAME" "${COMMON[@]}" \
         --tags "$TAG_KEY=$TAG_VALUE" --query agentRuntimeId --output text 2>"$TMP/err"); then break; fi
    grep -q "role" "$TMP/err" && [ "$attempt" -lt 4 ] && { echo "role not ready yet, retrying in 15 s"; sleep 15; continue; }
    cat "$TMP/err"; exit 1
  done
  echo "created $RUNTIME_ID"
else
  aws bedrock-agentcore-control update-agent-runtime --agent-runtime-id "$RUNTIME_ID" "${COMMON[@]}" --query agentRuntimeVersion --output text \
    | sed 's/^/updated, new version /'
fi

step "wait until READY"
for _ in $(seq 1 60); do
  STATUS=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query status --output text)
  case "$STATUS" in
    READY) echo "READY"; break ;;
    *FAILED) echo "runtime status $STATUS"; aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query failureReason --output text; exit 1 ;;
    *) echo "status $STATUS"; sleep 15 ;;
  esac
done
[ "$STATUS" = READY ] || { echo "timed out waiting for READY"; exit 1; }

step "observability: CloudWatch Transaction Search (account-level, reverted by teardown)"
cat > "$TMP/spans-policy.json" <<EOF
{"Version":"2012-10-17","Statement":[{"Sid":"TransactionSearchXRayAccess","Effect":"Allow","Principal":{"Service":"xray.amazonaws.com"},
 "Action":"logs:PutLogEvents","Resource":["arn:aws:logs:$REGION:$ACCOUNT:log-group:aws/spans:*","arn:aws:logs:$REGION:$ACCOUNT:log-group:/aws/application-signals/data:*"],
 "Condition":{"ArnLike":{"aws:SourceArn":"arn:aws:xray:$REGION:$ACCOUNT:*"},"StringEquals":{"aws:SourceAccount":"$ACCOUNT"}}}]}
EOF
aws logs put-resource-policy --policy-name IR_Swarm_TransactionSearch --policy-document "file://$TMP/spans-policy.json" --query resourcePolicy.policyName --output text
DEST=$(aws xray get-trace-segment-destination --query Destination --output text)
if [ "$DEST" = CloudWatchLogs ]; then echo "trace destination already CloudWatchLogs"; else
  aws xray update-trace-segment-destination --destination CloudWatchLogs >/dev/null; echo "trace destination set to CloudWatchLogs"; fi

ARN=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query agentRuntimeArn --output text)
VERSION=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query agentRuntimeVersion --output text)
echo
echo "DEPLOY COMPLETE"
echo "runtime: $ARN (version $VERSION)"
echo "try it:  make ui   (open http://127.0.0.1:8765, Live mode)"
echo "remove:  bash scripts/teardown.sh"
