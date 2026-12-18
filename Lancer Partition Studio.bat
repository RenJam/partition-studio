@echo off
rem Lance Partition Studio (application partition -> audio).
rem Double-cliquez sur ce fichier pour ouvrir l'application.
cd /d "%~dp0"
rem Moteur OMR par defaut : Audiveris (meilleur sur les scans bruits).
rem Pour repasser sur le moteur interne : PARTITION_OMR_ENGINE=custom
if not defined PARTITION_OMR_ENGINE set PARTITION_OMR_ENGINE=audiveris
if not defined AUDIVERIS_HOME set AUDIVERIS_HOME=%~dp0tests\debug\audiveris_console\SourceDir\Audiveris
where python >nul 2>nul
if errorlevel 1 (
    echo Python est introuvable. Installez Python 3.10+ depuis python.org
    pause
    exit /b 1
)
python -m app.studio
if errorlevel 1 pause