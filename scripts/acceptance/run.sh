#!/usr/bin/env bash
# Live acceptance suite entry point. It never sources secrets.env; the runner reads it in-process.
set -euo pipefail
cd "$(dirname "$0")/../.."
exec .venv/bin/python -m scripts.acceptance.main "$@"
