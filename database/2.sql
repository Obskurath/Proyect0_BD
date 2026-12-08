CREATE DATABASE PROYECTO_FINAL;
USE PROYECTO_FINAL;

-- TABLAS
CREATE TABLE Donantes (
    IdDonante INT PRIMARY KEY,
    Nombre NVARCHAR(100),
    Correo VARCHAR(150),
    IdentificadorFiscal VARBINARY(8000)
);

CREATE TABLE Alimentos (
    IdAlimento INT PRIMARY KEY,
    Nombre NVARCHAR(100),
    Unidad VARCHAR(15)
);

CREATE TABLE Lotes (
    IdLote INT PRIMARY KEY,
    IdDonante INT FOREIGN KEY REFERENCES Donantes(IdDonante),
    IdAlimento INT FOREIGN KEY REFERENCES Alimentos(IdAlimento),
    Recepcion DATE,
    Caducidad DATE,
    Existencia INT
);

CREATE TABLE Organizaciones (
    IdOrganizacion INT PRIMARY KEY,
    Nombre NVARCHAR(120),
    Zona NVARCHAR(80),
    Documento VARBINARY(8000)
);

CREATE TABLE Usuarios (
    IdUsuario INT IDENTITY(1,1) PRIMARY KEY,
    Usuario NVARCHAR(32) NOT NULL UNIQUE,
    Nombre NVARCHAR(100) NOT NULL,
    PasswordHash NVARCHAR(512) NOT NULL,
    Rol VARCHAR(20) NOT NULL CHECK (Rol IN ('admin', 'warehouse', 'representative')),
    IdOrganizacion INT NULL FOREIGN KEY REFERENCES Organizaciones(IdOrganizacion),
    Activo BIT NOT NULL DEFAULT 1 CHECK (Activo IN (0, 1)),
    Creado DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
    CHECK ((Rol = 'representative' AND IdOrganizacion IS NOT NULL)
        OR (Rol <> 'representative' AND IdOrganizacion IS NULL))
);
CREATE INDEX IX_Usuarios_Rol ON Usuarios(Rol, Activo);

CREATE TABLE Solicitudes (
    IdSolicitud INT PRIMARY KEY,
    Folio BIGINT UNIQUE,
    IdOrganizacion INT FOREIGN KEY REFERENCES Organizaciones(IdOrganizacion),
    Fecha DATE,
    Estado VARCHAR(20) CHECK (Estado IN ('Pendiente', 'Confirmada'))
);

CREATE TABLE DetalleSolicitudes (
    IdDetalle INT PRIMARY KEY,
    IdSolicitud INT FOREIGN KEY REFERENCES Solicitudes(IdSolicitud),
    IdAlimento INT FOREIGN KEY REFERENCES Alimentos(IdAlimento),
    Cantidad INT
);

CREATE TABLE SalidasLote (
    IdSalida INT PRIMARY KEY,
    IdDetalle INT FOREIGN KEY REFERENCES DetalleSolicitudes(IdDetalle),
    IdLote INT FOREIGN KEY REFERENCES Lotes(IdLote),
    Cantidad INT CHECK (Cantidad > 0),
    Fecha DATETIME2
);

-- SEQUENCE
CREATE SEQUENCE Seq_Folio
    AS INT START WITH 1000 INCREMENT BY 10 MINVALUE 1000 MAXVALUE 9999 CYCLE;

-- TABLAS DE AUDITORIA
CREATE TABLE LotesAuditoria (
    IdAuditoria INT IDENTITY(1,1) PRIMARY KEY,
    Operacion VARCHAR(10),
    FechaOperacion DATETIME DEFAULT GETDATE(),
    Usuario VARCHAR(100) DEFAULT USER_NAME(),
    IdLote INT,
    ExistenciaAnterior INT,
    ExistenciaActual INT
);

CREATE TABLE SolicitudesAuditoria (
    IdAuditoria INT IDENTITY(1,1) PRIMARY KEY,
    Operacion VARCHAR(10),
    FechaOperacion DATETIME DEFAULT GETDATE(),
    Usuario VARCHAR(100) DEFAULT USER_NAME(),
    IdSolicitud INT,
    EstadoAnterior VARCHAR(20),
    EstadoActual VARCHAR(20)
);

