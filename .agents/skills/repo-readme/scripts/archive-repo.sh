#!/usr/bin/env bash
#
# archive-repo.sh: put a GitHub repository into a clean, read-only archived state.
#
# Usage, on the host, after filling in the CONFIG block:
#   ./archive-repo.sh            dry run: prints every command, changes nothing
#   ./archive-repo.sh --apply    executes
#
# An agent may have filled in the CONFIG block. Read the block before you run
# this with your own GitHub login, and compare the rest with the original from
# a release of the template, not with a copy the agent can write: nothing
# outside the block may differ.
#
# Needs: gh (authenticated, admin rights on the repo). Nothing else.
# Order matters: an archived repository is read-only, so archiving is the last step.
# Undo: "gh repo unarchive OWNER/REPO" reverses the archive itself. Deleted branches,
# secrets, webhooks and deploy keys do not come back.

set -euo pipefail
unset HOMEPAGE  # only the CONFIG block sets it, not the caller's environment

# BEGIN CONFIG
# Text values stay in single quotes, so that nothing in them is executed.

# The repository to archive, as OWNER/REPO.
REPO=''

# Shown on the repo page, in search results and in link previews. Max 350 characters.
# Pattern: "[Archived] <what it was>. <what to use instead>."
DESCRIPTION=''

# Website field. Point it at the successor, or at the last published docs.
# Leave commented out to keep the current value; set to '' to clear it.
# HOMEPAGE='https://example.com/successor'

# Optional: the filled-in archived README, relative to this script. It replaces the README on
# the default branch.
README_FILE=''

# Posted on every issue and pull request the script closes.
CLOSE_COMMENT='This repository has been archived and is no longer maintained. Closing as part of the clean-up. See the README for alternatives.'

# Toggles: 1 = do it, 0 = skip.
CLOSE_PRS=1               # close open pull requests with the comment above
CLOSE_ISSUES=1            # close open issues as "not planned" with the comment above
DELETE_MERGED_BRANCHES=1  # only branches with no commits missing from the default branch
DISABLE_WIKI=1            # hides wiki pages; set 0 if the wiki holds user docs
DISABLE_PROJECTS=1
DISABLE_DISCUSSIONS=0     # disabling hides old threads; archiving already makes them read-only
DISABLE_ACTIONS=1         # stops all workflows, including scheduled ones
DISABLE_DEPENDABOT=1      # alerts and automated security pull requests
# Irreversible, therefore off by default:
DELETE_SECRETS=0          # Actions and Dependabot secrets, Actions variables
DELETE_WEBHOOKS=0
DELETE_DEPLOY_KEYS=0
UNPUBLISH_PAGES=0         # takes the GitHub Pages site offline

# END CONFIG

APPLY=0

die()  { printf 'error: %s\n' "$*" >&2; exit 1; }
step() { printf '\n== %s\n' "$*"; }
run()  {
  printf '  $'; printf ' %q' "$@"; printf '\n'
  if [[ $APPLY == 1 ]]; then "$@"; fi
}
# Like run, but a failure is reported and skipped (feature not enabled, plan does not allow it, ...).
try()  { run "$@" || printf '  (skipped: command failed, see message above)\n'; }

# A list that cannot be read must not pass for an empty one.
no_list() { die "cannot list $1, so the repository is not archived; if the feature is off or not wanted, set $2=0"; }
# Branch names as they go into a URL: a "#" would otherwise cut the name short.
uri='@uri | gsub("%2F"; "/")'

case "$#:${1:-}" in
  0:) ;;
  1:--apply) APPLY=1 ;;
  *) die "usage: $0 [--apply]" ;;
esac
cd "$(dirname "${BASH_SOURCE[0]}")"

