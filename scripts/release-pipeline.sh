#!/usr/bin/env bash
# One-click two-step release preparation pipeline for Doctor for Orca:
#   Step 1: Sync/check metadata & README -> run tests & Orca plugin gates ->
#           build clean release archives (.tar.gz + .zip), SHA256SUMS.txt,
#           and RELEASE_NOTES.md with purity & checksum self-verification.
#   Step 2: Strictly read-only reconciliation against local installed
#           `local.doctor` plugin directory (version + runtime file SHA-256).
#
# Safety boundaries:
#   - Never runs git tag, git push, gh pr create, or gh release create.
#   - Never modifies or restarts the local installed Orca plugin.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

usage() {
  cat <<'EOF'
Usage: scripts/release-pipeline.sh [options]

One-click two-step release preparation for Doctor for Orca:
  Step 1: Sync/check version + README from orca-plugin.json & CHANGELOG.md,
          run full test & Orca plugin gates, package clean .tar.gz/.zip
          bundles with purity checks, SHA256SUMS.txt self-check, and
          RELEASE_NOTES.md.
  Step 2: Read-only reconciliation of local installed `local.doctor` plugin
          version and runtime file SHA-256 fingerprints vs repository build.

Options:
  --check               Fail-closed drift check (writes nothing to repo; builds in temp dir)
  --dry-run             Zero-side-effect dry-run (no repo writes; temp bundle cleaned up)
  --skip-tests          Skip Python/TS/Orca verification gates (quick metadata preview)
  --output-dir <dir>    Output directory for release artifacts (default: dist/release/v<ver>)
  --plugin-dir <dir>    Override local installed Orca plugin path for Step 2
  --strict-reconcile    Exit non-zero if local installed plugin differs from repo
  --json                Emit machine-readable JSON summary
  -h, --help            Show this help message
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

exec python3 "${SCRIPT_DIR}/release_pipeline.py" --repo-root "${REPO_ROOT}" run "$@"
