#!/usr/bin/env bash
# Git transport for the exact private ALFA repo. Never invoke on BZU.
set -euo pipefail
umask 077
repo='yule4kamamchur-ai/ALFA'
repo_id='1503999681'
branch='refs/heads/alfa-runtime'
: "${GH_TOKEN:?GitHub workflow token required for private ALFA transport}"
: "${RUNNER_TEMP:?GitHub runner temp required}"

[ "${GITHUB_REPOSITORY:-}" = "$repo" ]
[ "${GITHUB_REPOSITORY_ID:-}" = "$repo_id" ]
[ "${GITHUB_REF:-}" = refs/heads/main ]
[ "${GITHUB_EVENT_NAME:-}" = workflow_dispatch ]
ALFA_TRANSPORT="$RUNNER_TEMP/alfa-transport"
ALFA_STATE_ROOT="$RUNNER_TEMP/alfa-private/.alfa-state"

assert_private() {
  local observed
  observed=$(gh api --hostname github.com --method GET "repos/$repo" \
    --jq '[.full_name, (.id|tostring), .visibility, (.private|tostring)] | join("|")')
  [ "$observed" = "$repo|$repo_id|private|true" ]
}
assert_private

askpass=$(mktemp "$RUNNER_TEMP/alfa-git-auth.XXXXXX")
trap 'rm -f -- "$askpass"' EXIT
cat > "$askpass" <<'ASK'
#!/bin/sh
case "$1" in
  *Username*) printf '%s\n' 'x-access-token';;
  *Password*) printf '%s\n' "$GH_TOKEN";;
  *) exit 1;;
esac
ASK
chmod 0700 "$askpass"
export GIT_ASKPASS="$askpass" GIT_TERMINAL_PROMPT=0 LC_ALL=C
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
unset GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS

case "${1:-}" in
  restore)
    git init --quiet --initial-branch=alfa-runtime "$ALFA_TRANSPORT"
    git -C "$ALFA_TRANSPORT" remote add origin "https://github.com/$repo.git"
    existing=0
    line=$(git -C "$ALFA_TRANSPORT" ls-remote --exit-code --refs origin "$branch") || existing=$?
    case "$existing" in
      0)
        read -r sha resolved <<< "$line"
        [[ "$sha" =~ ^[0-9a-f]{40}$ && "$resolved" = "$branch" ]]
        # Confirm the actual fetched head is the one we inspected. Any race fails closed.
        git -C "$ALFA_TRANSPORT" fetch --quiet --no-tags --depth=1 origin "$branch"
        [ "$(git -C "$ALFA_TRANSPORT" rev-parse FETCH_HEAD)" = "$sha" ]
        python3 ops/alfa_state_branch.py verify-tree "$ALFA_TRANSPORT" FETCH_HEAD
        git -C "$ALFA_TRANSPORT" checkout --quiet --detach FETCH_HEAD
        python3 ops/alfa_state_branch.py restore "$ALFA_TRANSPORT" "$ALFA_STATE_ROOT"
        printf '%s\n' 'new_ledger=false' >> "$GITHUB_OUTPUT"
        ;;
      2)
        [ "${ALFA_BOOTSTRAP:-false}" = true ] || { echo 'ALFA state missing; no automatic reset.' >&2; exit 2; }
        mkdir -m 0700 -p -- "$(dirname "$ALFA_STATE_ROOT")"
        printf '%s\n' 'new_ledger=true' >> "$GITHUB_OUTPUT"
        ;;
      *) echo 'Could not distinguish ALFA state loss from GitHub access failure.' >&2; exit 2;;
    esac
    ;;
  persist)
    [ "${ALFA_PERSIST:-false}" = true ]
    [ "$(git -C "$ALFA_TRANSPORT" remote get-url origin)" = "https://github.com/$repo.git" ]
    python3 ops/alfa_state_branch.py export "$ALFA_TRANSPORT" "$ALFA_STATE_ROOT"
    git -C "$ALFA_TRANSPORT" add --all -- .
    tree=$(git -C "$ALFA_TRANSPORT" write-tree)
    python3 ops/alfa_state_branch.py verify-tree "$ALFA_TRANSPORT" "$tree"
    git -C "$ALFA_TRANSPORT" -c user.name='github-actions[bot]' \
      -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
      -c core.hooksPath=/dev/null commit --quiet -m 'ALFA PAPER: persist verified state [skip ci]'
    # One normal fast-forward reference update. Never force or rewrite history.
    assert_private
    git -C "$ALFA_TRANSPORT" push --atomic origin "HEAD:$branch"
    ;;
  *) echo 'Expected restore or persist' >&2; exit 2;;
esac
