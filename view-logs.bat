@echo off
REM AnimeReelBot — live log viewer in a terminal.
REM Double-click to watch logs in real time. Closing this window does NOT stop
REM the bot (it only reads the log file; the bot is a separate process).
title AnimeReelBot Logs
cd /d "%~dp0"
if not exist "data\logs" mkdir "data\logs"
if not exist "data\logs\animereelbot.log" type nul > "data\logs\animereelbot.log"
echo ============================================================
echo  AnimeReelBot - live logs  (close this window anytime;
echo  it will NOT stop the bot)
echo ============================================================
echo.
powershell -NoProfile -NoExit -Command "Get-Content -LiteralPath 'data\logs\animereelbot.log' -Wait -Tail 50"
