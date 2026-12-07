# Alimenta · Sistema de trazabilidad

Panel web de demostración para registrar donaciones, controlar inventario por lote, capturar solicitudes y rastrear cada salida hasta su donante.

## Tecnologías

- **Frontend:** Astro 7 y Tailwind CSS 4.
- **Backend:** Flask con `pyodbc`, sesiones autenticadas, contraseñas con hash y protección CSRF.
- **Base de datos predeterminada:** SQL Server, instancia `.\SQLEXPRESS`, base `PROYECTO_FINAL` creada por `2.sql` y autenticación de Windows.

Al conectarse por primera vez, Flask añade la tabla `Usuarios` necesaria para el inicio de sesión web y restricciones de cantidad de hasta 9,999. No vuelve a ejecutar `2.sql`, no reemplaza ni borra las tablas existentes. Las cuentas web y sus roles son independientes de los usuarios/roles de base de datos definidos en el script.

> `2.sql` crea y cifra datos sensibles en SQL Server. La aplicación no muestra ni descifra los campos fiscales o documentos; antes de usarla en producción se deben revisar los permisos, secretos, certificados TLS y requisitos de seguridad.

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
   astro dev --background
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

- **Administrador:** gestiona catálogos y crea cuentas. Asigna el rol en el servidor; cada representante queda ligado a una organización.
- **Almacenista:** registra entradas, consulta existencias y confirma salidas de solicitudes.
- **Representante:** captura solicitudes y consulta solamente la actividad de Casa Hogar Esperanza, organización asociada a la cuenta inicial.
- Cierra la sesión antes de probar otra cuenta. El rol no se puede cambiar desde el navegador.
- El folio de ejemplo `202600108` solicita 7 kg de arroz. Al surtirlo, el servidor consume 4 kg del lote que caduca primero y 3 kg del siguiente.
- Al abrir un movimiento, la vista de trazabilidad muestra donante, lote, alimento y organización.

### Reglas de validación principales

- Cantidades de lotes y solicitudes: enteros de **1 a 9,999**. Cada solicitud admite hasta **20 alimentos distintos**.
- Contraseñas de cuentas nuevas: de **12 a 128 caracteres**, con minúscula, mayúscula, número y símbolo.
- Usuario: de **3 a 32 caracteres**; solo letras, números, punto, guion y guion bajo.
- Nombres, correo, unidad y zona tienen límites de longitud; el correo debe tener formato válido.
- Las fechas deben ser válidas; la recepción no puede ser futura y la caducidad no puede preceder a la recepción ni estar vencida al registrar un lote.
- Los datos se validan en el formulario y nuevamente en Flask; la base también impone restricciones numéricas y de relaciones.
- Los errores de validación, permisos, sesión, conexión e inventario se muestran en un diálogo accesible por encima de la pantalla y de los formularios abiertos; los mensajes indican qué corregir cuando es posible. El servidor limita cada petición a 64 KB.

Las cuentas iniciales son para demostración. Las contraseñas se guardan con hash; no se almacenan en texto plano. Puedes definir `ALIMENTA_DEMO_ADMIN_PASSWORD`, `ALIMENTA_DEMO_WAREHOUSE_PASSWORD` y `ALIMENTA_DEMO_REPRESENTATIVE_PASSWORD` antes de que Flask cree la tabla web. Define también `ALIMENTA_SECRET_KEY` para las sesiones.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend -p "test_*.py"
bun run build
```

Las pruebas del backend usan una base SQLite temporal y no modifican `PROYECTO_FINAL`.
