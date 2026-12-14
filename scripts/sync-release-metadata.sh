#!/usr/bin/env bash
# Deterministically synchronize or verify Doctor for Orca release metadata
# from the single source of truth (`orca-plugin.json` + `CHANGELOG.md`).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

usage() {
  cat <<'EOF'
Usage: scripts/sync-release-metadata.sh [options]

Synchronize version metadata, the README latest-release link, and controlled
README release highlights from orca-plugin.json ("version") and CHANGELOG.md.

Options:
  --check       Fail-closed drift check without writing any files
  --dry-run     Preview unified diffs without modifying repository files
  --json        Emit machine-readable JSON output
  -h, --help    Show this help message
EOF
}

for arg in "$@"; do
  case "$arg" in
    -h|--help)
      usage
      exit 0
      ;;
  esac
done

exec python3 "${SCRIPT_DIR}/release_pipeline.py" --repo-root "${REPO_ROOT}" sync "$@"
