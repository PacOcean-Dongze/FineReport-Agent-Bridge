@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "BASE=%USERPROFILE%\.finereport-agent-bridge"
set "PY=%BASE%\venv\Scripts\python.exe"
set "TARGET=%~1"
if not defined TARGET set "TARGET=menu"
set "STAGE=Python 3.13 x64"
echo [1/4] %STAGE%
echo "%BASE%"
if exist "%PY%" (
    "%PY%" -c "import sys,struct,pip;assert sys.version_info[:2]==(3,13) and struct.calcsize('P')==8" >nul 2>&1
    if not errorlevel 1 goto deps
)
py -3.13 -c "import struct;assert struct.calcsize('P')==8" >nul 2>&1
if not errorlevel 1 (
    py -3.13 -m venv "%BASE%\venv" || goto fail
    goto deps
)
python -c "import sys,struct;assert sys.version_info[:2]==(3,13) and struct.calcsize('P')==8" >nul 2>&1
if not errorlevel 1 (
    python -m venv "%BASE%\venv" || goto fail
    goto deps
)
if exist "%LocalAppData%\Programs\Python\Python313\python.exe" goto create
echo Installing Python via WinGet...
winget install -e --id Python.Python.3.13 --scope user --architecture x64 --source winget || goto fail
:create
if not exist "%LocalAppData%\Programs\Python\Python313\python.exe" goto fail
"%LocalAppData%\Programs\Python\Python313\python.exe" -m venv "%BASE%\venv" || goto fail
:deps
if not exist "%PY%" (
    echo 找不到解释器 "%PY%"。请检查用户目录写入权限。
    goto fail
)
set "STAGE=Python dependencies"
echo [2/4] %STAGE%
"%PY%" -m pip install -q --disable-pip-version-check --only-binary=:all: -r requirements.txt || goto fail
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" goto preview
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" goto preview
if exist "%LocalAppData%\Microsoft\Edge\Application\msedge.exe" goto preview
echo Optional browser checks: run preview-setup.cmd if needed.
goto tests
:preview
echo Installing optional preview support for local Edge...
"%PY%" -m pip install -q --disable-pip-version-check --only-binary=:all: -r requirements-preview.txt
if errorlevel 1 echo Optional preview support unavailable. Retry via preview-setup.cmd.
:tests
set "STAGE=MCP self-test"
echo [3/4] %STAGE%
"%PY%" -X utf8 test_fr.py || goto fail
"%PY%" -X utf8 test_studio.py || goto fail
set "STAGE=Agent setup"
echo [4/4] %STAGE%
"%PY%" -X utf8 setup_fr.py "%TARGET%" || goto fail
popd
pause
exit /b 0
:fail
echo 安装失败，出错阶段为 %STAGE%。请查看上方具体错误。
popd
pause
exit /b 1
