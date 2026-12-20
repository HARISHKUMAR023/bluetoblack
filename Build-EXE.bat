@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist "converter.py" goto extract
if not exist "mixed.pdf" goto extract
set "CHECK=import tkinter,sys,venv; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)"
for %%V in (3.12 3.13 3.14 3.11 3.10) do (
    py -%%V -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        set "PY=py -%%V"
        goto build
    )
)
python -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto missing
set "PY=python"
:build
echo [1/4] Preparing a private Python environment...
%PY% -m venv ".build-env" || goto failed
set "P=.build-env\Scripts\python.exe"
echo [2/4] Downloading build dependencies...
"%P%" -m pip install "pypdf==6.21.4" "pyinstaller>=6.17,<7" || goto failed
"%P%" converter.py --self-test || goto failed
echo [3/4] Building the standalone application...
"%P%" -m PyInstaller --clean --noconfirm --onefile --windowed --copy-metadata pypdf --name BlueToBlack converter.py || goto failed
echo [4/4] Testing the packaged EXE on mixed.pdf...
"%P%" -c "import subprocess; subprocess.run([r'dist\BlueToBlack.exe','--self-test'],check=True,timeout=120)" || goto failed
echo SUCCESS. Open dist\BlueToBlack.exe and test the file picker before sharing.
start "" explorer.exe "%CD%\dist"
goto done
:extract
echo Right-click the ZIP and select Extract All first. Keep all files together.
goto error
:missing
echo Install Windows Python 3.12 with Tcl/Tk and the Python launcher.
echo https://www.python.org/downloads/windows/
echo Then run Build-EXE.bat again.
goto error
:failed
echo Build or test failed. Check the output above and test-error.txt if present.
echo Do not distribute this build.
:error
pause
popd
exit /b 1
:done
pause
popd
exit /b 0
