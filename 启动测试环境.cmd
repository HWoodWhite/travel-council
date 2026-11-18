@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
set "TEST_PYTHON=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%TEST_PYTHON%" (
  echo [ERROR] Backend Python environment is missing.
  echo Please follow docs\WINDOWS_TEST_START.md to install the dependencies first.
  set "TEST_EXIT=1"
  goto :finish
)
"%TEST_PYTHON%" "%~dp0scripts\start_test_environment.py"
set "TEST_EXIT=%ERRORLEVEL%"
:finish
echo.
if not "%TEST_EXIT%"=="0" if not "%TEST_EXIT%"=="130" if /i not "%~1"=="--no-pause" pause
popd
exit /b %TEST_EXIT%
