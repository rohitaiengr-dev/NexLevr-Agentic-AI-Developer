@echo off
REM Runs the digest agent from this folder and logs the output.
REM Task Scheduler uses this file, so it always starts in the right folder.
cd /d "%~dp0"
python digest_agent.py >> run_log.txt 2>&1