@echo off
setlocal
cd /d "%~dp0"
echo Starting the Track 04 eyewear storefront...
py -3 -c "import sys,sqlite3; sys.exit(0 if sys.version_info >= (3,11) and sqlite3.sqlite_version_info >= (3,37) else 1)" >nul 2>&1
if not errorlevel 1 (
    py -3 server.py --open
    goto done
)
python -c "import sys,sqlite3; sys.exit(0 if sys.version_info >= (3,11) and sqlite3.sqlite_version_info >= (3,37) else 1)" >nul 2>&1
if not errorlevel 1 (
    python server.py --open
    goto done
)
echo This demo needs Python 3.11 or newer with SQLite 3.37 or newer.
echo Install Python from https://www.python.org/downloads/windows/ and try again.
:done
pause