CREATE TABLE SalidasLoteAuditoria (
    IdAuditoria INT IDENTITY(1,1) PRIMARY KEY,
    Operacion VARCHAR(10),
    FechaOperacion DATETIME DEFAULT GETDATE(),
    Usuario VARCHAR(100) DEFAULT USER_NAME(),
    IdSalida INT,
    CantidadAnterior INT,
    CantidadActual INT
);

CREATE TABLE ErroresLog (
    IdError INT IDENTITY(1,1) PRIMARY KEY,
    Numero INT,
    Mensaje NVARCHAR(4000),
    Procedimiento VARCHAR(128),
    FechaError DATETIME DEFAULT GETDATE()
);
GO

-- TRIGGERS
CREATE TRIGGER Tr_Aud_Lotes ON Lotes AFTER INSERT, UPDATE, DELETE AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO LotesAuditoria (Operacion, IdLote, ExistenciaAnterior, ExistenciaActual)
    SELECT CASE WHEN d.IdLote IS NULL THEN 'INSERT' WHEN i.IdLote IS NULL THEN 'DELETE' ELSE 'UPDATE' END,
           CASE WHEN i.IdLote IS NULL THEN d.IdLote ELSE i.IdLote END,
           d.Existencia, i.Existencia
    FROM inserted i FULL OUTER JOIN deleted d ON i.IdLote = d.IdLote;
END;
GO

CREATE TRIGGER Tr_Aud_Solicitudes ON Solicitudes AFTER INSERT, UPDATE, DELETE AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO SolicitudesAuditoria (Operacion, IdSolicitud, EstadoAnterior, EstadoActual)
    SELECT CASE WHEN d.IdSolicitud IS NULL THEN 'INSERT' WHEN i.IdSolicitud IS NULL THEN 'DELETE' ELSE 'UPDATE' END,
           CASE WHEN i.IdSolicitud IS NULL THEN d.IdSolicitud ELSE i.IdSolicitud END,
           d.Estado, i.Estado
    FROM inserted i FULL OUTER JOIN deleted d ON i.IdSolicitud = d.IdSolicitud;
END;
GO

CREATE TRIGGER Tr_Val_Aud_Salidas ON SalidasLote AFTER INSERT, UPDATE, DELETE AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (
        SELECT 1 FROM inserted i
        JOIN DetalleSolicitudes ds ON i.IdDetalle = ds.IdDetalle
        JOIN Lotes l ON i.IdLote = l.IdLote
        WHERE ds.IdAlimento <> l.IdAlimento OR l.Existencia <= 0 OR l.Caducidad < CAST(i.Fecha AS DATE)
    )
    BEGIN
        ROLLBACK TRANSACTION;
        THROW 50004, 'Salida invalida o lote no elegible', 1;
    END;

    INSERT INTO SalidasLoteAuditoria (Operacion, IdSalida, CantidadAnterior, CantidadActual)
    SELECT CASE WHEN d.IdSalida IS NULL THEN 'INSERT' WHEN i.IdSalida IS NULL THEN 'DELETE' ELSE 'UPDATE' END,
           CASE WHEN i.IdSalida IS NULL THEN d.IdSalida ELSE i.IdSalida END,
           d.Cantidad, i.Cantidad
    FROM inserted i FULL OUTER JOIN deleted d ON i.IdSalida = d.IdSalida;
END;
GO

-- PROCEDIMIENTOS
CREATE OR ALTER PROCEDURE Sp_RecibirLote
    @IdLote INT, @IdDonante INT, @IdAlimento INT, @Recepcion DATE, @Caducidad DATE, @Existencia INT
AS BEGIN
    SET NOCOUNT ON;
    BEGIN TRY
        BEGIN TRANSACTION;
        IF @Existencia NOT BETWEEN 1 AND 9999
            THROW 50001, 'Existencia debe ser un entero entre 1 y 9999', 1;
        IF @Caducidad < @Recepcion
            THROW 50006, 'La caducidad no puede ser anterior a la recepción', 1;
        INSERT INTO Lotes VALUES (@IdLote, @IdDonante, @IdAlimento, @Recepcion, @Caducidad, @Existencia);
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        INSERT INTO ErroresLog (Numero, Mensaje, Procedimiento)
        VALUES (ERROR_NUMBER(), N'Error controlado; detalle omitido para proteger datos sensibles.', ERROR_PROCEDURE());
        THROW;
    END CATCH;
