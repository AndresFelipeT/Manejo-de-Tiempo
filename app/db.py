"""Esquema SQLite y conexión. Equivale a las tablas/hojas del libro Excel."""
import sqlite3
from pathlib import Path

HORAS_MES = 210  # Valor Hora = Salario / 210 (columna E de DatosEmpleado)
HORAS_SEMANA = 42   # Excel semanal: menos de 42 h en la semana -> 'No trabajó todas sus horas'
MINUTOS_JORNADA_MINIMA = 7 * 60 + 50   # día con menos de 7:50 h trabajadas (sumando sus turnos) -> amarillo

# Hoja "Datos Recargo": (tipo, % recargo). El "Recargo Numerico" del Excel = 1 + %.
RECARGOS_INICIALES = [
    ("Recargo Nocturno en Jornada Ordinaria", 0.35),
    ("Hora extra diurna", 0.25),
    ("Hora extra nocturna", 0.75),
    ("Hora dominical o festiva ordinaria", 0.90),
    ("Hora nocturna dominical o Festiva", 1.25),
    ("Hora extra diurna dominical o festiva", 1.15),
    ("Hora extra nocturna dominical o festiva", 1.65),
]

RUTA_DATOS = Path.home() / "TurnoEmpleados" / "datos.db"        # base que usan la app y la línea de comandos
RUTA_ANTERIOR = Path.home() / "SalariosInventario" / "datos.db"  # nombre de la carpeta en versiones anteriores


