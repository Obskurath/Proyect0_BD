from __future__ import annotations

import os
import re
import secrets
import sqlite3
import hmac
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
    IdDonante INTEGER PRIMARY KEY,
    Nombre TEXT,
    Correo TEXT,
    IdentificadorFiscal BLOB
);
CREATE TABLE IF NOT EXISTS Alimentos (
    IdAlimento INTEGER PRIMARY KEY,
    Nombre TEXT,
    Unidad TEXT
);
CREATE TABLE IF NOT EXISTS Usuarios (
    IdUsuario INTEGER PRIMARY KEY AUTOINCREMENT,
    Usuario TEXT NOT NULL UNIQUE,
    Nombre TEXT NOT NULL,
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
   IdLote INTEGER PRIMARY KEY,
   IdDonante INTEGER REFERENCES Donantes(IdDonante),
   IdAlimento INTEGER REFERENCES Alimentos(IdAlimento),
   Recepcion TEXT,
   Caducidad TEXT,
   Existencia INTEGER
);
CREATE INDEX IF NOT EXISTS Donantes_Correo ON Donantes(Correo);
CREATE INDEX IF NOT EXISTS Lotes_IdAlimento_Caducidad ON Lotes(IdAlimento, Caducidad);
CREATE TABLE IF NOT EXISTS Organizaciones (
   IdOrganizacion INTEGER PRIMARY KEY,
   Nombre TEXT,
   Zona TEXT,
    Documento BLOB
);
CREATE TABLE IF NOT EXISTS Solicitudes (
   IdSolicitud INTEGER PRIMARY KEY,
   Folio INTEGER UNIQUE,
   IdOrganizacion INTEGER REFERENCES Organizaciones(IdOrganizacion),
   Fecha TEXT,
   Estado TEXT CHECK(Estado IN ('Pendiente', 'Confirmada'))
);
CREATE TABLE IF NOT EXISTS DetalleSolicitudes (
   IdDetalle INTEGER PRIMARY KEY,
   IdSolicitud INTEGER REFERENCES Solicitudes(IdSolicitud),
   IdAlimento INTEGER REFERENCES Alimentos(IdAlimento),
   Cantidad INTEGER
);
CREATE TABLE IF NOT EXISTS SalidasLote (
   IdSalida INTEGER PRIMARY KEY,
   IdDetalle INTEGER REFERENCES DetalleSolicitudes(IdDetalle),
   IdLote INTEGER REFERENCES Lotes(IdLote),
   Cantidad INTEGER CHECK(Cantidad > 0),
   Fecha TEXT
);

