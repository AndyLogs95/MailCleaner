@echo off
title MailCleaner
cd /d "%~dp0"
".venv\Scripts\python.exe" -m mailcleaner interfata
pause
