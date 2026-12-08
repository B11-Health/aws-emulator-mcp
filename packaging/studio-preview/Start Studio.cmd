@echo off
setlocal
cd /d "%~dp0"
where py.exe >nul 2>nul
if errorlevel 1 goto usepython
py -3 -B scripts\studio_quickstart.py
goto done
:usepython
python -B scripts\studio_quickstart.py
:done
if errorlevel 1 (
 echo Studio did not start. Check Python 3.10+ and the message above.
 pause
)
