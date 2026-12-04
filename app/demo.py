"""Base de DEMOSTRACIÓN para probar la app sin tocar los datos reales.

Crea ~/TurnoEmpleados/demo.db con trabajadores de ejemplo, 3 meses cerrados (Turnos Mensuales con y sin
observación), turnos del mes actual (con un día corto en amarillo y un día partido que no lo es), un turno
abierto y un turno olvidado (en rojo).
No crea administrador (no se guardan credenciales en el código): al entrar a *Admin* la app pide crear uno.

    python -m app.demo          # (re)crea la base de demostración
    python main.py --demo       # abre la app con ella (la crea si no existe)
"""
from datetime import date, datetime, timedelta
from pathlib import Path

from . import pagos
from .db import RUTA_DATOS, conectar

RUTA_DEMO = RUTA_DATOS.parent / "demo.db"

# (nombre, cédula, cargo, horas en cada uno de los 3 meses cerrados, del más antiguo al más reciente)
TRABAJADORES = [
    ("Ana", "1001", "Operaria", (210, 210, 200)),
    ("Carlos", "1002", "Operario", (210, 200, 210)),
    ("Sophie", "1003", "Supervisora", (210, 210, 210)),
    ("Diego", "1004", "Bodega", (180, 210, 195)),
    ("Laura", "1005", "Empaque", (210, 205, 210)),
]


def _mes_anterior(d: date, n: int) -> date:
    """Primer día del mes n meses antes del mes de d."""
    m = d.year * 12 + d.month - 1 - n
    return date(m // 12, m % 12 + 1, 1)


def _repartir(conn, emp, primer_dia, horas, hasta=None):
    """Turnos de hasta 10 h desde las 08:00, de lunes a sábado, hasta completar 'horas' (o llegar a 'hasta')."""
    dia = primer_dia
    while horas > 0 and dia.month == primer_dia.month and (hasta is None or dia < hasta):
        if dia.weekday() != 6:                          # domingo libre
            h = min(10, horas)
            pagos.registrar_pago(conn, dia, emp, "08:00", f"{8 + h:02d}:00")
            horas -= h
        dia += timedelta(days=1)


def crear_demo(ruta=RUTA_DEMO, hoy=None, ahora=None):
    """(Re)crea la base de demostración y devuelve su ruta. Nunca toca la base real."""
    ruta = Path(ruta)
    if ruta.resolve() == RUTA_DATOS.resolve():
        raise ValueError("La demostración no puede escribir en la base real.")
    ahora = (ahora or datetime.now()).replace(second=0, microsecond=0)
    hoy = hoy or ahora.date()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if ruta.exists():
        ruta.unlink()
    conn = conectar(ruta)
    try:
        ids = [pagos.guardar_empleado(conn, n, 0, cargo, ced) for n, ced, cargo, _ in TRABAJADORES]
        meses = [_mes_anterior(hoy, n) for n in (3, 2, 1)]          # p. ej. agosto, septiembre, octubre
        for k, primer_dia in enumerate(meses):
            for emp, (*_, horas) in zip(ids, TRABAJADORES):
                _repartir(conn, emp, primer_dia, horas[k])
            pagos.cerrar_mes(conn, primer_dia.strftime("%Y-%m"), hoy)
        # mes actual: 8 h por día hasta ayer (sin domingos) para todos menos el último
        inicio_mes = hoy.replace(day=1)
        for emp in ids[:-1]:
            _repartir(conn, emp, inicio_mes, 8 * 31, hasta=hoy)
        # jornada corta (amarillo): el último día de Diego solo 4 h.
        # Día partido (sin amarillo): el último día de Sophie 08-12 y 13-17 = 8 h.
        for emp, partido in ((ids[3], False), (ids[2], True)):
            ultimo = pagos.listar_pagos(conn, empleado_id=emp)
            if ultimo:
                p = ultimo[-1]
                pagos.editar_pago(conn, p["id"], p["fecha"], emp, "08:00", "12:00")
                if partido:
                    pagos.registrar_pago(conn, p["fecha"], emp, "13:00", "17:00")
        # turno olvidado (se cerró solo a las 12 h -> fila roja) y un turno abierto ahora mismo
        olvidado = ids[-1]
        entrada = datetime.combine(hoy - timedelta(days=1), datetime.min.time()).replace(hour=6)
        if entrada.month == hoy.month:
            pagos.iniciar_turno(conn, olvidado, entrada)
            pagos.cerrar_turnos_vencidos(conn, entrada + timedelta(hours=13))
        pagos.iniciar_turno(conn, ids[0], ahora - timedelta(hours=2))   # Ana está trabajando ahora
    finally:
        conn.close()
    return ruta


if __name__ == "__main__":
    print(f"Base de demostración creada en {crear_demo()}")