def preparar_ruta_datos(ruta: Path = RUTA_DATOS, anterior: Path = RUTA_ANTERIOR) -> Path:
    """Crea la carpeta de datos. Si aún no hay base ahí pero existe la de la carpeta anterior, la copia
    (API de backup de SQLite: copia completa aunque la otra esté abierta). La anterior no se toca."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if not ruta.exists() and Path(anterior).exists():
        origen = sqlite3.connect(f"file:{Path(anterior).as_posix()}?mode=ro", uri=True)
        destino = sqlite3.connect(str(ruta))
        try:
            origen.backup(destino)
        finally:
            origen.close()
            destino.close()
    return ruta

SCHEMA = """
-- Administradores. Nunca se guarda la contraseña, solo su hash (ver app/auth.py).
CREATE TABLE IF NOT EXISTS usuario (
    id          INTEGER PRIMARY KEY,
    nombre      TEXT NOT NULL UNIQUE,          -- usuario con el que se ingresa
    nombre_mostrar TEXT NOT NULL DEFAULT '',   -- nombre visible en la app ('' = se muestra el usuario)
    clave_hash  TEXT NOT NULL,   -- 'pbkdf2_sha256$iteraciones$sal_hex$hash_hex'
    creado      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS empleado (
    id       INTEGER PRIMARY KEY,
    codigo   TEXT COLLATE NOCASE,  -- ID interno (001...; antes T001...); índice único creado en _migrar
    cedula   TEXT UNIQUE,
    nombre   TEXT NOT NULL UNIQUE COLLATE NOCASE,
    salario  REAL NOT NULL DEFAULT 0 CHECK (salario >= 0),
    cargo    TEXT NOT NULL DEFAULT '',
    activo   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS recargo (
    id          INTEGER PRIMARY KEY,
    nombre      TEXT NOT NULL UNIQUE,
    porcentaje  REAL NOT NULL CHECK (porcentaje >= 0)
);

-- Cada cierre mensual reemplaza "copiar la hoja Pagos a una hoja nueva".
CREATE TABLE IF NOT EXISTS cierre (
    id      INTEGER PRIMARY KEY,
    nombre  TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- 'Noviembre 2026'
    fecha   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    mes     TEXT                                   -- 'YYYY-MM' (índice único en _migrar)
);

-- Turnos Mensuales: total de horas de cada trabajador en un mes cerrado (foto al cerrar el mes).
CREATE TABLE IF NOT EXISTS cierre_horas (
    cierre_id    INTEGER NOT NULL REFERENCES cierre(id),
    empleado_id  INTEGER NOT NULL REFERENCES empleado(id),
    codigo       TEXT NOT NULL DEFAULT '',
    trabajador   TEXT NOT NULL,
    horas        REAL NOT NULL DEFAULT 0,
    observacion  TEXT NOT NULL DEFAULT '',          -- 'No trabajó todas sus horas' si no llegó a HORAS_MES
    PRIMARY KEY (cierre_id, empleado_id)
);

-- cierre_id NULL = pago del mes abierto (la tabla "Pagos" de la hoja).
-- valor_hora y factor_recargo se congelan al registrar el pago.
CREATE TABLE IF NOT EXISTS pago (
    id               INTEGER PRIMARY KEY,
    fecha            TEXT NOT NULL,
    empleado_id      INTEGER NOT NULL REFERENCES empleado(id),
    valor_hora       REAL NOT NULL,
    hora_entrada     TEXT NOT NULL DEFAULT '',  -- HH:MM ('' en pagos anteriores a este campo)
    hora_salida      TEXT NOT NULL DEFAULT '',  -- HH:MM; si es menor que la entrada, cruza medianoche
    horas            REAL NOT NULL DEFAULT 0 CHECK (horas >= 0),  -- calculada de entrada/salida
    horas_extras     REAL NOT NULL DEFAULT 0 CHECK (horas_extras >= 0),
    recargo_id       INTEGER REFERENCES recargo(id),
    factor_recargo   REAL NOT NULL DEFAULT 0,
    bonificaciones   REAL NOT NULL DEFAULT 0,
    auxilio_transporte REAL NOT NULL DEFAULT 0,
    deducciones      REAL NOT NULL DEFAULT 0,
    observaciones    TEXT NOT NULL DEFAULT '',
    cierre_automatico INTEGER NOT NULL DEFAULT 0,  -- 1 = turno olvidado cerrado solo (se ve en rojo hasta editarlo)
    cierre_id        INTEGER REFERENCES cierre(id)
);

-- Turno iniciado en la pantalla de ID y aún sin terminar (máximo uno por trabajador).
-- Al terminar el turno se convierte en un pago y se borra de aquí.
CREATE TABLE IF NOT EXISTS turno_abierto (
    empleado_id  INTEGER PRIMARY KEY REFERENCES empleado(id),
    inicio       TEXT NOT NULL      -- 'YYYY-MM-DD HH:MM:SS' (reloj del equipo)
);

-- Suma de horas por trabajador y día (jornada corta) y búsqueda de cruces.
CREATE INDEX IF NOT EXISTS ix_pago_empleado_fecha ON pago(empleado_id, fecha);
"""

# Las vistas se recrean en cada conexión (después de _migrar) para que bases viejas
# reciban las columnas nuevas.
# horas_dia: horas de TODOS los turnos del trabajador en esa fecha (día de entrada); jornada_corta = 1 si
# en total no llega a 7:50 (se compara en minutos enteros). Se calcula al consultar: cambia sola al
# registrar, editar o eliminar otro turno del mismo día.
VISTAS = f"""
DROP VIEW IF EXISTS v_pago;
CREATE VIEW v_pago AS
SELECT v.*, CASE WHEN round(v.horas_dia * 60) < {MINUTOS_JORNADA_MINIMA} THEN 1 ELSE 0 END AS jornada_corta
FROM (
    SELECT p.*, e.nombre AS trabajador, e.codigo, e.cedula,
           r.nombre AS tipo_recargo,
           p.valor_hora * p.horas
         + p.factor_recargo * p.valor_hora * p.horas_extras
         + p.bonificaciones + p.auxilio_transporte - p.deducciones AS pago_dia,
           (SELECT SUM(q.horas) FROM pago q
            WHERE q.empleado_id = p.empleado_id AND q.fecha = p.fecha) AS horas_dia
    FROM pago p
    JOIN empleado e ON e.id = p.empleado_id
    LEFT JOIN recargo r ON r.id = p.recargo_id
) v;
"""


def _migrar(conn):
    """Agrega columnas nuevas a bases creadas con versiones anteriores."""
    # El módulo de inventario se eliminó: se borran sus tablas solo si están vacías (nunca se pierden datos).
    conn.execute("DROP VIEW IF EXISTS v_resumen")
    tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if {"producto", "movimiento"} <= tablas and not conn.execute(
            "SELECT 1 FROM producto UNION ALL SELECT 1 FROM movimiento LIMIT 1").fetchone():
        conn.execute("DROP TABLE movimiento")
        conn.execute("DROP TABLE producto")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(cierre)")}
    if "mes" not in cols:
        conn.execute("ALTER TABLE cierre ADD COLUMN mes TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cierre_mes ON cierre(mes) WHERE mes IS NOT NULL")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(usuario)")}
    if "nombre_mostrar" not in cols:
        conn.execute("ALTER TABLE usuario ADD COLUMN nombre_mostrar TEXT NOT NULL DEFAULT ''")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(pago)")}
    for col, tipo in (("hora_entrada", "TEXT NOT NULL DEFAULT ''"), ("hora_salida", "TEXT NOT NULL DEFAULT ''"),
                      ("observaciones", "TEXT NOT NULL DEFAULT ''"),
                      ("cierre_automatico", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            conn.execute(f"ALTER TABLE pago ADD COLUMN {col} {tipo}")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(empleado)")}
    if "codigo" not in cols:
        conn.execute("ALTER TABLE empleado ADD COLUMN codigo TEXT COLLATE NOCASE")
    # Trabajadores sin ID (bases viejas) reciben 001, 002... en orden de alta.
    sin_codigo = [r[0] for r in conn.execute(
        "SELECT id FROM empleado WHERE codigo IS NULL OR codigo = '' ORDER BY id")]
    for emp_id in sin_codigo:
        conn.execute("UPDATE empleado SET codigo=? WHERE id=?", (siguiente_codigo(conn), emp_id))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_empleado_codigo ON empleado(codigo)")


def siguiente_codigo(conn) -> str:
    """Siguiente ID libre con formato de tres números (001, 002...). Sigue al mayor número existente,
    contando también los IDs del formato anterior 'T001' (si existe T002, el siguiente es 003)."""
    nums = []
    for (c,) in conn.execute("SELECT codigo FROM empleado WHERE codigo IS NOT NULL"):
        n = c[1:] if c[:1] in ("T", "t") else c
        if n.isdigit():
            nums.append(int(n))
    return f"{max(nums, default=0) + 1:03d}"


def conectar(ruta: str | Path = "datos.db") -> sqlite3.Connection:
    """Abre (y crea si hace falta) la base. Use ':memory:' en pruebas."""
    conn = sqlite3.connect(str(ruta))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrar(conn)
    conn.executescript(VISTAS)
    if conn.execute("SELECT COUNT(*) FROM recargo").fetchone()[0] == 0:
        conn.executemany("INSERT INTO recargo(nombre, porcentaje) VALUES (?, ?)", RECARGOS_INICIALES)
    conn.commit()
    return conn
