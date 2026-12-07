# Alimenta · Sistema de trazabilidad

Aplicación Astro + Tailwind y Flask para el sistema descrito en `database/2.sql`.
La base de datos de SQL Server es `PROYECTO_FINAL`; Flask no crea ni modifica su
esquema, sus datos ni sus procedimientos al iniciar.

## Alcance

- Flask usa `Sp_RecibirLote`, `Sp_RegistrarSolicitud`, `Sp_SurtirSolicitud` y
  `Sp_ConsultarOrigenSalida` con las firmas definidas en `2.sql`.
- El resto de operaciones consulta o modifica únicamente las tablas de ese
  script, con consultas parametrizadas.
- El modo `real` (predeterminado) inicia sesión contra `Usuarios`, verifica el
  hash de contraseña de Werkzeug y aplica el rol de esa cuenta en Flask.
- El modo `demo` no pide credenciales y muestra **Cambiar rol**. Úsalo solo
  localmente; no es autenticación real y opera contra la base configurada.
- El modo demo no es una base aislada: los cambios que hagas se guardan en
  `PROYECTO_FINAL`. Para probar operaciones de escritura, usa una copia de la
  base y no la base con datos reales.
- El modo se elige en el servidor con `ALIMENTA_MODE=real` o `ALIMENTA_MODE=demo`;
  reinicia Flask después de cambiarlo. En modo real no aparece el selector.
- Los permisos de la aplicación se aplican en Flask. La conexión SQL Server
  usa la identidad Windows del proceso y no suplanta los usuarios SQL
  `WITHOUT LOGIN` de `2.sql`.
- La aplicación verifica que existan las tablas, procedimientos y secuencia
  esperados y devuelve un error explícito si la base no coincide.
- Las pruebas usan SQLite temporal, sin conectarse ni escribir en SQL Server.
  Su muestra refleja los datos del script y el caso de aceptación: 7 unidades,
  4 del lote 1 y 3 del lote 2.

## Preparar SQL Server

Ejecuta `database/2.sql` una sola vez en SQL Server 2022, en una base nueva.
En SSMS habilita **SQLCMD Mode** y define la variable SQLCMD `MasterKeyPassword`
con una contraseña privada antes de ejecutar el script. Este archivo crea la
base `PROYECTO_FINAL`, su esquema, roles, procedimientos, secuencia, auditorías,
datos de prueba y cifrado AES-256. No vuelvas a ejecutar el script completo
sobre una base ya creada.

Por defecto, Flask conecta a `.\SQLEXPRESS` con autenticación integrada de
Windows, base `PROYECTO_FINAL` y ODBC Driver 18. Puedes configurar el servidor y
el driver con `ALIMENTA_SQLSERVER_SERVER` y `ALIMENTA_SQLSERVER_DRIVER`.

## Ejecutar en Windows

Desde la raíz del proyecto, prepara dependencias si hace falta:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
bun install
```

Inicia Flask en una terminal:

```powershell
$env:ALIMENTA_MODE = 'real'
.\.venv\Scripts\python.exe backend\app.py
```

Inicia Astro en otra:

```powershell
bun run dev
```

Abre `http://localhost:4321`. La API queda en `http://127.0.0.1:5017/api`.
Instala Microsoft ODBC Driver 18 o 17 para SQL Server si aún no está disponible.
En modo real, inicia sesión con la cuenta creada en **Usuarios**. Para probar
los perfiles sin login, inicia Flask con `$env:ALIMENTA_MODE = 'demo'`.
Las cuentas creadas en modo demo se conservan en `Usuarios` y sirven para
iniciar sesión al volver a modo real, siempre que ambos modos usen la misma base.
Si aún no hay administrador, inicia una vez en modo demo, crea la cuenta desde
**Usuarios**, detén Flask y reinícialo con `ALIMENTA_MODE=real`.

Define `ALIMENTA_SECRET_KEY` con un valor privado y estable para conservar las
sesiones tras reiniciar Flask. Sin esa variable se genera una clave temporal al
iniciar el proceso. En producción, sirve la app por HTTPS y configura
`ALIMENTA_COOKIE_SECURE=true`.

## Probar y usar la aplicación

Para entrar sin credenciales, detén Flask con `Ctrl+C` y reinícialo en modo
demo:

```powershell
$env:ALIMENTA_MODE = 'demo'
.\.venv\Scripts\python.exe backend\app.py
```

Actualiza `http://localhost:4321`. El modo demo inicia como Administrador.
**Cambiar rol** permite probar los perfiles:

- **Administrador:** administra catálogos y cuentas, registra lotes, crea
  solicitudes para cualquier organización y puede surtirlas.
- **Almacenista:** registra lotes, consulta inventario y surte solicitudes.
- **Representante:** crea solicitudes y consulta el historial de su organización.

Flujo sugerido: registra o revisa los catálogos, recibe lotes como
Administrador/Almacenista, captura una solicitud como Representante y confírmala
como Administrador/Almacenista. Después abre una salida en **Trazabilidad** para
ver su lote y donante.

### Si olvidaste el usuario o la contraseña

En modo demo, elige Administrador y abre **Usuarios**. Ahí puedes consultar los
nombres de usuario; las contraseñas no se pueden recuperar porque se guardan
como hash. Crea otra cuenta con rol Administrador y una contraseña nueva. Luego
detén Flask, reinícialo con `ALIMENTA_MODE=real` y entra con esa cuenta. Ambos
modos deben apuntar a la misma base `PROYECTO_FINAL`.

En modo real no puedes cambiarte el rol desde la página: cierra sesión e inicia
con una cuenta del otro rol. El Administrador puede crear esas cuentas desde
**Usuarios** y asignar una organización a cada Representante.

## Pruebas automatizadas

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend -p "test_*.py"
bun run build
```
