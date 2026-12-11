#!/bin/sh
# Start the local UI. JAW_DB_PATH and JAW_USER_TOKEN from the environment.
set -eu
cd "$(dirname "$0")"
exec python3 server.py "$@"
