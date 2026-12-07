"""Exportación a Excel (.xlsx, con openpyxl): horas de cada trabajador en una semana (lunes a domingo).
Los datos salen de pagos.horas_semana; aquí solo se arma el archivo.

Las horas se escriben como duraciones de Excel (fracción de día con formato [h]:mm): se ven como 8:30 y
se pueden sumar; [h] permite totales de más de 24 horas (ej. 42:00)."""
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import db, pagos

_DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
_MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
FORMATO_HORAS = "[h]:mm"
_TITULO = Font(bold=True, size=14)
_NEGRITA = Font(bold=True)
_ENCABEZADO = PatternFill("solid", fgColor="D9E1F2")
_AVISO = PatternFill("solid", fgColor="FFCDD2")          # rojo claro: no trabajó todas sus horas
_TEXTO_AVISO = Font(color="9C0006")
_BORDE = Border(*(Side(style="thin", color="BFBFBF"),) * 4)


def _fecha_corta(d: date) -> str:
    return f"{d.day} {_MESES_CORTOS[d.month - 1]}"


def etiqueta_dia(d: date) -> str:
    """2026-11-30 -> 'Lun 30 nov'"""
    return f"{_DIAS[d.weekday()]} {_fecha_corta(d)}"


def etiqueta_semana(dia: date) -> str:
    """Semana (lunes a domingo) que contiene 'dia': 'Lun 30 nov al Dom 6 dic 2026'"""
    lunes = lunes_de(dia)
    domingo = lunes + timedelta(days=6)
    return f"{etiqueta_dia(lunes)} al {etiqueta_dia(domingo)} {domingo.year}"


def duracion(horas: float) -> float:
    """Horas -> valor de Excel (fracción de día), redondeado al minuto para que 8:30 no se vea 8:29."""
    return round(horas * 60) / (24 * 60)


def lunes_de(dia: date) -> date:
    return dia - timedelta(days=dia.weekday())


def nombre_archivo(dia: date | None = None) -> str:
    """Nombre sugerido con la fecha del lunes de la semana: Horas_semana_2026-11-30.xlsx"""
    return f"Horas_semana_{lunes_de(dia or date.today()).isoformat()}.xlsx"


def exportar_horas_semana(conn, ruta, dia=None, ahora=None) -> Path:
    """Crea el Excel de la semana que contiene 'dia' (por defecto hoy) en 'ruta' y la devuelve.
    ValueError si no se puede guardar (p. ej. el archivo está abierto en Excel)."""
    ahora = ahora or datetime.now()
    dia = dia or ahora.date()
    datos = pagos.horas_semana(conn, dia)
    dias, filas = datos["dias"], datos["filas"]
    wb = Workbook()
    ws = wb.active
    ws.title = f"Semana {dias[0]:%Y-%m-%d}"

    ws["A1"] = f"Horas de la semana: {etiqueta_semana(dias[0])}"
    ws["A1"].font = _TITULO
    ws["A2"] = (f"Generado el {ahora:%Y-%m-%d %H:%M} · Mínimo semanal: {db.HORAS_SEMANA}:00 h · "
                "Cada turno cuenta en su día de entrada; los turnos abiertos todavía no se incluyen.")

    encabezados = ["ID", "Trabajador"] + [etiqueta_dia(d) for d in dias] + ["Total semana", "Observación"]
    fila_enc = 4
    for col, texto in enumerate(encabezados, start=1):
        c = ws.cell(row=fila_enc, column=col, value=texto)
        c.font, c.fill, c.border = _NEGRITA, _ENCABEZADO, _BORDE
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    col_total = 3 + len(dias)
    for n, f in enumerate(filas, start=fila_enc + 1):
        valores = [f["codigo"], f["trabajador"], *map(duracion, f["horas"]), duracion(f["total"]), f["observacion"]]
        for col, v in enumerate(valores, start=1):
            c = ws.cell(row=n, column=col, value=v)
            c.border = _BORDE
            if 3 <= col <= col_total:
                c.number_format = FORMATO_HORAS
                c.alignment = Alignment(horizontal="right")
            if f["observacion"]:
                c.fill, c.font = _AVISO, _TEXTO_AVISO
        ws.cell(row=n, column=col_total).font = Font(bold=True, color="9C0006" if f["observacion"] else "000000")

    fila_tot = fila_enc + len(filas) + 1                      # totales por día y de la semana
    ws.cell(row=fila_tot, column=2, value="Total").font = _NEGRITA
    for i in range(len(dias) + 1):
        horas = sum((f["horas"][i] if i < len(dias) else f["total"]) for f in filas)
        c = ws.cell(row=fila_tot, column=3 + i, value=duracion(horas))
        c.number_format, c.font, c.border, c.fill = FORMATO_HORAS, _NEGRITA, _BORDE, _ENCABEZADO

    for col, ancho in enumerate([8, 26] + [11] * len(dias) + [13, 30], start=1):
        ws.column_dimensions[get_column_letter(col)].width = ancho
    ws.row_dimensions[fila_enc].height = 30
    ws.freeze_panes = ws.cell(row=fila_enc + 1, column=3)          # ID y trabajador fijos al desplazarse

    ruta = Path(ruta)
    try:
        wb.save(ruta)
    except PermissionError as e:
        raise ValueError(f"No se pudo guardar '{ruta.name}': ¿está abierto en Excel? Ciérrelo e intente "
                         "de nuevo.") from e
    except OSError as e:
        raise ValueError(f"No se pudo guardar el archivo: {e}") from e
    return ruta
