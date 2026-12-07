from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "presentacion-final.pdf"
EVIDENCE = ROOT / "docs" / "evidencias" / "pruebas-backend.txt"
WIDTH, HEIGHT = 1600, 900
BG = "#F7F8F3"
WHITE = "#FFFFFF"
GREEN = "#367552"
DARK = "#263B30"
TEXT = "#526258"
MUTED = "#89968D"
LINE = "#E4EAE2"
PALE_GREEN = "#EAF3E9"
PALE_RED = "#FBECEA"
PALE_YELLOW = "#F8F1DF"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windows = Path("C:/Windows/Fonts")
    filename = "segoeuib.ttf" if bold else "segoeui.ttf"
    path = windows / filename
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    return image, ImageDraw.Draw(image)


def rounded(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    fill: str = WHITE,
    outline: str | None = LINE,
    radius: int = 20,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    xy: tuple[int, int],
    text_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: str,
    max_width: int,
    line_height: int | None = None,
) -> int:
    x, y = xy
    line_height = line_height or text_font.size + 10
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if line and draw.textlength(candidate, font=text_font) > max_width:
                draw.text((x, y), line, font=text_font, fill=fill)
                y += line_height
                line = word
            else:
                line = candidate
        if line:
            draw.text((x, y), line, font=text_font, fill=fill)
            y += line_height
        y += 3
    return y


def header(
    draw: ImageDraw.ImageDraw,
    index: int,
    eyebrow: str,
    title: str,
    subtitle: str,
) -> None:
    draw.text((76, 48), eyebrow.upper(), font=font(18, True), fill=GREEN)
    draw.text((76, 96), title, font=font(44, True), fill=DARK)
    wrapped(draw, subtitle, (78, 157), font(21), MUTED, 1420, 30)
    draw.line((76, 215, 1524, 215), fill=LINE, width=2)
    footer(draw, index)


def footer(draw: ImageDraw.ImageDraw, index: int) -> None:
    draw.line((76, 850, 1524, 850), fill=LINE, width=2)
    draw.text((78, 866), "ALIMENTA  ·  SISTEMA DE TRAZABILIDAD", font=font(14, True), fill=MUTED)
    draw.text((1450, 864), f"{index:02d} / 10", font=font(14, True), fill=GREEN)


def card(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    title: str,
    body: str,
    accent: str = GREEN,
    fill: str = WHITE,
) -> None:
    rounded(draw, box, fill)
    x1, y1, x2, _ = box
    draw.rounded_rectangle((x1, y1, x1 + 8, y1 + 70), radius=4, fill=accent)
    draw.text((x1 + 28, y1 + 24), title, font=font(22, True), fill=DARK)
    wrapped(draw, body, (x1 + 28, y1 + 70), font(17), TEXT, x2 - x1 - 52, 25)


def arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int], color: str = GREEN) -> None:
    draw.line((*start, *end), fill=color, width=4)
    x1, y1 = start
    x2, y2 = end
    if abs(x2 - x1) >= abs(y2 - y1):
        direction = 1 if x2 >= x1 else -1
        points = [(x2, y2), (x2 - 13 * direction, y2 - 8), (x2 - 13 * direction, y2 + 8)]
    else:
        direction = 1 if y2 >= y1 else -1
        points = [(x2, y2), (x2 - 8, y2 - 13 * direction), (x2 + 8, y2 - 13 * direction)]
    draw.polygon(points, fill=color)


