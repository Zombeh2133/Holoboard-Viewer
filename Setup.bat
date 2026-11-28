@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (echo Install Python 3.11 or newer from python.org first. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto fail
if not exist vendor\holodori-profile-export\holodori_profile_export\client.py powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $sha='96edc3ea47120507ea5eda87dc8eb1922396b799'; New-Item -ItemType Directory -Force vendor | Out-Null; Invoke-WebRequest -Uri ('https://github.com/HolodoriDB/holodori-profile-export/archive/'+$sha+'.zip') -OutFile vendor\upstream.zip; Expand-Archive vendor\upstream.zip vendor -Force; Move-Item ('vendor\holodori-profile-export-'+$sha) vendor\holodori-profile-export; Remove-Item vendor\upstream.zip"
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r vendor\holodori-profile-export\requirements.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install Pillow
if errorlevel 1 goto fail
echo Setup complete. Run Start.bat.
pause
exit /b 0
:fail
echo Setup failed. Check the error above and try again.
pause
exit /b 1
