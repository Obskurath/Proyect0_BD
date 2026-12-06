# Alimenta · Sistema de trazabilidad

Panel web de demostración para registrar donaciones, controlar inventario por lote, capturar solicitudes y rastrear cada salida hasta su donante.

## Tecnologías

- **Frontend:** Astro 7 y Tailwind CSS 4.
- **Backend:** Flask con SQLite local, sesión autenticada, contraseñas con hash y protección CSRF.
- El esquema conserva las entidades del documento (`Donantes`, `Alimentos`, `Lotes`, `Organizaciones`, `Solicitudes`, `DetalleSolicitudes` y `SalidasLote`). Incluye usuarios, índices, folios incrementales, bitácoras por entidad y validaciones en la base.

> **Alcance de esta demostración:** el documento propone SQL Server 2022, cifrado con claves AES y controles de producción. Esta versión ejecutable usa SQLite y datos sintéticos; no implementa el cifrado SQL Server ni debe exponerse como sistema de producción.

## Iniciar en Windows

### Inicio rápido (dependencias ya instaladas)

Abre dos terminales de PowerShell en la carpeta del proyecto.

En la primera, inicia Flask:

```powershell
.\.venv\Scripts\python.exe backend\app.py
```

Comprueba que aparezca `http://127.0.0.1:5017` en la terminal, o abre `http://127.0.0.1:5017/api/health`: debe mostrar `{"service":"alimenta-api","status":"ok"}`. **No uses el puerto 5000** si ahí te aparece `/login`; es otro servidor.

En la segunda terminal, inicia Astro:

```powershell
bun run dev
```

Abre `http://localhost:4321`. Astro se conecta por defecto con la API de Alimenta en el puerto `5017`. Para detener cada servidor, presiona `Ctrl+C` en su terminal. La base local se crea automáticamente en `backend\instance\traceability.sqlite`.

### Primera instalación

Si todavía no configuraste las dependencias, desde la raíz del proyecto:

1. Instala las dependencias del frontend y levanta Astro:

   ```powershell
   bun install
   astro dev --background
   ```

   Abre `http://localhost:4321`.

2. En otra terminal, configura Flask:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   python backend\app.py
   ```

   La API queda disponible en `http://127.0.0.1:5017/api`. La base de demostración se crea automáticamente en `backend\instance\traceability.sqlite`.

La URL del backend se puede cambiar con `PUBLIC_API_URL` (por ejemplo, `http://127.0.0.1:5017/api`). El puerto de Flask se puede cambiar con `PORT`; si lo haces, actualiza `PUBLIC_API_URL` para que Astro apunte al mismo puerto. El archivo SQLite se puede ubicar en otra ruta con `ALIMENTA_DATABASE`.

## Probar la aplicación

- El sistema incluye estas cuentas iniciales para probar el inicio de sesión local:

  | Usuario | Contraseña inicial | Rol |
  | --- | --- | --- |
  | `admin` | `AdminDemo2026!` | Administrador |
  | `almacen` | `AlmacenDemo2026!` | Almacenista |
  | `representante` | `RepresentaDemo2026!` | Representante |

- **Administrador:** gestiona catálogos y crea cuentas. Asigna el rol en el servidor; cada representante queda ligado a una organización.
- **Almacenista:** registra entradas, consulta existencias y confirma salidas de solicitudes.
- **Representante:** captura solicitudes y consulta solamente la actividad de su propia organización.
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

Las cuentas iniciales son solo para la demostración local. Al inicializar la base se guardan las contraseñas con hash; no se almacena la contraseña en texto plano. Puedes configurar otras contraseñas iniciales con `ALIMENTA_DEMO_ADMIN_PASSWORD`, `ALIMENTA_DEMO_WAREHOUSE_PASSWORD` y `ALIMENTA_DEMO_REPRESENTATIVE_PASSWORD` **antes de crear la base**. Define también `ALIMENTA_SECRET_KEY` para las sesiones. Para producción se requiere SQL Server, claves secretas protegidas, HTTPS y revisar los requisitos de cifrado del documento.

## Pruebas

```powershell
python -m unittest discover -s backend -p "test_*.py"
bun run build
```
