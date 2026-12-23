@echo off
rem Double-click this file, or drop your packs folder on it.
setlocal
set "PACKS=%~1"
where py >nul 2>nul && (set "PYTHON=py -3") || (set "PYTHON=python")
%PYTHON% --version >nul 2>nul || (
  echo Python 3 is needed. Get it from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
%PYTHON% -c "import unicorn" >nul 2>nul || %PYTHON% -m pip install unicorn || (pause & exit /b 1)
if not defined PACKS set /p "PACKS=Folder with your game data packs: "
set "PACKS=%PACKS:"=%"
%PYTHON% "%~dp0viewer.py" --packs "%PACKS%"
pause
