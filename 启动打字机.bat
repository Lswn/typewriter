@echo off
setlocal EnableExtensions
title 逐字打字机
cd /d "%~dp0"

set "PYEXE="

rem ---- 1) py 启动器（安装了官方 Python 就会有）----
for /f "delims=" %%I in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%I"
if defined PYEXE goto :found

rem ---- 2) PATH 里真正能用的 python（跳过 Microsoft Store 的占位 python）----
for /f "delims=" %%I in ('where python 2^>nul') do (
  "%%I" -c "import sys;assert sys.version_info>=(3,8)" >nul 2>nul
  if not errorlevel 1 (
    set "PYEXE=%%I"
    goto :found
  )
)

rem ---- 3) DeepSeek Harness 自带的 Python 运行时 ----
for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
  if exist "%%D\dependencies\python\python.exe" set "PYEXE=%%D\dependencies\python\python.exe"
)
if defined PYEXE goto :found

rem ---- 4) 常见安装目录 ----
for %%V in (313 312 311 310 39 38) do (
  if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
)
if defined PYEXE goto :found

echo.
echo  [错误] 没有找到可用的 Python 3.8 或更高版本。
echo.
echo  请到 https://www.python.org/downloads/ 安装 Python 3，
echo  安装时务必勾选 "Add python.exe to PATH"，装好后再次双击本文件。
echo.
pause
exit /b 1

:found
set "PYW=%PYEXE:python.exe=pythonw.exe%"
if not exist "%PYW%" set "PYW=%PYEXE%"
cd /d "%TEMP%" 2>nul
start "" "%PYW%" "%~dp0typewriter.pyw"
exit /b 0
