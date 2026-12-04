"""Ventana principal: pantalla de ID (inicio), turno del trabajador, login de Admin, Pagos y Mi cuenta."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import auth, pagos
from .pagos_view import PagosView
from .turno_view import TurnoView
from .widgets import intentar

# Pantallas del QStackedWidget
INICIO_ID, LOGIN_ADMIN, PAGOS, CUENTA, TURNO = range(5)
_REQUIEREN_SESION = {PAGOS, CUENTA}
MS_REVISAR_TURNOS = 30_000   # cada cuánto se buscan turnos de más de 12 h para cerrarlos

_BOTON = ("QPushButton{{font-size:{tam}px;font-weight:bold;color:white;background:{color};"
          "border:none;border-radius:8px;padding:8px 24px}}QPushButton:hover{{background:{hover}}}")


def _boton(texto, color="#2e7d32", hover="#1b5e20", tam=18):
    b = QPushButton(texto)
    b.setCursor(Qt.PointingHandCursor)
    b.setStyleSheet(_BOTON.format(tam=tam, color=color, hover=hover))
    return b


def _titulo(texto, tam=22):
    t = QLabel(texto)
    t.setStyleSheet(f"font-size:{tam}px;font-weight:bold")
    t.setAlignment(Qt.AlignCenter)
    return t


class MainWindow(QMainWindow):
    def __init__(self, conn, titulo="Turnos"):
        super().__init__()
        self.conn = conn
        self.setWindowTitle(titulo)
        self.resize(1100, 640)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.usuario = None              # administrador con sesión iniciada (fila de auth.obtener_usuario)
        self._botones_usuario = []       # pestaña con el nombre, una por pantalla con sesión
        self._antes_de_cuenta = PAGOS    # a dónde vuelve "Mi cuenta"

        self.pagos = PagosView(conn)
        self.stack.addWidget(self._inicio_id())                            # INICIO_ID
        self.stack.addWidget(self._login_admin())                          # LOGIN_ADMIN
        self.stack.addWidget(self._con_barra(self.pagos))                  # PAGOS (inicio del administrador)
        self.stack.addWidget(self._cuenta())                               # CUENTA
        self.turno = TurnoView(conn)
        self.turno.terminado.connect(self._fin_turno_view)
        self.stack.addWidget(self.turno)                                   # TURNO
        self._ir(INICIO_ID)

        # Turnos olvidados: se cierran solos en cuanto pasan 12 h, aunque nadie use la app.
        self._vigilante = QTimer(self)
        self._vigilante.timeout.connect(self._revisar_turnos)
        self._vigilante.start(MS_REVISAR_TURNOS)
        self._revisar_turnos()

    def _revisar_turnos(self):
        if pagos.cerrar_turnos_vencidos(self.conn) and self.stack.currentIndex() == PAGOS:
            self.pagos.refrescar()

    # --- Sesión ---
    def _barra_sesion(self, volver_texto=None, volver_a=None):
        """Barra superior de las pantallas con sesión: [volver] ......... [👤 Nombre] [Cerrar sesión]"""
        barra = QHBoxLayout()
        if volver_texto:
            volver = QPushButton(volver_texto)
            volver.clicked.connect(volver_a)
            barra.addWidget(volver)
        barra.addStretch()
        cuenta = QPushButton()
        cuenta.setCursor(Qt.PointingHandCursor)
        cuenta.setToolTip("Mi cuenta: cambiar nombre, usuario o contraseña")
        cuenta.clicked.connect(self._abrir_cuenta)
        self._botones_usuario.append(cuenta)
        barra.addWidget(cuenta)
        salir = QPushButton("Cerrar sesión")
        salir.clicked.connect(self._cerrar_sesion)
        barra.addWidget(salir)
        return barra

    def _iniciar_sesion(self, usuario):
        self.usuario = usuario
        texto = f"👤 {auth.nombre_visible(usuario)}"
        for b in self._botones_usuario:
            b.setText(texto)

    def _cerrar_sesion(self):
        self.usuario = None
        for b in self._botones_usuario:
            b.setText("")
        self._ir(INICIO_ID)

    def _abrir_cuenta(self):
        if self.stack.currentIndex() != CUENTA:
            self._antes_de_cuenta = self.stack.currentIndex()
        self._ir(CUENTA)

    # --- Pantalla inicial: el trabajador escribe su ID ---
    def _inicio_id(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        arriba = QHBoxLayout()
        arriba.addStretch()
        admin = QPushButton("Admin")                    # pestaña pequeña -> login de administrador
        admin.setCursor(Qt.PointingHandCursor)
        admin.setToolTip("Ingreso de administrador")   # estilo por defecto: se ve bien en tema claro y oscuro
        admin.clicked.connect(lambda: self._ir(LOGIN_ADMIN))
        arriba.addWidget(admin)
        lay.addLayout(arriba)

        lay.addStretch()
        lay.addWidget(_titulo("Por favor entre su ID", 40))
        lay.addSpacing(24)
        self.txt_id = QLineEdit()
        self.txt_id.setPlaceholderText("Ej. 001")
        self.txt_id.setAlignment(Qt.AlignCenter)
        self.txt_id.setFixedWidth(360)
        self.txt_id.setStyleSheet("font-size:24px;padding:8px")
        self.txt_id.returnPressed.connect(self._entrar_id)
        lay.addWidget(self.txt_id, alignment=Qt.AlignHCenter)
        lay.addSpacing(16)
        entrar = _boton("Entrar", tam=20)
        entrar.setFixedWidth(360)
        entrar.clicked.connect(self._entrar_id)
        lay.addWidget(entrar, alignment=Qt.AlignHCenter)
        lay.addStretch()
        return w

    def _entrar_id(self):
        """ID válido -> pantalla de turno del trabajador; si no, aviso y se queda para corregirlo."""
        pagos.cerrar_turnos_vencidos(self.conn)     # un turno de más de 12 h ya no se puede cerrar a mano
        ok, empleado = intentar(self, pagos.buscar_empleado_por_codigo, self.conn, self.txt_id.text())
        if not ok:
            self.txt_id.selectAll()
            self.txt_id.setFocus()
            return
        self.turno.mostrar(empleado)
        self._ir(TURNO)

    def _fin_turno_view(self):
        if self.stack.currentIndex() == TURNO:      # el temporizador no debe sacar de otra pantalla
            self._ir(INICIO_ID)

    # --- Login de administrador ---
    def _login_admin(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        volver = QPushButton("← Volver")
        volver.clicked.connect(lambda: self._ir(INICIO_ID))
        lay.addWidget(volver, alignment=Qt.AlignLeft)
        lay.addStretch()
        self.lbl_login = _titulo("Ingreso de administrador", 28)
        lay.addWidget(self.lbl_login)
        self.lbl_login_ayuda = QLabel("No hay administradores todavía: cree el primero.")
        self.lbl_login_ayuda.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl_login_ayuda)
        lay.addSpacing(16)
        self.txt_usuario = QLineEdit()
        self.txt_clave = QLineEdit()
        self.txt_confirmar = QLineEdit()
        self.form_login = QFormLayout()
        for etiqueta, campo in (("Usuario:", self.txt_usuario), ("Contraseña:", self.txt_clave),
                                ("Repita la contraseña:", self.txt_confirmar)):
            if campo is not self.txt_usuario:
                campo.setEchoMode(QLineEdit.Password)
            campo.setFixedWidth(280)
            campo.setStyleSheet("font-size:16px;padding:6px")
            campo.returnPressed.connect(self._ingresar_admin)
            self.form_login.addRow(etiqueta, campo)
        caja = QWidget()
        caja.setLayout(self.form_login)
        lay.addWidget(caja, alignment=Qt.AlignHCenter)
        lay.addSpacing(12)
        self.btn_ingresar = _boton("Ingresar", color="#1565c0", hover="#0d47a1", tam=16)
        self.btn_ingresar.clicked.connect(self._ingresar_admin)
        lay.addWidget(self.btn_ingresar, alignment=Qt.AlignHCenter)
        lay.addStretch()
        return w

    def _preparar_login(self):
        """Base sin usuarios (instalación nueva) -> el mismo formulario crea el primer administrador."""
        self._creando_admin = not auth.hay_usuarios(self.conn)
        self.lbl_login.setText("Crear administrador" if self._creando_admin else "Ingreso de administrador")
        self.lbl_login_ayuda.setVisible(self._creando_admin)
        self.form_login.setRowVisible(self.txt_confirmar, self._creando_admin)
        self.btn_ingresar.setText("Crear e ingresar" if self._creando_admin else "Ingresar")
        for campo in (self.txt_usuario, self.txt_clave, self.txt_confirmar):
            campo.clear()

    def _ingresar_admin(self):
        if self._creando_admin:
            ok, usuario = intentar(self, auth.crear_primer_admin, self.conn, self.txt_usuario.text(),
                                   self.txt_clave.text(), self.txt_confirmar.text())
        else:
            ok, usuario = intentar(self, auth.verificar_admin, self.conn, self.txt_usuario.text(),
                                   self.txt_clave.text())
        self.txt_clave.clear()
        self.txt_confirmar.clear()
        if ok:
            self.txt_usuario.clear()
            self._iniciar_sesion(usuario)
            self.pagos.mostrar_inicio()
            self._ir(PAGOS)

    def _con_barra(self, vista):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addLayout(self._barra_sesion())
        lay.addWidget(vista)
        return w

    # --- Mi cuenta: nombre para mostrar, usuario y contraseña ---
    def _cuenta(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addLayout(self._barra_sesion("← Volver", lambda: self._ir(self._antes_de_cuenta)))
        lay.addStretch()
        lay.addWidget(_titulo("Mi cuenta", 28))
        lay.addSpacing(16)
        self.cta_mostrar = QLineEdit()
        self.cta_usuario = QLineEdit()
        self.cta_nueva = QLineEdit()
        self.cta_confirmar = QLineEdit()
        self.cta_actual = QLineEdit()
        self.cta_mostrar.setPlaceholderText("Si se deja vacío se muestra el usuario")
        self.cta_nueva.setPlaceholderText("Dejar vacío para no cambiarla")
        self.cta_actual.setPlaceholderText("Obligatoria para guardar cambios")
        form = QFormLayout()
        for etiqueta, campo in (("Nombre para mostrar:", self.cta_mostrar), ("Usuario:", self.cta_usuario),
                                ("Nueva contraseña:", self.cta_nueva),
                                ("Repita la nueva contraseña:", self.cta_confirmar),
                                ("Contraseña actual:", self.cta_actual)):
            if campo in (self.cta_nueva, self.cta_confirmar, self.cta_actual):
                campo.setEchoMode(QLineEdit.Password)
            campo.setFixedWidth(300)
            campo.setStyleSheet("font-size:16px;padding:6px")
            campo.returnPressed.connect(self._guardar_cuenta)
            if campo is self.cta_actual:
                form.addRow(QLabel(""))                      # separa la confirmación del resto
            form.addRow(etiqueta, campo)
        caja = QWidget()
        caja.setLayout(form)
        lay.addWidget(caja, alignment=Qt.AlignHCenter)
        lay.addSpacing(12)
        guardar = _boton("Guardar cambios", color="#1565c0", hover="#0d47a1", tam=16)
        guardar.clicked.connect(self._guardar_cuenta)
        lay.addWidget(guardar, alignment=Qt.AlignHCenter)
        lay.addStretch()
        return w

    def _preparar_cuenta(self):
        self.cta_mostrar.setText(self.usuario["nombre_mostrar"])
        self.cta_usuario.setText(self.usuario["nombre"])
        for campo in (self.cta_nueva, self.cta_confirmar, self.cta_actual):
            campo.clear()

    def _guardar_cuenta(self):
        ok, usuario = intentar(self, auth.actualizar_cuenta, self.conn, self.usuario["id"],
                               self.cta_actual.text(), self.cta_mostrar.text(), self.cta_usuario.text(),
                               self.cta_nueva.text(), self.cta_confirmar.text())
        for campo in (self.cta_nueva, self.cta_confirmar, self.cta_actual):
            campo.clear()
        if ok:
            self._iniciar_sesion(usuario)
            QMessageBox.information(self, "Mi cuenta", "Cambios guardados.")
            self._ir(self._antes_de_cuenta)

    def _ir(self, i):
        if i in _REQUIEREN_SESION and self.usuario is None:
            i = INICIO_ID
        if i == TURNO and self.turno.empleado is None:
            i = INICIO_ID
        if i != TURNO:
            self.turno.detener()
        if i == PAGOS:
            self.pagos.refrescar()
        elif i == INICIO_ID:
            self.txt_id.clear()
        elif i == LOGIN_ADMIN:
            self._preparar_login()
        elif i == CUENTA:
            self._preparar_cuenta()
        self.stack.setCurrentIndex(i)
        foco = {INICIO_ID: self.txt_id, LOGIN_ADMIN: self.txt_usuario, CUENTA: self.cta_mostrar}
        foco.get(i, self.stack).setFocus()