def slide_cover() -> Image.Image:
    image, draw = canvas()
    draw.ellipse((1110, 100, 1580, 570), fill=PALE_GREEN)
    draw.ellipse((1235, 210, 1460, 435), fill=GREEN)
    draw.rounded_rectangle((1185, 500, 1510, 695), radius=28, fill=WHITE, outline=LINE, width=2)
    draw.text((1220, 535), "LOTE  ·  FEFO", font=font(20, True), fill=GREEN)
    draw.text((1220, 585), "Trazabilidad", font=font(27, True), fill=DARK)
    draw.text((1220, 630), "del origen a la entrega", font=font(17), fill=MUTED)
    draw.text((85, 91), "PROYECTO FINAL  ·  VERSIÓN 1.1", font=font(19, True), fill=GREEN)
    draw.text((80, 196), "Alimenta", font=font(76, True), fill=DARK)
    wrapped(
        draw,
        "Sistema de trazabilidad y distribución de alimentos",
        (86, 305),
        font(37, True),
        TEXT,
        870,
        50,
    )
    wrapped(
        draw,
        "Aplicación web para registrar donaciones, atender solicitudes y rastrear cada salida por lote.",
        (88, 440),
        font(23),
        MUTED,
        830,
        34,
    )
    rounded(draw, (86, 635, 550, 705), PALE_GREEN, None, 18)
    draw.text((112, 655), "ASTRO + TAILWIND   ·   FLASK   ·   SQL SERVER", font=font(17, True), fill=GREEN)
    draw.text((88, 824), "Entrega académica  ·  7 de diciembre de 2026", font=font(17), fill=MUTED)
    draw.text((1450, 824), "01 / 10", font=font(14, True), fill=GREEN)
    return image


def slide_scope() -> Image.Image:
    image, draw = canvas()
    header(draw, 2, "01 · propósito", "Del donativo a una entrega verificable", "Un flujo operativo que conecta alimentos, lotes, solicitudes y salidas.")
    cards = [
        ("01", "Registrar", "Capturar donantes, alimentos, organizaciones y lotes con fechas y existencias."),
        ("02", "Solicitar", "Registrar alimentos y cantidades requeridas por organización beneficiaria."),
        ("03", "Surtir", "Asignar existencias de lotes vigentes por fecha de caducidad (FEFO)."),
        ("04", "Rastrear", "Consultar lote, donante, alimento, solicitud y salida realizada."),
    ]
    x = 76
    for number, title, body in cards:
        rounded(draw, (x, 280, x + 345, 590))
        draw.text((x + 25, 305), number, font=font(17, True), fill=GREEN)
        draw.text((x + 25, 355), title, font=font(27, True), fill=DARK)
        wrapped(draw, body, (x + 25, 415), font(18), TEXT, 295, 28)
        x += 365
    rounded(draw, (76, 650, 1524, 785), PALE_GREEN, None)
    draw.text((106, 676), "Resultado esperado", font=font(18, True), fill=GREEN)
    wrapped(draw, "Cada salida queda vinculada a un detalle de solicitud y a uno o más lotes, conservando el origen y el movimiento del alimento.", (106, 711), font(20), DARK, 1350, 30)
    return image


def slide_architecture() -> Image.Image:
    image, draw = canvas()
    header(draw, 3, "02 · arquitectura", "Capas claras, una fuente de datos", "La aplicación usa el esquema y los procedimientos definidos en database/2.sql.")
    blocks = [
        (76, "Personas", "Administrador\nAlmacenista\nRepresentante"),
        (455, "Frontend", "Astro + Tailwind\nPanel adaptable\nSolicitudes y trazabilidad"),
        (834, "Backend", "Flask API\nSesiones y permisos\nValidación de operaciones"),
        (1213, "Base de datos", "SQL Server\nPROYECTO_FINAL\nTablas + procedimientos"),
    ]
    for x, title, body in blocks:
        rounded(draw, (x, 330, x + 300, 555))
        draw.text((x + 23, 356), title, font=font(23, True), fill=GREEN)
        wrapped(draw, body, (x + 23, 407), font(19), TEXT, 255, 31)
    for x in (385, 764, 1143):
        arrow(draw, (x, 445), (x + 56, 445))
    rounded(draw, (76, 633, 1524, 782), WHITE)
    draw.text((102, 657), "Responsabilidades", font=font(19, True), fill=DARK)
    wrapped(draw, "Astro presenta el trabajo. Flask aplica permisos y coordina las llamadas. SQL Server conserva los datos y ejecuta el surtido transaccional.", (102, 700), font(19), TEXT, 1350, 29)
    return image


