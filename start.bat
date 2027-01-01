@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if exist env\ready.txt goto run
echo Setting up Auto-Fixer. This happens only once.
if exist env rmdir /s /q env
set PYV=
for %%V in (3.13 3.14 3.12) do if not defined PYV py -%%V -c "pass" >nul 2>&1 && set PYV=-%%V
py %PYV% -m venv env || goto bad
env\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt || goto bad
echo ok> env\ready.txt
:run
env\Scripts\python studio.py
goto end
:bad
echo.
echo Setup failed. Install Python 3.13 from python.org, check your internet, then try again.
:end
pause
