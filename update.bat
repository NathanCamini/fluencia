@echo off
cd /d "%~dp0"
echo Feche o Fluencia (icone perto do relogio, opcao Sair) antes de continuar.
pause
git pull --ff-only || goto :erro
.venv\Scripts\python -m pip install -q -r requirements.txt || goto :erro
start "" .venv\Scripts\pythonw.exe main.py
exit /b 0
:erro
echo.
echo A atualizacao parou. Veja a mensagem acima.
pause
exit /b 1
