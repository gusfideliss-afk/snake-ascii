@echo off
echo Verificando dependencias...
pip install -q windows-curses
echo.
python snake.py
pause
