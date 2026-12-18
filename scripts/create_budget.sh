#!/usr/bin/env bash
# Create the P03 USD 10 monthly budget with 4 alerts. usage: bash scripts/create_budget.sh you@example.com
set -eu
EMAIL="${1:?give the alert email address}"
# shellcheck source=scripts/aws_env.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/aws_env.sh"  # profile and account; a shell AWS_PROFILE must not pick another account
N() { printf '{"Notification":{"NotificationType":"%s","ComparisonOperator":"GREATER_THAN","Threshold":%s,"ThresholdType":"PERCENTAGE"},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"%s"}]}' "$1" "$2" "$EMAIL"; }
aws budgets create-budget --region us-east-1 --account-id "$ACCOUNT" \
  --budget '{"BudgetName":"P03-incident-response-swarm","BudgetLimit":{"Amount":"10","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}' \
  --notifications-with-subscribers "[$(N ACTUAL 50),$(N ACTUAL 80),$(N ACTUAL 100),$(N FORECASTED 100)]"
aws budgets describe-notifications-for-budget --region us-east-1 --account-id "$ACCOUNT" --budget-name P03-incident-response-swarm \
  --query 'Notifications[].[NotificationType,Threshold]' --output text | tee evidence/budget-proof.txt
