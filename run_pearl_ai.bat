@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo        PEARL AI - SETUP AND START
echo ==========================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating Python virtual environment...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -m venv .venv
    ) else (
        python -m venv .venv
    )
    if errorlevel 1 goto :error
) else (
    echo [1/4] Virtual environment already exists.
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 goto :error

echo [2/4] Installing project dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 goto :error

if not exist ".env" (
    echo [3/4] Creating your local .env configuration file...
    copy ".env.example" ".env" >nul
)

if not exist "instance" mkdir "instance"

echo [4/4] Open .env and add your Groq API key.
echo Save the file and close Notepad to start Pearl AI.
start /wait notepad ".env"

python app.py
goto :end

:error
echo.
echo Setup failed. Read the error above and check Python and internet connectivity.
pause

:end
endlocal
