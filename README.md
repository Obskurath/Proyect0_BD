# Alimenta · Sistema de trazabilidad

Panel web de demostración para registrar donaciones, controlar inventario por lote, capturar solicitudes y rastrear cada salida hasta su donante.

## Tecnologías

- **Frontend:** Astro 7 y Tailwind CSS 4.
- **Backend:** Flask con `pyodbc`, sesiones autenticadas, contraseñas con hash y protección CSRF.
- **Base de datos predeterminada:** SQL Server, instancia `.\SQLEXPRESS`, base `PROYECTO_FINAL` creada por `2.sql` y autenticación de Windows.
- El único script SQL del proyecto es [database/2.sql](./database/2.sql). En SQL Server crea las tablas originales, `Usuarios`, los procedimientos almacenados, roles, auditorías y datos de prueba. Flask asegura `Usuarios` si falta, pero no ejecuta `2.sql` ni modifica los procedimientos almacenados al iniciar.

Flask invoca `Sp_RecibirLote`, `Sp_RegistrarSolicitud`, `Sp_SurtirSolicitud` y `Sp_ConsultarOrigenSalida` para sus operaciones correspondientes. Los catálogos y las cuentas web usan consultas parametrizadas porque `2.sql` no define procedimientos para administrarlos. Se agrega `Usuarios` para las cuentas web; las tablas originales conservan sus columnas y restricciones. Los roles de la aplicación no son los usuarios SQL `WITHOUT LOGIN` definidos en el script.

> `2.sql` crea y cifra datos sensibles en SQL Server. Para ejecutarlo desde SSMS, habilita **SQLCMD Mode** y define la variable SQLCMD `MasterKeyPassword` con una contraseña privada y nueva. El script no incluye una contraseña real de llave maestra. Ejecútalo una sola vez en una base nueva: crea la base `PROYECTO_FINAL`, agrega datos de demostración y no es idempotente. Si la base ya existe, no vuelvas a ejecutar el archivo completo; Flask no actualizará los procedimientos almacenados automáticamente.

## Iniciar en Windows

### Inicio rápido (dependencias ya instaladas)

Abre dos terminales de PowerShell en la carpeta raíz `Proyect0_BD`.

En la primera, inicia Flask:

```powershell
.\.venv\Scripts\python.exe backend\app.py
```

Flask se conecta a `.\SQLEXPRESS` con autenticación de Windows. Comprueba `http://127.0.0.1:5017/api/health`: debe mostrar `{"service":"alimenta-api","status":"ok"}`. **No uses el puerto 5000** si ahí te aparece `/login`; es otro servidor.

En la segunda terminal, inicia Astro:

```powershell
bun run dev
```

Abre `http://localhost:4321`. Astro se conecta por defecto con la API de Alimenta en el puerto `5017`. Para detener cada servidor, presiona `Ctrl+C` en su terminal. En la configuración predeterminada, los datos quedan en SQL Server, dentro de `PROYECTO_FINAL`.

### Primera instalación

Si todavía no configuraste las dependencias, desde la raíz del proyecto:

1. Instala las dependencias del frontend y levanta Astro:

   ```powershell
   bun install
   bun run dev
   ```

   Abre `http://localhost:4321`.

2. En otra terminal, configura Flask y su controlador ODBC:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   python backend\app.py
   ```

   La API queda disponible en `http://127.0.0.1:5017/api`. Instala el controlador Microsoft ODBC Driver 18 o 17 para SQL Server si aún no está disponible en Windows.

La conexión SQL Server se puede cambiar con `ALIMENTA_SQLSERVER_SERVER`, `ALIMENTA_SQLSERVER_DATABASE` y `ALIMENTA_SQLSERVER_DRIVER`. Valores predeterminados: `.\SQLEXPRESS`, `PROYECTO_FINAL` y `ODBC Driver 18 for SQL Server`. Para conservar SQLite en lugar de SQL Server, define `$env:ALIMENTA_DATABASE_BACKEND = 'sqlite'` antes de iniciar Flask.

La URL del backend se puede cambiar con `PUBLIC_API_URL` (por ejemplo, `http://127.0.0.1:5017/api`). El puerto de Flask se puede cambiar con `PORT`; si lo haces, actualiza `PUBLIC_API_URL` para que Astro apunte al mismo puerto.

## Probar la aplicación

- Si la tabla web `Usuarios` está vacía, el sistema crea estas cuentas iniciales al conectarse:

  | Usuario | Contraseña inicial | Rol |
  | --- | --- | --- |
  | `admin` | `AdminDemo2026!` | Administrador |
  | `almacen` | `AlmacenDemo2026!` | Almacenista |
  | `representante` | `RepresentaDemo2026!` | Representante |

- **Administrador:** acceso completo a la aplicación. Gestiona catálogos y cuentas, registra lotes, crea solicitudes para cualquier organización y surte solicitudes pendientes.
- **Almacenista:** registra entradas, consulta existencias y confirma salidas de solicitudes.
- **Representante:** captura solicitudes y consulta solamente la actividad de Casa Hogar Esperanza, organización asociada a la cuenta inicial.
- Cierra la sesión antes de probar otra cuenta. El rol no se puede cambiar desde el navegador.
- En el ejemplo SQLite de pruebas, el folio `202600108` solicita 7 kg de arroz; al surtirlo consume 4 kg del primer lote y 3 kg del siguiente. En SQL Server, los folios los genera `Seq_Folio` al ejecutar `Sp_RegistrarSolicitud`.
- Al abrir un movimiento, la vista de trazabilidad muestra donante, lote, alimento y organización.

### Reglas de validación principales

- Cantidades de lotes y solicitudes: enteros de **1 a 9,999**. Cada solicitud admite hasta **20 alimentos distintos**.
- Contraseñas de cuentas nuevas: de **12 a 128 caracteres**, con minúscula, mayúscula, número y símbolo.
- Usuario: de **3 a 32 caracteres**; solo letras, números, punto, guion y guion bajo.
- Nombres, correo, unidad y zona tienen límites de longitud; el correo debe tener formato válido.
- Las fechas deben ser válidas; la recepción no puede ser futura y la caducidad no puede preceder a la recepción ni estar vencida al registrar un lote.
- Los datos se validan en el formulario y nuevamente en Flask. Los procedimientos almacenados limitan las cantidades; se conservan las restricciones y relaciones que ya define el esquema original.
- Los errores de validación, permisos, sesión, conexión e inventario se muestran en un diálogo accesible por encima de la pantalla y de los formularios abiertos; los mensajes indican qué corregir cuando es posible. El servidor limita cada petición a 64 KB.

Las cuentas iniciales son para demostración. Las contraseñas se guardan con hash; no se almacenan en texto plano. Puedes definir `ALIMENTA_DEMO_ADMIN_PASSWORD`, `ALIMENTA_DEMO_WAREHOUSE_PASSWORD` y `ALIMENTA_DEMO_REPRESENTATIVE_PASSWORD` antes de que Flask cree la tabla web. Define también `ALIMENTA_SECRET_KEY` para las sesiones. Para que las cuentas `WITHOUT LOGIN` de `2.sql` se usen también para autenticar a cada persona desde la aplicación, habría que implementar autenticación delegada independiente; actualmente los roles de usuario web se comprueban en Flask.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend -p "test_*.py"
bun run build
```

Las pruebas del backend usan una base SQLite temporal y no modifican `PROYECTO_FINAL`.
