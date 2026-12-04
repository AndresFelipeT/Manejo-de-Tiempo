import sys

from PySide6.QtWidgets import QApplication

from app.db import conectar, preparar_ruta_datos
from app.ui.main_window import MainWindow

# El .exe (PyInstaller define sys.frozen) solo abre la versión real: la demostración se usa únicamente
# desde la consola con `python main.py --demo`. Además, app.demo no se incluye en el .exe (TurnoEmpleados.spec).
ES_EXE = getattr(sys, "frozen", False)


def main():
    if "--demo" in sys.argv and not ES_EXE:   # base de demostración (~/TurnoEmpleados/demo.db), nunca la real
        from app.demo import RUTA_DEMO, crear_demo
        conn = conectar(RUTA_DEMO if RUTA_DEMO.exists() else crear_demo())
        titulo = "Turnos (DEMO)"
    else:
        conn = conectar(preparar_ruta_datos())   # ~/TurnoEmpleados/datos.db (copia la anterior si hace falta)
        titulo = "Turnos"
    app = QApplication(sys.argv)
    ventana = MainWindow(conn, titulo)
    ventana.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
