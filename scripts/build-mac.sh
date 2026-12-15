#!/bin/sh
# Builds the backend, then the Mac app and installer image.
set -e
cd "$(dirname "$0")/../backend"
uv sync -q && uv run pyinstaller -y --log-level ERROR cy3er-backend.spec
cd ../desktop
npm ci --silent && npx tauri build --bundles app,dmg
