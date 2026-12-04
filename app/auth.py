"""Usuarios administradores con contraseña guardada como hash (PBKDF2-HMAC-SHA256, biblioteca estándar).

En la base (tabla `usuario`) solo se guarda 'pbkdf2_sha256$iteraciones$sal$hash':
- sal: 16 bytes aleatorios distintos por usuario (dos claves iguales dan hashes distintos).
- iteraciones: se guardan con el hash, así se pueden subir en el futuro sin romper los existentes.
Este archivo no contiene ningún usuario ni contraseña.

Línea de comandos (sobre la base de la app, ~/TurnoEmpleados/datos.db):
    python -m app.auth crear <usuario>          # pide la contraseña sin mostrarla
    python -m app.auth cambiar-clave <usuario>
    python -m app.auth listar
"""
import hashlib
import hmac
import secrets
import sqlite3

ALGORITMO = "pbkdf2_sha256"
ITERACIONES = 600_000      # recomendación OWASP para PBKDF2-HMAC-SHA256
LARGO_MINIMO = 4


def hash_clave(clave: str, iteraciones: int | None = None) -> str:
    iteraciones = iteraciones or ITERACIONES
    sal = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, iteraciones)
    return f"{ALGORITMO}${iteraciones}${sal.hex()}${h.hex()}"


def clave_coincide(clave: str, guardado: str) -> bool:
    try:
        algoritmo, iteraciones, sal, esperado = guardado.split("$")
        if algoritmo != ALGORITMO:
            return False
        h = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), bytes.fromhex(sal), int(iteraciones))
    except ValueError:
        return False
    return hmac.compare_digest(h.hex(), esperado)


def _validar_clave(clave):
    if len(clave or "") < LARGO_MINIMO:
        raise ValueError(f"La contraseña debe tener al menos {LARGO_MINIMO} caracteres.")


def _validar(nombre, clave):
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("El usuario es obligatorio.")
    _validar_clave(clave)
    return nombre


def nombre_visible(usuario) -> str:
    """Nombre que se muestra en la app: el nombre para mostrar, o el usuario si está vacío."""
    return usuario["nombre_mostrar"] or usuario["nombre"]


def obtener_usuario(conn, uid):
    return conn.execute("SELECT id, nombre, nombre_mostrar FROM usuario WHERE id=?", (uid,)).fetchone()


def hay_usuarios(conn) -> bool:
    return conn.execute("SELECT 1 FROM usuario LIMIT 1").fetchone() is not None


def crear_usuario(conn, nombre: str, clave: str, nombre_mostrar: str = "") -> int:
    nombre = _validar(nombre, clave)
    try:
        uid = conn.execute("INSERT INTO usuario(nombre, nombre_mostrar, clave_hash) VALUES (?, ?, ?)",
                           (nombre, (nombre_mostrar or "").strip(), hash_clave(clave))).lastrowid
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        raise ValueError(f"Ya existe el usuario '{nombre}'.") from e
    return uid


def crear_primer_admin(conn, nombre: str, clave: str, confirmacion: str):
    """Solo funciona si la base no tiene usuarios (primer uso de una instalación nueva).
    Devuelve el usuario creado (ya queda con la sesión iniciada)."""
    if hay_usuarios(conn):
        raise ValueError("Ya existe un administrador. Ingrese con su usuario.")
    if clave != confirmacion:
        raise ValueError("Las contraseñas no coinciden.")
    return obtener_usuario(conn, crear_usuario(conn, nombre, clave))


def cambiar_clave(conn, nombre: str, clave: str) -> None:
    nombre = _validar(nombre, clave)
    cur = conn.execute("UPDATE usuario SET clave_hash=? WHERE nombre=?", (hash_clave(clave), nombre))
    conn.commit()
    if cur.rowcount == 0:
        raise ValueError(f"No existe el usuario '{nombre}'.")


def listar_usuarios(conn):
    return conn.execute("SELECT id, nombre, nombre_mostrar, creado FROM usuario ORDER BY nombre").fetchall()


_HASH_FALSO = hash_clave(secrets.token_hex(8), 1000)


def verificar_admin(conn, usuario: str, clave: str):
    """Devuelve el usuario (id, nombre, nombre_mostrar) si las credenciales son correctas; si no, lanza
    ValueError (mismo mensaje exista o no el usuario, para no revelar qué usuarios hay)."""
    fila = conn.execute("SELECT id, clave_hash FROM usuario WHERE nombre=?", ((usuario or "").strip(),)).fetchone()
    if fila is None:
        clave_coincide(clave or "", _HASH_FALSO)
        raise ValueError("Usuario o contraseña incorrectos.")
    if not clave_coincide(clave or "", fila["clave_hash"]):
        raise ValueError("Usuario o contraseña incorrectos.")
    return obtener_usuario(conn, fila["id"])


def actualizar_cuenta(conn, uid, clave_actual, nombre_mostrar, usuario, nueva_clave="", confirmacion=""):
    """Pantalla 'Mi cuenta'. Exige la contraseña actual. nueva_clave vacía = no se cambia.
    Devuelve el usuario actualizado."""
    fila = conn.execute("SELECT clave_hash FROM usuario WHERE id=?", (uid,)).fetchone()
    if fila is None:
        raise ValueError("El usuario ya no existe.")
    if not clave_coincide(clave_actual or "", fila["clave_hash"]):
        raise ValueError("La contraseña actual no es correcta.")
    usuario = (usuario or "").strip()
    if not usuario:
        raise ValueError("El usuario es obligatorio.")
    nuevo_hash = fila["clave_hash"]
    if nueva_clave or confirmacion:
        _validar_clave(nueva_clave)
        if nueva_clave != confirmacion:
            raise ValueError("Las contraseñas nuevas no coinciden.")
        nuevo_hash = hash_clave(nueva_clave)
    try:
        conn.execute("UPDATE usuario SET nombre=?, nombre_mostrar=?, clave_hash=? WHERE id=?",
                     (usuario, (nombre_mostrar or "").strip(), nuevo_hash, uid))
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        raise ValueError(f"Ya existe el usuario '{usuario}'.") from e
    return obtener_usuario(conn, uid)


def _main(argv=None):
    import argparse
    import getpass

    from .db import RUTA_DATOS, conectar, preparar_ruta_datos

    p = argparse.ArgumentParser(prog="python -m app.auth", description="Administra los usuarios de la app.")
    p.add_argument("--db", default=str(RUTA_DATOS), help="ruta de la base (por defecto la de la app)")
    sub = p.add_subparsers(dest="accion", required=True)
    for accion in ("crear", "cambiar-clave"):
        sub.add_parser(accion).add_argument("usuario")
    sub.add_parser("listar")
    args = p.parse_args(argv)

    if args.db == str(RUTA_DATOS):
        preparar_ruta_datos()   # misma carpeta (y copia de la anterior) que la app
    conn = conectar(args.db)
    try:
        if args.accion == "listar":
            for u in listar_usuarios(conn):
                print(f"{u['nombre']}  (creado {u['creado']})")
            return 0
        clave = getpass.getpass("Contraseña: ")
        if clave != getpass.getpass("Repita la contraseña: "):
            raise ValueError("Las contraseñas no coinciden.")
        if args.accion == "crear":
            crear_usuario(conn, args.usuario, clave)
            print(f"Usuario '{args.usuario}' creado.")
        else:
            cambiar_clave(conn, args.usuario, clave)
            print(f"Contraseña de '{args.usuario}' cambiada.")
        return 0
    except ValueError as e:
        print(f"Error: {e}")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(_main())
