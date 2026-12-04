"""Pantallas del trabajador tras escribir su ID: 'Bienvenido <nombre>' con Inicio / Fin de turno,
y el mensaje de confirmación con la hora. Todo en letra muy grande. Emite `terminado` para volver al inicio."""
from PySide6.QtCore import QEasingCurve, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import pagos
from .widgets import intentar

MS_MENSAJE = 3000        # cuánto se ve "Hora de entrada/salida" antes de volver al inicio
MS_INACTIVIDAD = 20000   # si nadie toca un botón, vuelve al inicio (para el siguiente trabajador)

_COLORES = {  # (fondo, texto, brillo)
    "verde": ("#2e7d32", "white", "#66bb6a"),
    "rojo": ("#c62828", "white", "#ef5350"),
}
_ESTILO_BOTON = ("QPushButton{{font-size:44px;font-weight:bold;border:none;border-radius:18px;"
                 "padding:24px;background:{fondo};color:{texto}}}")
_ESTILO_APAGADO = _ESTILO_BOTON.format(fondo="#9e9e9e", texto="#e0e0e0")


def _etiqueta(tam):
    t = QLabel()
    t.setAlignment(Qt.AlignCenter)
    t.setWordWrap(True)
    t.setStyleSheet(f"font-size:{tam}px;font-weight:bold")
    return t


class TurnoView(QStackedWidget):
    terminado = Signal()

    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.empleado = None
        self._anim = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.terminado)
        self.addWidget(self._pagina_botones())
        self.addWidget(self._pagina_mensaje())

    # --- páginas ---
    def _pagina_botones(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        volver = QPushButton("← Volver")           # por si se equivocó de ID
        volver.clicked.connect(self.terminado)
        lay.addWidget(volver, alignment=Qt.AlignLeft)
        lay.addStretch()
        self.lbl_bienvenido = _etiqueta(64)
        lay.addWidget(self.lbl_bienvenido)
        lay.addStretch()
        fila = QHBoxLayout()
        fila.setSpacing(48)
        self.btn_inicio = QPushButton("Inicio de turno")
        self.btn_fin = QPushButton("Fin de turno")
        for b, fn in ((self.btn_inicio, self._iniciar), (self.btn_fin, self._finalizar)):
            b.setMinimumSize(420, 180)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            fila.addWidget(b)
        lay.addLayout(fila)
        lay.addSpacing(40)
        return w

    def _pagina_mensaje(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addStretch()
        self.lbl_msj_arriba = _etiqueta(72)
        lay.addWidget(self.lbl_msj_arriba)
        lay.addStretch()
        self.lbl_msj_abajo = _etiqueta(56)
        lay.addWidget(self.lbl_msj_abajo)
        lay.addStretch()
        return w

    # --- estados ---
    def mostrar(self, empleado):
        """Prepara la pantalla para el trabajador: el turno abierto decide qué botón se activa."""
        self.empleado = empleado
        self.lbl_bienvenido.setText(f"Bienvenido\n{empleado['nombre']}")
        abierto = pagos.turno_abierto(self.conn, empleado["id"]) is not None
        self._activar(self.btn_fin if abierto else self.btn_inicio, "rojo" if abierto else "verde")
        self._apagar(self.btn_inicio if abierto else self.btn_fin)
        self.setCurrentIndex(0)
        self._timer.start(MS_INACTIVIDAD)

    def _activar(self, boton, color):
        self._detener_brillo()                      # antes de reemplazar el efecto que animaba
        fondo, texto, brillo = _COLORES[color]
        boton.setEnabled(True)
        boton.setStyleSheet(_ESTILO_BOTON.format(fondo=fondo, texto=texto))
        efecto = QGraphicsDropShadowEffect(boton)
        efecto.setColor(QColor(brillo))
        efecto.setOffset(0, 0)
        boton.setGraphicsEffect(efecto)
        # brillo suave que "respira"
        self._anim = QVariantAnimation(self, startValue=18.0, endValue=60.0, duration=1400,
                                       easingCurve=QEasingCurve.InOutSine)
        self._anim.valueChanged.connect(efecto.setBlurRadius)
        self._anim.finished.connect(self._invertir_brillo)
        self._anim.start()

    def _invertir_brillo(self):
        if self._anim is not None:
            self._anim.setDirection(QVariantAnimation.Backward if self._anim.direction() == QVariantAnimation.Forward
                                    else QVariantAnimation.Forward)
            self._anim.start()

    def _detener_brillo(self):
        if self._anim is not None:
            anim, self._anim = self._anim, None
            anim.stop()
            anim.deleteLater()

    def _apagar(self, boton):
        boton.setEnabled(False)
        boton.setGraphicsEffect(None)
        boton.setStyleSheet(_ESTILO_APAGADO)

    # --- acciones ---
    def _iniciar(self):
        self._registrar(pagos.iniciar_turno, "¡Bienvenido!", "Hora de entrada")

    def _finalizar(self):
        self._registrar(lambda c, e: pagos.finalizar_turno(c, e)[1], "¡Que tengas un buen día!", "Hora de salida")

    def _registrar(self, fn, titulo, etiqueta_hora):
        self._timer.stop()
        self._detener_brillo()
        for b in (self.btn_inicio, self.btn_fin):   # evita doble clic mientras se guarda
            self._apagar(b)
        ok, momento = intentar(self, fn, self.conn, self.empleado["id"])
        if not ok:
            self.terminado.emit()
            return
        self.lbl_msj_arriba.setText(titulo)
        self.lbl_msj_abajo.setText(f"{etiqueta_hora}: {momento:%H:%M}")
        self.setCurrentIndex(1)
        self._timer.start(MS_MENSAJE)

    def detener(self):
        """Al salir de esta pantalla: sin temporizadores ni animación pendientes."""
        self._timer.stop()
        self._detener_brillo()
        self.empleado = None
