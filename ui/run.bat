@echo off
rem Start the local UI. JAW_DB_PATH and JAW_USER_TOKEN from the environment.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 server.py %*) || (python server.py %*)
