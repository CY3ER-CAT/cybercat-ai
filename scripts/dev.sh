#!/bin/sh
# Runs the desktop app from source with hot reload. Quit the installed app first: both use port 8737.
set -e
cd "$(dirname "$0")/../backend" && uv sync -q
cd ../desktop && npm install --silent && npx tauri dev --config '{"bundle":{"resources":[]}}'
