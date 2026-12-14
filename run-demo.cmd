@echo off
setlocal
pushd "%~dp0" || exit /b 2
set "PYTHONUTF8=1"
where python.exe >nul 2>&1 || goto :missing
python demo.py --open
set "result=%ERRORLEVEL%"
if not "%result%"=="0" pause
popd
exit /b %result%
:missing
echo Please install Python 3.10+ and GCC, or open the offline HTML package.
pause
popd
exit /b 2