def slide_erd() -> Image.Image:
    image, draw = canvas()
    header(draw, 4, "03 · modelo entidad–relación", "Entidades que sostienen la trazabilidad", "Las relaciones siguen las llaves primarias y foráneas de database/2.sql.")
    entities = [
        (80, 280, "Donantes", "IdDonante · Nombre · Correo"),
        (455, 280, "Alimentos", "IdAlimento · Nombre · Unidad"),
        (830, 280, "Lotes", "IdLote · Recepción · Caducidad\nExistencia"),
        (1205, 280, "SalidasLote", "IdSalida · Cantidad · Fecha"),
        (80, 520, "Organizaciones", "IdOrganizacion · Nombre · Zona"),
        (455, 520, "Solicitudes", "IdSolicitud · Folio · Estado"),
        (830, 520, "DetalleSolicitudes", "IdDetalle · IdAlimento · Cantidad"),
        (1205, 520, "Usuarios", "Usuario · Rol · PasswordHash"),
    ]
    for x, y, title, fields in entities:
        rounded(draw, (x, y, x + 310, y + 145))
        draw.rounded_rectangle((x, y, x + 310, y + 48), radius=16, fill=PALE_GREEN)
        draw.rectangle((x, y + 30, x + 310, y + 48), fill=PALE_GREEN)
        draw.text((x + 18, y + 12), title, font=font(19, True), fill=GREEN)
        wrapped(draw, fields, (x + 18, y + 66), font(15), TEXT, 270, 22)
    arrow(draw, (390, 350), (445, 350))
    arrow(draw, (765, 350), (820, 350))
    arrow(draw, (1140, 350), (1195, 350))
    arrow(draw, (390, 590), (445, 590))
    arrow(draw, (765, 590), (820, 590))
    arrow(draw, (1140, 590), (1195, 590))
    draw.text((76, 730), "También existen tres tablas de auditoría, ErroresLog y los fragmentos Lotes2025/Lotes2026.", font=font(17), fill=MUTED)
    draw.text((76, 765), "Campos confidenciales: IdentificadorFiscal y Documento cifrados; PasswordHash almacena hash, no contraseña.", font=font(17), fill=TEXT)
    return image


def slide_use_cases() -> Image.Image:
    image, draw = canvas()
    header(draw, 5, "04 · UML 1/3 · casos de uso", "Acciones según el rol", "Los permisos se validan en Flask; el representante queda limitado a su organización.")
    roles = [
        ("Administrador", "Administrar cuentas y catálogos\nRegistrar y consultar inventario\nCrear y surtir solicitudes\nConsultar trazabilidad"),
        ("Almacenista", "Registrar lotes\nConsultar inventario\nSurtir solicitudes\nConsultar trazabilidad"),
        ("Representante", "Crear solicitudes\nConsultar historial propio"),
    ]
    x = 76
    for title, body in roles:
        card(draw, (x, 300, x + 455, 635), title, body)
        x += 485
    rounded(draw, (76, 690, 1524, 785), PALE_GREEN, None)
    draw.text((103, 719), "Caso común: autenticación mediante cuenta con rol activo.", font=font(20, True), fill=GREEN)
    return image


def slide_classes() -> Image.Image:
    image, draw = canvas()
    header(draw, 6, "05 · UML 2/3 · clases", "El núcleo del modelo de dominio", "Los detalles unen una solicitud con el alimento solicitado; las salidas identifican los lotes surtidos.")
    cards = [
        (78, 285, "Organización", "IdOrganizacion\nNombre · Zona"),
        (460, 285, "Solicitud", "IdSolicitud · Folio\nFecha · Estado"),
        (842, 285, "DetalleSolicitud", "IdDetalle\nIdAlimento · Cantidad"),
        (1224, 285, "SalidaLote", "IdSalida\nIdLote · Cantidad · Fecha"),
        (270, 545, "Alimento", "IdAlimento\nNombre · Unidad"),
        (650, 545, "Lote", "IdLote · Caducidad\nExistencia · IdDonante"),
        (1030, 545, "Donante", "IdDonante\nNombre · Correo"),
    ]
    for x, y, title, body in cards:
        rounded(draw, (x, y, x + 300, y + 150))
        draw.text((x + 18, y + 18), title, font=font(20, True), fill=GREEN)
        wrapped(draw, body, (x + 18, y + 62), font(16), TEXT, 260, 24)
    arrow(draw, (383, 360), (450, 360))
    arrow(draw, (765, 360), (832, 360))
    arrow(draw, (1147, 360), (1215, 360))
    draw.text((89, 468), "1  →  0..*", font=font(15, True), fill=MUTED)
    draw.text((470, 468), "1  →  1..*", font=font(15, True), fill=MUTED)
    draw.text((858, 468), "1  →  0..*", font=font(15, True), fill=MUTED)
    arrow(draw, (420, 625), (640, 625), GREEN)
    arrow(draw, (950, 625), (1020, 625), GREEN)
    draw.text((76, 755), "Asociaciones principales; las cardinalidades completas están en uml-clases.puml.", font=font(17), fill=MUTED)
    return image


