#!/usr/bin/env bash
# Print the version the next release should get.
#
# Releases are identified by v<major>.<minor>.<patch> git tags; CI never
# commits to main. The next version is the latest tag with its patch number
# increased by one. To start a new minor or major line, raise the VERSION file
# in a PR: when VERSION is higher than every tag, it is used as is.
#
# If the current commit already carries a release tag (the workflow was
# re-run), that version is printed again instead of inventing a second one.
#
# Usage: bash scripts/next_version.sh      (run inside the repository, tags fetched)
set -euo pipefail
cd "$(dirname "$0")/.."

semver='^[0-9]+\.[0-9]+\.[0-9]+$'

base="$(tr -d '[:space:]' < VERSION)"
if ! [[ "$base" =~ $semver ]]; then
  echo "VERSION must be MAJOR.MINOR.PATCH, got '$base'" >&2
  exit 1
fi

existing="$(git tag --points-at HEAD --list 'v*' | sed 's/^v//' | grep -E "$semver" | sort -V | tail -n 1 || true)"
if [[ -n "$existing" ]]; then
  echo "$existing"
  exit 0
fi

latest="$(git tag --list 'v*' | sed 's/^v//' | grep -E "$semver" | sort -V | tail -n 1 || true)"

if [[ -z "$latest" ]]; then
  echo "$base"
  exit 0
fi

highest="$(printf '%s\n%s\n' "$base" "$latest" | sort -V | tail -n 1)"
if [[ "$highest" == "$base" && "$base" != "$latest" ]]; then
  echo "$base"
else
  IFS='.' read -r major minor patch <<< "$latest"
  echo "${major}.${minor}.$((patch + 1))"
fi
