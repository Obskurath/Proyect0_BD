from __future__ import annotations

import os
import re
import secrets
import sqlite3
import hmac
import threading
from collections.abc import Iterator, Mapping
from datetime import date, datetime, timedelta
from functools import wraps
from typing import Any, Callable
from urllib.parse import urlparse

from flask import Flask, current_app, g, jsonify, request, session
import pyodbc
from werkzeug.security import check_password_hash, generate_password_hash


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS Donantes (
    IdDonante INTEGER PRIMARY KEY AUTOINCREMENT,
    Nombre TEXT NOT NULL CHECK(length(Nombre) <= 100),
    Correo TEXT NOT NULL UNIQUE CHECK(length(Correo) <= 150),
    IdentificadorFiscal BLOB
);
CREATE TABLE IF NOT EXISTS Alimentos (
    IdAlimento INTEGER PRIMARY KEY AUTOINCREMENT,
    Nombre TEXT NOT NULL UNIQUE CHECK(length(Nombre) <= 100),
    Unidad TEXT NOT NULL CHECK(length(Unidad) BETWEEN 1 AND 15)
);
CREATE TABLE IF NOT EXISTS Usuarios (
    IdUsuario INTEGER PRIMARY KEY AUTOINCREMENT,
    Usuario TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK(length(Usuario) BETWEEN 3 AND 32),
    Nombre TEXT NOT NULL CHECK(length(Nombre) BETWEEN 1 AND 100),
    PasswordHash TEXT NOT NULL,
    Rol TEXT NOT NULL CHECK(Rol IN ('admin', 'warehouse', 'representative')),
    IdOrganizacion INTEGER REFERENCES Organizaciones(IdOrganizacion),
    Activo INTEGER NOT NULL DEFAULT 1 CHECK(Activo IN (0, 1)),
    Creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK((Rol = 'representative' AND IdOrganizacion IS NOT NULL)
       OR (Rol != 'representative' AND IdOrganizacion IS NULL))
);
CREATE INDEX IF NOT EXISTS IX_Usuarios_Rol ON Usuarios(Rol, Activo);
CREATE TABLE IF NOT EXISTS Lotes (
    IdLote INTEGER PRIMARY KEY AUTOINCREMENT,
    IdDonante INTEGER NOT NULL REFERENCES Donantes(IdDonante),
    IdAlimento INTEGER NOT NULL REFERENCES Alimentos(IdAlimento),
    Recepcion TEXT NOT NULL,
    Caducidad TEXT NOT NULL,
    Existencia INTEGER NOT NULL CHECK(Existencia BETWEEN 0 AND 9999),
    CHECK(Caducidad >= Recepcion)
);
CREATE INDEX IF NOT EXISTS IX_Lotes_Alimento_Caducidad_Id
    ON Lotes(IdAlimento, Caducidad, IdLote);
CREATE INDEX IF NOT EXISTS IX_Donantes_Correo ON Donantes(Correo);