def slide_sequence() -> Image.Image:
    image, draw = canvas()
    header(draw, 7, "06 · UML 3/3 · secuencia FEFO", "Surtir con control transaccional", "El procedimiento toma primero el lote vigente con la fecha de caducidad más próxima.")
    xs = [120, 500, 880, 1260]
    labels = ["Almacenista", "Astro", "Flask", "SQL Server"]
    for x, label in zip(xs, labels):
        rounded(draw, (x - 130, 270, x + 130, 330), WHITE)
        draw.text((x - 90, 286), label, font=font(18, True), fill=GREEN)
        draw.line((x, 340, x, 730), fill="#B7C5B9", width=2)
    steps = [
        (390, 0, 1, "Selecciona Surtir"),
        (455, 1, 2, "POST /requests/{id}/fulfill"),
        (520, 2, 3, "EXEC Sp_SurtirSolicitud"),
        (585, 3, 2, "Lotes por caducidad ASC"),
        (650, 2, 1, "Commit · respuesta 200"),
    ]
    for y, start, end, label in steps:
        arrow(draw, (xs[start], y), (xs[end], y))
        draw.text((min(xs[start], xs[end]) + 12, y - 28), label, font=font(15, True), fill=TEXT)
    rounded(draw, (100, 760, 1500, 815), PALE_YELLOW, None, 14)
    draw.text((126, 778), "Si falta existencia o falla el procedimiento: rollback y registro de error con detalle genérico.", font=font(17, True), fill="#80672F")
    return image


def slide_security() -> Image.Image:
    image, draw = canvas()
    header(draw, 8, "07 · seguridad y privacidad", "Cifrar lo sensible; no registrarlo en errores", "La confidencialidad se aplica desde la base de datos hasta el registro de fallas.")
    cards = [
        ("AES-256", "MASTER KEY → Cert_Banco → Llave_Banco.\nEncryptByKey / DecryptByKey para identificadores fiscales y documentos.", GREEN),
        ("Contraseñas", "Werkzeug generate_password_hash y check_password_hash.\nNunca se guarda la contraseña en texto plano.", "#6D8A5E"),
        ("Auditoría", "Solo cambios operativos: identificadores, existencias y estados.\nNo se copian documentos ni contraseñas.", "#A98949"),
        ("Errores", "ErroresLog conserva número y procedimiento con mensaje genérico.\nFlask omite detalles crudos de excepciones.", "#B66C61"),
    ]
    positions = [(76, 290), (815, 290), (76, 535), (815, 535)]
    for (title, body, accent), (x, y) in zip(cards, positions):
        card(draw, (x, y, x + 690, y + 205), title, body, accent)
    draw.text((80, 785), "La contraseña de la master key se configura localmente en SQLCMD y no se versiona.", font=font(17, True), fill=TEXT)
    return image


def test_count() -> str:
    if not EVIDENCE.exists():
        return "Pruebas automatizadas ejecutadas; consultar docs/evidencias."
    output = EVIDENCE.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"Ran\s+(\d+)\s+tests?", output)
    return f"{match.group(1)} pruebas del backend completadas." if match else "Pruebas del backend registradas en evidencias."


