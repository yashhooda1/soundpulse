#!/usr/bin/env bash
# Commit this run's Bronze batches, watermarks and gold, and push them.
#
# If the branch moved while this run was working (a re-run of an older run,
# or any push that landed in between), don't rebase: the gold JSON and the
# watermarks are generated files, so a text rebase can only conflict. Instead
# start again from the new tip and rebuild on top of it:
#   - keep every Bronze batch this run wrote (batch names are unique),
#   - drop the small files this run compacted away, if they're still there,
#   - merge the watermarks, newest value of each key,
#   - regenerate gold from the merged Bronze, validate it, commit, push.
# Plays that both runs fetched are dropped by the staging models' dedupe, so
# nothing is counted twice.
set -euo pipefail

BRANCH="${GITHUB_REF_NAME:-main}"
PATHS=(data/bronze state public_data_music_gold.json)
MSG="chore: soundpulse refresh [skip ci]"

git add -A "${PATHS[@]}" 2>/dev/null || true
if git diff --staged --quiet; then
  echo "nothing new"
  exit 0
fi
git commit -q -m "$MSG"

for attempt in 1 2 3; do
  git fetch -q origin "$BRANCH"
  if git merge-base --is-ancestor "origin/$BRANCH" HEAD; then
    if git push origin "HEAD:$BRANCH"; then
      exit 0
    fi
    echo "::notice::push lost a race (attempt $attempt); fetching again"
    sleep $((attempt * 5))
    continue
  fi

  echo "::notice::$BRANCH moved during this run; rebuilding on top of it (attempt $attempt)"
  ours=$(git rev-parse HEAD)
  base=$(git merge-base HEAD "origin/$BRANCH")
  tmp=$(mktemp -d)
  git diff --name-only --no-renames --diff-filter=A "$base" "$ours" -- data/bronze > "$tmp/added"
  git diff --name-only --no-renames --diff-filter=D "$base" "$ours" -- data/bronze > "$tmp/deleted"
  git show "$ours:state/watermarks.json" > "$tmp/ours.json"

  git reset -q --hard "origin/$BRANCH"
  xargs -r -d '\n' git checkout "$ours" -- < "$tmp/added"
  xargs -r -d '\n' git rm -q --ignore-unmatch -- < "$tmp/deleted"
  python scripts/merge_state.py "$tmp/ours.json" state/watermarks.json > "$tmp/merged.json"
  mv "$tmp/merged.json" state/watermarks.json
  echo "kept $(grep -c . "$tmp/added" || true) new Bronze file(s) from this run"

  python scripts/compact.py
  python scripts/build.py
  python scripts/validate_gold.py

  git add -A "${PATHS[@]}" 2>/dev/null || true
  if git diff --staged --quiet; then
    echo "nothing new on top of $BRANCH"
    exit 0
  fi
  git commit -q -m "$MSG"
done

echo "::error title=Refresh not pushed::$BRANCH kept moving; the next run fetches these plays again"
exit 1