END;
GO

CREATE OR ALTER PROCEDURE Sp_RegistrarSolicitud
    @IdSolicitud INT, @IdOrganizacion INT, @Fecha DATE, @IdDetalle INT, @IdAlimento INT, @Cantidad INT
AS BEGIN
    SET NOCOUNT ON;
    BEGIN TRY
        BEGIN TRANSACTION;
        IF @Cantidad NOT BETWEEN 1 AND 9999
            THROW 50005, 'Cantidad debe ser un entero entre 1 y 9999', 1;
        IF NOT EXISTS (SELECT 1 FROM Solicitudes WHERE IdSolicitud = @IdSolicitud)
            INSERT INTO Solicitudes VALUES (@IdSolicitud, NEXT VALUE FOR Seq_Folio, @IdOrganizacion, @Fecha, 'Pendiente');
        INSERT INTO DetalleSolicitudes VALUES (@IdDetalle, @IdSolicitud, @IdAlimento, @Cantidad);
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        INSERT INTO ErroresLog (Numero, Mensaje, Procedimiento)
        VALUES (ERROR_NUMBER(), N'Error controlado; detalle omitido para proteger datos sensibles.', ERROR_PROCEDURE());
        THROW;
    END CATCH;
END;
GO

CREATE OR ALTER PROCEDURE Sp_SurtirSolicitud @IdSolicitud INT AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @Fecha DATETIME2 = SYSDATETIME(), @IdDetalle INT, @IdAlimento INT, @Pendiente INT, @IdLote INT, @Surtido INT, @IdSalida INT;
    BEGIN TRY
        BEGIN TRANSACTION;
        IF NOT EXISTS (
            SELECT 1 FROM Solicitudes WITH (UPDLOCK, HOLDLOCK)
            WHERE IdSolicitud = @IdSolicitud AND Estado = 'Pendiente'
        )
            THROW 50002, 'Solicitud no pendiente o inexistente', 1;

        SELECT @IdDetalle = MIN(IdDetalle) FROM DetalleSolicitudes WHERE IdSolicitud = @IdSolicitud;
        WHILE @IdDetalle IS NOT NULL
        BEGIN
            SELECT @IdAlimento = IdAlimento, @Pendiente = Cantidad FROM DetalleSolicitudes WHERE IdDetalle = @IdDetalle;
            WHILE @Pendiente > 0
            BEGIN
                SET @IdLote = NULL;
                SET @Surtido = NULL;
                SELECT TOP (1) @IdLote = IdLote FROM Lotes WITH (UPDLOCK, HOLDLOCK)
                WHERE IdAlimento = @IdAlimento AND Existencia > 0 AND Caducidad >= CAST(@Fecha AS DATE)
                ORDER BY Caducidad ASC, IdLote ASC;

                IF @IdLote IS NULL THROW 50003, 'Sin existencia suficiente', 1;

                SELECT @Surtido = CASE WHEN Existencia < @Pendiente THEN Existencia ELSE @Pendiente END FROM Lotes WHERE IdLote = @IdLote;
                SELECT @IdSalida = ISNULL(MAX(IdSalida), 0) + 1
                FROM SalidasLote WITH (UPDLOCK, HOLDLOCK);

                INSERT INTO SalidasLote VALUES (@IdSalida, @IdDetalle, @IdLote, @Surtido, @Fecha);
                UPDATE Lotes SET Existencia = Existencia - @Surtido WHERE IdLote = @IdLote;
                SET @Pendiente = @Pendiente - @Surtido;
            END;
            SELECT @IdDetalle = MIN(IdDetalle) FROM DetalleSolicitudes WHERE IdSolicitud = @IdSolicitud AND IdDetalle > @IdDetalle;
        END;

        UPDATE Solicitudes SET Estado = 'Confirmada' WHERE IdSolicitud = @IdSolicitud;
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        INSERT INTO ErroresLog (Numero, Mensaje, Procedimiento)
        VALUES (ERROR_NUMBER(), N'Error controlado; detalle omitido para proteger datos sensibles.', ERROR_PROCEDURE());
        THROW;
    END CATCH;
END;
GO