CREATE TABLE IF NOT EXISTS LotesAuditoria (
   IdAuditoria INTEGER PRIMARY KEY AUTOINCREMENT,
   Operacion TEXT,
   FechaOperacion TEXT DEFAULT CURRENT_TIMESTAMP,
   Usuario TEXT DEFAULT 'system',
   IdLote INTEGER,
   ExistenciaAnterior INTEGER,
   ExistenciaActual INTEGER
);
CREATE TABLE IF NOT EXISTS SolicitudesAuditoria (
    IdAuditoria INTEGER PRIMARY KEY AUTOINCREMENT,
   Operacion TEXT,
   FechaOperacion TEXT DEFAULT CURRENT_TIMESTAMP,
   Usuario TEXT DEFAULT 'system',
   IdSolicitud INTEGER,
   EstadoAnterior TEXT,
   EstadoActual TEXT
);
CREATE TABLE IF NOT EXISTS SalidasLoteAuditoria (
    IdAuditoria INTEGER PRIMARY KEY AUTOINCREMENT,
   Operacion TEXT,
   FechaOperacion TEXT DEFAULT CURRENT_TIMESTAMP,
   Usuario TEXT DEFAULT 'system',
   IdSalida INTEGER,
   CantidadAnterior INTEGER,
   CantidadActual INTEGER
);
CREATE TABLE IF NOT EXISTS ErroresLog (
   IdError INTEGER PRIMARY KEY AUTOINCREMENT,
   Numero INTEGER,
   Mensaje TEXT,
   Procedimiento TEXT,
   FechaError TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS Lotes2025 (
   IdLote INTEGER PRIMARY KEY,
   IdDonante INTEGER,
   IdAlimento INTEGER,
   Recepcion TEXT NOT NULL CHECK(Recepcion < '2026-01-01'),
   Caducidad TEXT,
   Existencia INTEGER
);
CREATE TABLE IF NOT EXISTS Lotes2026 (
   IdLote INTEGER PRIMARY KEY,
   IdDonante INTEGER,
   IdAlimento INTEGER,
   Recepcion TEXT NOT NULL CHECK(Recepcion >= '2026-01-01' AND Recepcion < '2027-01-01'),
   Caducidad TEXT,
   Existencia INTEGER
);

CREATE TRIGGER IF NOT EXISTS Tr_Aud_Lotes_Insert AFTER INSERT ON Lotes BEGIN
   INSERT INTO LotesAuditoria(Operacion, Usuario, IdLote, ExistenciaActual)
   VALUES ('INSERT', demo_actor(), NEW.IdLote, NEW.Existencia);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Lotes_Update AFTER UPDATE ON Lotes BEGIN
   INSERT INTO LotesAuditoria(Operacion, Usuario, IdLote, ExistenciaAnterior, ExistenciaActual)
   VALUES ('UPDATE', demo_actor(), NEW.IdLote, OLD.Existencia, NEW.Existencia);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Lotes_Delete AFTER DELETE ON Lotes BEGIN
   INSERT INTO LotesAuditoria(Operacion, Usuario, IdLote, ExistenciaAnterior)
   VALUES ('DELETE', demo_actor(), OLD.IdLote, OLD.Existencia);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Solicitudes_Insert AFTER INSERT ON Solicitudes BEGIN
   INSERT INTO SolicitudesAuditoria(Operacion, Usuario, IdSolicitud, EstadoActual)
   VALUES ('INSERT', demo_actor(), NEW.IdSolicitud, NEW.Estado);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Solicitudes_Update AFTER UPDATE ON Solicitudes BEGIN
   INSERT INTO SolicitudesAuditoria(Operacion, Usuario, IdSolicitud, EstadoAnterior, EstadoActual)
   VALUES ('UPDATE', demo_actor(), NEW.IdSolicitud, OLD.Estado, NEW.Estado);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Solicitudes_Delete AFTER DELETE ON Solicitudes BEGIN
   INSERT INTO SolicitudesAuditoria(Operacion, Usuario, IdSolicitud, EstadoAnterior)
   VALUES ('DELETE', demo_actor(), OLD.IdSolicitud, OLD.Estado);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Salidas_Insert AFTER INSERT ON SalidasLote BEGIN
   INSERT INTO SalidasLoteAuditoria(Operacion, Usuario, IdSalida, CantidadActual)
   VALUES ('INSERT', demo_actor(), NEW.IdSalida, NEW.Cantidad);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Salidas_Update AFTER UPDATE ON SalidasLote BEGIN
   INSERT INTO SalidasLoteAuditoria(Operacion, Usuario, IdSalida, CantidadAnterior, CantidadActual)
   VALUES ('UPDATE', demo_actor(), NEW.IdSalida, OLD.Cantidad, NEW.Cantidad);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Aud_Salidas_Delete AFTER DELETE ON SalidasLote BEGIN
   INSERT INTO SalidasLoteAuditoria(Operacion, Usuario, IdSalida, CantidadAnterior)
   VALUES ('DELETE', demo_actor(), OLD.IdSalida, OLD.Cantidad);
END;
CREATE TRIGGER IF NOT EXISTS Tr_Val_Salidas_Insert
BEFORE INSERT ON SalidasLote
WHEN (SELECT IdAlimento FROM DetalleSolicitudes WHERE IdDetalle = NEW.IdDetalle)
    <> (SELECT IdAlimento FROM Lotes WHERE IdLote = NEW.IdLote)
 OR (SELECT Existencia FROM Lotes WHERE IdLote = NEW.IdLote) <= 0
 OR (SELECT Caducidad FROM Lotes WHERE IdLote = NEW.IdLote) < date(NEW.Fecha)
BEGIN
   SELECT RAISE(ABORT, 'Salida inválida o lote no elegible.');
END;
"""

ROLE_LABELS = {
    "admin": "Administrador",
    "warehouse": "Almacenista",
    "representative": "Representante",
}
ROLE_IDS = set(ROLE_LABELS)
MAX_QUANTITY = 9999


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


def register_sqlserver_request(
    connection: SqlServerConnection,
    organization_id: int,
    request_date: date,
    items: list[tuple[int, int]],
) -> tuple[int, int]:
    request_id = next_sqlserver_id(connection, "Solicitudes", "IdSolicitud")
    first_detail_id = next_sqlserver_id(connection, "DetalleSolicitudes", "IdDetalle")
    for index, (food_id, quantity) in enumerate(items):
        connection.execute(
            "EXEC dbo.Sp_RegistrarSolicitud ?, ?, ?, ?, ?, ?",
            (
                request_id,
                organization_id,
                request_date,
                first_detail_id + index,
                food_id,
                quantity,
            ),
        )
    folio = connection.execute(
        "SELECT Folio FROM dbo.Solicitudes WHERE IdSolicitud = ?", (request_id,)
    ).fetchone()[0]
    return request_id, int(folio)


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
            validate_sqlserver_schema(connection)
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


def validate_sqlserver_schema(connection: SqlServerConnection) -> None:
    if current_app.extensions["alimenta_sqlserver_schema_ready"]:
        return

    tables = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sys.tables WHERE schema_id = SCHEMA_ID(N'dbo')"
        ).fetchall()
    }
    procedures = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sys.procedures WHERE schema_id = SCHEMA_ID(N'dbo')"
        ).fetchall()
    }
    sequences = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sys.sequences WHERE schema_id = SCHEMA_ID(N'dbo')"
        ).fetchall()
    }
    required_tables = {
        "Donantes", "Alimentos", "Lotes", "Organizaciones", "Usuarios",
        "Solicitudes", "DetalleSolicitudes", "SalidasLote", "LotesAuditoria",
        "SolicitudesAuditoria", "SalidasLoteAuditoria", "ErroresLog",
        "Lotes2025", "Lotes2026",
    }
    required_procedures = {
        "Sp_RecibirLote", "Sp_RegistrarSolicitud",
        "Sp_SurtirSolicitud", "Sp_ConsultarOrigenSalida",
    }
    missing = (required_tables - tables) | (required_procedures - procedures)
    if "Seq_Folio" not in sequences:
        missing.add("Seq_Folio")
    if missing:
        raise RuntimeError(
            "La base no coincide con database/2.sql. Faltan: " + ", ".join(sorted(missing))
        )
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
        connection.executemany(
            "INSERT INTO Donantes(IdDonante, Nombre, Correo) VALUES (?, ?, ?)",
            [
                (1, "Granja San Jose", "contacto@granjasanjose.mx"),
                (2, "Panaderia La Espiga", "ventas@laespiga.mx"),
            ],
        )
        connection.executemany(
            "INSERT INTO Alimentos(IdAlimento, Nombre, Unidad) VALUES (?, ?, ?)",
            [(1, "Arroz", "kg"), (2, "Frijol", "kg")],
        )
        connection.executemany(
            "INSERT INTO Organizaciones(IdOrganizacion, Nombre, Zona) VALUES (?, ?, ?)",
            [
                (1, "Casa Hogar Esperanza", "Norte"),
                (2, "Comedor Comunitario Luz", "Sur"),
                (3, "Asilo San Rafael", "Norte"),
            ],
        )
        connection.executemany(
            """INSERT INTO Lotes(IdLote, IdDonante, IdAlimento, Recepcion, Caducidad, Existencia)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                (1, 1, 1, "2025-11-10", "2027-01-31", 4),
                (2, 2, 1, "2026-01-20", "2027-03-31", 5),
                (3, 1, 1, "2025-12-05", "2026-03-31", 10),
                (4, 2, 2, "2026-02-01", "2027-05-31", 20),
            ],
        )
        connection.execute(
            """INSERT INTO Solicitudes(IdSolicitud, Folio, IdOrganizacion, Fecha, Estado)
               VALUES (1, 1000, 1, '2026-02-10', 'Pendiente')"""
        )
        connection.execute(
            """INSERT INTO DetalleSolicitudes(IdDetalle, IdSolicitud, IdAlimento, Cantidad)
               VALUES (1, 1, 1, 7)"""
        )
        connection.execute(
            """INSERT INTO SalidasLote(IdSalida, IdDetalle, IdLote, Cantidad, Fecha)
               VALUES (1, 1, 1, 4, '2026-02-10T00:00:00'),
                      (2, 1, 2, 3, '2026-02-10T00:00:00')"""
        )
        connection.execute("UPDATE Lotes SET Existencia = 0 WHERE IdLote = 1")
        connection.execute("UPDATE Lotes SET Existencia = 2 WHERE IdLote = 2")
        connection.execute("UPDATE Solicitudes SET Estado = 'Confirmada' WHERE IdSolicitud = 1")
        connection.execute("INSERT INTO Lotes2025 SELECT * FROM Lotes WHERE Recepcion < '2026-01-01'")
        connection.execute(
            """INSERT INTO Lotes2026 SELECT * FROM Lotes
               WHERE Recepcion >= '2026-01-01' AND Recepcion < '2027-01-01'"""
        )
    connection.commit()
    connection.close()


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.path.join(app.instance_path, "traceability.sqlite"),
        DATABASE_BACKEND="sqlserver",
        APP_MODE=os.environ.get("ALIMENTA_MODE", "real").strip().lower(),
        SQLSERVER_DRIVER=os.environ.get("ALIMENTA_SQLSERVER_DRIVER", "ODBC Driver 18 for SQL Server"),
        SQLSERVER_SERVER=os.environ.get("ALIMENTA_SQLSERVER_SERVER", r".\SQLEXPRESS"),
        SQLSERVER_DATABASE="PROYECTO_FINAL",
        SECRET_KEY=os.environ.get("ALIMENTA_SECRET_KEY") or secrets.token_urlsafe(32),
        JSON_SORT_KEYS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ALIMENTA_COOKIE_SECURE", "").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )
    if test_config:
        app.config.update(test_config)
        if test_config.get("TESTING") and "DATABASE_BACKEND" not in test_config:
            app.config["DATABASE_BACKEND"] = "sqlite"
    if app.config["APP_MODE"] not in {"demo", "real"}:
        raise RuntimeError("ALIMENTA_MODE debe ser 'demo' o 'real'.")
    if app.config["DATABASE_BACKEND"] == "sqlite":
        initialize_database(app)
    app.extensions["alimenta_sqlserver_schema_ready"] = False
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_session_user() -> Any:
        session.setdefault("csrf_token", secrets.token_urlsafe(32))
        session.permanent = True
        if app.config["APP_MODE"] == "demo":
            role = session.get("demo_role", "admin")
            if role not in ROLE_IDS:
                role = "admin"
            session["demo_role"] = role
            organization_id = session.get("demo_organization_id") if role == "representative" else None
            g.user = {
                "IdUsuario": None,
                "Usuario": ROLE_LABELS[role],
                "Nombre": ROLE_LABELS[role],
                "Rol": role,
                "IdOrganizacion": organization_id,
            }
        else:
            g.user = None
            user_id = session.get("user_id")
            if user_id is not None:
                user = get_db().execute(
                    """SELECT IdUsuario, Usuario, Nombre, Rol, IdOrganizacion
                       FROM Usuarios WHERE IdUsuario = ? AND Activo = 1""",
                    (user_id,),
                ).fetchone()
                if user is None:
                    session.pop("user_id", None)
                else:
                    g.user = dict(user)

        if request.method not in {"GET", "HEAD", "OPTIONS"}:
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

    @app.get("/api/auth/me")
    def current_session() -> Any:
        return jsonify(
            mode=app.config["APP_MODE"],
            user=public_user(g.user) if g.user else None,
            csrf_token=session.get("csrf_token"),
        )

    @app.post("/api/auth/login")
    def login() -> Any:
        if app.config["APP_MODE"] != "real":
            return jsonify(
                error="El inicio de sesión no está habilitado en modo demo.",
                code="MODE_DISABLED",
            ), 404
        payload = json_body()
        username = required_text(payload.get("username"), "El usuario", 32)
        password = payload.get("password")
        validate_password(password)
        user = get_db().execute(
            """SELECT IdUsuario, Usuario, Nombre, PasswordHash, Rol, IdOrganizacion
               FROM Usuarios WHERE Usuario = ? AND Activo = 1""",
            (username,),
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
        g.user = dict(user)
        return jsonify(
            user=public_user(g.user),
            csrf_token=session["csrf_token"],
        )

    @app.post("/api/auth/logout")
    def logout() -> Any:
        if app.config["APP_MODE"] != "real":
            return jsonify(
                error="El cierre de sesión no está habilitado en modo demo.",
                code="MODE_DISABLED",
            ), 404
        session.clear()
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        g.user = None
        return jsonify(message="Sesión cerrada.", csrf_token=session["csrf_token"])

    @app.post("/api/auth/role")
    def change_demo_role() -> Any:
        if app.config["APP_MODE"] != "demo":
            return jsonify(
                error="El cambio de rol solo está disponible en modo demo.",
                code="MODE_DISABLED",
            ), 403
        payload = json_body()
        role = payload.get("role")
        if not isinstance(role, str) or role not in ROLE_IDS:
            raise ValueError("Selecciona un rol definido por el sistema.")
        organization_id = None
        if role == "representative":
            organization_id = positive_integer(payload.get("organization_id"), "La organización")
            if get_db().execute(
                "SELECT 1 FROM Organizaciones WHERE IdOrganizacion = ?", (organization_id,)
            ).fetchone() is None:
                raise ValueError("La organización seleccionada no existe.")
        session["demo_role"] = role
        session["demo_organization_id"] = organization_id
        g.user = {
            "IdUsuario": None,
            "Usuario": ROLE_LABELS[role],
            "Nombre": ROLE_LABELS[role],
            "Rol": role,
            "IdOrganizacion": organization_id,
        }
        return jsonify(user=public_user(g.user))

    @app.get("/api/catalogs")
    @require_role("warehouse", "representative", "admin")
    def catalogs() -> Any:
        connection = get_db()
        if g.user["Rol"] == "representative":
            organizations_query = (
                "SELECT IdOrganizacion AS id, Nombre AS name, Zona AS zone "
                "FROM Organizaciones WHERE IdOrganizacion = ? ORDER BY Nombre"
                if app.config["APP_MODE"] == "real"
                else "SELECT IdOrganizacion AS id, Nombre AS name, Zona AS zone "
                "FROM Organizaciones ORDER BY Nombre"
            )
            organization_parameters = (
                (g.user["IdOrganizacion"],)
                if app.config["APP_MODE"] == "real"
                else ()
            )
            organizations = connection.execute(
                organizations_query,
                organization_parameters,
            ).fetchall()
            return jsonify(
                foods=[dict(row) for row in connection.execute("SELECT IdAlimento AS id, Nombre AS name, Unidad AS unit FROM Alimentos ORDER BY Nombre")],
                donors=[],
                organizations=[dict(row) for row in organizations],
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
        include_all = request.args.get("full") == "1"
        top_five = "TOP (5) " if sqlserver and not include_all else ""
        top_eight = "TOP (8) " if sqlserver and not include_all else ""
        limit_five = "" if sqlserver or include_all else " LIMIT 5"
        limit_eight = "" if sqlserver or include_all else " LIMIT 8"
        available_lots_filter = "" if include_all else " AND l.Caducidad >= ?"
        if is_representative:
            rep_filter = " AND s.IdOrganizacion = ?"
            parameters = (g.user["IdOrganizacion"],)

        stats = connection.execute(
            f"""SELECT
                COALESCE(SUM(CASE WHEN Caducidad >= ? THEN Existencia ELSE 0 END), 0) AS available_units,
                COALESCE(SUM(CASE WHEN Caducidad >= ? AND Existencia > 0 THEN 1 ELSE 0 END), 0) AS available_lots
               FROM Lotes""",
            (today, today),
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
            f"""SELECT {top_five}l.IdLote AS id, {received_projection} AS received,
                      {expiration_projection} AS expiration,
                      l.Existencia AS quantity, a.Nombre AS food, a.Unidad AS unit, d.Nombre AS donor,
                      CASE WHEN l.Caducidad < ? THEN 'expired'
                           ELSE 'available' END AS expiration_status
               FROM Lotes l JOIN Alimentos a ON a.IdAlimento = l.IdAlimento
               JOIN Donantes d ON d.IdDonante = l.IdDonante
               WHERE l.Existencia > 0{available_lots_filter}
               ORDER BY l.Caducidad ASC, l.IdLote ASC{limit_five}""",
            (today, today) if not include_all else (today,),
        ).fetchall()
        requests = connection.execute(
            f"""SELECT {top_five}s.IdSolicitud AS id, s.Folio AS folio,
                      {request_date_projection} AS date, s.Estado AS status,
                      o.Nombre AS organization, COUNT(ds.IdDetalle) AS item_count
               FROM Solicitudes s JOIN Organizaciones o ON o.IdOrganizacion = s.IdOrganizacion
               LEFT JOIN DetalleSolicitudes ds ON ds.IdSolicitud = s.IdSolicitud
               WHERE 1 = 1""" + rep_filter + """
               GROUP BY s.IdSolicitud, s.Folio, s.Fecha, s.Estado, o.Nombre
               ORDER BY CASE WHEN s.Estado = 'Pendiente' THEN 0 ELSE 1 END,
                        s.Folio DESC, s.IdSolicitud DESC""" + limit_five,
            parameters,
        ).fetchall()
        request_ids = [row["id"] for row in requests]
        request_items: dict[int, list[dict[str, Any]]] = {
            request_id: [] for request_id in request_ids
        }
        for offset in range(0, len(request_ids), 900):
            batch = request_ids[offset:offset + 900]
            placeholders = ", ".join("?" for _ in batch)
            details = connection.execute(
                f"""SELECT ds.IdSolicitud AS request_id, ds.IdAlimento AS food_id, a.Nombre AS food,
                           ds.Cantidad AS quantity, a.Unidad AS unit
                    FROM DetalleSolicitudes ds
                    JOIN Alimentos a ON a.IdAlimento = ds.IdAlimento
                    WHERE ds.IdSolicitud IN ({placeholders})
                    ORDER BY ds.IdSolicitud, ds.IdDetalle""",
                tuple(batch),
            ).fetchall()
            for detail in details:
                request_items[detail["request_id"]].append({
                    "food_id": detail["food_id"],
                    "food": detail["food"],
                    "quantity": detail["quantity"],
                    "unit": detail["unit"],
                })
        requests = [
            {**dict(row), "items": request_items[row["id"]]}
            for row in requests
        ]
        stock = [] if is_representative else connection.execute(
            """SELECT a.IdAlimento AS id, a.Nombre AS name, a.Unidad AS unit, COALESCE(SUM(
                      CASE WHEN l.Caducidad >= ? THEN l.Existencia ELSE 0 END), 0) AS quantity
               FROM Alimentos a LEFT JOIN Lotes l ON l.IdAlimento = a.IdAlimento
               GROUP BY a.IdAlimento, a.Nombre, a.Unidad ORDER BY quantity DESC, a.Nombre""",
            (today,),
        ).fetchall()
        movements = connection.execute(
            f"""SELECT {top_eight}sl.IdSalida AS id, sl.Cantidad AS quantity,
                      {movement_date_projection} AS date,
                      l.IdLote AS lot_id, a.Nombre AS food, a.Unidad AS unit,
                      o.Nombre AS organization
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

    @app.get("/api/movements")
    @require_role("warehouse", "representative", "admin")
    def list_movements() -> Any:
        data = dashboard().get_json()
        return jsonify(movements=data["movements"])

    @app.post("/api/lots")
    @require_role("warehouse", "admin")
    def receive_lot() -> Any:
        payload = json_body()
        donor_id = positive_integer(payload.get("donor_id"), "El donante", maximum=2_147_483_647)
        food_id = positive_integer(payload.get("food_id"), "El alimento", maximum=2_147_483_647)
        quantity = positive_integer(payload.get("quantity"), "La cantidad", maximum=MAX_QUANTITY)
        received = valid_date(payload.get("received"), "La fecha de recepción")
        expiration = valid_date(payload.get("expiration"), "La fecha de caducidad")
        if expiration < received:
            raise ValueError("La fecha de caducidad no puede ser anterior a la fecha de recepción.")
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
        clean_items: list[tuple[int, int]] = []
        for item in items:
            if not isinstance(item, dict):
                return jsonify(
                    error="Cada renglón debe incluir un alimento válido y una cantidad entera de 1 a 9,999.",
                    code="INVALID_REQUEST_LINE",
                ), 400
            food_id = positive_integer(item.get("food_id"), "El alimento", maximum=2_147_483_647)
            quantity = positive_integer(item.get("quantity"), "La cantidad", maximum=MAX_QUANTITY)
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
                request_id, folio = register_sqlserver_request(
                    connection, organization_id, date.today(), clean_items
                )
            else:
                last_folio = connection.execute("SELECT MAX(Folio) FROM Solicitudes").fetchone()[0]
                folio = 1000 if last_folio is None or last_folio >= 9990 else last_folio + 10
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
            current_app.logger.error("No se pudo registrar la solicitud; detalles técnicos omitidos.")
            return jsonify(
                error="No se pudo guardar la solicitud mediante el procedimiento SQL. Verifica los datos e inténtalo de nuevo.",
                code="REQUEST_PROCEDURE_ERROR",
            ), 500
        request_table = "dbo.Solicitudes" if uses_sql_server() else "Solicitudes"
        try:
            saved_request = connection.execute(
                f"""SELECT IdSolicitud AS id, Folio AS folio, IdOrganizacion AS organization_id
                    FROM {request_table}
                    WHERE IdSolicitud = ? AND Folio = ? AND IdOrganizacion = ?""",
                (request_id, folio, organization_id),
            ).fetchone()
        except DB_ERRORS:
            current_app.logger.error("No se pudo verificar la solicitud guardada; detalles técnicos omitidos.")
            return jsonify(
                error="No se pudo confirmar que la solicitud quedó guardada. Revisa el historial antes de volver a intentarlo.",
                code="REQUEST_PERSISTENCE_CHECK_FAILED",
            ), 500
        if saved_request is None:
            current_app.logger.error(
                "La solicitud no existe después del commit (IdSolicitud=%s, Folio=%s)",
                request_id,
                folio,
            )
            return jsonify(
                error="La solicitud no quedó guardada después de la transacción. Actualiza el historial antes de volver a intentarlo.",
                code="REQUEST_NOT_PERSISTED",
            ), 500
        return jsonify(
            id=saved_request["id"],
            folio=saved_request["folio"],
            organization_id=saved_request["organization_id"],
            message="Solicitud registrada.",
        ), 201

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
                current_app.logger.error("No se pudo confirmar la solicitud; detalles técnicos omitidos.")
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
            current_app.logger.error("No se pudo confirmar la solicitud; detalles técnicos omitidos.")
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
        current_app.logger.info("La base rechazó una operación; detalles técnicos omitidos.")
        return jsonify(
            error=f"La operación no cumple las restricciones de datos: {integrity_message(error)}",
            code="DATABASE_CONSTRAINT",
        ), 409

    @app.errorhandler(pyodbc.Error)
    @app.errorhandler(sqlite3.Error)
    def database_operation_error(error: Exception) -> Any:
        current_app.logger.error("Error al consultar la base de datos; detalles técnicos omitidos.")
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
    if not isinstance(password, str) or not password:
        raise ValueError("La contraseña es obligatoria.")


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