CREATE TABLE IF NOT EXISTS Organizaciones (
    IdOrganizacion INTEGER PRIMARY KEY AUTOINCREMENT,
    Nombre TEXT NOT NULL UNIQUE CHECK(length(Nombre) <= 120),
    Zona TEXT NOT NULL CHECK(length(Zona) <= 80),
    Documento BLOB
);
CREATE TABLE IF NOT EXISTS Solicitudes (
    IdSolicitud INTEGER PRIMARY KEY AUTOINCREMENT,
    Folio INTEGER NOT NULL UNIQUE,
    IdOrganizacion INTEGER NOT NULL REFERENCES Organizaciones(IdOrganizacion),
    Fecha TEXT NOT NULL,
    Estado TEXT NOT NULL CHECK(Estado IN ('Pendiente', 'Confirmada'))
);
CREATE TABLE IF NOT EXISTS DetalleSolicitudes (
    IdDetalle INTEGER PRIMARY KEY AUTOINCREMENT,
    IdSolicitud INTEGER NOT NULL REFERENCES Solicitudes(IdSolicitud) ON DELETE CASCADE,
    IdAlimento INTEGER NOT NULL REFERENCES Alimentos(IdAlimento),
    Cantidad INTEGER NOT NULL CHECK(Cantidad BETWEEN 1 AND 9999),
    UNIQUE(IdSolicitud, IdAlimento)
);
CREATE TABLE IF NOT EXISTS SalidasLote (
    IdSalida INTEGER PRIMARY KEY AUTOINCREMENT,
    IdDetalle INTEGER NOT NULL REFERENCES DetalleSolicitudes(IdDetalle),
    IdLote INTEGER NOT NULL REFERENCES Lotes(IdLote),
    Cantidad INTEGER NOT NULL CHECK(Cantidad BETWEEN 1 AND 9999),
    Fecha TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS IX_SalidasLote_Detalle ON SalidasLote(IdDetalle);

CREATE TABLE IF NOT EXISTS AuditoriaLotes (
    IdAuditoria INTEGER PRIMARY KEY AUTOINCREMENT,
    Operacion TEXT NOT NULL,
    Fecha TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    Usuario TEXT NOT NULL,
    ValoresAnteriores TEXT,
    ValoresNuevos TEXT
);
CREATE TABLE IF NOT EXISTS AuditoriaSolicitudes (
    IdAuditoria INTEGER PRIMARY KEY AUTOINCREMENT,
    Operacion TEXT NOT NULL,
    Fecha TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    Usuario TEXT NOT NULL,
    ValoresAnteriores TEXT,
    ValoresNuevos TEXT
);
CREATE TABLE IF NOT EXISTS AuditoriaSalidasLote (
    IdAuditoria INTEGER PRIMARY KEY AUTOINCREMENT,
    Operacion TEXT NOT NULL,
    Fecha TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    Usuario TEXT NOT NULL,
    ValoresAnteriores TEXT,
    ValoresNuevos TEXT
);
CREATE TABLE IF NOT EXISTS SecuenciaFolios (
    Id INTEGER PRIMARY KEY CHECK(Id = 1),
    UltimoFolio INTEGER NOT NULL
);
INSERT OR IGNORE INTO SecuenciaFolios(Id, UltimoFolio) VALUES (1, 202600000);

CREATE TRIGGER IF NOT EXISTS TR_Lotes_Insert_Auditoria AFTER INSERT ON Lotes BEGIN
    INSERT INTO AuditoriaLotes(Operacion, Usuario, ValoresNuevos)
    VALUES ('INSERT', demo_actor(), json_object('IdLote', NEW.IdLote, 'IdDonante', NEW.IdDonante,
        'IdAlimento', NEW.IdAlimento, 'Recepcion', NEW.Recepcion, 'Caducidad', NEW.Caducidad, 'Existencia', NEW.Existencia));
END;
CREATE TRIGGER IF NOT EXISTS TR_Lotes_Update_Auditoria AFTER UPDATE ON Lotes BEGIN
    INSERT INTO AuditoriaLotes(Operacion, Usuario, ValoresAnteriores, ValoresNuevos)
    VALUES ('UPDATE', demo_actor(), json_object('IdLote', OLD.IdLote, 'IdDonante', OLD.IdDonante,
        'IdAlimento', OLD.IdAlimento, 'Recepcion', OLD.Recepcion, 'Caducidad', OLD.Caducidad, 'Existencia', OLD.Existencia),
        json_object('IdLote', NEW.IdLote, 'IdDonante', NEW.IdDonante, 'IdAlimento', NEW.IdAlimento,
        'Recepcion', NEW.Recepcion, 'Caducidad', NEW.Caducidad, 'Existencia', NEW.Existencia));
END;
CREATE TRIGGER IF NOT EXISTS TR_Lotes_Delete_Auditoria AFTER DELETE ON Lotes BEGIN
    INSERT INTO AuditoriaLotes(Operacion, Usuario, ValoresAnteriores)
    VALUES ('DELETE', demo_actor(), json_object('IdLote', OLD.IdLote, 'IdDonante', OLD.IdDonante,
        'IdAlimento', OLD.IdAlimento, 'Recepcion', OLD.Recepcion, 'Caducidad', OLD.Caducidad, 'Existencia', OLD.Existencia));
END;
CREATE TRIGGER IF NOT EXISTS TR_Solicitudes_Insert_Auditoria AFTER INSERT ON Solicitudes BEGIN
    INSERT INTO AuditoriaSolicitudes(Operacion, Usuario, ValoresNuevos)
    VALUES ('INSERT', demo_actor(), json_object('IdSolicitud', NEW.IdSolicitud, 'Folio', NEW.Folio,
        'IdOrganizacion', NEW.IdOrganizacion, 'Fecha', NEW.Fecha, 'Estado', NEW.Estado));
END;
CREATE TRIGGER IF NOT EXISTS TR_Solicitudes_Update_Auditoria AFTER UPDATE ON Solicitudes BEGIN
    INSERT INTO AuditoriaSolicitudes(Operacion, Usuario, ValoresAnteriores, ValoresNuevos)
    VALUES ('UPDATE', demo_actor(), json_object('IdSolicitud', OLD.IdSolicitud, 'Folio', OLD.Folio,
        'IdOrganizacion', OLD.IdOrganizacion, 'Fecha', OLD.Fecha, 'Estado', OLD.Estado),
        json_object('IdSolicitud', NEW.IdSolicitud, 'Folio', NEW.Folio,
        'IdOrganizacion', NEW.IdOrganizacion, 'Fecha', NEW.Fecha, 'Estado', NEW.Estado));
END;
CREATE TRIGGER IF NOT EXISTS TR_Solicitudes_Delete_Auditoria AFTER DELETE ON Solicitudes BEGIN
    INSERT INTO AuditoriaSolicitudes(Operacion, Usuario, ValoresAnteriores)
    VALUES ('DELETE', demo_actor(), json_object('IdSolicitud', OLD.IdSolicitud, 'Folio', OLD.Folio,
        'IdOrganizacion', OLD.IdOrganizacion, 'Fecha', OLD.Fecha, 'Estado', OLD.Estado));
END;
CREATE TRIGGER IF NOT EXISTS TR_Salidas_Insert_Auditoria AFTER INSERT ON SalidasLote BEGIN
    INSERT INTO AuditoriaSalidasLote(Operacion, Usuario, ValoresNuevos)
    VALUES ('INSERT', demo_actor(), json_object('IdSalida', NEW.IdSalida, 'IdDetalle', NEW.IdDetalle,
        'IdLote', NEW.IdLote, 'Cantidad', NEW.Cantidad, 'Fecha', NEW.Fecha));
END;
CREATE TRIGGER IF NOT EXISTS TR_Salidas_Update_Auditoria AFTER UPDATE ON SalidasLote BEGIN
    INSERT INTO AuditoriaSalidasLote(Operacion, Usuario, ValoresAnteriores, ValoresNuevos)
    VALUES ('UPDATE', demo_actor(), json_object('IdSalida', OLD.IdSalida, 'IdDetalle', OLD.IdDetalle,
        'IdLote', OLD.IdLote, 'Cantidad', OLD.Cantidad, 'Fecha', OLD.Fecha),
        json_object('IdSalida', NEW.IdSalida, 'IdDetalle', NEW.IdDetalle,
        'IdLote', NEW.IdLote, 'Cantidad', NEW.Cantidad, 'Fecha', NEW.Fecha));
END;
CREATE TRIGGER IF NOT EXISTS TR_Salidas_Delete_Auditoria AFTER DELETE ON SalidasLote BEGIN
    INSERT INTO AuditoriaSalidasLote(Operacion, Usuario, ValoresAnteriores)
    VALUES ('DELETE', demo_actor(), json_object('IdSalida', OLD.IdSalida, 'IdDetalle', OLD.IdDetalle,
        'IdLote', OLD.IdLote, 'Cantidad', OLD.Cantidad, 'Fecha', OLD.Fecha));
END;

CREATE TRIGGER IF NOT EXISTS TR_Salida_Alimento_Insert
BEFORE INSERT ON SalidasLote
WHEN (SELECT IdAlimento FROM DetalleSolicitudes WHERE IdDetalle = NEW.IdDetalle)
     != (SELECT IdAlimento FROM Lotes WHERE IdLote = NEW.IdLote)
BEGIN
    SELECT RAISE(ABORT, 'El lote no corresponde al alimento solicitado.');
END;
CREATE TRIGGER IF NOT EXISTS TR_Salida_Lote_Elegible_Insert
BEFORE INSERT ON SalidasLote
WHEN (SELECT Existencia FROM Lotes WHERE IdLote = NEW.IdLote) < NEW.Cantidad
  OR (SELECT Caducidad FROM Lotes WHERE IdLote = NEW.IdLote) < date(NEW.Fecha)
BEGIN
    SELECT RAISE(ABORT, 'El lote no tiene existencias o ya caducó.');
END;
"""

ROLE_LABELS = {
    "admin": "Administrador",
    "warehouse": "Almacenista",
    "representative": "Representante",
}
ROLE_IDS = set(ROLE_LABELS)
MAX_QUANTITY = 9999
MAX_REQUEST_ITEMS = 20


class SqlServerRow(Mapping[str, Any]):
    def __init__(self, columns: tuple[str, ...], values: Any):
        self._columns = columns
        self._values = values
        self._column_indexes = {name.casefold(): index for index, name in enumerate(columns)}

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return self._values[self._column_indexes[key.casefold()]]

    def __iter__(self) -> Iterator[str]:
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._columns)


class SqlServerCursor:
    def __init__(self, cursor: Any):
        self._cursor = cursor
        self._columns = tuple(column[0] for column in cursor.description or ())
        if not self._columns:
            self._cursor.close()

    def fetchone(self) -> SqlServerRow | None:
        if not self._columns:
            return None
        row = self._cursor.fetchone()
        self._cursor.close()
        return SqlServerRow(self._columns, row) if row is not None else None

    def fetchall(self) -> list[SqlServerRow]:
        if not self._columns:
            return []
        rows = [SqlServerRow(self._columns, row) for row in self._cursor.fetchall()]
        self._cursor.close()
        return rows

    def __iter__(self) -> Iterator[SqlServerRow]:
        return iter(self.fetchall())


class SqlServerConnection:
    def __init__(self, connection: Any):
        self._connection = connection

    def execute(self, statement: str, parameters: tuple[Any, ...] = ()) -> SqlServerCursor:
        cursor = self._connection.cursor()
        try:
            if parameters:
                cursor.execute(statement, parameters)
            else:
                cursor.execute(statement)
        except pyodbc.Error:
            cursor.close()
            raise
        return SqlServerCursor(cursor)

    def executemany(self, statement: str, parameters: list[tuple[Any, ...]]) -> SqlServerCursor:
        cursor = self._connection.cursor()
        try:
            cursor.executemany(statement, parameters)
        except pyodbc.Error:
            cursor.close()
            raise
        return SqlServerCursor(cursor)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError, pyodbc.IntegrityError)
DB_ERRORS = (sqlite3.Error, pyodbc.Error)


class InsufficientStock(Exception):
    def __init__(self, food_name: str):
        self.food_name = food_name


def uses_sql_server() -> bool:
    return current_app.config["DATABASE_BACKEND"] == "sqlserver"


def next_sqlserver_id(connection: SqlServerConnection, table: str, column: str) -> int:
    allowed = {
        ("Donantes", "IdDonante"),
        ("Alimentos", "IdAlimento"),
        ("Lotes", "IdLote"),
        ("Organizaciones", "IdOrganizacion"),
        ("Solicitudes", "IdSolicitud"),
        ("DetalleSolicitudes", "IdDetalle"),
        ("SalidasLote", "IdSalida"),
    }
    if (table, column) not in allowed:
        raise ValueError("No se puede generar un identificador para esa tabla.")
    value = connection.execute(
        f"SELECT ISNULL(MAX({column}), 0) + 1 FROM dbo.{table} WITH (UPDLOCK, HOLDLOCK)"
    ).fetchone()[0]
    return int(value)


def get_db() -> Any:
    if "db" not in g:
        if uses_sql_server():
            connection_string = (
                f"DRIVER={{{current_app.config['SQLSERVER_DRIVER']}}};"
                f"SERVER={current_app.config['SQLSERVER_SERVER']};"
                f"DATABASE={current_app.config['SQLSERVER_DATABASE']};"
                "Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes;"
            )
            raw_connection = pyodbc.connect(connection_string, timeout=5, autocommit=False)
            connection = SqlServerConnection(raw_connection)
            g.db = connection
            ensure_sqlserver_schema(connection)
        else:
            connection = sqlite3.connect(current_app.config["DATABASE"], timeout=5)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.create_function(
                "demo_actor", 0, lambda: getattr(g, "user", {}).get("Usuario", "system")
            )
        g.db = connection
    return g.db


def ensure_sqlserver_schema(connection: SqlServerConnection) -> None:
    lock = current_app.extensions["alimenta_schema_lock"]
    if current_app.extensions["alimenta_sqlserver_schema_ready"]:
        return
    with lock:
        if current_app.extensions["alimenta_sqlserver_schema_ready"]:
            return
        connection.execute(
            """DECLARE @lock_result int;
               EXEC @lock_result = sys.sp_getapplock
                   @Resource = N'AlimentaWebSchema',
                   @LockMode = 'Exclusive',
                   @LockOwner = 'Transaction',
                   @LockTimeout = 10000;
               IF @lock_result < 0 THROW 51000, 'No se pudo bloquear la inicialización de Alimenta.', 1;"""
        )
        connection.execute(
            """IF OBJECT_ID(N'dbo.Usuarios', N'U') IS NULL
               BEGIN
                   CREATE TABLE dbo.Usuarios (
                       IdUsuario INT IDENTITY(1,1) PRIMARY KEY,
                       Usuario NVARCHAR(32) NOT NULL UNIQUE,
                       Nombre NVARCHAR(100) NOT NULL,
                       PasswordHash NVARCHAR(512) NOT NULL,
                       Rol VARCHAR(20) NOT NULL CHECK (Rol IN ('admin', 'warehouse', 'representative')),
                       IdOrganizacion INT NULL REFERENCES dbo.Organizaciones(IdOrganizacion),
                       Activo BIT NOT NULL DEFAULT 1 CHECK (Activo IN (0, 1)),
                       Creado DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
                       CHECK ((Rol = 'representative' AND IdOrganizacion IS NOT NULL)
                           OR (Rol <> 'representative' AND IdOrganizacion IS NULL))
                   );
                   CREATE INDEX IX_Usuarios_Rol ON dbo.Usuarios(Rol, Activo);
               END;
               DECLARE @legacyCheck sysname;
               DECLARE @legacySql nvarchar(300);
               WHILE EXISTS (
                   SELECT 1 FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.Lotes')
               )
               BEGIN
                   SELECT TOP (1) @legacyCheck = name FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.Lotes');
                   SET @legacySql = N'ALTER TABLE dbo.Lotes DROP CONSTRAINT ' + QUOTENAME(@legacyCheck);
                   EXEC sys.sp_executesql @legacySql;
               END;
               WHILE EXISTS (
                   SELECT 1 FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.DetalleSolicitudes')
               )
               BEGIN
                   SELECT TOP (1) @legacyCheck = name FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.DetalleSolicitudes');
                   SET @legacySql = N'ALTER TABLE dbo.DetalleSolicitudes DROP CONSTRAINT ' + QUOTENAME(@legacyCheck);
                   EXEC sys.sp_executesql @legacySql;
               END;
               WHILE EXISTS (
                   SELECT 1 FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.SalidasLote')
                     AND definition LIKE N'%9999%'
               )
               BEGIN
                   SELECT TOP (1) @legacyCheck = name FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.SalidasLote')
                     AND definition LIKE N'%9999%';
                   SET @legacySql = N'ALTER TABLE dbo.SalidasLote DROP CONSTRAINT ' + QUOTENAME(@legacyCheck);
                   EXEC sys.sp_executesql @legacySql;
               END;
               IF NOT EXISTS (
                   SELECT 1 FROM sys.check_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.SalidasLote')
                     AND REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(definition, N'[', N''), N']', N''), N'(', N''), N')', N''), N' ', N'') = N'Cantidad>0'
               )
                   ALTER TABLE dbo.SalidasLote ADD CHECK (Cantidad > 0);
               IF EXISTS (
                   SELECT 1 FROM sys.key_constraints
                   WHERE parent_object_id = OBJECT_ID(N'dbo.DetalleSolicitudes')
                     AND name = N'UQ_DetalleSolicitudes_Solicitud_Alimento'
               )
                   ALTER TABLE dbo.DetalleSolicitudes
                       DROP CONSTRAINT UQ_DetalleSolicitudes_Solicitud_Alimento;
               IF EXISTS (
                   SELECT 1 FROM sys.indexes
                   WHERE object_id = OBJECT_ID(N'dbo.DetalleSolicitudes')
                     AND name = N'UX_DetalleSolicitudes_Solicitud_Alimento'
                     AND is_unique_constraint = 0
               )
                   DROP INDEX UX_DetalleSolicitudes_Solicitud_Alimento ON dbo.DetalleSolicitudes;"""
        )
        user_count = connection.execute("SELECT COUNT(*) FROM dbo.Usuarios").fetchone()[0]
        if user_count == 0:
            initial_accounts = [
                ("admin", "Administración", os.environ.get("ALIMENTA_DEMO_ADMIN_PASSWORD", "AdminDemo2026!"), "admin", None),
                ("almacen", "Equipo de almacén", os.environ.get("ALIMENTA_DEMO_WAREHOUSE_PASSWORD", "AlmacenDemo2026!"), "warehouse", None),
                ("representante", "Representante Casa Hogar Esperanza", os.environ.get("ALIMENTA_DEMO_REPRESENTATIVE_PASSWORD", "RepresentaDemo2026!"), "representative", 1),
            ]
            for _username, _name, password, _role, _organization_id in initial_accounts:
                validate_password(password)
            connection.executemany(
                """INSERT INTO dbo.Usuarios(Usuario, Nombre, PasswordHash, Rol, IdOrganizacion)
                   VALUES (?, ?, ?, ?, ?)""",
                [
                    (username, name, generate_password_hash(password), role, organization_id)
                    for username, name, password, role, organization_id in initial_accounts
                ],
            )
        connection.commit()
        current_app.extensions["alimenta_sqlserver_schema_ready"] = True


def close_db(_error: BaseException | None = None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def initialize_database(app: Flask) -> None:
    database_path = app.config["DATABASE"]
    os.makedirs(os.path.dirname(os.path.abspath(database_path)), exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.create_function("demo_actor", 0, lambda: "system")
    connection.executescript(SCHEMA)

    if connection.execute("SELECT COUNT(*) FROM Donantes").fetchone()[0] == 0:
        today = date.today()
        connection.executemany(
            "INSERT INTO Donantes(Nombre, Correo) VALUES (?, ?)",
            [
                ("Cooperativa del Valle", "donaciones@cooperativavalle.org"),
                ("Mercado Central", "apoyo@mercadocentral.org"),
                ("Red de Productores", "contacto@productores.org"),
            ],
        )
        connection.executemany(
            "INSERT INTO Alimentos(Nombre, Unidad) VALUES (?, ?)",
            [("Arroz", "kg"), ("Frijol", "kg"), ("Pasta", "paquete"), ("Avena", "kg")],
        )
        connection.executemany(
            "INSERT INTO Organizaciones(Nombre, Zona) VALUES (?, ?)",
            [
                ("Comedor Manos Unidas", "Centro"),
                ("Casa Comunitaria La Esperanza", "Norte"),
                ("Red de Apoyo Familiar", "Sur"),
            ],
        )
        connection.executemany(
            """INSERT INTO Lotes(IdLote, IdDonante, IdAlimento, Recepcion, Caducidad, Existencia)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                (
                    302,
                    1,
                    1,
                    (today - date.resolution).isoformat(),
                    (today + timedelta(days=24)).isoformat(),
                    4,
                ),
                (
                    303,
                    2,
                    1,
                    (today - date.resolution).isoformat(),
                    (today + timedelta(days=42)).isoformat(),
                    5,
                ),
                (
                    304,
                    3,
                    2,
                    (today - date.resolution).isoformat(),
                    (today + timedelta(days=55)).isoformat(),
                    30,
                ),
                (
                    305,
                    2,
                    3,
                    (today - date.resolution).isoformat(),
                    (today + timedelta(days=7)).isoformat(),
                    18,
                ),
                (
                    306,
                    1,
                    4,
                    (today - date.resolution).isoformat(),
                    (today + timedelta(days=93)).isoformat(),
                    25,
                ),
            ],
        )
        connection.execute(
            "INSERT INTO Solicitudes(IdSolicitud, Folio, IdOrganizacion, Fecha, Estado) VALUES (1, 202600107, 2, ?, 'Confirmada')",
            ((today - date.resolution).isoformat(),),
        )
        connection.execute(
            "INSERT INTO DetalleSolicitudes(IdDetalle, IdSolicitud, IdAlimento, Cantidad) VALUES (1, 1, 2, 10)"
        )
        connection.execute(
            "INSERT INTO SalidasLote(IdSalida, IdDetalle, IdLote, Cantidad, Fecha) VALUES (1, 1, 304, 10, ?)",
            (datetime.combine(today - date.resolution, datetime.min.time()).replace(hour=9, minute=30).isoformat(),),
        )
        connection.execute("UPDATE Lotes SET Existencia = 20 WHERE IdLote = 304")
        connection.execute(
            "INSERT INTO Solicitudes(IdSolicitud, Folio, IdOrganizacion, Fecha, Estado) VALUES (2, 202600108, 1, ?, 'Pendiente')",
            (today.isoformat(),),
        )
        connection.execute(
            "INSERT INTO DetalleSolicitudes(IdDetalle, IdSolicitud, IdAlimento, Cantidad) VALUES (2, 2, 1, 7)"
        )
        connection.execute("UPDATE SecuenciaFolios SET UltimoFolio = 202600108 WHERE Id = 1")
    if connection.execute("SELECT COUNT(*) FROM Usuarios").fetchone()[0] == 0:
        initial_accounts = [
            ("admin", "Administración", os.environ.get("ALIMENTA_DEMO_ADMIN_PASSWORD", "AdminDemo2026!"), "admin", None),
            ("almacen", "Equipo de almacén", os.environ.get("ALIMENTA_DEMO_WAREHOUSE_PASSWORD", "AlmacenDemo2026!"), "warehouse", None),
            ("representante", "Representante Manos Unidas", os.environ.get("ALIMENTA_DEMO_REPRESENTATIVE_PASSWORD", "RepresentaDemo2026!"), "representative", 1),
        ]
        for _username, _name, password, _role, _organization_id in initial_accounts:
            validate_password(password)
        connection.executemany(
            """INSERT INTO Usuarios(Usuario, Nombre, PasswordHash, Rol, IdOrganizacion)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (username, name, generate_password_hash(password), role, organization_id)
                for username, name, password, role, organization_id in initial_accounts
            ],
        )
    connection.commit()
    connection.close()


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("ALIMENTA_DATABASE", os.path.join(app.instance_path, "traceability.sqlite")),
        DATABASE_BACKEND=os.environ.get("ALIMENTA_DATABASE_BACKEND", "sqlserver").lower(),
        SQLSERVER_DRIVER=os.environ.get("ALIMENTA_SQLSERVER_DRIVER", "ODBC Driver 18 for SQL Server"),
        SQLSERVER_SERVER=os.environ.get("ALIMENTA_SQLSERVER_SERVER", r".\SQLEXPRESS"),
        SQLSERVER_DATABASE=os.environ.get("ALIMENTA_SQLSERVER_DATABASE", "PROYECTO_FINAL"),
        SECRET_KEY=os.environ.get("ALIMENTA_SECRET_KEY", "local-demo-key-change-before-deployment"),
        JSON_SORT_KEYS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ALIMENTA_COOKIE_SECURE", "").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config:
        app.config.update(test_config)
        if test_config.get("TESTING") and "DATABASE_BACKEND" not in test_config:
            app.config["DATABASE_BACKEND"] = "sqlite"
    if app.config["DATABASE_BACKEND"] not in {"sqlite", "sqlserver"}:
        raise ValueError("ALIMENTA_DATABASE_BACKEND debe ser 'sqlite' o 'sqlserver'.")
    if app.config["DATABASE_BACKEND"] == "sqlite":
        initialize_database(app)
    app.extensions["alimenta_schema_lock"] = threading.Lock()
    app.extensions["alimenta_sqlserver_schema_ready"] = False
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_authenticated_user() -> Any:
        user_id = session.get("user_id")
        g.user = None
        if user_id is not None:
            row = get_db().execute(
                """SELECT IdUsuario, Usuario, Nombre, Rol, IdOrganizacion
                   FROM Usuarios WHERE IdUsuario = ? AND Activo = 1""",
                (user_id,),
            ).fetchone()
            if row is None:
                session.clear()
            else:
                g.user = dict(row)

        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.path != "/api/auth/login"
            and g.user is not None
        ):
            expected_token = session.get("csrf_token", "")
            supplied_token = request.headers.get("X-CSRF-Token", "")
            if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
                return jsonify(
                    error="La sesión expiró o la solicitud no es válida. Actualiza la página e inténtalo de nuevo.",
                    code="CSRF_TOKEN_INVALID",
                ), 403
        return None

    @app.after_request
    def add_local_cors(response: Any) -> Any:
        origin = request.headers.get("Origin")
        parsed_origin = urlparse(origin) if origin else None
        if parsed_origin and parsed_origin.hostname in {"localhost", "127.0.0.1", "::1"}:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Vary"] = "Origin"
        return response

    @app.errorhandler(404)
    def not_found(_error: Any) -> Any:
        return jsonify(error="No se encontró el recurso solicitado.", code="RESOURCE_NOT_FOUND"), 404

    @app.errorhandler(405)
    def method_not_allowed(_error: Any) -> Any:
        return jsonify(
            error="Ese método no está permitido para esta dirección. Revisa la operación solicitada.",
            code="METHOD_NOT_ALLOWED",
        ), 405

    @app.errorhandler(413)
    def request_too_large(_error: Any) -> Any:
        return jsonify(
            error="La solicitud supera el límite de 64 KB. Reduce los datos enviados e inténtalo de nuevo.",
            code="REQUEST_TOO_LARGE",
        ), 413

    @app.get("/api/health")
    def health() -> Any:
        return jsonify(status="ok", service="alimenta-api")

    @app.post("/api/auth/login")
    def login() -> Any:
        payload = json_body()
        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return jsonify(
                error="Escribe tu usuario y contraseña.",
                code="LOGIN_FIELDS_REQUIRED",
            ), 400
        if len(username) > 32 or len(password) > 128:
            return jsonify(
                error="Usuario o contraseña incorrectos.",
                code="INVALID_CREDENTIALS",
            ), 401

        user = get_db().execute(
            """SELECT IdUsuario, Usuario, Nombre, PasswordHash, Rol, IdOrganizacion
               FROM Usuarios WHERE Usuario = ? AND Activo = 1""",
            (username.strip(),),
        ).fetchone()
        if user is None or not check_password_hash(user["PasswordHash"], password):
            return jsonify(
                error="Usuario o contraseña incorrectos.",
                code="INVALID_CREDENTIALS",
            ), 401

        session.clear()
        session["user_id"] = user["IdUsuario"]
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        return jsonify(
            user=public_user(dict(user)),
            csrf_token=session["csrf_token"],
        )

    @app.get("/api/auth/me")
    @require_role("admin", "warehouse", "representative")
    def current_session() -> Any:
        return jsonify(
            user=public_user(g.user),
            csrf_token=session.get("csrf_token"),
        )

    @app.post("/api/auth/logout")
    @require_role("admin", "warehouse", "representative")
    def logout() -> Any:
        session.clear()
        return jsonify(message="Sesión cerrada.")

    @app.get("/api/catalogs")
    @require_role("warehouse", "representative", "admin")
    def catalogs() -> Any:
        connection = get_db()
        if g.user["Rol"] == "representative":
            organization = connection.execute(
                "SELECT IdOrganizacion AS id, Nombre AS name, Zona AS zone FROM Organizaciones WHERE IdOrganizacion = ?",
                (g.user["IdOrganizacion"],),
            ).fetchall()
            return jsonify(
                foods=[dict(row) for row in connection.execute("SELECT IdAlimento AS id, Nombre AS name, Unidad AS unit FROM Alimentos ORDER BY Nombre")],
                donors=[],
                organizations=[dict(row) for row in organization],
            )
        return jsonify(
            foods=[dict(row) for row in connection.execute("SELECT IdAlimento AS id, Nombre AS name, Unidad AS unit FROM Alimentos ORDER BY Nombre")],
            donors=[dict(row) for row in connection.execute("SELECT IdDonante AS id, Nombre AS name, Correo AS email FROM Donantes ORDER BY Nombre")],
            organizations=[dict(row) for row in connection.execute("SELECT IdOrganizacion AS id, Nombre AS name, Zona AS zone FROM Organizaciones ORDER BY Nombre")],
        )

    @app.get("/api/users")
    @require_role("admin")
    def list_users() -> Any:
        users = get_db().execute(
            """SELECT u.IdUsuario AS id, u.Usuario AS username, u.Nombre AS name,
                      u.Rol AS role, u.Activo AS active, o.Nombre AS organization
               FROM Usuarios u LEFT JOIN Organizaciones o ON o.IdOrganizacion = u.IdOrganizacion
               ORDER BY u.Usuario"""
        ).fetchall()
        return jsonify(users=[dict(user) for user in users])

    @app.post("/api/users")
    @require_role("admin")
    def create_user() -> Any:
        payload = json_body()
        username = required_text(payload.get("username"), "El usuario", 32)
        if not re.fullmatch(r"[A-Za-z0-9._-]{3,32}", username):
            raise ValueError(
                "El usuario debe tener entre 3 y 32 caracteres y solo puede incluir letras, números, punto, guion y guion bajo."
            )
        name = required_text(payload.get("name"), "El nombre", 100)
        password = payload.get("password")
        validate_password(password)
        role = payload.get("role")
        if not isinstance(role, str) or role not in ROLE_IDS:
            raise ValueError("Selecciona un rol válido: administrador, almacenista o representante.")

        organization_id = None
        if role == "representative":
            organization_id = positive_integer(
                payload.get("organization_id"), "La organización", maximum=2_147_483_647
            )
            if get_db().execute(
                "SELECT 1 FROM Organizaciones WHERE IdOrganizacion = ?", (organization_id,)
            ).fetchone() is None:
                raise ValueError("La organización seleccionada no existe.")
        elif payload.get("organization_id") not in (None, ""):
            raise ValueError("Solo las cuentas representante se asignan a una organización.")

        connection = get_db()
        try:
            if uses_sql_server():
                user_id = connection.execute(
                    """INSERT INTO dbo.Usuarios(Usuario, Nombre, PasswordHash, Rol, IdOrganizacion)
                       OUTPUT INSERTED.IdUsuario VALUES (?, ?, ?, ?, ?)""",
                    (username, name, generate_password_hash(password), role, organization_id),
                ).fetchone()[0]
            else:
                cursor = connection.execute(
                    """INSERT INTO Usuarios(Usuario, Nombre, PasswordHash, Rol, IdOrganizacion)
                       VALUES (?, ?, ?, ?, ?)""",
                    (username, name, generate_password_hash(password), role, organization_id),
                )
                user_id = cursor.lastrowid
            connection.commit()
        except DB_INTEGRITY_ERRORS as error:
            return jsonify(
                error=f"No se pudo crear el usuario: {integrity_message(error)}",
                code="USER_ALREADY_EXISTS",
            ), 409
        return jsonify(id=user_id, message="Usuario creado correctamente."), 201

    @app.get("/api/dashboard")
    @require_role("warehouse", "representative", "admin")
    def dashboard() -> Any:
        connection = get_db()
        today = date.today().isoformat()
        rep_filter = ""
        parameters: tuple[Any, ...] = ()
        is_representative = g.user["Rol"] == "representative"
        sqlserver = uses_sql_server()
        days_until_expiration = "DATEADD(day, 7, ?)" if sqlserver else "date(?, '+7 day')"
        top_six = "TOP (6) " if sqlserver else ""
        top_eight = "TOP (8) " if sqlserver else ""
        limit_six = "" if sqlserver else " LIMIT 6"
        limit_eight = "" if sqlserver else " LIMIT 8"
        if is_representative:
            rep_filter = " AND s.IdOrganizacion = ?"
            parameters = (g.user["IdOrganizacion"],)

        stats = connection.execute(
            f"""SELECT
                COALESCE(SUM(CASE WHEN Caducidad >= ? THEN Existencia ELSE 0 END), 0) AS available_units,
                COALESCE(SUM(CASE WHEN Caducidad >= ? AND Existencia > 0 THEN 1 ELSE 0 END), 0) AS available_lots,
                COALESCE(SUM(CASE WHEN Caducidad BETWEEN ? AND {days_until_expiration} AND Existencia > 0 THEN 1 ELSE 0 END), 0) AS expiring_soon
               FROM Lotes""",
            (today, today, today, today),
        ).fetchone()
        pending = connection.execute(
            "SELECT COUNT(*) FROM Solicitudes s WHERE s.Estado = 'Pendiente'" + rep_filter,
            parameters,
        ).fetchone()[0]

        received_projection = "CONVERT(char(10), l.Recepcion, 23)" if sqlserver else "l.Recepcion"
        expiration_projection = "CONVERT(char(10), l.Caducidad, 23)" if sqlserver else "l.Caducidad"
        request_date_projection = "CONVERT(char(10), s.Fecha, 23)" if sqlserver else "s.Fecha"
        movement_date_projection = "CONVERT(char(19), sl.Fecha, 126)" if sqlserver else "sl.Fecha"
        lots = [] if is_representative else connection.execute(
            f"""SELECT {top_six}l.IdLote AS id, {received_projection} AS received,
                      {expiration_projection} AS expiration,
                      l.Existencia AS quantity, a.Nombre AS food, a.Unidad AS unit, d.Nombre AS donor,
                      CASE WHEN l.Caducidad < ? THEN 'expired'
                           WHEN l.Caducidad <= {days_until_expiration} THEN 'soon'
                           ELSE 'available' END AS expiration_status
               FROM Lotes l JOIN Alimentos a ON a.IdAlimento = l.IdAlimento
               JOIN Donantes d ON d.IdDonante = l.IdDonante
               WHERE l.Existencia > 0
               ORDER BY l.Caducidad ASC, l.IdLote ASC{limit_six}""",
            (today, today),
        ).fetchall()
        requests = connection.execute(
            f"""SELECT {top_six}s.IdSolicitud AS id, s.Folio AS folio,
                      {request_date_projection} AS date, s.Estado AS status,
                      o.Nombre AS organization, COUNT(ds.IdDetalle) AS item_count
               FROM Solicitudes s JOIN Organizaciones o ON o.IdOrganizacion = s.IdOrganizacion
               LEFT JOIN DetalleSolicitudes ds ON ds.IdSolicitud = s.IdSolicitud
               WHERE 1 = 1""" + rep_filter + """
               GROUP BY s.IdSolicitud, s.Folio, s.Fecha, s.Estado, o.Nombre
               ORDER BY s.Fecha DESC, s.IdSolicitud DESC""" + limit_six,
            parameters,
        ).fetchall()
        stock = [] if is_representative else connection.execute(
            """SELECT a.Nombre AS name, a.Unidad AS unit, COALESCE(SUM(
                      CASE WHEN l.Caducidad >= ? THEN l.Existencia ELSE 0 END), 0) AS quantity
               FROM Alimentos a LEFT JOIN Lotes l ON l.IdAlimento = a.IdAlimento
               GROUP BY a.IdAlimento, a.Nombre, a.Unidad ORDER BY quantity DESC, a.Nombre""",
            (today,),
        ).fetchall()
        movements = connection.execute(
            f"""SELECT {top_eight}sl.IdSalida AS id, sl.Cantidad AS quantity,
                      {movement_date_projection} AS date,
                      l.IdLote AS lot_id, a.Nombre AS food, o.Nombre AS organization
               FROM SalidasLote sl JOIN Lotes l ON l.IdLote = sl.IdLote
               JOIN Alimentos a ON a.IdAlimento = l.IdAlimento
               JOIN DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
               JOIN Solicitudes s ON s.IdSolicitud = ds.IdSolicitud
               JOIN Organizaciones o ON o.IdOrganizacion = s.IdOrganizacion
               WHERE 1 = 1""" + (" AND s.IdOrganizacion = ?" if is_representative else "") + """
               ORDER BY sl.Fecha DESC, sl.IdSalida DESC""" + limit_eight,
            parameters,
        ).fetchall()

        return jsonify(
            stats={
                "available_units": 0 if is_representative else stats["available_units"],
                "available_lots": 0 if is_representative else stats["available_lots"],
                "pending_requests": pending,
                "expiring_soon": 0 if is_representative else stats["expiring_soon"],
            },
            lots=[dict(row) for row in lots],
            requests=[dict(row) for row in requests],
            stock_by_food=[dict(row) for row in stock],
            movements=[dict(row) for row in movements],
        )

    @app.get("/api/lots")
    @require_role("warehouse", "representative", "admin")
    def list_lots() -> Any:
        data = dashboard().get_json()
        return jsonify(lots=data["lots"])

    @app.get("/api/requests")
    @require_role("warehouse", "representative", "admin")
    def list_requests() -> Any:
        data = dashboard().get_json()
        return jsonify(requests=data["requests"])

    @app.post("/api/lots")
    @require_role("warehouse", "admin")
    def receive_lot() -> Any:
        payload = json_body()
        donor_id = positive_integer(payload.get("donor_id"), "El donante", maximum=2_147_483_647)
        food_id = positive_integer(payload.get("food_id"), "El alimento", maximum=2_147_483_647)
        quantity = positive_integer(payload.get("quantity"), "La cantidad", maximum=MAX_QUANTITY)
        received = valid_date(payload.get("received"), "La fecha de recepción")
        expiration = valid_date(payload.get("expiration"), "La fecha de caducidad")
        if received > date.today().isoformat():
            raise ValueError("La fecha de recepción no puede ser futura.")
        if expiration < received:
            raise ValueError("La fecha de caducidad no puede ser anterior a la fecha de recepción.")
        if expiration < date.today().isoformat():
            raise ValueError("No se puede registrar un lote de alimento que ya caducó.")
        connection = get_db()
        if connection.execute(
            "SELECT 1 FROM Donantes WHERE IdDonante = ?", (donor_id,)
        ).fetchone() is None:
            raise ValueError("El donante seleccionado ya no existe. Actualiza la página y elige uno disponible.")
        if connection.execute(
            "SELECT 1 FROM Alimentos WHERE IdAlimento = ?", (food_id,)
        ).fetchone() is None:
            raise ValueError("El alimento seleccionado ya no existe. Actualiza la página y elige uno disponible.")
        try:
            if uses_sql_server():
                lot_id = next_sqlserver_id(connection, "Lotes", "IdLote")
                connection.execute(
                    "EXEC dbo.Sp_RecibirLote ?, ?, ?, ?, ?, ?",
                    (lot_id, donor_id, food_id, received, expiration, quantity),
                )
            else:
                cursor = connection.execute(
                    "INSERT INTO Lotes(IdDonante, IdAlimento, Recepcion, Caducidad, Existencia) VALUES (?, ?, ?, ?, ?)",
                    (donor_id, food_id, received, expiration, quantity),
                )
                lot_id = cursor.lastrowid
            connection.commit()
        except DB_ERRORS as error:
            if uses_sql_server():
                connection.commit()
            else:
                connection.rollback()
            if uses_sql_server() and "50001" in str(error):
                return jsonify(
                    error="La existencia del lote debe ser un entero entre 1 y 9,999.",
                    code="INVALID_INPUT",
                ), 400
            if uses_sql_server() and "50006" in str(error):
                return jsonify(
                    error="La fecha de caducidad no puede ser anterior a la fecha de recepción.",
                    code="INVALID_INPUT",
                ), 400
            return jsonify(
                error=f"No se pudo registrar el lote: {integrity_message(error)}",
                code="LOT_CONSTRAINT",
            ), 409 if isinstance(error, DB_INTEGRITY_ERRORS) else 500
        return jsonify(id=lot_id, message="Lote registrado."), 201

    @app.post("/api/requests")
    @require_role("representative", "admin")
    def create_request() -> Any:
        payload = json_body()
        items = payload.get("items")
        if not isinstance(items, list) or not items:
            raise ValueError("Agrega al menos un alimento a la solicitud.")
        if len(items) > MAX_REQUEST_ITEMS:
            raise ValueError(f"Una solicitud admite como máximo {MAX_REQUEST_ITEMS} renglones.")
        clean_items: list[tuple[int, int]] = []
        seen_foods: set[int] = set()
        for item in items:
            if not isinstance(item, dict):
                return jsonify(
                    error="Cada renglón debe incluir un alimento válido y una cantidad entera de 1 a 9,999.",
                    code="INVALID_REQUEST_LINE",
                ), 400
            food_id = positive_integer(item.get("food_id"), "El alimento", maximum=2_147_483_647)
            quantity = positive_integer(item.get("quantity"), "La cantidad", maximum=MAX_QUANTITY)
            if food_id in seen_foods:
                return jsonify(
                    error="No repitas un alimento. Combina las cantidades en un solo renglón antes de enviar la solicitud.",
                    code="DUPLICATE_REQUEST_FOOD",
                ), 400
            seen_foods.add(food_id)
            clean_items.append((food_id, quantity))

        if g.user["Rol"] == "representative":
            organization_id = g.user["IdOrganizacion"]
        else:
            organization_id = positive_integer(
                payload.get("organization_id"), "La organización", maximum=2_147_483_647
            )
        connection = get_db()
        if connection.execute(
            "SELECT 1 FROM Organizaciones WHERE IdOrganizacion = ?", (organization_id,)
        ).fetchone() is None:
            raise ValueError("La organización seleccionada no existe. Actualiza el catálogo y selecciona una organización disponible.")
        try:
            if uses_sql_server():
                connection.commit()
                connection.execute("BEGIN TRANSACTION")
            else:
                connection.execute("BEGIN IMMEDIATE")
            unknown_food = next(
                (food_id for food_id, _quantity in clean_items
                 if connection.execute("SELECT 1 FROM Alimentos WHERE IdAlimento = ?", (food_id,)).fetchone() is None),
                None,
            )
            if unknown_food is not None:
                connection.rollback()
                return jsonify(
                    error="Uno de los alimentos seleccionados ya no existe. Actualiza la página y vuelve a elegir los alimentos.",
                    code="FOOD_NOT_FOUND",
                ), 400
            if uses_sql_server():
                request_id = next_sqlserver_id(connection, "Solicitudes", "IdSolicitud")
                first_detail_id = next_sqlserver_id(connection, "DetalleSolicitudes", "IdDetalle")
                for index, (food_id, quantity) in enumerate(clean_items):
                    connection.execute(
                        "EXEC dbo.Sp_RegistrarSolicitud ?, ?, ?, ?, ?, ?",
                        (
                            request_id,
                            organization_id,
                            date.today(),
                            first_detail_id + index,
                            food_id,
                            quantity,
                        ),
                    )
                folio = connection.execute(
                    "SELECT Folio FROM dbo.Solicitudes WHERE IdSolicitud = ?", (request_id,)
                ).fetchone()[0]
            else:
                connection.execute("UPDATE SecuenciaFolios SET UltimoFolio = UltimoFolio + 1 WHERE Id = 1")
                folio = connection.execute("SELECT UltimoFolio FROM SecuenciaFolios WHERE Id = 1").fetchone()[0]
                cursor = connection.execute(
                    "INSERT INTO Solicitudes(Folio, IdOrganizacion, Fecha, Estado) VALUES (?, ?, ?, 'Pendiente')",
                    (folio, organization_id, date.today().isoformat()),
                )
                request_id = cursor.lastrowid
                connection.executemany(
                    "INSERT INTO DetalleSolicitudes(IdSolicitud, IdAlimento, Cantidad) VALUES (?, ?, ?)",
                    [(request_id, food_id, quantity) for food_id, quantity in clean_items],
                )
            connection.commit()
        except DB_INTEGRITY_ERRORS as error:
            if uses_sql_server():
                connection.commit()
            else:
                connection.rollback()
            return jsonify(
                error=f"No se pudo guardar la solicitud: {integrity_message(error)}",
                code="REQUEST_CONSTRAINT",
            ), 400
        except DB_ERRORS as error:
            if uses_sql_server():
                connection.commit()
            else:
                connection.rollback()
            if uses_sql_server() and "50005" in str(error):
                return jsonify(
                    error="La cantidad de cada alimento debe ser un entero entre 1 y 9,999.",
                    code="INVALID_INPUT",
                ), 400
            current_app.logger.exception("No se pudo registrar la solicitud")
            return jsonify(
                error="No se pudo guardar la solicitud mediante el procedimiento SQL. Verifica los datos e inténtalo de nuevo.",
                code="REQUEST_PROCEDURE_ERROR",
            ), 500
        return jsonify(id=request_id, folio=folio, message="Solicitud registrada."), 201

    @app.post("/api/requests/<int:request_id>/fulfill")
    @require_role("warehouse", "admin")
    def fulfill_request(request_id: int) -> Any:
        connection = get_db()
        today = date.today().isoformat()
        output_time = datetime.now().isoformat(timespec="seconds")
        if uses_sql_server():
            procedure_started = False
            try:
                connection.commit()
                connection.execute("BEGIN TRANSACTION")
                procedure_started = True
                connection.execute("EXEC dbo.Sp_SurtirSolicitud ?", (request_id,))
                output_rows = connection.execute(
                    """SELECT sl.IdSalida AS id, sl.IdLote AS lot_id, sl.Cantidad AS quantity
                       FROM dbo.SalidasLote sl
                       JOIN dbo.DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
                       WHERE ds.IdSolicitud = ?
                       ORDER BY sl.IdSalida""",
                    (request_id,),
                ).fetchall()
                connection.commit()
            except DB_ERRORS as error:
                if procedure_started:
                    connection.commit()
                else:
                    connection.rollback()
                error_text = str(error)
                if "50002" in error_text:
                    solicitud = connection.execute(
                        "SELECT Estado FROM dbo.Solicitudes WHERE IdSolicitud = ?", (request_id,)
                    ).fetchone()
                    connection.commit()
                    if solicitud is None:
                        return jsonify(
                            error="La solicitud no existe. Actualiza la lista y selecciona una solicitud disponible.",
                            code="REQUEST_NOT_FOUND",
                        ), 404
                    return jsonify(
                        error="Esta solicitud ya fue atendida y no se puede surtir nuevamente. Actualiza la lista.",
                        code="REQUEST_ALREADY_FULFILLED",
                    ), 409
                if "50003" in error_text:
                    shortage = connection.execute(
                        """SELECT TOP (1) a.Nombre AS food
                           FROM dbo.DetalleSolicitudes ds
                           JOIN dbo.Alimentos a ON a.IdAlimento = ds.IdAlimento
                           LEFT JOIN dbo.Lotes l ON l.IdAlimento = ds.IdAlimento
                           WHERE ds.IdSolicitud = ?
                           GROUP BY ds.IdDetalle, ds.Cantidad, a.Nombre
                           HAVING COALESCE(SUM(
                               CASE WHEN l.Caducidad >= ? THEN l.Existencia ELSE 0 END
                           ), 0) < ds.Cantidad
                           ORDER BY ds.IdDetalle""",
                        (request_id, today),
                    ).fetchone()
                    connection.commit()
                    food = shortage["food"] if shortage else "uno o más alimentos"
                    return jsonify(
                        error=f"No hay existencias vigentes suficientes de {food} para completar esta solicitud. No se hicieron cambios.",
                        code="INSUFFICIENT_STOCK",
                    ), 409
                current_app.logger.exception("No se pudo confirmar la solicitud %s", request_id)
                return jsonify(
                    error="Ocurrió un error en Sp_SurtirSolicitud. No se hicieron cambios; revisa ErroresLog e inténtalo de nuevo.",
                    code="FULFILLMENT_PROCEDURE_ERROR",
                ), 500
            return jsonify(
                request_id=request_id,
                outputs=[dict(row) for row in output_rows],
                message="Solicitud surtida.",
            ), 200

        try:
            connection.execute("BEGIN IMMEDIATE")
            solicitud = connection.execute(
                "SELECT Estado FROM Solicitudes WHERE IdSolicitud = ?", (request_id,)
            ).fetchone()
            if solicitud is None:
                connection.rollback()
                return jsonify(error="La solicitud no existe. Actualiza la lista y selecciona una solicitud disponible.", code="REQUEST_NOT_FOUND"), 404
            if solicitud["Estado"] != "Pendiente":
                connection.rollback()
                return jsonify(error="Esta solicitud ya fue atendida y no se puede surtir nuevamente. Actualiza la lista.", code="REQUEST_ALREADY_FULFILLED"), 409

            details = connection.execute(
                """SELECT ds.IdDetalle AS id, ds.IdAlimento AS food_id, ds.Cantidad AS quantity,
                          a.Nombre AS food
                   FROM DetalleSolicitudes ds JOIN Alimentos a ON a.IdAlimento = ds.IdAlimento
                   WHERE ds.IdSolicitud = ? ORDER BY ds.IdDetalle""",
                (request_id,),
            ).fetchall()
            outputs: list[dict[str, int]] = []
            for detail in details:
                remaining = detail["quantity"]
                lots = connection.execute(
                    """SELECT IdLote, Existencia FROM Lotes
                       WHERE IdAlimento = ? AND Existencia > 0 AND Caducidad >= ?
                       ORDER BY Caducidad ASC, IdLote ASC""",
                    (detail["food_id"], today),
                ).fetchall()
                for lot in lots:
                    quantity = min(remaining, lot["Existencia"])
                    if quantity <= 0:
                        continue
                    if uses_sql_server():
                        output_id = next_sqlserver_id(connection, "SalidasLote", "IdSalida")
                        connection.execute(
                            """INSERT INTO dbo.SalidasLote(IdSalida, IdDetalle, IdLote, Cantidad, Fecha)
                               VALUES (?, ?, ?, ?, ?)""",
                            (output_id, detail["id"], lot["IdLote"], quantity, output_time),
                        )
                    else:
                        cursor = connection.execute(
                            "INSERT INTO SalidasLote(IdDetalle, IdLote, Cantidad, Fecha) VALUES (?, ?, ?, ?)",
                            (detail["id"], lot["IdLote"], quantity, output_time),
                        )
                        output_id = cursor.lastrowid
                    connection.execute(
                        "UPDATE Lotes SET Existencia = Existencia - ? WHERE IdLote = ?",
                        (quantity, lot["IdLote"]),
                    )
                    outputs.append({"id": output_id, "lot_id": lot["IdLote"], "quantity": quantity})
                    remaining -= quantity
                    if remaining == 0:
                        break
                if remaining > 0:
                    raise InsufficientStock(detail["food"])

            connection.execute(
                "UPDATE Solicitudes SET Estado = 'Confirmada' WHERE IdSolicitud = ?", (request_id,)
            )
            connection.commit()
        except InsufficientStock as error:
            connection.rollback()
            return jsonify(
                error=f"No hay existencias vigentes suficientes de {error.food_name} para completar esta solicitud. No se hicieron cambios.",
                code="INSUFFICIENT_STOCK",
            ), 409
        except DB_ERRORS:
            connection.rollback()
            current_app.logger.exception("No se pudo confirmar la solicitud %s", request_id)
            return jsonify(
                error="Ocurrió un error al surtir la solicitud. No se hicieron cambios; actualiza e inténtalo de nuevo.",
                code="FULFILLMENT_ERROR",
            ), 500
        return jsonify(request_id=request_id, outputs=outputs, message="Solicitud surtida."), 200

    @app.get("/api/trace/<int:output_id>")
    @require_role("warehouse", "representative", "admin")
    def trace_output(output_id: int) -> Any:
        connection = get_db()
        if uses_sql_server():
            procedure_row = connection.execute(
                "EXEC dbo.Sp_ConsultarOrigenSalida ?", (output_id,)
            ).fetchone()
            if procedure_row is None:
                return jsonify(
                    error="No se encontró el movimiento solicitado. Actualiza el historial e inténtalo de nuevo.",
                    code="MOVEMENT_NOT_FOUND",
                ), 404
            related = connection.execute(
                """SELECT ds.IdAlimento AS food_id, a.Nombre AS food, a.Unidad AS unit,
                          o.IdOrganizacion AS organization_id, o.Nombre AS organization,
                          o.Zona AS zone, s.Folio AS folio
                   FROM dbo.SalidasLote sl
                   JOIN dbo.DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
                   JOIN dbo.Solicitudes s ON s.IdSolicitud = ds.IdSolicitud
                   JOIN dbo.Organizaciones o ON o.IdOrganizacion = s.IdOrganizacion
                   JOIN dbo.Alimentos a ON a.IdAlimento = ds.IdAlimento
                   WHERE sl.IdSalida = ?""",
                (output_id,),
            ).fetchone()
            if related is None:
                return jsonify(
                    error="No se encontró la solicitud asociada a este movimiento.",
                    code="TRACE_DATA_INCOMPLETE",
                ), 404
            if (
                g.user["Rol"] == "representative"
                and related["organization_id"] != g.user["IdOrganizacion"]
            ):
                return jsonify(
                    error="No tienes permiso para consultar la trazabilidad de otra organización.",
                    code="ROLE_FORBIDDEN",
                ), 403
            output_time = procedure_row["Fecha"]
            received_date = procedure_row["Recepcion"]
            expiration_date = procedure_row["Caducidad"]
            return jsonify(
                output={
                    "id": procedure_row["IdSalida"],
                    "quantity": procedure_row["Cantidad"],
                    "date": output_time.isoformat(timespec="seconds")
                    if isinstance(output_time, datetime) else output_time,
                },
                lot={
                    "id": procedure_row["IdLote"],
                    "received": received_date.isoformat()
                    if isinstance(received_date, date) else received_date,
                    "expiration": expiration_date.isoformat()
                    if isinstance(expiration_date, date) else expiration_date,
                },
                food={"name": related["food"], "unit": related["unit"]},
                donor={
                    "name": procedure_row["Donante"],
                    "email": procedure_row["Correo"],
                },
                organization={
                    "id": related["organization_id"],
                    "name": related["organization"],
                    "zone": related["zone"],
                },
                request={"folio": related["folio"]},
            )

        output_date = "CONVERT(char(19), sl.Fecha, 126)" if uses_sql_server() else "sl.Fecha"
        received_date = "CONVERT(char(10), l.Recepcion, 23)" if uses_sql_server() else "l.Recepcion"
        expiration_date = "CONVERT(char(10), l.Caducidad, 23)" if uses_sql_server() else "l.Caducidad"
        row = connection.execute(
            f"""SELECT sl.IdSalida AS output_id, sl.Cantidad AS quantity, {output_date} AS output_date,
                      l.IdLote AS lot_id, {received_date} AS received, {expiration_date} AS expiration,
                      a.Nombre AS food, a.Unidad AS unit, d.Nombre AS donor, d.Correo AS donor_email,
                      o.IdOrganizacion AS organization_id, o.Nombre AS organization, o.Zona AS zone,
                      s.Folio AS folio
               FROM SalidasLote sl JOIN DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
               JOIN Solicitudes s ON s.IdSolicitud = ds.IdSolicitud
               JOIN Organizaciones o ON o.IdOrganizacion = s.IdOrganizacion
               JOIN Lotes l ON l.IdLote = sl.IdLote
               JOIN Alimentos a ON a.IdAlimento = l.IdAlimento
               JOIN Donantes d ON d.IdDonante = l.IdDonante
               WHERE sl.IdSalida = ?""",
            (output_id,),
        ).fetchone()
        if row is None:
            return jsonify(error="No se encontró el movimiento solicitado. Actualiza el historial e inténtalo de nuevo.", code="MOVEMENT_NOT_FOUND"), 404
        if (
            g.user["Rol"] == "representative"
            and row["organization_id"] != g.user["IdOrganizacion"]
        ):
            return jsonify(
                error="No tienes permiso para consultar la trazabilidad de otra organización.",
                code="ROLE_FORBIDDEN",
            ), 403
        return jsonify(
            output={"id": row["output_id"], "quantity": row["quantity"], "date": row["output_date"]},
            lot={"id": row["lot_id"], "received": row["received"], "expiration": row["expiration"]},
            food={"name": row["food"], "unit": row["unit"]},
            donor={"name": row["donor"], "email": row["donor_email"]},
            organization={"id": row["organization_id"], "name": row["organization"], "zone": row["zone"]},
            request={"folio": row["folio"]},
        )

    @app.post("/api/catalogs/<resource>")
    @require_role("admin")
    def create_catalog_entry(resource: str) -> Any:
        payload = json_body()
        connection = get_db()
        entry_id: int | None = None
        try:
            if resource == "foods":
                name = required_text(payload.get("name"), "El nombre del alimento", 100)
                unit = required_text(payload.get("unit"), "La unidad de inventario", 15)
                if uses_sql_server():
                    entry_id = next_sqlserver_id(connection, "Alimentos", "IdAlimento")
                    connection.execute(
                        "INSERT INTO dbo.Alimentos(IdAlimento, Nombre, Unidad) VALUES (?, ?, ?)",
                        (entry_id, name, unit),
                    )
                else:
                    cursor = connection.execute("INSERT INTO Alimentos(Nombre, Unidad) VALUES (?, ?)", (name, unit))
                    entry_id = cursor.lastrowid
            elif resource == "donors":
                name = required_text(payload.get("name"), "El nombre del donante", 100)
                email = required_text(payload.get("email"), "El correo del donante", 150)
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                    raise ValueError("Escribe un correo electrónico válido para el donante.")
                if uses_sql_server():
                    entry_id = next_sqlserver_id(connection, "Donantes", "IdDonante")
                    connection.execute(
                        "INSERT INTO dbo.Donantes(IdDonante, Nombre, Correo) VALUES (?, ?, ?)",
                        (entry_id, name, email),
                    )
                else:
                    cursor = connection.execute("INSERT INTO Donantes(Nombre, Correo) VALUES (?, ?)", (name, email))
                    entry_id = cursor.lastrowid
            elif resource == "organizations":
                name = required_text(payload.get("name"), "El nombre de la organización", 120)
                zone = required_text(payload.get("zone"), "La zona de atención", 80)
                if uses_sql_server():
                    entry_id = next_sqlserver_id(connection, "Organizaciones", "IdOrganizacion")
                    connection.execute(
                        "INSERT INTO dbo.Organizaciones(IdOrganizacion, Nombre, Zona) VALUES (?, ?, ?)",
                        (entry_id, name, zone),
                    )
                else:
                    cursor = connection.execute("INSERT INTO Organizaciones(Nombre, Zona) VALUES (?, ?)", (name, zone))
                    entry_id = cursor.lastrowid
            else:
                return jsonify(error="Ese tipo de catálogo no está disponible. Elige alimento, donante u organización.", code="CATALOG_NOT_FOUND"), 404
        except DB_INTEGRITY_ERRORS as error:
            connection.rollback()
            error_text = str(error)
            if "UNIQUE" in error_text.upper() or "2627" in error_text or "2601" in error_text:
                duplicate_messages = {
                    "foods": "Ya existe un alimento con ese nombre. Escribe un nombre diferente.",
                    "donors": "Ya existe un donante con ese correo. Verifica el correo capturado.",
                    "organizations": "Ya existe una organización con ese nombre. Escribe un nombre diferente.",
                }
                message = duplicate_messages[resource]
            else:
                message = f"No se pudo agregar el registro: {integrity_message(error)}"
            return jsonify(error=message, code="CATALOG_CONSTRAINT"), 409
        connection.commit()
        return jsonify(id=entry_id, message="Registro agregado al catálogo."), 201

    @app.errorhandler(ValueError)
    def invalid_value(error: ValueError) -> Any:
        return jsonify(error=str(error), code="INVALID_INPUT"), 400

    @app.errorhandler(pyodbc.IntegrityError)
    @app.errorhandler(sqlite3.IntegrityError)
    def database_constraint_error(error: Exception) -> Any:
        current_app.logger.info("La base rechazó una operación: %s", error)
        return jsonify(
            error=f"La operación no cumple las restricciones de datos: {integrity_message(error)}",
            code="DATABASE_CONSTRAINT",
        ), 409

    @app.errorhandler(pyodbc.Error)
    @app.errorhandler(sqlite3.Error)
    def database_operation_error(error: Exception) -> Any:
        current_app.logger.exception("Error al consultar la base de datos")
        return jsonify(
            error="No se pudo completar la operación por un error de base de datos. Inténtalo de nuevo.",
            code="DATABASE_ERROR",
        ), 500

    return app


def require_role(*allowed_roles: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorator(function: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(function)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            user = getattr(g, "user", None)
            if user is None:
                return jsonify(
                    error="Inicia sesión para continuar.",
                    code="AUTHENTICATION_REQUIRED",
                ), 401
            role = user["Rol"]
            if role not in allowed_roles:
                return jsonify(
                    error=f"El rol {ROLE_LABELS[role]} no tiene permiso para realizar esta operación.",
                    code="ROLE_FORBIDDEN",
                ), 403
            return function(*args, **kwargs)
        return wrapped
    return decorator


def json_body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("Envía los datos en formato JSON válido.")
    return payload


def positive_integer(value: Any, field: str, maximum: int = 2_147_483_647) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} debe ser un número entero.")
    if value < 1:
        raise ValueError(f"{field} debe ser un número entero de al menos 1.")
    if value > maximum:
        raise ValueError(f"{field} no puede ser mayor que {maximum:,}.")
    return value


def valid_date(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{field} debe ser una fecha válida.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f"{field} debe ser una fecha válida.") from error


def required_text(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} es obligatorio.")
    if len(value.strip()) > maximum:
        raise ValueError(f"{field} admite como máximo {maximum} caracteres.")
    return value.strip()


def validate_password(password: Any) -> None:
    if not isinstance(password, str):
        raise ValueError("La contraseña es obligatoria.")
    if len(password) < 12:
        raise ValueError("La contraseña debe tener al menos 12 caracteres.")
    if len(password) > 128:
        raise ValueError("La contraseña no puede superar 128 caracteres.")
    if not re.search(r"[a-z]", password):
        raise ValueError("La contraseña debe incluir al menos una letra minúscula.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("La contraseña debe incluir al menos una letra mayúscula.")
    if not re.search(r"\d", password):
        raise ValueError("La contraseña debe incluir al menos un número.")
    if not re.search(r"[^A-Za-z0-9]", password):
        raise ValueError("La contraseña debe incluir al menos un símbolo.")


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    organization = None
    if user.get("IdOrganizacion") is not None:
        row = get_db().execute(
            "SELECT Nombre FROM Organizaciones WHERE IdOrganizacion = ?",
            (user["IdOrganizacion"],),
        ).fetchone()
        organization = row["Nombre"] if row else None
    return {
        "id": user["IdUsuario"],
        "username": user["Usuario"],
        "name": user["Nombre"],
        "role": user["Rol"],
        "role_label": ROLE_LABELS[user["Rol"]],
        "organization_id": user.get("IdOrganizacion"),
        "organization": organization,
    }


def integrity_message(error: Exception) -> str:
    message = str(error).upper()
    if "UNIQUE" in message or "2627" in message or "2601" in message:
        return "ya existe un registro con esos datos."
    if "FOREIGN KEY" in message:
        return "revisa que el alimento y el donante existan."
    if "CHECK" in message or "CHECK CONSTRAINT" in message:
        return "alguno de los valores no cumple las reglas del sistema."
    return "revisa los datos enviados."


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5017")), debug=True)
