# Paquete de entrega

## Contenido

- `../database/2.sql`: creación de `PROYECTO_FINAL`, tablas, procedimientos,
  roles, datos de prueba, cifrado y caso de aceptación.
- `../database/validar_entrega.sql`: verifica el surtido FEFO del caso de
  aceptación y el acceso autorizado a un dato cifrado.
- `diagramas/modelo-entidad-relacion.puml`: modelo entidad–relación completo.
- `diagramas/uml-casos-de-uso.puml`: actores y funcionalidades por rol.
- `diagramas/uml-clases.puml`: clases del dominio.
- `diagramas/uml-secuencia-surtido-fefo.puml`: secuencia del surtido.
- `evidencias/`: resultados de las pruebas automatizadas y compilación.
- `presentacion-final.pdf`: presentación lista para exponer.
- `../ENTREGA_Alimenta.zip`: copia portable del código y los materiales de
  entrega, sin entornos virtuales, dependencias instaladas ni bases locales.
- `../backend/` y `../src/`: código Flask y Astro/Tailwind.

Los diagramas son fuentes PlantUML editables. La presentación resume los cuatro
diagramas y el funcionamiento del sistema.

## Seguridad de datos

- `IdentificadorFiscal` y `Documento` se guardan cifrados con la llave
  simétrica `Llave_Banco` (AES-256), protegida por `Cert_Banco` y la master key.
- Las contraseñas de la aplicación se procesan con `generate_password_hash` y
  `check_password_hash` de Werkzeug; no se guarda la contraseña en texto plano.
- Las tablas de auditoría guardan identificadores y cambios operativos, no
  documentos ni contraseñas. Los procedimientos guardan en `ErroresLog` un
  mensaje genérico, número y nombre del procedimiento; omiten el mensaje crudo
  del motor que podría incluir datos de entrada.
- No compartas la contraseña de la master key ni la incluyas en el repositorio.

## Validación de la base

1. Ejecuta `database/2.sql` una sola vez en una base SQL Server nueva. En SSMS
   activa SQLCMD Mode y define `MasterKeyPassword` como secreto local.
2. Ejecuta `database/validar_entrega.sql` en esa base.
3. La prueba informa el resultado sin imprimir el identificador fiscal
   descifrado.

La aplicación se ejecuta con las instrucciones de `../README.md`. Las pruebas
automatizadas usan una base SQLite temporal; no modifican SQL Server.

## Regenerar la presentación PDF

Con Python y Pillow instalados:

```powershell
py -m pip install -r docs\requirements-presentacion.txt
py docs\generar_presentacion.py
```

El script vuelve a generar `docs/presentacion-final.pdf` y usa el resultado de
`docs/evidencias/pruebas-backend.txt` si está disponible.
