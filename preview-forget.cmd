@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%USERPROFILE%\.finereport-agent-bridge" || exit /b 1
"venv\Scripts\python.exe" -X utf8 -c "from pathlib import Path; (Path.home()/'.finereport-agent-bridge'/'preview-session.bin').unlink(missing_ok=True);print('已清除本机预览会话副本。')"
set "RC=%ERRORLEVEL%"
popd
pause
exit /b %RC%
