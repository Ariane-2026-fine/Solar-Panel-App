@echo off
rem Run once: creates the database and asks for the first Admin username and password.
set CONDA_ROOT=%USERPROFILE%\anaconda3
set CONDA_ENV=gasmeter
cd /d "%~dp0"
call "%CONDA_ROOT%\Scripts\activate.bat" %CONDA_ENV%
python manage.py migrate --noinput
python manage.py createsuperuser
pause
