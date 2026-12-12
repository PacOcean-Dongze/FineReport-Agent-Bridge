@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0..\.." || exit /b 1
if not exist "setup.cmd" (
    echo Extract the complete ZIP before running setup.
    pause
    exit /b 1
)
call setup.cmd workbuddy
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