CREATE OR ALTER PROCEDURE Sp_ConsultarOrigenSalida @IdSalida INT AS
BEGIN
    SET NOCOUNT ON;
    SELECT S.IdSalida, S.Cantidad, S.Fecha, L.IdLote, L.Recepcion, L.Caducidad, D.IdDonante, D.Nombre AS Donante, D.Correo
    FROM SalidasLote S
    JOIN Lotes L ON S.IdLote = L.IdLote
    JOIN Donantes D ON L.IdDonante = D.IdDonante
    WHERE S.IdSalida = @IdSalida;
END;
GO

-- CIFRADO
CREATE MASTER KEY ENCRYPTION BY PASSWORD = '$(MasterKeyPassword)';
CREATE CERTIFICATE Cert_Banco WITH SUBJECT = 'Certificado para cifrar datos sensibles';
CREATE SYMMETRIC KEY Llave_Banco WITH ALGORITHM = AES_256 ENCRYPTION BY CERTIFICATE Cert_Banco;

-- ROLES Y PERMISOS
CREATE ROLE Administrador; CREATE ROLE Almacenista; CREATE ROLE Representante;
CREATE USER UsuarioAdministrador WITHOUT LOGIN; CREATE USER UsuarioAlmacenista WITHOUT LOGIN;
CREATE USER UsuarioRepresentante WITHOUT LOGIN; CREATE USER UsuarioSinPermiso WITHOUT LOGIN;
ALTER ROLE Administrador ADD MEMBER UsuarioAdministrador;
ALTER ROLE Almacenista ADD MEMBER UsuarioAlmacenista;
ALTER ROLE Representante ADD MEMBER UsuarioRepresentante;

GRANT SELECT, INSERT, UPDATE, DELETE ON Donantes TO Administrador;
GRANT SELECT, INSERT, UPDATE, DELETE ON Alimentos TO Administrador;
GRANT SELECT, INSERT, UPDATE, DELETE ON Organizaciones TO Administrador;
GRANT SELECT ON Lotes TO Administrador;
GRANT SELECT ON Solicitudes TO Administrador;
GRANT SELECT ON DetalleSolicitudes TO Administrador;
GRANT SELECT ON SalidasLote TO Administrador;
GRANT CONTROL ON CERTIFICATE::Cert_Banco TO Administrador;
GRANT CONTROL ON SYMMETRIC KEY::Llave_Banco TO Administrador;
ALTER ROLE db_securityadmin ADD MEMBER Administrador;

GRANT EXECUTE ON Sp_RecibirLote TO Administrador;
GRANT EXECUTE ON Sp_RegistrarSolicitud TO Administrador;
GRANT EXECUTE ON Sp_SurtirSolicitud TO Administrador;
GRANT EXECUTE ON Sp_ConsultarOrigenSalida TO Administrador;

GRANT EXECUTE ON Sp_RecibirLote TO Almacenista;
GRANT EXECUTE ON Sp_SurtirSolicitud TO Almacenista;
GRANT EXECUTE ON Sp_ConsultarOrigenSalida TO Almacenista;

GRANT EXECUTE ON Sp_RegistrarSolicitud TO Representante;
GRANT SELECT ON Solicitudes TO Representante;
GRANT SELECT ON DetalleSolicitudes TO Representante;
GO

-- DATOS DE PRUEBA
OPEN SYMMETRIC KEY Llave_Banco DECRYPTION BY CERTIFICATE Cert_Banco;
INSERT INTO Donantes VALUES
(1, N'Granja San Jose', 'contacto@granjasanjose.mx', EncryptByKey(Key_GUID('Llave_Banco'), 'GSJ010101AB1')),
(2, N'Panaderia La Espiga', 'ventas@laespiga.mx', EncryptByKey(Key_GUID('Llave_Banco'), 'PLE020202CD2'));
INSERT INTO Organizaciones VALUES
(1, N'Casa Hogar Esperanza', N'Norte', EncryptByKey(Key_GUID('Llave_Banco'), 'DOC-CHE-001')),
(2, N'Comedor Comunitario Luz', N'Sur', EncryptByKey(Key_GUID('Llave_Banco'), 'DOC-CCL-002')),
(3, N'Asilo San Rafael', N'Norte', EncryptByKey(Key_GUID('Llave_Banco'), 'DOC-ASR-003'));
CLOSE SYMMETRIC KEY Llave_Banco;

