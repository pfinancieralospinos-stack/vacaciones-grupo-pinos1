# Portal de vacaciones | Grupo Pinos

Aplicación web multiusuario, adaptable a computadora y celular, con base SQLite central. No contiene datos reales ni credenciales preestablecidas. La URL pública se obtiene al desplegarla en un servidor; este paquete no está publicado.

## 1. Probar localmente en Windows
1. Instala Python 3.10 o superior desde https://www.python.org/downloads/ (incluye el lanzador `py`).
2. En PowerShell, dentro de la carpeta, ejecuta `py -3 -m pip install tzdata` si tu equipo no tiene la base de zonas horarias IANA (Windows normalmente la necesita).
3. Abre `iniciar_windows.bat`; el primer arranque solicita una contraseña temporal de mínimo 12 caracteres. No reutilices una contraseña personal. También puedes ejecutar en PowerShell: `$env:ADMIN_PASSWORD='tu-contraseña-temporal'` y `py -3 app.py`.
4. Abre http://localhost:8000. Usuario inicial: `admin`. Cambia la contraseña al entrar.
5. No expongas el servidor local de pruebas directamente a internet. Los datos de prueba se guardan en `data/vacaciones.db`.

## 2. Publicar en internet
Ejemplo: Render (requiere cuenta y un plan que permita disco persistente; no incluido). También se puede desplegar en un VPS propio con Docker y un proxy HTTPS.
1. Sube el contenido del paquete a un repositorio **privado** GitHub, sin la carpeta data ni archivos de contraseñas.
2. En https://dashboard.render.com/ crea un Web Service, selecciona el repositorio y runtime Docker. Usa una sola instancia.
3. Contrata y monta un disco persistente en `/var/data`. Sin disco persistente se perderían los datos en los reinicios/despliegues.
4. Define las variables de entorno `ADMIN_PASSWORD` (única, aleatoria, 12+ caracteres), `ADMIN_USER` (opcional; admin por omisión), `DB_PATH=/var/data/vacaciones.db`, `COOKIE_SECURE=1`. No incluyas secretos en Git. El puerto es proporcionado por Render. Configura `/health` como ruta de health check.
5. Despliega y abre la URL HTTPS que proporciona Render. Ingresa y cambia inmediatamente la contraseña inicial. La variable ADMIN_PASSWORD solo se utiliza si la base está vacía. Puedes retirarla del entorno tras inicializar una base persistente, conservando el acceso de administrador.
6. Comparte exclusivamente la URL HTTPS y las credenciales individuales de forma segura; no compartas el CSV de contraseñas. Cada empleado debe cambiar su contraseña al primer acceso.
7. Antes de usar datos reales, verifica HTTPS, permisos, respaldos y política de tratamiento de datos. Esta versión inicial no ha pasado auditoría de seguridad externa. El limitador de intentos funciona por usuario y por IP del servidor; tras un proxy puede agrupar usuarios. Para producción configura limitación adicional en el proxy/hosting, monitoreo y una política de incidentes.
Documentación: https://render.com/docs/web-services y https://render.com/docs/disks

## 3. Carga inicial de empleados
En Personal > Alta de personal, captura número de empleado, nombre, razón social, sucursal, puesto, fecha de ingreso o antigüedad reconocida, fecha de corte, saldo inicial real, jornada, perfil, jefe directo y usuario con contraseña temporal única.

La fecha de corte es la fecha a la que se refiere el saldo inicial. Si a esa fecha ya le otorgaste los días de su aniversario, inclúyelos en el saldo inicial: solo se suman aniversarios estrictamente posteriores al corte, para evitar duplicar los derechos. Si se ingresa con corte histórico, registra un saldo confiable y considera las vacaciones tomadas después del corte mediante ajustes justificados, antes de abrir el portal a los empleados.

