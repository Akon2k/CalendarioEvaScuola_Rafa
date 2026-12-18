@echo off
rem Ejecucion silenciosa para la Tarea Programada de Windows.
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist logs mkdir logs
rem 0) Avisos de fecha fija (Navidad y Ano Nuevo): salen en punto de la
rem    medianoche, solo esos dos dias. Va PRIMERO para que el saludo llegue
rem    apenas cambia la fecha, sin esperar el scrapeo ni la publicacion.
rem    Cualquier otro dia no envia nada ni escribe en el log. El resto de
rem    avisos mantiene su horario de dia (08:00-22:00).
python avisos.py --solo-especiales >> "logs\tarea.log" 2>&1
rem 1) Baja el calendario y regenera salida/ (Excel/CSV/JSON y la pagina HTML).
python main.py >> "logs\tarea.log" 2>&1
if errorlevel 1 (
    echo [%date% %time%] main.py fallo: no se publica ni se avisa >> "logs\tarea.log"
    exit /b 1
)
rem 2) Sube la pagina a Cloudflare Pages (URL fija de la PWA).
python publicar.py >> "logs\tarea.log" 2>&1
rem 3) Envia los avisos (resumen del sabado + cambios del dia), solo de dia:
rem    la corrida de la medianoche actualiza y publica, pero no avisa a nadie.
set /a HORA_AVISOS=%time:~0,2%
if %HORA_AVISOS% GEQ 8 if %HORA_AVISOS% LSS 22 python avisos.py >> "logs\tarea.log" 2>&1
