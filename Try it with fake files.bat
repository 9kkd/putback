@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -3 tests\demo.py & exit /b)
where python >nul 2>nul && (python tests\demo.py & exit /b)
echo putback needs Python 3.9 or newer, from python.org
pause
