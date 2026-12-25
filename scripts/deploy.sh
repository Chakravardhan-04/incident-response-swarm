#!/usr/bin/env bash
# Deploy (or update) the P03 incident swarm on Amazon Bedrock AgentCore. Safe to run again: it creates what is
# missing and updates the rest. Remove everything with scripts/teardown.sh.
#
#   bash scripts/deploy.sh 2>&1 | tee evidence/deploy-run.txt
#   IR_ROLLBACK_TO=<release id> bash scripts/deploy.sh      # redeploy an earlier release (see scripts/rollback.sh)
#
# Needs: aws CLI v2, uv, zip, python3, make, git, and scripts/aws.env (copy scripts/aws.env.example) for the profile and account.
# The shell's AWS_PROFILE is ignored on purpose so this can never deploy into another account.
# Optional shell variables: INCIDENT_MODEL_ID (overrides the model pin below), INCIDENT_MAX_TOTAL_TOKENS,
# IR_ALERT_EMAIL (subscribe this address to the alarm topic).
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
SECRET_NAME=IR_Swarm/approver-key
TOPIC=IR_Swarm_Alerts
# The model pin. This is a deploy-time default only: the runtime code has no default and refuses to start without INCIDENT_MODEL_ID.
# tests/golden/release.json records this value, so changing it fails `make test` until `make golden-update` is run on purpose.
MODEL_ID="${INCIDENT_MODEL_ID:-in.anthropic.claude-haiku-4-5-20251001-v1:0}"
ROLLBACK_TO="${IR_ROLLBACK_TO:-}"
LOG_RETENTION_DAYS="${IR_LOG_RETENTION_DAYS:-30}"
TAG_KEY=Project
TAG_VALUE=P03-incident-response-swarm
step() { echo; echo "== $(date -u +%FT%TZ) $*"; }
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

step "check tools and account"
for t in aws uv zip python3 make git; do command -v "$t" >/dev/null || { echo "missing tool: $t"; exit 1; }; done
CALLER=$(aws sts get-caller-identity --query Account --output text)
echo "profile $AWS_PROFILE -> account $CALLER, region $REGION"
[ "$CALLER" = "$ACCOUNT" ] || { echo "ABORT: expected account $ACCOUNT"; exit 1; }

step "approver key ($KEY_FILE)"
if [ -s "$KEY_FILE" ]; then echo "exists, reusing"; else
  (umask 077; python3 -c "import secrets; print(secrets.token_hex(32))" > "$KEY_FILE"); echo "created (mode 600)"; fi

step "artifact bucket s3://$BUCKET (versioned: every release and its settings stay available for rollback)"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then echo "exists"; else
  aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration "LocationConstraint=$REGION" >/dev/null
  aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging "TagSet=[{Key=$TAG_KEY,Value=$TAG_VALUE}]"
  echo "created (public access blocked, tagged)"
fi
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
echo "versioning enabled"

step "approver key in Secrets Manager ($SECRET_NAME), so it is not in the runtime's environment variables (decision D19)"
if aws secretsmanager describe-secret --secret-id "$SECRET_NAME" >/dev/null 2>&1; then
  CURRENT=$(aws secretsmanager get-secret-value --secret-id "$SECRET_NAME" --query SecretString --output text)
  if [ "$CURRENT" = "$(tr -d '\n' < "$KEY_FILE")" ]; then echo "exists, same key"; else
    aws secretsmanager put-secret-value --secret-id "$SECRET_NAME" --secret-string "file://$KEY_FILE" --query VersionId --output text | sed 's/^/updated, new version /'
  fi
  unset CURRENT
else
  aws secretsmanager create-secret --name "$SECRET_NAME" --description "P03 approver key (HMAC) for IR_Swarm_incident" \
    --secret-string "file://$KEY_FILE" --tags "Key=$TAG_KEY,Value=$TAG_VALUE" --query ARN --output text
fi