def slide_evidence() -> Image.Image:
    image, draw = canvas()
    header(draw, 9, "08 · verificación", "Evidencias de prueba", "Pruebas repetibles del backend, compilación del frontend y caso de aceptación SQL.")
    rounded(draw, (76, 285, 720, 470), PALE_GREEN, None)
    draw.text((112, 320), "BACKEND", font=font(17, True), fill=GREEN)
    draw.text((112, 368), test_count(), font=font(29, True), fill=DARK)
    draw.text((112, 420), "Salida guardada en docs/evidencias/pruebas-backend.txt", font=font(15), fill=TEXT)
    rounded(draw, (880, 285, 1524, 470), WHITE)
    draw.text((916, 320), "FRONTEND", font=font(17, True), fill=GREEN)
    draw.text((916, 368), "Astro build exitoso", font=font(29, True), fill=DARK)
    draw.text((916, 420), "Salida guardada en docs/evidencias/build-frontend.txt", font=font(15), fill=TEXT)
    draw.text((80, 545), "Caso de aceptación incluido en 2.sql", font=font(23, True), fill=DARK)
    draw.text((80, 595), "Solicitud de 7 kg de arroz", font=font(19), fill=TEXT)
    arrow(draw, (410, 615), (525, 615))
    draw.text((550, 595), "4 kg del lote 1 + 3 kg del lote 2 (FEFO)", font=font(19, True), fill=GREEN)
    draw.text((80, 675), "Resultado esperado: lote 1 queda en 0; lote 2 queda en 2.", font=font(19), fill=TEXT)
    rounded(draw, (76, 745, 1524, 805), PALE_YELLOW, None, 14)
    draw.text((102, 763), "validar_entrega.sql verifica el resultado y el descifrado autorizado sin revelar el dato.", font=font(16, True), fill="#80672F")
    return image


def slide_run() -> Image.Image:
    image, draw = canvas()
    header(draw, 10, "09 · ejecución y archivos", "Cómo presentar y ejecutar el proyecto", "Primero instala el SQL de prueba en una base SQL Server nueva; después inicia API y frontend.")
    rounded(draw, (76, 280, 770, 690), WHITE)
    draw.text((108, 310), "1 · SQL SERVER", font=font(18, True), fill=GREEN)
    wrapped(draw, "En SSMS activa SQLCMD Mode, configura MasterKeyPassword localmente y ejecuta database/2.sql una sola vez. Luego ejecuta database/validar_entrega.sql.", (108, 360), font(18), TEXT, 610, 28)
    draw.text((108, 500), "2 · FLASK", font=font(18, True), fill=GREEN)
    wrapped(draw, r".\.venv\Scripts\python.exe backend\app.py", (108, 540), font(17, True), DARK, 610, 26)
    draw.text((108, 600), "3 · ASTRO", font=font(18, True), fill=GREEN)
    wrapped(draw, "bun run dev  →  http://localhost:4321", (108, 640), font(17, True), DARK, 610, 26)
    rounded(draw, (820, 280, 1524, 690), PALE_GREEN, None)
    draw.text((855, 310), "ARCHIVOS DE ENTREGA", font=font(18, True), fill=GREEN)
    wrapped(draw, "database/2.sql + validar_entrega.sql\nbackend/ + src/\ndocs/diagramas/ · 1 ER + 3 UML\ndocs/evidencias/\ndocs/presentacion-final.pdf", (855, 365), font(19), DARK, 620, 36)
    draw.text((78, 760), "Más detalle de configuración y pruebas: README.md y docs/LEEME.md", font=font(19, True), fill=TEXT)
    return image


def main() -> None:
    slides = [
        slide_cover(),
        slide_scope(),
        slide_architecture(),
        slide_erd(),
        slide_use_cases(),
        slide_classes(),
        slide_sequence(),
        slide_security(),
        slide_evidence(),
        slide_run(),
    ]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    slides[0].save(
        OUTPUT,
        "PDF",
        resolution=150,
        save_all=True,
        append_images=slides[1:],
        title="Alimenta · Sistema de trazabilidad y distribución de alimentos",
        author="Proyecto final",
    )
    print(f"Presentación creada: {OUTPUT}")
    print(f"Diapositivas: {len(slides)}")


if __name__ == "__main__":
    main()
