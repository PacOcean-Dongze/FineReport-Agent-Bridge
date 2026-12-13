@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PY=%USERPROFILE%\.finereport-agent-bridge\venv\Scripts\python.exe"
if not exist "%PY%" (
 echo Please run setup.cmd first.
 pause
 exit /b 1
)
"%PY%" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-preview.txt || goto fail
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" goto ok
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" goto ok
if exist "%LocalAppData%\Microsoft\Edge\Application\msedge.exe" goto ok
"%PY%" -m playwright install chromium || goto fail
:ok
echo 安装完成。需登录时运行 preview-login.cmd。请重启客户端。
popd
pause
exit /b 0
:fail
echo Preview setup failed. See error above.
popd
pause
exit /b 1
