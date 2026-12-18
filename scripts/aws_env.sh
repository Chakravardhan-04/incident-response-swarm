# Sourced by deploy.sh, teardown.sh and create_budget.sh (not run directly).
# Reads scripts/aws.env (gitignored; copy scripts/aws.env.example) for variables that are not already set in the
# environment, then requires the AWS profile and account. The shell's AWS_PROFILE is ignored on purpose, so these
# scripts can never act on another account. The file is parsed as KEY=VALUE lines, never executed.

_aws_env_file="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/aws.env"
if [ -f "$_aws_env_file" ]; then
  while IFS='=' read -r _k _v || [ -n "$_k" ]; do
    case "$_k" in '' | \#*) continue ;; esac
    _v="${_v%\"}"; _v="${_v#\"}"
    [ -z "${!_k:-}" ] && export "$_k=$_v"
  done < "$_aws_env_file"
fi
unset _aws_env_file _k _v

: "${IR_AWS_PROFILE:?IR_AWS_PROFILE is not set. Copy scripts/aws.env.example to scripts/aws.env and fill it in.}"
: "${IR_AWS_ACCOUNT:?IR_AWS_ACCOUNT is not set. Copy scripts/aws.env.example to scripts/aws.env and fill it in.}"
export AWS_PROFILE="$IR_AWS_PROFILE"
export AWS_DEFAULT_REGION="${IR_AWS_REGION:-ap-south-1}"
ACCOUNT="$IR_AWS_ACCOUNT"
