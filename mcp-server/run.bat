@echo off
rem Start the MCP server. Stdio by default; set JAW_HTTP_PORT for HTTP.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 -m server %*) || (python -m server %*)
