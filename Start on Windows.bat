@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 putback.pyw & exit /b)
where pythonw >nul 2>nul && (start "" pythonw putback.pyw & exit /b)
echo putback needs Python 3.9 or newer, from python.org
pause
