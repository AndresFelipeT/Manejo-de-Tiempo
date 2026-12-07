"""Empleados y turnos (guardados en la tabla `pago`), turnos abiertos y Turnos Mensuales (cierre de mes).
Los cálculos de pago (valor hora, recargos, pago día) siguen aquí aunque la pantalla ya no los muestra."""
import sqlite3
from datetime import date, datetime, timedelta

from . import db
from .db import HORAS_MES


def valor_hora(salario: float) -> float:
    return salario / HORAS_MES


def calcular_pago_dia(vh, horas, horas_extras, factor_recargo, bonificaciones=0, auxilio=0, deducciones=0):
    """Misma fórmula que la columna 'Pago Dia' del Excel."""
    return (vh * horas + factor_recargo * vh * horas_extras
            + bonificaciones + auxilio - deducciones)


# ---------- Empleados ----------
def listar_empleados(conn, solo_activos=True):
    sql = "SELECT *, salario / ? AS valor_hora FROM empleado"
    if solo_activos:
        sql += " WHERE activo = 1"
    return conn.execute(sql + " ORDER BY nombre", (HORAS_MES,)).fetchall()


def siguiente_codigo(conn) -> str:
    """ID sugerido para un trabajador nuevo (001, 002...)."""
    return db.siguiente_codigo(conn)


def guardar_empleado(conn, nombre, salario, cargo="", cedula=None, id=None, codigo=None):
    """codigo = ID interno. Vacío: se asigna el siguiente (nuevo) o se conserva el actual (edición)."""
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("El nombre del trabajador es obligatorio.")
    if salario < 0:
        raise ValueError("El salario no puede ser negativo.")
    cedula = (cedula or "").strip() or None
    codigo = (codigo or "").strip().upper() or None
    try:
        if id is None:
            cur = conn.execute(
                "INSERT INTO empleado(codigo, cedula, nombre, salario, cargo) VALUES (?,?,?,?,?)",
                (codigo or siguiente_codigo(conn), cedula, nombre, salario, cargo.strip()))
            id = cur.lastrowid
        else:
            conn.execute(
                """UPDATE empleado SET codigo=COALESCE(?, codigo), cedula=?, nombre=?, salario=?, cargo=?,
                   activo=1 WHERE id=?""",
                (codigo, cedula, nombre, salario, cargo.strip(), id))
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        raise ValueError("Ya existe un trabajador con ese ID, nombre o cédula.") from e
    return id


def eliminar_empleado(conn, id):
    """Borra si no tiene historial (turnos o Turnos Mensuales); si lo tiene, lo desactiva para conservarlo."""
    tiene = conn.execute("""SELECT 1 FROM pago WHERE empleado_id=?
                            UNION ALL SELECT 1 FROM cierre_horas WHERE empleado_id=? LIMIT 1""",
                         (id, id)).fetchone()
    conn.execute("DELETE FROM turno_abierto WHERE empleado_id=?", (id,))   # un inactivo no puede cerrarlo
    if tiene:
        conn.execute("UPDATE empleado SET activo=0 WHERE id=?", (id,))
    else:
        conn.execute("DELETE FROM empleado WHERE id=?", (id,))
    conn.commit()


# ---------- Recargos ----------
def listar_recargos(conn):
    return conn.execute(
        "SELECT id, nombre, porcentaje, 1 + porcentaje AS numerico FROM recargo ORDER BY id").fetchall()


def guardar_recargo(conn, nombre, porcentaje, id=None):
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("El nombre del recargo es obligatorio.")
    try:
        if id is None:
            id = conn.execute("INSERT INTO recargo(nombre, porcentaje) VALUES (?,?)",
                              (nombre, porcentaje)).lastrowid
        else:
            conn.execute("UPDATE recargo SET nombre=?, porcentaje=? WHERE id=?", (nombre, porcentaje, id))
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        raise ValueError("Ya existe un recargo con ese nombre.") from e
    return id


# ---------- Pagos diarios ----------
def _fecha_iso(f):
    if isinstance(f, date):
        return f.isoformat()
    return date.fromisoformat(str(f)).isoformat()  # ValueError si es inválida


def _hora(txt, etiqueta):
    """'7:5' / '07:05' -> '07:05'. ValueError si no es una hora válida."""
    try:
        h, m = (int(x) for x in str(txt).strip().split(":"))
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError
    except ValueError:
        raise ValueError(f"{etiqueta} inválida (use HH:MM).") from None
    return f"{h:02d}:{m:02d}"


