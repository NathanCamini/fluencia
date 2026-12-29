@echo off
cd /d "%~dp0"
py -3.12 -m venv .venv || goto :erro
.venv\Scripts\python -m pip install --upgrade pip || goto :erro
.venv\Scripts\python -m pip install -r requirements.txt || goto :erro
if not exist .env copy .env.example .env >nul
echo Baixando o modelo de voz...
.venv\Scripts\python -m app.stt || goto :erro
echo Preparando a IA...
.venv\Scripts\python -m app.check || goto :erro
echo.
echo Pronto. Execute run.bat
pause
exit /b 0
:erro
echo.
echo A instalacao parou. Resolva o problema indicado acima e execute setup.bat de novo.
pause
exit /b 1
