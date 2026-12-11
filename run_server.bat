@echo off
rem Starts the Solar Panel App on port 8005 (open http://<this-PC-IP>:8005 from phones on the same network).
rem Change CONDA_ROOT / CONDA_ENV if Python is installed elsewhere (on the server: C:\Users\Administrator\miniconda3).
set CONDA_ROOT=%USERPROFILE%\anaconda3
set CONDA_ENV=gasmeter
cd /d "%~dp0"
call "%CONDA_ROOT%\Scripts\activate.bat" %CONDA_ENV%
python manage.py migrate --noinput
python manage.py collectstatic --noinput >nul
waitress-serve --listen=*:8005 --threads=8 solarapp.wsgi:application
