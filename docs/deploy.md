# Deploy and teardown

Account 705229834629, region ap-south-1, profile `team-a-705`. Requires `uv`, `zip`, AWS CLI.

## 1. Offline check
    uv venv --python 3.12 .venv
    uv pip install --python .venv/bin/python -r requirements.txt pytest pytest-asyncio
    .venv/bin/python -m pytest -q          # expect 109 passed

## 2. Build the code zip (arm64, Python 3.12)
    rm -rf build && mkdir -p build/pkg
    uv pip install --python-platform aarch64-manylinux2014 --python-version 3.12 \
      --target build/pkg --only-binary=:all: -r requirements.txt
    cp -r incident_swarm scenarios entrypoint.py build/pkg/
    (cd build/pkg && zip -qr ../ir_swarm.zip .)

## 0. Before the first deploy
Create a USD 10 budget with four alerts (actual 50/80/100 %, forecast 100 %):

    aws budgets create-budget --region us-east-1 --account-id 705229834629 \
      --budget '{"BudgetName":"P03-incident-response-swarm","BudgetLimit":{"Amount":"10","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}' \
      --notifications-with-subscribers file://budget-notifications.json   # four entries, EMAIL subscriber

## 3. Upload and create or update the runtime
    aws s3 cp build/ir_swarm.zip s3://ir-swarm-artifacts-705229834629/ir_swarm.zip
First time only: create the bucket and role `IR_Swarm_RuntimeRole` (trust `bedrock-agentcore.amazonaws.com`, conditions on
SourceAccount and SourceArn) with inline policy `IR_Swarm_RuntimePolicy` (statements in decisions D16).

Environment (`env.json`, never commit it):

    {"INCIDENT_MODEL_ID":"in.anthropic.claude-haiku-4-5-20251001-v1:0","INCIDENT_REGION":"ap-south-1",
     "INCIDENT_APPROVER_KEY":"<64 hex chars from ~/.ir_swarm_approver_key>","INCIDENT_AUDIT_STDOUT":"1",
     "INCIDENT_AUDIT_PATH":"/tmp/audit.jsonl","INCIDENT_BEDROCK_MAX_ATTEMPTS":"8",
     "INCIDENT_NODE_TIMEOUT_S":"120","INCIDENT_EXECUTION_TIMEOUT_S":"600","INCIDENT_APPROVERS":"alice",
     "AGENT_OBSERVABILITY_ENABLED":"true","OTEL_PYTHON_DISTRO":"aws_distro","OTEL_PYTHON_CONFIGURATOR":"aws_configurator",
     "OTEL_SERVICE_NAME":"IR_Swarm_incident","OTEL_EXPORTER_OTLP_PROTOCOL":"http/protobuf","OTEL_TRACES_EXPORTER":"otlp",
     "OTEL_LOGS_EXPORTER":"none"}

Generate the key once: `umask 077; python3 -c "import secrets;print(secrets.token_hex(32))" > ~/.ir_swarm_approver_key`.

    ART='{"codeConfiguration":{"code":{"s3":{"bucket":"ir-swarm-artifacts-705229834629","prefix":"ir_swarm.zip"}},"runtime":"PYTHON_3_12","entryPoint":["opentelemetry-instrument","entrypoint.py"]}}'
    aws bedrock-agentcore-control create-agent-runtime --agent-runtime-name IR_Swarm_incident \
      --agent-runtime-artifact "$ART" --role-arn arn:aws:iam::705229834629:role/IR_Swarm_RuntimeRole \
      --network-configuration networkMode=PUBLIC --lifecycle-configuration idleRuntimeSessionTimeout=900,maxLifetime=28800 \
      --environment-variables file://env.json
    # later versions: update-agent-runtime --agent-runtime-id IR_Swarm_incident-F7RIRR7PBI with the same arguments
    # poll until READY:
    aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id IR_Swarm_incident-F7RIRR7PBI --query status

Observability (once per account and region, decisions D14): a CloudWatch Logs resource policy that lets `xray.amazonaws.com` put
events into `aws/spans`, then `aws xray update-trace-segment-destination --destination CloudWatchLogs`. Spans appear in log group `aws/spans`
and in CloudWatch > GenAI Observability.

## 4. Smoke test
Use one session id (at least 33 characters) for investigate and approve, because proposals live in process memory (D4).

    aws bedrock-agentcore invoke-agent-runtime --agent-runtime-arn arn:aws:bedrock-agentcore:ap-south-1:705229834629:runtime/IR_Swarm_incident-F7RIRR7PBI \
      --runtime-session-id <sid> --payload fileb://inv.json --cli-read-timeout 400 out.txt
    .venv/bin/python scripts/sign_approval.py ~/.ir_swarm_approver_key alice <incident_id> <proposal_id> > ap.json
    aws bedrock-agentcore invoke-agent-runtime ... --runtime-session-id <same sid> --payload fileb://ap.json ap_out.txt

Run one investigation at a time (model quota, D12). Results: evidence/smoke-test.txt. Audit lines: CloudWatch filter `"AUDIT"`.

## 5. Teardown
    bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt

It deletes the runtime, role and policy, bucket and runtime log group, reverts Transaction Search (`KEEP_TRANSACTION_SEARCH=1` skips that),
and ends with an empty resource search. Save that last part as evidence/tag-search.txt. Delete `~/.ir_swarm_approver_key` afterwards.
