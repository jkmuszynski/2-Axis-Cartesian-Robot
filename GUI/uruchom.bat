@echo off
rem Uruchamia panel operatora robota XY. Przy pierwszym uruchomieniu instaluje biblioteki.
cd /d "%~dp0"
py -c "import PyQt6, pyqtgraph, serial" 2>nul
if errorlevel 1 (
    echo Instaluje biblioteki, to potrwa chwile...
    py -m pip install -r requirements.txt
)
py -m xygui
if errorlevel 1 pause