def horas_trabajadas(hora_entrada, hora_salida) -> float:
    """Horas entre entrada y salida (HH:MM). Si la salida es menor, el turno cruza la medianoche."""
    e = _hora(hora_entrada, "Hora de entrada")
    s = _hora(hora_salida, "Hora de salida")
    if e == s:
        raise ValueError("La hora de salida debe ser distinta de la hora de entrada.")
    minutos = lambda t: int(t[:2]) * 60 + int(t[3:])
    return ((minutos(s) - minutos(e)) % (24 * 60)) / 60


HORAS_MAXIMAS_TURNO = 12          # ningún pago puede pasar de 12:00 horas trabajadas
OBS_OLVIDO = "Olvidó cerrar el turno"               # avisos: la fila queda en rojo (cierre_automatico=1)
OBS_12_HORAS = "Turno de 12 horas"
OBS_CERRADO_ADMIN = "Turno cerrado por el administrador"


def _con_aviso(aviso, observaciones):
    """'Turno de 12 horas' + lo que escribió el administrador (si escribió algo)."""
    observaciones = (observaciones or "").strip()
    return aviso if not observaciones or observaciones.startswith(aviso) else f"{aviso} · {observaciones}"


def _intervalo(fecha, hora_entrada, horas):
    """(inicio, fin) reales de un turno: la salida puede caer al día siguiente."""
    inicio = datetime.combine(date.fromisoformat(fecha), datetime.strptime(hora_entrada, "%H:%M").time())
    return inicio, inicio + timedelta(hours=horas)


def _validar_sin_cruce(conn, empleado_id, inicio, fin, excluir_id=None):
    """Un trabajador no puede tener dos turnos que compartan tiempo (pegados sí: 08-12 y 12-16).
    Compara con sus turnos registrados (de cualquier mes) y con su turno abierto, que puede durar desde la
    entrada hasta el cierre automático (entrada + 12:00)."""
    desde = (inicio.date() - timedelta(days=1)).isoformat()   # los turnos duran máx. 12 h:
    hasta = (fin.date() + timedelta(days=1)).isoformat()      # basta mirar los días vecinos
    for p in conn.execute(
            """SELECT id, fecha, hora_entrada, hora_salida, horas FROM pago
               WHERE empleado_id=? AND hora_entrada != '' AND fecha BETWEEN ? AND ? AND id IS NOT ?""",
            (empleado_id, desde, hasta, excluir_id)):
        p_ini, p_fin = _intervalo(p["fecha"], p["hora_entrada"], p["horas"])
        if inicio < p_fin and p_ini < fin:
            raise ValueError(f"Se cruza con otro turno del mismo trabajador: {p['fecha']} "
                             f"{p['hora_entrada']}–{p['hora_salida']}.")
    abierto = turno_abierto(conn, empleado_id)
    if abierto is not None and inicio < _minuto(abierto) + TURNO_MAXIMO and fin > _minuto(abierto):
        raise ValueError(f"Se cruza con el turno abierto del trabajador (entró el {abierto:%Y-%m-%d %H:%M}). "
                         "Ciérrelo o descártelo primero en 'Turnos abiertos'.")


def _validar_pago(conn, fecha, empleado_id, hora_entrada, hora_salida, recargo_id, excluir_id=None,
                  permitir_inactivo=False):
    """Validaciones comunes de registrar/editar. Devuelve (fecha, entrada, salida, horas, salario, factor).
    excluir_id: el propio turno al editarlo. permitir_inactivo: editar un turno de un trabajador desactivado."""
    if empleado_id is None:
        raise ValueError("Escriba el ID de un trabajador y elíjalo de la lista.")
    horas = horas_trabajadas(hora_entrada, hora_salida)
    if horas > HORAS_MAXIMAS_TURNO:
        raise ValueError(f"Un turno no puede pasar de {HORAS_MAXIMAS_TURNO}:00 horas "
                         f"({horas_a_texto(horas)} entre entrada y salida).")
    emp = conn.execute("SELECT salario, activo FROM empleado WHERE id=?", (empleado_id,)).fetchone()
    if emp is None or not (emp["activo"] or permitir_inactivo):
        raise ValueError("Trabajador no encontrado.")
    if mes_cerrado(conn, _fecha_iso(fecha)):
        raise ValueError(f"{nombre_mes(_fecha_iso(fecha)[:7])} ya está cerrado: no se pueden agregar ni "
                         "mover turnos a ese mes.")
    _validar_sin_cruce(conn, empleado_id, *_intervalo(_fecha_iso(fecha), _hora(hora_entrada, "Hora de entrada"),
                                                      horas), excluir_id)
    factor = 0.0
    if recargo_id is not None:
        r = conn.execute("SELECT porcentaje FROM recargo WHERE id=?", (recargo_id,)).fetchone()
        if r is None:
            raise ValueError("Tipo de recargo no encontrado.")
        factor = 1 + r["porcentaje"]
    return (_fecha_iso(fecha), _hora(hora_entrada, "Hora de entrada"), _hora(hora_salida, "Hora de salida"),
            horas, emp["salario"], factor)