if [ -n "$ROLLBACK_TO" ]; then
  RELEASE_ID=$ROLLBACK_TO
  step "rollback: reuse release $RELEASE_ID (code zip and settings stored at deploy time, no rebuild)"
  aws s3api head-object --bucket "$BUCKET" --key "releases/$RELEASE_ID/ir_swarm.zip" >/dev/null || { echo "no such release: $RELEASE_ID (list them with scripts/rollback.sh)"; exit 1; }
  aws s3 cp "s3://$BUCKET/releases/$RELEASE_ID/env.json" "$TMP/env.json" --only-show-errors
  NEW_RELEASE=0
else
  GIT_SHA=$(git rev-parse --short=12 HEAD 2>/dev/null || echo unknown)
  DIRTY=""; if [ -n "$(git status --porcelain 2>/dev/null)" ]; then DIRTY="-dirty"; fi
  RELEASE_ID="${GIT_SHA}${DIRTY}-$(date -u +%Y%m%dT%H%M%SZ)"
  step "release $RELEASE_ID: build the code package"
  make -s package
  NEW_RELEASE=1

  step "runtime settings (written to a private temp file, never to the repo; the secret itself is not in it)"
  (umask 077; MODEL_ID="$MODEL_ID" REGION="$REGION" SECRET_NAME="$SECRET_NAME" RELEASE_ID="$RELEASE_ID" GIT_SHA="${GIT_SHA}${DIRTY}" python3 - > "$TMP/env.json" <<'EOF'
import json, os
env = {
    "INCIDENT_MODEL_ID": os.environ["MODEL_ID"], "INCIDENT_REGION": os.environ["REGION"],
    "INCIDENT_APPROVER_KEY_SECRET_ID": os.environ["SECRET_NAME"], "INCIDENT_APPROVERS": "alice",
    "INCIDENT_REQUIRE_SIGNED_APPROVALS": "1",
    "INCIDENT_RELEASE_ID": os.environ["RELEASE_ID"], "INCIDENT_GIT_SHA": os.environ["GIT_SHA"],
    "INCIDENT_AUDIT_STDOUT": "1", "INCIDENT_AUDIT_PATH": "/tmp/audit.jsonl", "INCIDENT_BEDROCK_MAX_ATTEMPTS": "8",
    # Deliberate deviation from the R6 defaults (30 s per node, 90 s per run): the Bedrock quota is 10 requests a minute, and a call that
    # backs off after a 429 must not be cut off (decisions D11, D12). The code defaults stay at the R6 values.
    "INCIDENT_NODE_TIMEOUT_S": "120", "INCIDENT_EXECUTION_TIMEOUT_S": "600",
    "AGENT_OBSERVABILITY_ENABLED": "true", "OTEL_PYTHON_DISTRO": "aws_distro", "OTEL_PYTHON_CONFIGURATOR": "aws_configurator",
    "OTEL_SERVICE_NAME": "IR_Swarm_incident", "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf", "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "none",
}
for key, value in os.environ.items():  # optional pass-through from the shell
    if key == "INCIDENT_MAX_TOTAL_TOKENS" and value:
        env[key] = value
print(json.dumps(env))
EOF
)
  echo "INCIDENT_* and OTEL_* variables prepared (see decisions D3, D12, D14, D15, D17, D19)"
fi

step "execution role $ROLE (permissions explained in docs/decisions.md D16)"
cat > "$TMP/trust.json" <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"bedrock-agentcore.amazonaws.com"},"Action":"sts:AssumeRole",
 "Condition":{"StringEquals":{"aws:SourceAccount":"$ACCOUNT"},"ArnLike":{"aws:SourceArn":"arn:aws:bedrock-agentcore:$REGION:$ACCOUNT:*"}}}]}
