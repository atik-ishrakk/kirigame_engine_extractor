@echo off
rem ===========================================================================
rem  Game Text Extractor - Command Prompt launcher
rem
rem  Usage:
rem    extract.bat                     asks for the game folder
rem    extract.bat "C:\path\to\game"   uses the folder given
rem    extract.bat "C:\game" --voice   passes extra options to extract.py
rem
rem  The game folder is the one holding the .xp3 files. Quotes around it are
rem  optional. You can also drag that folder onto this file in Explorer.
rem
rem  The transcript is written to the "output" folder next to this script.
rem ===========================================================================

setlocal
set "PROJECT=%~dp0"
if "%PROJECT:~-1%"=="\" set "PROJECT=%PROJECT:~0,-1%"
set "ERR=0"

echo ===========================================================================
echo  Game Text Extractor
echo ===========================================================================
echo.

rem --- locate a usable Python 3 ---------------------------------------------
set "PY="
call :find_python
if not defined PY goto :no_python
echo Python      : %PY%

rem --- work out which folder to read ----------------------------------------
rem %~1 drops the quotes Explorer adds when a folder is dropped on this file.
rem A path typed at the prompt may still arrive quoted; extract.py trims that,
rem which keeps this script clear of cmd's quote-escaping traps.
set "GAME=%~1"
if not defined GAME call :ask_folder
if not defined GAME goto :no_folder

echo.
echo Reading the game files, this takes a few seconds...
echo.

rem --- run the extractor ----------------------------------------------------
rem %PY% stays unquoted on purpose: it may be "py -3", which has to remain two
rem tokens. The paths are quoted, so spaces and apostrophes come through fine.
%PY% "%PROJECT%\extract.py" "%GAME%" %2 %3 %4 %5
if errorlevel 1 goto :failed

echo.
echo ===========================================================================
echo  Done. Your text file is in:
echo    %PROJECT%\output
echo ===========================================================================
goto :done

rem ===========================================================================
rem  subroutines
rem ===========================================================================

:find_python
rem Keep the first candidate that is really Python 3.8 or newer. The test is
rem written without parentheses so it survives inside this for block, and a
rem failed assert exits non-zero, which is exactly the signal needed here.
for %%C in ("py -3" "python" "python3") do (
    %%~C -c "import sys; assert sys.version_info[0]>2 and sys.version_info[1]>7" >nul 2>&1
    if not errorlevel 1 (
        set "PY=%%~C"
        goto :eof
    )
)
goto :eof

:ask_folder
echo Paste the game folder location below, then press Enter.
echo (the folder holding the .xp3 files)
echo.
set /p "GAME=Game folder: "
goto :eof

rem ===========================================================================
rem  failure paths
rem ===========================================================================

:no_python
set "ERR=1"
echo ERROR: Python 3.8 or newer was not found.
echo.
echo Install it from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH" during setup, then run this again.
goto :done

:no_folder
set "ERR=1"
echo.
echo ERROR: No game folder given, nothing to do.
goto :done

:failed
set "ERR=1"
echo.
echo ERROR: Extraction failed. The message above says why.
goto :done

rem ===========================================================================
rem  keep the window open when started by double-click
rem ===========================================================================

:done
rem Explorer runs this as: cmd /c "...extract.bat". Spotting that /c token is
rem safer than echoing %cmdcmdline%, which can hold quotes that break a pipe.
set "KEEP_OPEN="
for %%X in (%cmdcmdline%) do if /i "%%~X"=="/c" set "KEEP_OPEN=1"
if defined KEEP_OPEN (
    echo.
    pause
)
exit /b %ERR%