[[ "$REPO" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || die "set REPO to OWNER/REPO in the CONFIG block"
[[ -n "$DESCRIPTION" ]] || die "set DESCRIPTION in the CONFIG block"
(( ${#DESCRIPTION} <= 350 )) || die "DESCRIPTION is ${#DESCRIPTION} characters; GitHub allows 350"
[[ -z "$README_FILE" || -f "$README_FILE" ]] || die "README_FILE not found: $README_FILE"
command -v gh >/dev/null || die "gh is not installed"
gh auth status >/dev/null 2>&1 || die "gh is not authenticated; run: gh auth login"

step "Preflight"
read -r archived admin default_branch default_uri < <(
  gh api "repos/$REPO" --jq "[.archived, .permissions.admin, .default_branch, (.default_branch | $uri)] | @tsv"
) || die "cannot read $REPO"
[[ "$archived" == "false" ]] || die "$REPO is already archived (unarchive it first to change anything)"
[[ "$admin" == "true" ]] || die "you need admin rights on $REPO"
printf '  repo: %s   default branch: %s   mode: %s\n' \
  "$REPO" "$default_branch" "$([[ $APPLY == 1 ]] && echo APPLY || echo 'dry run')"

if [[ -n "$README_FILE" ]]; then
  if found=$(gh api "repos/$REPO/readme" --jq '.sha + " " + .path' 2>&1); then
    readme_sha=${found%% *}
    readme_path=${found#* }
  elif [[ "$found" == *"HTTP 404"* ]]; then
    readme_sha=""
    readme_path=README.md
  else
    die "cannot read the current README: $found"
  fi
  [[ "$readme_path" =~ \.([Mm][Dd]|[Mm][Aa][Rr][Kk][Dd][Oo][Ww][Nn])$ ]] ||
    die "the current README is $readme_path, not Markdown; replace it with a README.md in a normal change, then rerun with README_FILE=''"
fi

step "User-facing fields: description, website, topic"
meta=(--description "$DESCRIPTION" --add-topic archived)
[[ -n "${HOMEPAGE+set}" ]] && meta+=(--homepage "$HOMEPAGE")
run gh repo edit "$REPO" "${meta[@]}"

if [[ -n "$README_FILE" ]]; then
  step "Replace README on $default_branch"
  put=(-X PUT "repos/$REPO/contents/$readme_path"
       -f message="docs: mark repository as archived"
       -f branch="$default_branch"
       -f content="$(base64 < "$README_FILE" | tr -d '\n')")
  [[ -n "$readme_sha" ]] && put+=(-f sha="$readme_sha")
  printf '  $ gh api -X PUT repos/%s/contents/%s  (content from %s)\n' "$REPO" "$readme_path" "$README_FILE"
  if [[ $APPLY == 1 ]]; then
    gh api "${put[@]}" --silent || die "README update failed (branch protection? push it by hand, then rerun with README_FILE='')"
  fi
fi

if [[ $CLOSE_PRS == 1 ]]; then
  step "Close open pull requests"
  list=$(gh pr list -R "$REPO" --state open --limit 1000 --json number --jq '.[].number') || no_list "pull requests" CLOSE_PRS
  for n in $list; do
    try gh pr close "$n" -R "$REPO" --comment "$CLOSE_COMMENT"
  done
fi

if [[ $CLOSE_ISSUES == 1 ]]; then
  step "Close open issues"
  list=$(gh issue list -R "$REPO" --state open --limit 1000 --json number --jq '.[].number') || no_list "issues" CLOSE_ISSUES
  for n in $list; do
    try gh issue close "$n" -R "$REPO" --reason "not planned" --comment "$CLOSE_COMMENT"
  done
fi

if [[ $DELETE_MERGED_BRANCHES == 1 ]]; then
  step "Delete fully merged branches (unprotected, nothing ahead of $default_branch)"
  list=$(gh api --paginate "repos/$REPO/branches" --jq ".[] | select(.protected | not) | .name | $uri") || no_list "branches" DELETE_MERGED_BRANCHES
  for b in $list; do
    [[ "$b" == "$default_uri" ]] && continue
    ahead=$(gh api "repos/$REPO/compare/$default_uri...$b" --jq .ahead_by 2>/dev/null || echo unknown)
    if [[ "$ahead" == "0" ]]; then
      try gh api -X DELETE "repos/$REPO/git/refs/heads/$b" --silent
    else
      printf '  kept: %s (%s commits not in %s)\n' "$b" "$ahead" "$default_branch"
    fi
  done
fi

step "Switch off development-only features"
feat=()
[[ $DISABLE_WIKI == 1 ]]        && feat+=(--enable-wiki=false)
[[ $DISABLE_PROJECTS == 1 ]]    && feat+=(--enable-projects=false)
[[ $DISABLE_DISCUSSIONS == 1 ]] && feat+=(--enable-discussions=false)
feat+=(--template=false --enable-auto-merge=false)
try gh repo edit "$REPO" "${feat[@]}"
# Issues stay enabled on purpose: disabling them hides the whole issue history from users.

if [[ $DISABLE_ACTIONS == 1 ]]; then
  step "Disable GitHub Actions"
  try gh api -X PUT "repos/$REPO/actions/permissions" -F enabled=false --silent
fi

if [[ $DISABLE_DEPENDABOT == 1 ]]; then
  step "Disable Dependabot"
  try gh api -X DELETE "repos/$REPO/automated-security-fixes" --silent
  try gh api -X DELETE "repos/$REPO/vulnerability-alerts" --silent
fi

if [[ $DELETE_SECRETS == 1 ]]; then
  step "Delete secrets and variables"
  for app in actions dependabot; do
    list=$(gh secret list -R "$REPO" --app "$app" --json name --jq '.[].name') || no_list "$app secrets" DELETE_SECRETS
    for s in $list; do
      try gh secret delete "$s" -R "$REPO" --app "$app"
    done
  done
  list=$(gh variable list -R "$REPO" --json name --jq '.[].name') || no_list "variables" DELETE_SECRETS
  for v in $list; do
    try gh variable delete "$v" -R "$REPO"
  done
fi

if [[ $DELETE_WEBHOOKS == 1 ]]; then
  step "Delete webhooks"
  list=$(gh api --paginate "repos/$REPO/hooks" --jq '.[].id') || no_list "webhooks" DELETE_WEBHOOKS
  for id in $list; do
    try gh api -X DELETE "repos/$REPO/hooks/$id" --silent
  done
fi

if [[ $DELETE_DEPLOY_KEYS == 1 ]]; then
  step "Delete deploy keys"
  list=$(gh repo deploy-key list -R "$REPO" --json id --jq '.[].id') || no_list "deploy keys" DELETE_DEPLOY_KEYS
  for id in $list; do
    try gh repo deploy-key delete "$id" -R "$REPO"
  done
fi

if [[ $UNPUBLISH_PAGES == 1 ]]; then
  step "Unpublish GitHub Pages"
  try gh api -X DELETE "repos/$REPO/pages" --silent
fi

step "Archive"
run gh repo archive "$REPO" --yes

step "Result"
if [[ $APPLY == 1 ]]; then
  gh repo view "$REPO" --json nameWithOwner,isArchived,description,homepageUrl,repositoryTopics \
    --jq '"  \(.nameWithOwner)  archived=\(.isArchived)\n  \(.description)\n  \(.homepageUrl)\n  topics: \([.repositoryTopics[]?.name] | join(", "))"'
else
  printf '  dry run only. Re-run with --apply to execute.\n'
fi

cat <<'EOF'

Not available through gh or the API; do these by hand, before archiving if possible:
  - About box (gear icon): untick Releases, Packages and Deployments if they are empty
  - Settings > General > Social preview: upload an image that says "archived"
  - Your profile or organisation page: unpin the repository
  - Package registries (PyPI, npm, ...): mark the package deprecated and link the successor
EOF
