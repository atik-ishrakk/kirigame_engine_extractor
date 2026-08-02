@echo off
rem ===========================================================================
rem  Build a standalone GameTextExtractor.exe
rem
rem  Run this once on this machine. It produces an .exe that needs no Python
rem  installed, so you can copy it anywhere or hand it to someone else.
rem
rem  PyInstaller cannot build a Windows .exe from another operating system,
rem  which is why this step happens here rather than being shipped ready-made.
rem
rem  Everything PyInstaller prints goes to build\build.log. If the build fails,
rem  that file has the full story.
rem ===========================================================================

setlocal
set "PROJECT=%~dp0"
if "%PROJECT:~-1%"=="\" set "PROJECT=%PROJECT:~0,-1%"
set "ERR=0"
set "LOG=%PROJECT%\build\build.log"

echo ===========================================================================
echo  Game Text Extractor - build the app
echo ===========================================================================
echo.

rem --- locate a usable Python 3 ---------------------------------------------
set "PY="
for %%C in ("py -3" "python" "python3") do (
    %%~C -c "import sys; assert sys.version_info[0]>2 and sys.version_info[1]>7" >nul 2>&1
    if not errorlevel 1 (
        set "PY=%%~C"
        goto :got_python
    )
)
echo ERROR: Python 3.8 or newer was not found.
echo.
echo Install it from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH" during setup, then run this again.
set "ERR=1"
goto :done

:got_python
echo Python      : %PY%

rem --- the app needs tkinter, and so will the frozen build ------------------
%PY% -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo.
    echo ERROR: This Python has no tkinter, so the app cannot be built.
    echo Reinstall Python from python.org leaving the default options ticked.
    set "ERR=1"
    goto :done
)

rem --- make sure PyInstaller is present -------------------------------------
%PY% -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo PyInstaller : not installed, fetching it now...
    echo.
    %PY% -m pip install --upgrade pyinstaller
    if errorlevel 1 (
        echo.
        echo ERROR: Could not install PyInstaller. Check your internet connection.
        set "ERR=1"
        goto :done
    )
    echo.
)
for /f "delims=" %%V in ('%PY% -m PyInstaller --version 2^>nul') do set "PYIVER=%%V"
echo PyInstaller : %PYIVER%

rem --- clear out anything a previous attempt left behind ---------------------
rem  A half-finished build/ or dist/ is also what makes PyInstaller stop to ask
rem  whether it may delete them, so clearing them first keeps the run silent.
if exist "%PROJECT%\dist"  rd /s /q "%PROJECT%\dist"
if exist "%PROJECT%\build" rd /s /q "%PROJECT%\build"
md "%PROJECT%\build" 2>nul

echo Log         : %LOG%
echo.
echo Building, this usually takes a minute or two...
echo.

rem --- build ----------------------------------------------------------------
rem  --noconfirm            never stop to ask about replacing output folders
rem  --onefile              a single .exe rather than a folder of parts
rem  --windowed             no console window behind the app
rem  --paths                where to find gui.py, extract.py and gametext
rem  --collect-submodules   freeze every gametext module, including any that
rem                         are only reached indirectly
rem
rem  gametext is deliberately NOT passed as --add-data: it is a package to be
rem  frozen into the executable, not loose files to copy alongside it.
pushd "%PROJECT%"
%PY% -m PyInstaller --noconfirm --onefile --windowed --name GameTextExtractor --paths "%PROJECT%" --collect-submodules gametext --distpath "%PROJECT%\dist" --workpath "%PROJECT%\build\work" --specpath "%PROJECT%\build" "%PROJECT%\GameTextExtractor.pyw" > "%LOG%" 2>&1
set "BUILD_ERR=%errorlevel%"
popd

if not "%BUILD_ERR%"=="0" goto :build_failed
if not exist "%PROJECT%\dist\GameTextExtractor.exe" goto :no_exe

echo ===========================================================================
echo  Built: %PROJECT%\dist\GameTextExtractor.exe
echo.
echo  Double-click it to run. It writes its "output" folder alongside
echo  wherever you put the .exe, so keep it somewhere you can write to.
echo ===========================================================================
goto :done

:build_failed
echo ERROR: PyInstaller stopped with error %BUILD_ERR%.
call :show_log
set "ERR=1"
goto :done

:no_exe
echo ERROR: PyInstaller finished but no .exe appeared.
echo.
echo Some antivirus tools quarantine a freshly built executable. Check your
echo antivirus quarantine, then try again.
call :show_log
set "ERR=1"
goto :done

:show_log
echo.
if not exist "%LOG%" (
    echo No log was written, so PyInstaller failed before it started.
    goto :eof
)
echo Lines mentioning a problem:
echo ---------------------------------------------------------------------------
findstr /i /c:"error" /c:"exception" /c:"failed" /c:"not found" "%LOG%"
if errorlevel 1 echo (nothing obvious - read the whole log)
echo ---------------------------------------------------------------------------
echo Full log: %LOG%
goto :eof

rem ===========================================================================
rem  keep the window open when started by double-click
rem ===========================================================================

:done
rem Explorer runs this as: cmd /c "...build_exe.bat". Spotting that /c token is
rem safer than echoing %cmdcmdline%, which can hold quotes that break a pipe.
set "KEEP_OPEN="
for %%X in (%cmdcmdline%) do if /i "%%~X"=="/c" set "KEEP_OPEN=1"
if defined KEEP_OPEN (
    echo.
    pause
)
exit /b %ERR%
