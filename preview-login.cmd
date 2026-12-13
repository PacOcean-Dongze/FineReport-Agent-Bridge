@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%USERPROFILE%\.finereport-agent-bridge" || exit /b 1
if not exist "venv\Scripts\python.exe" goto missing
"venv\Scripts\python.exe" -c "import playwright" || goto missing
"venv\Scripts\python.exe" -X utf8 -c "import report, asyncio; from frstudio.verify import login; asyncio.run(login())"
set "RC=%ERRORLEVEL%"
popd
pause
exit /b %RC%
:missing
echo Run setup.cmd and preview-setup.cmd first.
popd
pause
exit /b 1
