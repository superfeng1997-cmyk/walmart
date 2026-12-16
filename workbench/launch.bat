@echo off
setlocal DisableDelayedExpansion
set "PYTHONUTF8=1"
cd /d "%~dp0" || goto error
if exist ".venv\Scripts\python.exe" goto deps
where py >nul 2>&1
if errorlevel 1 goto usepython
py -3 -c "import sys; sys.exit(sys.version_info < (3,11))" || goto usepython
py -3 -m venv .venv || goto error
goto deps
:usepython
python -c "import sys; sys.exit(sys.version_info < (3,11))" || goto needpython
python -m venv .venv || goto error
:deps
fc /b requirements.lock .venv\harbor-installed.lock >nul 2>&1
if not errorlevel 1 goto run
.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock || goto error
copy /y requirements.lock .venv\harbor-installed.lock >nul
:run
if not "%~1"=="" goto console
if not exist ".venv\Scripts\pythonw.exe" goto needpython
start "" ".venv\Scripts\pythonw.exe" start.py --background
if errorlevel 1 goto error
exit /b 0
:console
.venv\Scripts\python.exe start.py %*
if errorlevel 1 goto error
exit /b 0
:needpython
echo Please install standard Python 3.11-3.14 from python.org and enable the Python launcher.
:error
pause
exit /b 1
