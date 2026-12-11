#!/bin/sh
# Start the MCP server. Stdio by default; set JAW_HTTP_PORT for HTTP.
set -eu
cd "$(dirname "$0")"
exec python3 -m server "$@"