INSERT INTO Alimentos VALUES (1, N'Arroz', 'kg'), (2, N'Frijol', 'kg');

EXEC Sp_RecibirLote 1, 1, 1, '2025-11-10', '2027-01-31', 4;
EXEC Sp_RecibirLote 2, 2, 1, '2026-01-20', '2027-03-31', 5;
EXEC Sp_RecibirLote 3, 1, 1, '2025-12-05', '2026-03-31', 10;
EXEC Sp_RecibirLote 4, 2, 2, '2026-02-01', '2027-05-31', 20;

-- CASO DE ACEPTACION
EXEC Sp_RegistrarSolicitud 1, 1, '2026-02-10', 1, 1, 7;
EXEC Sp_SurtirSolicitud 1;

-- FRAGMENTACION HORIZONTAL DE LOTES
CREATE TABLE Lotes2025 (IdLote INT PRIMARY KEY, IdDonante INT, IdAlimento INT, Recepcion DATE NOT NULL CHECK (Recepcion < '2026-01-01'), Caducidad DATE, Existencia INT);
CREATE TABLE Lotes2026 (IdLote INT PRIMARY KEY, IdDonante INT, IdAlimento INT, Recepcion DATE NOT NULL CHECK (Recepcion >= '2026-01-01' AND Recepcion < '2027-01-01'), Caducidad DATE, Existencia INT);
INSERT INTO Lotes2025 SELECT * FROM Lotes WHERE Recepcion < '2026-01-01';
INSERT INTO Lotes2026 SELECT * FROM Lotes WHERE Recepcion >= '2026-01-01' AND Recepcion < '2027-01-01';

-- PIVOT
SELECT * FROM (
    SELECT O.Zona, MONTH(S.Fecha) AS Mes, S.IdSolicitud
    FROM Solicitudes S JOIN Organizaciones O ON S.IdOrganizacion = O.IdOrganizacion
    WHERE S.Estado = 'Confirmada'
) F PIVOT (COUNT(IdSolicitud) FOR Mes IN ([1],[2],[3],[4],[5],[6],[7],[8],[9],[10],[11],[12])) P;

-- CASE
SELECT IdLote, Caducidad, Existencia, CASE WHEN Caducidad < CAST(GETDATE() AS DATE) THEN 'Vencido' ELSE 'Vigente' END AS Vigencia FROM Lotes;

-- JOIN
SELECT S.IdSalida, S.Cantidad, L.IdLote, D.Nombre AS Donante
FROM SalidasLote S JOIN Lotes L ON S.IdLote = L.IdLote JOIN Donantes D ON L.IdDonante = D.IdDonante;

-- DENSE_RANK
SELECT DENSE_RANK() OVER (ORDER BY COUNT(S.IdSolicitud) DESC) AS Posicion, O.Nombre, COUNT(S.IdSolicitud) AS Total
FROM Organizaciones O JOIN Solicitudes S ON O.IdOrganizacion = S.IdOrganizacion
WHERE S.Estado = 'Confirmada' GROUP BY O.IdOrganizacion, O.Nombre;

-- INDEX
SET STATISTICS TIME ON; SET STATISTICS IO ON;
SELECT IdDonante, Correo FROM Donantes WHERE Correo = 'ventas@laespiga.mx';
CREATE INDEX Donantes_Correo ON Donantes(Correo);
CREATE INDEX Lotes_IdAlimento_Caducidad ON Lotes(IdAlimento, Caducidad);
SELECT IdDonante, Correo FROM Donantes WHERE Correo = 'ventas@laespiga.mx';
SET STATISTICS TIME OFF; SET STATISTICS IO OFF;

-- ACCESO AUTORIZADO
EXECUTE AS USER = 'UsuarioAdministrador';
OPEN SYMMETRIC KEY Llave_Banco DECRYPTION BY CERTIFICATE Cert_Banco;
SELECT IdDonante, Nombre, CONVERT(VARCHAR(50), DecryptByKey(IdentificadorFiscal)) AS IdentificadorFiscal FROM Donantes;
SELECT IdOrganizacion, Nombre, CONVERT(VARCHAR(50), DecryptByKey(Documento)) AS Documento FROM Organizaciones;
CLOSE SYMMETRIC KEY Llave_Banco;
REVERT;

SELECT * FROM Alimentos