@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title 打包为 exe

echo 本脚本会把 typewriter.pyw 打包成单文件 exe（需要先安装 PyInstaller）。
echo.

set "PYEXE="
for /f "delims=" %%I in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%I"
if not defined PYEXE for /f "delims=" %%I in ('where python 2^>nul') do (
  "%%I" -c "import sys" >nul 2>nul && if not defined PYEXE set "PYEXE=%%I"
)
if not defined PYEXE (
  for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
    if exist "%%D\dependencies\python\python.exe" set "PYEXE=%%D\dependencies\python\python.exe"
  )
)
if not defined PYEXE (
  echo [错误] 找不到 Python。
  pause & exit /b 1
)

"%PYEXE%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo 正在安装 PyInstaller ...
  "%PYEXE%" -m pip install --user pyinstaller
  if errorlevel 1 (
    echo.
    echo [失败] PyInstaller 安装失败，请检查网络后重试。
    pause & exit /b 1
  )
)

echo 正在打包 ...
"%PYEXE%" -m PyInstaller --noconfirm --onefile --windowed ^
  --name TypeWriter --icon icon.ico --add-data "icon.ico;." typewriter.pyw
if errorlevel 1 (
  echo [失败] 打包出错。
  pause & exit /b 1
)

echo.
echo 完成：dist\TypeWriter.exe   （可以直接改名为 逐字打字机.exe）
echo.
pause