Importación masiva: plantilla CSV UTF-8 incluida y disponible dentro del portal. Fechas AAAA-MM-DD. Columnas `code,name,company,branch,job,hire,cutoff,opening,schedule,role,username,password`. Usa `01234` para lunes a viernes; `012345` para lunes a sábado; `123456` para martes a domingo; `012346` para domingo a viernes. En Excel conserva la columna schedule como texto, para no perder el cero inicial. Roles: employee, supervisor, admin. Asigna jefes desde la ficha individual después de importar. La importación crea altas nuevas y revierte el lote si hay algún error. Borra el CSV de contraseñas cuando termines y evita enviarlo sin cifrado.

## 4. Cómo opera
- Colaborador: saldo disponible, fecha de aniversario siguiente, días a recibir, solicitudes e historial individual. Jefatura: sus propios datos y solicitudes de sus reportes directos. RH/Administración: toda la base, ajustes, autorizaciones, exportación CSV y bitácora. La cuenta administrativa no solicita vacaciones; si la persona también requiere solicitarlas, crea un perfil de colaborador distinto.
- Solicitud: selecciona primer y último día, inclusive. El sistema cuenta días de la jornada habitual y excluye descansos y festivos obligatorios recurrentes; los electorales y particulares deben agregarse manualmente. Si un trabajador tiene jornadas variables, se requiere revisión y ajuste de calendario antes de usar el portal para esa persona.
- Las solicitudes reservan días inmediatamente y bloquean traslapes y saldos insuficientes. El jefe puede autorizar para remitir a RH o rechazar. RH resuelve definitivamente, y tiene facultad de resolver directamente incluso si sigue pendiente de jefe (queda en bitácora). Si no se asignó jefe activo, va directo a RH. No se permite solicitar días futuros aún no acreditados. No hay correos automáticos ni notificaciones push; revisar bandeja en el portal.
- Autorizada: se descuenta del saldo contable. Rechazada/cancelada: se libera el saldo. El colaborador cancela solicitudes pendientes; RH cancela autorizadas antes de su inicio. Los casos retroactivos se resuelven mediante ajuste justificado.
- Los aniversarios se calculan en tiempo real, sin necesidad de que un usuario oprima un botón ni de ejecutar un proceso nocturno. Para ingreso el 29 de febrero se utiliza el último día de febrero en años no bisiestos (criterio configurable en código; validar internamente).
- Fórmula anual LFT art. 76: 1 año 12; 2 14; 3 16; 4 18; 5 20; 6–10 22; 11–15 24; 16–20 26; 21–25 28; 26–30 30; 31–35 32; y continúa sumando 2 cada bloque de 5. No elimina saldos automáticamente; el plazo de seis meses del art. 81 es una alerta orientativa basada en el último aniversario y saldo total, no un cálculo de vencimiento por bolsa individual. El art. 78 permite al trabajador distribuir sus vacaciones a su potestad; no se impone mínimo por solicitud.
- Fuente legal: https://www.dof.gob.mx/nota_detalle.php?codigo=5675889&fecha=27/12/2022 y https://www.ordenjuridico.gob.mx/Documentos/Federal/html/wo125151.html. Los días corresponden al mínimo legal de jornada ordinaria; prestaciones superiores se registran por ajustes. No calcula prima vacacional ni nómina.

## 5. Respaldos y mantenimiento
Exportar saldos CSV es un reporte, no un respaldo íntegro. Para respaldo real usa `python backup.py /ruta/segura/copia.db` en el servidor (o `py -3 backup.py` localmente). El archivo incluye datos personales y hashes de contraseñas; mantenlo cifrado y fuera del repositorio. Configura respaldos periódicos y prueba restauración en un ambiente separado. En el Dockerfile de producción puedes incluir `backup.py` o ejecutarlo desde un entorno con acceso al disco. Para restauración detén el servicio y conserva una copia del estado actual antes de reemplazar la base. No uses múltiples instancias con este diseño SQLite. Para cargas más altas, considera PostgreSQL y auditoría de seguridad.

## 6. Pruebas
`python -m unittest -v test_app` prueba flujo alta, login, cambio de contraseña, roles, bloqueo de traslapes, doble autorización, acreditación por aniversario, cancelación y vistas administrativas en una base temporal. No se ha probado el despliegue real ni con empleados reales.
