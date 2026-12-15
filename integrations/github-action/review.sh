#!/usr/bin/env bash
# Prepare and send one AgentJury change review, then render the verdict.
# Inputs arrive in the environment. Writes status, verdict_file and
# comment_file to $GITHUB_OUTPUT.
set -uo pipefail

work="${RUNNER_TEMP:-/tmp}/agentjury"
mkdir -p "$work"
out="${GITHUB_OUTPUT:-/dev/null}"

finish() {  # status [message]
  echo "status=$1" >> "$out"
  if [ -n "${2:-}" ]; then
    printf '%s\n\n### AgentJury: review did not run\n\n%s\n' '<!-- agentjury-verdict -->' "$2" > "$work/comment.md"
    echo "comment_file=$work/comment.md" >> "$out"
  fi
  exit 0
}

base="${INPUT_BASE:-}"
[ -n "$base" ] || base="${PR_BASE_SHA:-}"
if [ -z "$base" ]; then
  echo "::error::No base commit. Run on pull_request events or set the base input."
  finish not_run
fi
if ! git cat-file -e "${base}^{commit}" 2>/dev/null; then
  echo "::error::Base commit $base is not in this checkout. Use actions/checkout with fetch-depth: 0."
  finish not_run "The base commit is not in the checkout. Set \`fetch-depth: 0\` on actions/checkout."
fi

task="${INPUT_TASK:-}"
if [ -z "$task" ]; then
  task="${PR_TITLE:-}"
  [ -z "${PR_BODY:-}" ] || task="$task"$'\n\n'"${PR_BODY}"
fi
if [ -z "$task" ]; then
  echo "::error::No task. Set the task input or give the pull request a title."
  finish not_run
fi

args=(change prepare --task-file - --base "$base" --json)
[ -z "${INPUT_PANEL:-}" ] || args+=(--panel "$INPUT_PANEL")
while IFS= read -r path; do
  path="${path#"${path%%[![:space:]]*}"}"
  path="${path%"${path##*[![:space:]]}"}"
  [ -z "$path" ] || args+=(--path "$path")
done <<< "${INPUT_PATHS:-}"
while IFS= read -r role; do
  role="${role#"${role%%[![:space:]]*}"}"
  role="${role%"${role##*[![:space:]]}"}"
  [ -z "$role" ] || args+=(--require "$role")
done <<< "${INPUT_REQUIRE:-}"

# The CLI refuses tasks over 20,000 characters; long descriptions are cut.
task=$(printf '%s' "$task" | python -c "import sys; sys.stdout.write(sys.stdin.read()[:19000])")

if ! printf '%s' "$task" | agentjury "${args[@]}" > "$work/prepare.json" 2> "$work/prepare.err"; then
  cat "$work/prepare.err" >&2
  echo "::warning::AgentJury could not prepare a review. Nothing was sent."
  finish not_run "AgentJury could not prepare a review, so nothing was sent to reviewers. See the workflow log for the reason."
fi

read -r id code < <(python - "$work/prepare.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print(data["prepared"], data["confirmation_code"])
PY
)

agentjury change send "$id" --confirm "$code" --allow-repeat --dir "$work/verdicts" --json > "$work/verdict.json" 2> "$work/send.err"
code_send=$?
cat "$work/send.err" >&2
case "$code_send" in
  0) status=verified ;;
  1) status=needs_revision ;;
  2) status=blocked ;;
  3) status=insufficient_jury ;;
  *) echo "::warning::AgentJury did not complete the review (exit $code_send)."
     finish not_run "AgentJury did not complete the review. See the workflow log for the reason." ;;
esac

if python -m agentjury.ci_comment "$work/verdict.json" > "$work/comment.md"; then
  echo "comment_file=$work/comment.md" >> "$out"
  [ -z "${GITHUB_STEP_SUMMARY:-}" ] || cat "$work/comment.md" >> "$GITHUB_STEP_SUMMARY"
fi
echo "verdict_file=$work/verdict.json" >> "$out"
echo "status=$status" >> "$out"
