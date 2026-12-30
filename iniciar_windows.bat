@echo off
cd /d "%~dp0"
set "COOKIE_SECURE=0"
if not exist data\vacaciones.db (
 echo Define la contrasena temporal del administrador. Minimo 12 caracteres.
 set /p ADMIN_PASSWORD=Contrasena temporal: 
)
start "" http://localhost:8000
py -3 app.py
pause