def horas_a_texto(horas) -> str:
    """8.5 -> '8:30'"""
    minutos = round(horas * 60)
    return f"{minutos // 60}:{minutos % 60:02d}"


def registrar_pago(conn, fecha, empleado_id, hora_entrada, hora_salida, horas_extras=0, recargo_id=None,
                   bonificaciones=0, auxilio_transporte=0, deducciones=0, observaciones="",
                   _cierre_automatico=None):
    """Registro manual del administrador: si llega al máximo (12:00 h) queda con aviso (rojo + observación).
    _cierre_automatico (uso interno de los turnos): True/False fuerza la marca en vez de esa regla."""
    fecha, entrada, salida, horas, salario, factor = _validar_pago(
        conn, fecha, empleado_id, hora_entrada, hora_salida, recargo_id)
    if _cierre_automatico is None:
        _cierre_automatico = horas >= HORAS_MAXIMAS_TURNO
        if _cierre_automatico:
            observaciones = _con_aviso(OBS_12_HORAS, observaciones)
    cur = conn.execute(
        """INSERT INTO pago(fecha, empleado_id, valor_hora, hora_entrada, hora_salida, horas, horas_extras,
                            recargo_id, factor_recargo, bonificaciones, auxilio_transporte, deducciones,
                            observaciones, cierre_automatico)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (fecha, empleado_id, valor_hora(salario), entrada, salida, horas, horas_extras,
         recargo_id, factor, bonificaciones, auxilio_transporte, deducciones,
         (observaciones or "").strip(), int(_cierre_automatico)))
    conn.commit()
    return cur.lastrowid


def obtener_pago(conn, id):
    return conn.execute("SELECT * FROM v_pago WHERE id=?", (id,)).fetchone()


def editar_pago(conn, id, fecha, empleado_id, hora_entrada, hora_salida, horas_extras=0, recargo_id=None,
                bonificaciones=0, auxilio_transporte=0, deducciones=0, observaciones=""):
    """Edita un pago del mes abierto. Al editarlo deja de estar marcado como cierre automático (rojo).
    El valor hora se conserva salvo que cambie el trabajador (entonces se toma su salario actual).
    Un turno de un trabajador desactivado se puede editar si sigue siendo del mismo trabajador."""
    actual = conn.execute("SELECT empleado_id, valor_hora FROM pago WHERE id=? AND cierre_id IS NULL",
                          (id,)).fetchone()
    if actual is None:
        raise ValueError("Solo se pueden editar pagos del mes abierto.")
    fecha, entrada, salida, horas, salario, factor = _validar_pago(
        conn, fecha, empleado_id, hora_entrada, hora_salida, recargo_id, excluir_id=id,
        permitir_inactivo=empleado_id == actual["empleado_id"])
    vh = actual["valor_hora"] if actual["empleado_id"] == empleado_id else valor_hora(salario)
    conn.execute(
        """UPDATE pago SET fecha=?, empleado_id=?, valor_hora=?, hora_entrada=?, hora_salida=?, horas=?,
                  horas_extras=?, recargo_id=?, factor_recargo=?, bonificaciones=?, auxilio_transporte=?,
                  deducciones=?, observaciones=?, cierre_automatico=0
           WHERE id=?""",
        (fecha, empleado_id, vh, entrada, salida, horas, horas_extras, recargo_id, factor, bonificaciones,
         auxilio_transporte, deducciones, (observaciones or "").strip(), id))
    conn.commit()


# ---------- Turnos (pantalla de ID: Inicio / Fin de turno) ----------
TURNO_MAXIMO = timedelta(hours=HORAS_MAXIMAS_TURNO)
_FMT_MOMENTO = "%Y-%m-%d %H:%M:%S"


def _minuto(dt):
    """Los turnos se miden con los minutos que se guardan (HH:MM); así los límites coinciden con el pago."""
    return dt.replace(second=0, microsecond=0)


def _cerrar_turno(conn, empleado_id, inicio, salida, observaciones="", automatico=False):
    """Convierte el turno abierto en pago (fecha = día de entrada) y lo borra, en una sola transacción."""
    duracion = _minuto(salida) - _minuto(inicio)
    if duracion < timedelta(minutes=1):   # también cubre el reloj atrasado (duración negativa)
        raise ValueError("El turno debe durar al menos un minuto.")
    if duracion > TURNO_MAXIMO:
        raise ValueError(f"Un turno no puede pasar de {HORAS_MAXIMAS_TURNO}:00 horas.")
    try:
        conn.execute("DELETE FROM turno_abierto WHERE empleado_id=?", (empleado_id,))
        return registrar_pago(conn, inicio.date(), empleado_id, inicio.strftime("%H:%M"), salida.strftime("%H:%M"),
                              observaciones=observaciones, _cierre_automatico=automatico)  # confirma ambos
    except Exception:
        conn.rollback()
        raise


def cerrar_turnos_vencidos(conn, ahora=None):
    """Cierra los turnos con más de 12:00 horas: salida = entrada + 12:00, observación 'Olvidó cerrar el turno'
    y marca de cierre automático (se ve en rojo). Devuelve los empleado_id cerrados."""
    ahora = _minuto(ahora or datetime.now())
    cerrados = []
    for r in conn.execute("SELECT empleado_id, inicio FROM turno_abierto").fetchall():
        inicio = datetime.strptime(r["inicio"], _FMT_MOMENTO)
        limite = _minuto(inicio) + TURNO_MAXIMO
        if ahora > limite:
            try:
                _cerrar_turno(conn, r["empleado_id"], inicio, limite, OBS_OLVIDO, automatico=True)
                cerrados.append(r["empleado_id"])
            except ValueError:
                pass   # p. ej. trabajador desactivado: queda en "Turnos abiertos" para el administrador
    return cerrados


def listar_turnos_abiertos(conn, empleado_id=None, codigo=None, ahora=None):
    """Turnos abiertos con los mismos filtros que listar_pagos. Incluye minutos transcurridos y el momento
    del cierre automático."""
    ahora = ahora or datetime.now()
    sql = """SELECT t.empleado_id AS id, t.empleado_id, t.inicio, e.codigo, e.cedula, e.nombre AS trabajador
             FROM turno_abierto t JOIN empleado e ON e.id = t.empleado_id WHERE 1=1"""
    args = []
    if empleado_id is not None:
        sql += " AND t.empleado_id = ?"
        args.append(empleado_id)
    codigo = (codigo or "").strip()
    if codigo:
        sql += " AND instr(lower(e.codigo), lower(?)) > 0"
        args.append(codigo)
    filas = []
    for r in conn.execute(sql + " ORDER BY t.inicio", args):
        inicio = datetime.strptime(r["inicio"], _FMT_MOMENTO)
        transcurrido = max(int((_minuto(ahora) - _minuto(inicio)).total_seconds() // 60), 0)
        filas.append({**dict(r), "fecha": f"{inicio:%Y-%m-%d}", "hora_entrada": f"{inicio:%H:%M}",
                      "transcurrido": horas_a_texto(transcurrido / 60),
                      "cierre_auto": f"{_minuto(inicio) + TURNO_MAXIMO:%Y-%m-%d %H:%M}"})
    return filas


def cerrar_turno_manual(conn, empleado_id, momento=None):
    """El administrador cierra un turno abierto con la hora del equipo ('momento' solo en pruebas).
    Queda con aviso: observación 'Turno cerrado por el administrador' y fila en rojo. Devuelve (pago_id, salida)."""
    momento = (momento or datetime.now()).replace(microsecond=0)
    if empleado_id in cerrar_turnos_vencidos(conn, momento):
        raise ValueError(f"Ese turno pasó de {HORAS_MAXIMAS_TURNO} horas y ya se cerró automáticamente.")
    inicio = turno_abierto(conn, empleado_id)
    if inicio is None:
        raise ValueError("Ese turno ya no está abierto.")
    return _cerrar_turno(conn, empleado_id, inicio, momento, OBS_CERRADO_ADMIN, automatico=True), momento


def descartar_turno(conn, empleado_id):
    """Borra un turno abierto sin crear pago (p. ej. se marcó por error)."""
    cur = conn.execute("DELETE FROM turno_abierto WHERE empleado_id=?", (empleado_id,))
    conn.commit()
    if cur.rowcount == 0:
        raise ValueError("Ese turno ya no está abierto.")


def buscar_empleado_por_codigo(conn, codigo):
    """Trabajador activo con ese ID (sin distinguir mayúsculas ni espacios). ValueError si no existe."""
    codigo = (codigo or "").strip()
    emp = conn.execute("SELECT * FROM empleado WHERE codigo=? AND activo=1", (codigo,)).fetchone() if codigo else None
    if emp is None:
        raise ValueError("ID no válido. Verifique e intente de nuevo." if codigo else "Escriba su ID.")
    return emp


def turno_abierto(conn, empleado_id):
    """datetime de inicio del turno abierto del trabajador, o None si no tiene."""
    r = conn.execute("SELECT inicio FROM turno_abierto WHERE empleado_id=?", (empleado_id,)).fetchone()
    return datetime.strptime(r["inicio"], _FMT_MOMENTO) if r else None


def iniciar_turno(conn, empleado_id, momento=None) -> datetime:
    """Guarda la hora de entrada. 'momento' solo se usa en pruebas (por defecto, el reloj)."""
    momento = (momento or datetime.now()).replace(microsecond=0)
    if conn.execute("SELECT 1 FROM empleado WHERE id=? AND activo=1", (empleado_id,)).fetchone() is None:
        raise ValueError("Trabajador no encontrado.")
    if turno_abierto(conn, empleado_id) is not None:
        raise ValueError("Ya tiene un turno iniciado. Use 'Fin de turno'.")
    try:   # la entrada no puede caer dentro de un turno ya registrado (p. ej. uno cargado a mano)
        _validar_sin_cruce(conn, empleado_id, _minuto(momento), _minuto(momento) + timedelta(minutes=1))
    except ValueError:
        raise ValueError("Ya tiene un turno registrado que cubre esta hora. Avise al administrador.") from None
    conn.execute("INSERT INTO turno_abierto(empleado_id, inicio) VALUES (?, ?)",
                 (empleado_id, momento.strftime(_FMT_MOMENTO)))
    conn.commit()
    return momento


def finalizar_turno(conn, empleado_id, momento=None):
    """Cierra el turno abierto y registra el pago (fecha = día de entrada; demás campos en 0).
    Devuelve (pago_id, momento_salida)."""
    momento = (momento or datetime.now()).replace(microsecond=0)
    if empleado_id in cerrar_turnos_vencidos(conn, momento):
        raise ValueError(f"Su turno pasó de {HORAS_MAXIMAS_TURNO} horas y se cerró automáticamente. "
                         "Avise al administrador.")
    inicio = turno_abierto(conn, empleado_id)
    if inicio is None:
        raise ValueError("No tiene un turno iniciado. Use 'Inicio de turno'.")
    return _cerrar_turno(conn, empleado_id, inicio, momento), momento


def eliminar_pago(conn, id):
    cur = conn.execute("DELETE FROM pago WHERE id=? AND cierre_id IS NULL", (id,))
    conn.commit()
    if cur.rowcount == 0:
        raise ValueError("Solo se pueden eliminar pagos del mes abierto.")


def listar_pagos(conn, empleado_id=None, cierre_id=None, codigo=None):
    """cierre_id=None -> mes abierto. empleado_id filtra (equivale al filtro G3 del Excel).
    codigo filtra por ID del trabajador: coincidencia parcial, sin distinguir mayúsculas."""
    sql = "SELECT * FROM v_pago WHERE cierre_id IS ?"
    args = [cierre_id]
    if empleado_id is not None:
        sql += " AND empleado_id = ?"
        args.append(empleado_id)
    codigo = (codigo or "").strip()
    if codigo:
        sql += " AND instr(lower(codigo), lower(?)) > 0"
        args.append(codigo)
    return conn.execute(sql + " ORDER BY fecha, id", args).fetchall()


def horas_por_semana(conn, empleado_id, cierre_id=None):
    """Horas de un trabajador agrupadas por semana (lunes a domingo) en el periodo (None = mes abierto)."""
    return conn.execute(
        """SELECT desde, date(desde, '+6 days') AS hasta, COUNT(DISTINCT fecha) AS dias,
                  SUM(horas) AS horas, SUM(horas_extras) AS horas_extras,
                  SUM(horas) + SUM(horas_extras) AS horas_total, SUM(pago_dia) AS pago
           FROM (SELECT *, date(fecha, 'weekday 0', '-6 days') AS desde FROM v_pago
                 WHERE empleado_id = ? AND cierre_id IS ?)
           GROUP BY desde ORDER BY desde""", (empleado_id, cierre_id)).fetchall()


# ---------- Turnos Mensuales (cierre de mes) ----------
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
         "Septiembre", "Octubre", "Noviembre", "Diciembre"]
OBS_HORAS_MES = "No trabajó todas sus horas"     # menos de HORAS_MES (210) horas en el mes


def nombre_mes(mes: str) -> str:
    """'2026-11' -> 'Noviembre 2026'"""
    anio, m = mes.split("-")
    return f"{MESES[int(m) - 1]} {anio}"


def _mes_valido(mes) -> str:
    try:
        anio, m = str(mes).split("-")
        if len(anio) != 4 or not 1 <= int(m) <= 12:
            raise ValueError
        return f"{int(anio):04d}-{int(m):02d}"
    except ValueError:
        raise ValueError("Mes inválido (use AAAA-MM).") from None


def mes_cerrado(conn, fecha) -> bool:
    """¿El mes de esa fecha ('YYYY-MM-DD') ya se cerró?"""
    return conn.execute("SELECT 1 FROM cierre WHERE mes=?", (str(fecha)[:7],)).fetchone() is not None


def meses_cerrables(conn, hoy=None):
    """Meses ya terminados que tienen turnos sin archivar (los que se ofrecen en 'Cerrar mes')."""
    actual = (hoy or date.today()).strftime("%Y-%m")
    return [r[0] for r in conn.execute(
        """SELECT DISTINCT substr(fecha, 1, 7) AS mes FROM pago
           WHERE cierre_id IS NULL AND substr(fecha, 1, 7) < ?
             AND substr(fecha, 1, 7) NOT IN (SELECT mes FROM cierre WHERE mes IS NOT NULL)
           ORDER BY mes""", (actual,))]


def cerrar_mes(conn, mes, hoy=None) -> int:
    """Archiva un mes terminado: sus turnos salen de la pestaña Turnos y queda el total de horas de cada
    trabajador (activos y los que trabajaron ese mes) con 'No trabajó todas sus horas' si no llegó a 210."""
    mes = _mes_valido(mes)
    if mes >= (hoy or date.today()).strftime("%Y-%m"):
        raise ValueError(f"{nombre_mes(mes)} todavía no ha terminado.")
    if conn.execute("SELECT 1 FROM cierre WHERE mes=?", (mes,)).fetchone():
        raise ValueError(f"{nombre_mes(mes)} ya está cerrado.")
    if conn.execute("SELECT 1 FROM turno_abierto WHERE substr(inicio, 1, 7)=?", (mes,)).fetchone():
        raise ValueError(f"Hay turnos abiertos de {nombre_mes(mes)}. Ciérrelos en 'Turnos abiertos' primero.")
    if not conn.execute("SELECT 1 FROM pago WHERE cierre_id IS NULL AND substr(fecha, 1, 7)=?", (mes,)).fetchone():
        raise ValueError(f"No hay turnos de {nombre_mes(mes)} para cerrar.")
    try:
        cid = conn.execute("INSERT INTO cierre(nombre, mes) VALUES (?, ?)", (nombre_mes(mes), mes)).lastrowid
        conn.execute("UPDATE pago SET cierre_id=? WHERE cierre_id IS NULL AND substr(fecha, 1, 7)=?", (cid, mes))
        conn.execute(
            """INSERT INTO cierre_horas(cierre_id, empleado_id, codigo, trabajador, horas, observacion)
               SELECT ?, e.id, COALESCE(e.codigo, ''), e.nombre, round(COALESCE(SUM(p.horas), 0), 4),
                      CASE WHEN round(COALESCE(SUM(p.horas), 0), 4) < ? THEN ? ELSE '' END
               FROM empleado e LEFT JOIN pago p ON p.empleado_id = e.id AND p.cierre_id = ?
               GROUP BY e.id
               HAVING e.activo = 1 OR COUNT(p.id) > 0""",
            (cid, HORAS_MES, OBS_HORAS_MES, cid))   # round: sumas de minutos (1/60) no fallan por decimales
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return cid


def listar_cierres(conn):
    """Meses cerrados (más reciente primero), para el filtro 'Por mes'."""
    return conn.execute("SELECT * FROM cierre WHERE mes IS NOT NULL ORDER BY mes DESC").fetchall()


def horas_semana(conn, dia=None):
    """Horas de cada trabajador en la semana (lunes a domingo) que contiene 'dia' (por defecto hoy), para
    exportar a Excel. Cada turno cuenta en su fecha (día de entrada); los turnos abiertos aún no cuentan.
    Observación 'No trabajó todas sus horas' si la semana suma menos de HORAS_SEMANA (42 h).
    Entran los trabajadores activos y los que tienen turnos esa semana.
    Devuelve {'dias': [7 fechas], 'filas': [{codigo, trabajador, horas: [por día], total, observacion}]}."""
    dia = dia or date.today()
    lunes = dia - timedelta(days=dia.weekday())
    dias = [lunes + timedelta(days=i) for i in range(7)]
    desde, hasta = dias[0].isoformat(), dias[-1].isoformat()
    sumas = {(r["empleado_id"], r["fecha"]): r["horas"] for r in conn.execute(
        """SELECT empleado_id, fecha, SUM(horas) AS horas FROM pago
           WHERE fecha BETWEEN ? AND ? GROUP BY empleado_id, fecha""", (desde, hasta))}
    personas = conn.execute(
        """SELECT e.id, COALESCE(e.codigo, '') AS codigo, e.nombre AS trabajador FROM empleado e
           WHERE e.activo = 1 OR EXISTS (SELECT 1 FROM pago p WHERE p.empleado_id = e.id
                                                             AND p.fecha BETWEEN ? AND ?)
           ORDER BY e.codigo""", (desde, hasta)).fetchall()
    filas = []
    for p in personas:
        horas = [round(sumas.get((p["id"], d.isoformat()), 0), 4) for d in dias]
        total = round(sum(horas), 4)
        corto = round(total * 60) < db.HORAS_SEMANA * 60          # en minutos enteros, sin errores de decimales
        filas.append({"codigo": p["codigo"], "trabajador": p["trabajador"], "horas": horas, "total": total,
                      "observacion": OBS_HORAS_MES if corto else ""})
    return {"dias": dias, "filas": filas}


def semanas_exportables(conn, hoy=None):
    """Lunes de las semanas que se pueden exportar a Excel: la actual y todas las que tienen turnos (de cualquier
    mes, cerrado o no), de la más reciente a la más antigua."""
    hoy = hoy or date.today()
    lunes = {date.fromisoformat(r[0]) for r in conn.execute(
        """SELECT DISTINCT date(fecha, 'weekday 0', '-6 days') AS lunes FROM pago WHERE lunes IS NOT NULL""")}
    lunes.add(hoy - timedelta(days=hoy.weekday()))
    return sorted(lunes, reverse=True)


def turnos_mensuales(conn, mes=None, empleado_id=None, solo_observacion=False):
    """Totales archivados, ordenados por mes y por ID. Filtros: un mes ('YYYY-MM'), un trabajador,
    o solo los que tienen observación."""
    sql = """SELECT c.mes, c.nombre AS nombre_mes, h.empleado_id, h.codigo, h.trabajador, h.horas, h.observacion
             FROM cierre_horas h JOIN cierre c ON c.id = h.cierre_id WHERE 1=1"""
    args = []
    if mes is not None:
        sql += " AND c.mes = ?"
        args.append(_mes_valido(mes))
    if empleado_id is not None:
        sql += " AND h.empleado_id = ?"
        args.append(empleado_id)
    if solo_observacion:
        sql += " AND h.observacion != ''"
    return conn.execute(sql + " ORDER BY c.mes, h.codigo", args).fetchall()
