@echo off
REM ===================================================================
REM  GenomePredict India - one-click launcher
REM  Double-click this file, or run  start.bat  from a terminal.
REM ===================================================================
title GenomePredict India
cd /d "%~dp0"

echo ================================================================
echo   GenomePredict India
echo   Indian Genomic Variant Analysis Platform
echo ================================================================
echo.

REM --- 1. Is Python available? ---------------------------------------
where python >nul 2>&1
if errorlevel 1 (
    echo [X] Python was not found on your PATH.
    echo.
    echo     Install Python 3.9 or newer from python.org and tick
    echo     "Add Python to PATH" during setup, then run this again.
    echo.
    pause
    exit /b 1
)
echo [OK] Python found
python --version

REM --- 2. Is Flask installed? ----------------------------------------
python -c "import flask" >nul 2>&1
if errorlevel 1 (
    echo [X] Flask is not installed.
    echo.
    echo     Fix it with:  pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)
echo [OK] Flask found

REM --- 3. Has the data pipeline been run? -----------------------------
if not exist "dataset\processed\variants.db" (
    echo [X] The processed dataset is missing:
    echo       dataset\processed\variants.db
    echo.
    echo     The website needs the pipeline to have run at least once.
    echo     See section 3 of README.md for the rebuild steps.
    echo.
    pause
    exit /b 1
)
echo [OK] Processed dataset found

REM --- 4. Is port 8000 already taken? ---------------------------------
netstat -ano | findstr /R /C:"LISTENING" | findstr ":8000" >nul 2>&1
if not errorlevel 1 (
    echo.
    echo [!] Something is already listening on port 8000.
    echo     An older copy of the website is probably still running.
    echo     Close that window, or open http://127.0.0.1:8000 directly.
    echo.
    pause
    exit /b 1
)

REM --- 5. Start -------------------------------------------------------
echo.
echo Starting the website. Your browser will open automatically.
echo Keep THIS window open while you use the site.
echo Press Ctrl+C here to stop it.
echo.

python run.py

REM --- 6. Stopped -----------------------------------------------------
echo.
echo ================================================================
echo   The website has stopped.
echo ================================================================
pause