EOF
# The model statement lists exactly the model in the runtime settings, nothing broader.
ENV_JSON="$TMP/env.json" REGION="$REGION" ACCOUNT="$ACCOUNT" SECRET_NAME="$SECRET_NAME" python3 - > "$TMP/policy.json" <<'EOF'
import json, os
env = json.load(open(os.environ["ENV_JSON"]))
region, account = os.environ["REGION"], os.environ["ACCOUNT"]
ids = [env["INCIDENT_MODEL_ID"]]
resources = []
for mid in ids:
    head, _, rest = mid.partition(".")
    if head in ("in", "us", "eu", "apac", "global", "us-gov", "jp", "au"):  # cross-region inference profile
        resources.append(f"arn:aws:bedrock:{region}:{account}:inference-profile/{mid}")
        for r in (["ap-south-1", "ap-south-2"] if head == "in" else ["*"]):
            resources.append(f"arn:aws:bedrock:{r}::foundation-model/{rest}")
    else:
        resources.append(f"arn:aws:bedrock:{region}::foundation-model/{mid}")
print(json.dumps({"Version": "2012-10-17", "Statement": [
    {"Sid": "InvokeModels", "Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], "Resource": resources},
    {"Sid": "ReadApproverKey", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
     "Resource": f"arn:aws:secretsmanager:{region}:{account}:secret:{os.environ['SECRET_NAME']}-*"},
    {"Sid": "Logs", "Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"],
     "Resource": f"arn:aws:logs:{region}:{account}:log-group:/aws/bedrock-agentcore/runtimes/*"},
    {"Sid": "Tracing", "Effect": "Allow", "Action": ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"], "Resource": "*"},
    {"Sid": "Metrics", "Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*", "Condition": {"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}}},
]}))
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

ZIP_KEY="releases/$RELEASE_ID/ir_swarm.zip"
if [ "$NEW_RELEASE" = 1 ]; then
  step "upload release $RELEASE_ID to s3://$BUCKET/releases/$RELEASE_ID/"
  aws s3 cp build/ir_swarm.zip "s3://$BUCKET/$ZIP_KEY" --only-show-errors
  aws s3 cp "$TMP/env.json" "s3://$BUCKET/releases/$RELEASE_ID/env.json" --only-show-errors
  echo "uploaded $ZIP_KEY and env.json"
fi

step "create or update runtime $NAME"
ARTIFACT="{\"codeConfiguration\":{\"code\":{\"s3\":{\"bucket\":\"$BUCKET\",\"prefix\":\"$ZIP_KEY\"}},\"runtime\":\"PYTHON_3_12\",\"entryPoint\":[\"opentelemetry-instrument\",\"entrypoint.py\"]}}"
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

step "log retention ($LOG_RETENTION_DAYS days), cost and limit metrics, alarms (decision D26)"
LOG_GROUP="/aws/bedrock-agentcore/runtimes/$RUNTIME_ID-DEFAULT"
aws logs create-log-group --log-group-name "$LOG_GROUP" --tags "$TAG_KEY=$TAG_VALUE" 2>/dev/null || true
aws logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days "$LOG_RETENTION_DAYS"
echo "retention set on $LOG_GROUP"
# The audit lines are plain JSON on stdout (decision D22), so the metric filters read their fields directly.
metric() {  # name, pattern, value
  aws logs put-metric-filter --log-group-name "$LOG_GROUP" --filter-name "IR_Swarm_$1" --filter-pattern "$2" \
    --metric-transformations "metricName=$1,metricNamespace=IR_Swarm,metricValue=$3,unit=None"
  echo "metric filter IR_Swarm_$1"
}
metric InvestigationsFinished '{ $.type = "investigation_finished" }' 1
metric EstCostUsd '{ $.type = "investigation_finished" }' '$.est_cost_usd'
metric TotalTokens '{ $.type = "investigation_finished" }' '$.total_tokens'
metric LimitReached '{ $.type = "limit_reached" }' 1
metric TokenBudgetHits '{ $.type = "limit_reached" && $.limit = "max_total_tokens" }' 1
metric UnauthorisedApprovals '{ $.type = "approval" && $.reason = "not_authorised" }' 1
TOPIC_ARN=$(aws sns create-topic --name "$TOPIC" --tags "Key=$TAG_KEY,Value=$TAG_VALUE" --query TopicArn --output text)
if [ -n "${IR_ALERT_EMAIL:-}" ]; then
  aws sns subscribe --topic-arn "$TOPIC_ARN" --protocol email --notification-endpoint "$IR_ALERT_EMAIL" --query SubscriptionArn --output text
  echo "subscription for $IR_ALERT_EMAIL created: confirm it from the email"
else
  echo "no IR_ALERT_EMAIL set: topic $TOPIC has no subscriber yet (aws sns subscribe --topic-arn $TOPIC_ARN --protocol email --notification-endpoint you@example.com)"
fi
alarm() {  # name, metric, period seconds, threshold, description
  aws cloudwatch put-metric-alarm --alarm-name "IR_Swarm_$1" --alarm-description "$5" --namespace IR_Swarm --metric-name "$2" \
    --statistic Sum --period "$3" --evaluation-periods 1 --threshold "$4" --comparison-operator GreaterThanOrEqualToThreshold \
    --treat-missing-data notBreaching --alarm-actions "$TOPIC_ARN" --tags "Key=$TAG_KEY,Value=$TAG_VALUE"
  echo "alarm IR_Swarm_$1"
}
alarm CostPerHour EstCostUsd 3600 1 "Estimated model cost of the swarm reached USD 1 in an hour (a normal investigation costs about USD 0.08)."
alarm CostPerDay EstCostUsd 86400 3 "Estimated model cost of the swarm reached USD 3 in a day (the monthly budget is USD 10)."
alarm LimitHits LimitReached 3600 3 "Three or more investigations hit a safety limit within an hour: check prompts, model quota and the model."
alarm TokenBudgetHit TokenBudgetHits 3600 2 "Investigations are hitting the per-request token budget: a prompt or model change may have made runs longer."
alarm UnauthorisedApprovals UnauthorisedApprovals 3600 5 "Five or more approval attempts without a valid approver token within an hour."

step "release manifest"
ARN=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query agentRuntimeArn --output text)
VERSION=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query agentRuntimeVersion --output text)
if [ "$NEW_RELEASE" = 1 ]; then
  PROMPT_VERSION=$(.venv/bin/python -c 'from incident_swarm.config import Settings; from incident_swarm.release import prompt_version; print(prompt_version(Settings()))')
  ZIP_SHA=$(sha256sum build/ir_swarm.zip | cut -d' ' -f1)
  RELEASE_ID="$RELEASE_ID" GIT_SHA="${GIT_SHA}${DIRTY}" PROMPT_VERSION="$PROMPT_VERSION" ZIP_SHA="$ZIP_SHA" VERSION="$VERSION" ENV_JSON="$TMP/env.json" python3 - > "$TMP/manifest.json" <<'EOF'
import json, os, datetime
env = json.load(open(os.environ["ENV_JSON"]))
print(json.dumps({
    "release_id": os.environ["RELEASE_ID"], "git_sha": os.environ["GIT_SHA"], "prompt_version": os.environ["PROMPT_VERSION"],
    "model_id": env["INCIDENT_MODEL_ID"],
    "zip_sha256": os.environ["ZIP_SHA"], "runtime_version": os.environ["VERSION"],
    "created_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
}, indent=2))
EOF
  aws s3 cp "$TMP/manifest.json" "s3://$BUCKET/releases/$RELEASE_ID/manifest.json" --only-show-errors
  echo "manifest s3://$BUCKET/releases/$RELEASE_ID/manifest.json"
else
  echo "rollback to $RELEASE_ID: runtime version $VERSION (manifest unchanged)"
fi

echo
echo "DEPLOY COMPLETE"
echo "runtime: $ARN (version $VERSION), release $RELEASE_ID"
echo "check:   make eval   (live golden set, about 5 minutes)"
echo "try it:  make ui   (open http://127.0.0.1:8765, Live mode)"
echo "undo:    bash scripts/rollback.sh   (lists releases), then bash scripts/rollback.sh <release id>"
echo "remove:  bash scripts/teardown.sh"
