USE PROYECTO_FINAL;
GO
SET NOCOUNT ON;

DECLARE @TotalSurtido INT;
DECLARE @CantidadSalidas INT;
DECLARE @Estado VARCHAR(20);

SELECT @Estado = Estado
FROM dbo.Solicitudes
WHERE IdSolicitud = 1;

SELECT
    @TotalSurtido = COALESCE(SUM(sl.Cantidad), 0),
    @CantidadSalidas = COUNT(sl.IdSalida)
FROM dbo.SalidasLote sl
JOIN dbo.DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
WHERE ds.IdSolicitud = 1;

IF @Estado <> 'Confirmada'
    THROW 51001, 'El caso de aceptación no quedó confirmado.', 1;

IF @TotalSurtido <> 7 OR @CantidadSalidas <> 2
    THROW 51002, 'El caso de aceptación no generó dos salidas por un total de siete unidades.', 1;

IF NOT EXISTS (
    SELECT 1
    FROM dbo.SalidasLote sl
    JOIN dbo.DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
    WHERE ds.IdSolicitud = 1 AND sl.IdLote = 1 AND sl.Cantidad = 4
)
OR NOT EXISTS (
    SELECT 1
    FROM dbo.SalidasLote sl
    JOIN dbo.DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
    WHERE ds.IdSolicitud = 1 AND sl.IdLote = 2 AND sl.Cantidad = 3
)
    THROW 51003, 'El surtido no respetó la prioridad FEFO del caso de aceptación.', 1;

IF (SELECT Existencia FROM dbo.Lotes WHERE IdLote = 1) <> 0
OR (SELECT Existencia FROM dbo.Lotes WHERE IdLote = 2) <> 2
    THROW 51004, 'Las existencias finales de los lotes no son las esperadas.', 1;

DECLARE @IdentificadorFiscal VARCHAR(50);

EXECUTE AS USER = 'UsuarioAdministrador';
OPEN SYMMETRIC KEY Llave_Banco DECRYPTION BY CERTIFICATE Cert_Banco;
SELECT @IdentificadorFiscal =
    CONVERT(VARCHAR(50), DecryptByKey(IdentificadorFiscal))
FROM dbo.Donantes
WHERE IdDonante = 1;
CLOSE SYMMETRIC KEY Llave_Banco;
REVERT;

IF @IdentificadorFiscal <> 'GSJ010101AB1'
    THROW 51005, 'La verificación del cifrado AES-256 no fue satisfactoria.', 1;

PRINT 'OK: surtido FEFO y descuento de inventario verificados.';
PRINT 'OK: lectura autorizada del dato cifrado verificada; el valor no se muestra.';

SELECT IdLote, Existencia
FROM dbo.Lotes
WHERE IdLote IN (1, 2)
ORDER BY IdLote;

SELECT sl.IdLote, sl.Cantidad
FROM dbo.SalidasLote sl
JOIN dbo.DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
WHERE ds.IdSolicitud = 1
ORDER BY sl.IdLote;
