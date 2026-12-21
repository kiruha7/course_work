@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto dependencies
where py >nul 2>nul
if errorlevel 1 goto pythonExe
py -3 -m venv .venv
if exist ".venv\Scripts\python.exe" goto dependencies
:pythonExe
where python >nul 2>nul
if errorlevel 1 goto noPython
python -m venv .venv
if errorlevel 1 goto failed
:dependencies
".venv\Scripts\python.exe" -c "import streamlit, psycopg, plotly, pandas; assert streamlit.__version__ == '1.55.0'" >nul 2>nul
if not errorlevel 1 goto launch
echo Installing packages. Internet is required on the first launch.
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
:launch
echo Open http://127.0.0.1:8501 if the browser does not open.
echo. | ".venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless false --browser.gatherUsageStats false
if errorlevel 1 goto failed
exit /b 0
:noPython
echo Python 3.11, 3.12 or 3.13 is recommended: https://www.python.org/downloads/windows/
pause
exit /b 1
:failed
echo Could not start MV Advisor. Check the message above.
pause
exit /b 1
