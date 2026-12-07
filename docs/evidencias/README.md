# Evidencias

- `pruebas-backend.txt`: salida del conjunto automatizado Flask/SQLite.
- `build-frontend.txt`: salida de `bun run build`.
- `seguridad-estatica.txt`: comprobación de primitives de cifrado, hash de
  contraseñas y ausencia de registro crudo de errores.
- La base SQL Server se valida ejecutando `database/validar_entrega.sql`
  después de `database/2.sql`. No se reporta como ejecutada si no se ejecutó
  contra una instancia SQL Server.

Las pruebas automatizadas usan una base temporal; no cambian la base real.
