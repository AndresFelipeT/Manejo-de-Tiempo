"""Pantalla del administrador: Datos Empleado, Turnos (registros de entrada/salida), Turnos abiertos y
Turnos Mensuales (meses cerrados con el total de horas de cada trabajador).

Solo se manejan horas: lo relacionado con pagos (salario, valor hora, bonificaciones, deducciones, pago del día)
ya no se muestra. La base y app/pagos.py lo conservan; los turnos se guardan en la tabla `pago` y, al editar,
los campos ocultos mantienen su valor.
"""
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QPushButton,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import db, exportar, pagos
from .widgets import Buscador, Tabla, aviso, confirmar, intentar, pedir

# Horas extras y recargos desactivados por ahora: se ocultan sus campos, columnas y la pestaña
# "Datos Recargo". Los datos y cálculos siguen en la base; poner True para volver a mostrarlos.
MOSTRAR_HORAS_EXTRAS = False
_CLAVES_EXTRAS = {"horas_extras", "tipo_recargo", "factor_recargo", "recargo_id", "horas_total"}


def _sin_extras(items, pos_clave):
    """Quita columnas de Tabla (clave en pos 1) o campos de pedir (pos 0) de horas extras si está desactivado."""
    if MOSTRAR_HORAS_EXTRAS:
        return items
    return [it for it in items if it[pos_clave] not in _CLAVES_EXTRAS]


def _barra(*botones):
    lay = QHBoxLayout()
    for b in botones:
        lay.addWidget(b)
    lay.addStretch()
    return lay


def _btn(texto, fn):
    b = QPushButton(texto)
    b.clicked.connect(fn)
    return b


class PagosView(QTabWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self._emp = self._tab_empleados()
        self._rec = self._tab_recargos()
        self.setTabVisible(self.indexOf(self._rec.parentWidget()), MOSTRAR_HORAS_EXTRAS)
        self._pag = self._tab_registros()
        self._tur = self._tab_turnos()
        self._men = self._tab_mensuales()
        self.refrescar()

    def mostrar_inicio(self):
        """Pestaña que se ve al ingresar el administrador: Datos Empleado."""
        self.setCurrentIndex(self.indexOf(self._emp.parentWidget()))

    # --- helpers de pestaña ---
    def _pestana(self, titulo, tabla, botones, extra_top=None):
        w = QWidget()
        lay = QVBoxLayout(w)
        if extra_top is not None:
            lay.addLayout(extra_top)
        lay.addLayout(_barra(*botones))
        lay.addWidget(tabla)
        self.addTab(w, titulo)
        return tabla

    def _filtro_trabajador(self, al_cambiar):
        filtro = Buscador("Todos · escriba el ID o el nombre…")
        filtro.editTextChanged.connect(al_cambiar)
        top = QHBoxLayout()
        top.addWidget(QLabel("Trabajador (ID):"))
        top.addWidget(filtro)
        top.addStretch()
        return filtro, top

    @staticmethod
    def _criterio(filtro):
        """Trabajador reconocido -> (su id, ''); texto sin resolver -> (None, ID parcial)."""
        emp_id = filtro.valor()
        return emp_id, ("" if emp_id is not None else filtro.texto().split(" - ")[0])

    # --- Datos Empleado ---
    def _tab_empleados(self):
        t = Tabla([("ID", "codigo", "txt"), ("Cédula", "cedula", "txt"), ("Trabajador", "nombre", "txt"),
                   ("Cargo", "cargo", "txt")])
        t.doubleClicked.connect(lambda _: self._editar_emp(t.id_seleccionado()))
        return self._pestana("Datos Empleado", t, [
            _btn("Agregar", lambda: self._editar_emp(None)),
            _btn("Editar", lambda: self._editar_emp(t.id_seleccionado())),
            _btn("Eliminar", self._borrar_emp)])

    def _editar_emp(self, id):
        if id is None:
            vals = {"codigo": pagos.siguiente_codigo(self.conn)}
        else:
            vals = dict(self.conn.execute("SELECT * FROM empleado WHERE id=?", (id,)).fetchone())
        d = pedir(self, "Empleado", [("codigo", "ID", "txt", None), ("nombre", "Trabajador", "txt", None),
                                     ("cedula", "Cédula", "txt", None), ("cargo", "Cargo", "txt", None)], vals)
        if d:
            # el salario ya no se muestra: se conserva el que tenga (0 para trabajadores nuevos)
            ok, _ = intentar(self, pagos.guardar_empleado, self.conn, d["nombre"], vals.get("salario", 0),
                             d["cargo"], d["cedula"], id, d["codigo"])
            if ok:
                self.refrescar()

    def _borrar_emp(self):
        id = self._emp.id_seleccionado()
        if id and confirmar(self, "¿Eliminar al trabajador? (si tiene turnos registrados solo se desactiva)"):
            pagos.eliminar_empleado(self.conn, id)
            self.refrescar()

    # --- Recargos (oculta mientras MOSTRAR_HORAS_EXTRAS = False) ---
    def _tab_recargos(self):
        t = Tabla([("Tipo de Hora o Recargo", "nombre", "txt"), ("% Recargo", "porcentaje", "pct"),
                   ("Recargo Numérico", "numerico", "num")])
        return self._pestana("Datos Recargo", t, [
            _btn("Agregar", lambda: self._editar_rec(None)),
            _btn("Editar", lambda: self._editar_rec(t.id_seleccionado()))])

    def _editar_rec(self, id):
        vals = None
        if id is not None:
            r = self.conn.execute("SELECT * FROM recargo WHERE id=?", (id,)).fetchone()
            vals = {"nombre": r["nombre"], "porcentaje": r["porcentaje"] * 100}
        d = pedir(self, "Recargo", [("nombre", "Tipo", "txt", None),
                                    ("porcentaje", "% Recargo (ej. 25)", "num", None)], vals)
        if d:
            ok, _ = intentar(self, pagos.guardar_recargo, self.conn, d["nombre"], d["porcentaje"] / 100, id)
            if ok:
                self.refrescar()

    # --- Turnos (registros con entrada y salida) ---
    def _tab_registros(self):
        self.filtro, top = self._filtro_trabajador(self._cargar_registros)
        t = Tabla(_sin_extras([
            ("Fecha", "fecha", "txt"), ("ID", "codigo", "txt"), ("Cédula", "cedula", "txt"),
            ("Trabajador", "trabajador", "txt"), ("Hora de entrada", "hora_entrada", "txt"),
            ("Hora de salida", "hora_salida", "txt"), ("Horas trabajadas", "horas", "num"),
            ("H. Extras", "horas_extras", "num"), ("Observaciones", "observaciones", "txt")], 1),
            resaltar=self._color_registro, nota=self._nota_registro)
        t.doubleClicked.connect(lambda _: self._editar_registro())
        self.lbl_total = QLabel()
        tabla = self._pestana("Turnos", t, [_btn("Registrar turno", self._nuevo_registro),
                                            _btn("Editar turno", self._editar_registro),
                                            _btn("Eliminar turno", self._borrar_registro), self.lbl_total], top)
        # Horas por semana: solo visible cuando el filtro corresponde a un único trabajador.
        self.semanas = QWidget()
        lay = QVBoxLayout(self.semanas)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lbl_semanas = QLabel()
        self.lbl_semanas.setStyleSheet("font-weight:bold")
        self._sem = Tabla(_sin_extras([
            ("Desde (lunes)", "desde", "txt"), ("Hasta (domingo)", "hasta", "txt"),
            ("Días", "dias", "num"), ("Horas trabajadas", "horas", "num"),
            ("Horas extras", "horas_extras", "num"), ("Total horas", "horas_total", "num")], 1))
        self._sem.setMaximumHeight(220)
        lay.addWidget(self.lbl_semanas)
        lay.addWidget(self._sem)
        tabla.parentWidget().layout().addWidget(self.semanas)
        return tabla

    def _formulario_registro(self, titulo, valores=None):
        """Formulario de registrar/editar turno. Devuelve los datos o None si se cancela."""
        emps = [(f"{e['codigo']} - {e['nombre']}", e["id"]) for e in pagos.listar_empleados(self.conn)]
        recs = [("(sin recargo)", None)] + [(r["nombre"], r["id"]) for r in pagos.listar_recargos(self.conn)]
        actual = (valores or {}).get("empleado_id")
        if actual is not None and actual not in {v for _, v in emps}:
            # turno de un trabajador desactivado: se puede editar sin cambiarle el trabajador
            emps.append((f"{valores['codigo']} - {valores['trabajador']} (inactivo)", actual))
        if not emps:
            aviso(self, "Primero agrega trabajadores.")
            return None
        return pedir(self, titulo, _sin_extras([
            ("fecha", "Fecha", "date", None), ("empleado_id", "Trabajador (ID)", "buscar", emps),
            ("hora_entrada", "Hora de entrada", "time", "08:00"),
            ("hora_salida", "Hora de salida", "time", "16:00"),
            ("horas_extras", "Horas extras", "num", None),
            ("recargo_id", "Tipo de recargo", "combo", recs),
            ("observaciones", "Observaciones", "txt", None)], 0), valores)

    def _guardar_registro(self, fn, *antes, d, base=None):
        """Los campos que no están en el formulario conservan su valor (base) o van en 0 si es nuevo."""
        base = base or {}
        v = lambda k, defecto=0: d.get(k, base.get(k, defecto))
        return intentar(self, fn, self.conn, *antes, d["fecha"], d["empleado_id"], d["hora_entrada"],
                        d["hora_salida"], v("horas_extras"), v("recargo_id", None), v("bonificaciones"),
                        v("auxilio_transporte"), v("deducciones"), d["observaciones"])[0]

    def _nuevo_registro(self):
        d = self._formulario_registro("Registrar turno")
        if d and self._guardar_registro(pagos.registrar_pago, d=d):
            self.refrescar()

    def _editar_registro(self):
        id = self._pag.id_seleccionado()
        if not id:
            aviso(self, "Seleccione el turno a editar.")
            return
        p = dict(pagos.obtener_pago(self.conn, id))
        if p["cierre_id"] is not None:
            aviso(self, "Ese turno pertenece a un mes cerrado y no se puede editar.")
            return
        d = self._formulario_registro("Editar turno", p)
        if d and self._guardar_registro(pagos.editar_pago, id, d=d, base=p):
            self.refrescar()

    @staticmethod
    def _color_registro(f):
        """Rojo = turno con aviso (olvidado, cerrado por el admin, 12 h) hasta editarlo; tiene prioridad.
        Amarillo = ese día el trabajador no llega a 7:50 h sumando todos sus turnos (jornada corta)."""
        if f["cierre_automatico"]:
            return "rojo"
        return "amarillo" if f["jornada_corta"] else None

    @staticmethod
    def _nota_registro(f):
        partes = [f["observaciones"]] if f["observaciones"] else []
        if f["jornada_corta"]:
            partes.append(f"Jornada corta: {pagos.horas_a_texto(f['horas_dia'])} h en el día "
                          f"(mínimo {pagos.horas_a_texto(db.MINUTOS_JORNADA_MINIMA / 60)})")
        return "\n".join(partes)

    def _borrar_registro(self):
        id = self._pag.id_seleccionado()
        if id and confirmar(self, "¿Eliminar el turno seleccionado?"):
            intentar(self, pagos.eliminar_pago, self.conn, id)
            self.refrescar()

    def _cargar_registros(self):
        emp_id, texto = self._criterio(self.filtro)
        filas = pagos.listar_pagos(self.conn, emp_id, codigo=texto)
        self._pag.cargar(filas)
        horas = sum(f["horas"] for f in filas)
        cortos = sum(1 for f in filas if f["jornada_corta"] and not f["cierre_automatico"])
        self.lbl_total.setText(f"   Turnos mostrados: {len(filas)}  ·  horas: {pagos.horas_a_texto(horas)}"
                               f"  ·  en amarillo (día con menos de "
                               f"{pagos.horas_a_texto(db.MINUTOS_JORNADA_MINIMA / 60)} h): {cortos}")

        self.semanas.setVisible(emp_id is not None)
        if emp_id is not None:
            sem = pagos.horas_por_semana(self.conn, emp_id)
            self._sem.cargar(sem)
            total = sum(s["horas_total" if MOSTRAR_HORAS_EXTRAS else "horas"] for s in sem)
            self.lbl_semanas.setText(f"Horas por semana — {self.filtro.itemText(self.filtro.findData(emp_id))}"
                                     f"   (total: {pagos.horas_a_texto(total)} h)")

    # --- Turnos abiertos (marcados en la pantalla de ID y aún sin cerrar) ---
    def _tab_turnos(self):
        self.filtro_tur, top = self._filtro_trabajador(self._cargar_turnos)
        t = Tabla([("ID", "codigo", "txt"), ("Cédula", "cedula", "txt"), ("Trabajador", "trabajador", "txt"),
                   ("Fecha", "fecha", "txt"), ("Hora de entrada", "hora_entrada", "txt"),
                   ("Tiempo transcurrido", "transcurrido", "txt"),
                   ("Cierre automático", "cierre_auto", "txt")])
        self.lbl_turnos = QLabel()
        return self._pestana("Turnos abiertos", t, [
            _btn("Cerrar turno", self._cerrar_turno), _btn("Descartar turno", self._descartar_turno),
            _btn("Actualizar", self.refrescar), self.lbl_turnos], top)

    def _cargar_turnos(self):
        emp_id, texto = self._criterio(self.filtro_tur)
        filas = pagos.listar_turnos_abiertos(self.conn, emp_id, codigo=texto)
        self._tur.cargar(filas)
        self.lbl_turnos.setText(f"   Turnos abiertos mostrados: {len(filas)}  ·  se cierran solos a las "
                                f"{pagos.HORAS_MAXIMAS_TURNO}:00 horas")

    def _cerrar_turno(self):
        emp_id = self._tur.id_seleccionado()
        if not emp_id:
            aviso(self, "Seleccione el turno a cerrar.")
            return
        fila = self._tur.item(self._tur.currentRow(), 2).text()
        if confirmar(self, f"¿Cerrar el turno de {fila} con la hora actual ({datetime.now():%H:%M})?\n"
                           "El turno quedará marcado en rojo con la observación "
                           f"'{pagos.OBS_CERRADO_ADMIN}'."):
            intentar(self, pagos.cerrar_turno_manual, self.conn, emp_id)
            self.refrescar()

    def _descartar_turno(self):
        emp_id = self._tur.id_seleccionado()
        if emp_id and confirmar(self, "¿Descartar el turno seleccionado? No quedará registrado."):
            intentar(self, pagos.descartar_turno, self.conn, emp_id)
            self.refrescar()

    # --- Turnos Mensuales (meses cerrados: total de horas por trabajador) ---
    VISTAS_MES = [("Por mes", "mes"), ("Por trabajador", "trabajador"), ("Con observación", "observacion")]

    def _tab_mensuales(self):
        self.ver_mes = QComboBox()
        for texto, clave in self.VISTAS_MES:
            self.ver_mes.addItem(texto, clave)
        self.sel_mes = QComboBox()                      # meses cerrados (vista "Por mes")
        self.sel_mes.setMinimumWidth(180)
        self.sel_trab = Buscador("Escriba el ID o el nombre…")   # vista "Por trabajador"
        self.ver_mes.currentIndexChanged.connect(self._cargar_mensuales)
        self.sel_mes.currentIndexChanged.connect(self._cargar_mensuales)
        self.sel_trab.editTextChanged.connect(self._cargar_mensuales)
        top = QHBoxLayout()
        top.addWidget(QLabel("Ver:"))
        top.addWidget(self.ver_mes)
        top.addSpacing(12)
        top.addWidget(self.sel_mes)
        top.addWidget(self.sel_trab)
        top.addStretch()
        t = Tabla([("Mes", "nombre_mes", "txt"), ("ID", "codigo", "txt"), ("Trabajador", "trabajador", "txt"),
                   ("Horas trabajadas", "horas", "num"), ("Observación", "observacion", "txt")],
                  resaltar=lambda f: bool(f["observacion"]))
        self.lbl_mensual = QLabel()
        return self._pestana("Turnos Mensuales", t, [_btn("Cerrar mes", self._cerrar_mes),
                                                     _btn("Exportar semana a Excel", self._exportar_excel),
                                                     self.lbl_mensual], top)

    def _exportar_excel(self):
        """Horas de cada trabajador en la semana elegida (lunes a domingo) a un archivo .xlsx."""
        actual = exportar.lunes_de(date.today())
        opciones = [(("Esta semana · " if lunes == actual else "") + exportar.etiqueta_semana(lunes), lunes.isoformat())
                    for lunes in pagos.semanas_exportables(self.conn)]
        d = pedir(self, "Exportar semana a Excel", [("lunes", "Semana", "combo", opciones)],
                  {"lunes": actual.isoformat()})
        if not d:
            return
        dia = date.fromisoformat(d["lunes"])
        destino = Path.home() / "Documents"
        destino = destino if destino.is_dir() else Path.home()
        ruta, _ = QFileDialog.getSaveFileName(self, "Guardar horas de la semana",
                                              str(destino / exportar.nombre_archivo(dia)), "Libro de Excel (*.xlsx)")
        if not ruta:
            return
        if not ruta.lower().endswith(".xlsx"):
            ruta += ".xlsx"
        ok, guardado = intentar(self, exportar.exportar_horas_semana, self.conn, ruta, dia)
        if ok and confirmar(self, f"Se guardó:\n{guardado}\n\n¿Abrir el archivo ahora?"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(guardado)))

    def _cargar_mensuales(self):
        vista = self.ver_mes.currentData()
        self.sel_mes.setVisible(vista == "mes")
        self.sel_trab.setVisible(vista == "trabajador")
        if vista == "mes":
            mes = self.sel_mes.currentData()
            filas = pagos.turnos_mensuales(self.conn, mes=mes) if mes else []
        elif vista == "trabajador":
            emp_id = self.sel_trab.valor()
            filas = pagos.turnos_mensuales(self.conn, empleado_id=emp_id) if emp_id is not None else []
        else:
            filas = pagos.turnos_mensuales(self.conn, solo_observacion=True)
        self._men.cargar(filas)
        con_obs = sum(1 for f in filas if f["observacion"])
        self.lbl_mensual.setText(f"   Filas: {len(filas)}  ·  con observación: {con_obs}  ·  "
                                 f"horas esperadas por mes: {db.HORAS_MES}")

    def _cerrar_mes(self):
        meses = pagos.meses_cerrables(self.conn)
        if not meses:
            aviso(self, "No hay meses terminados con turnos para cerrar.\n"
                        "Un mes se puede cerrar cuando ya terminó (por ejemplo, noviembre desde el 1 de diciembre).")
            return
        nombres = [pagos.nombre_mes(m) for m in meses]
        elegido, ok = QInputDialog.getItem(self, "Cerrar mes", "Mes a cerrar:", nombres, 0, False)
        if not ok:
            return
        mes = meses[nombres.index(elegido)]
        if confirmar(self, f"Se cerrará {elegido}: sus turnos saldrán de la pestaña 'Turnos' y quedará el total de "
                           "horas de cada trabajador en 'Turnos Mensuales'.\n"
                           "Después ya no se podrán editar los turnos de ese mes. ¿Continuar?"):
            ok2, _ = intentar(self, pagos.cerrar_mes, self.conn, mes)
            if ok2:
                self.refrescar()
                self.ver_mes.setCurrentIndex(0)
                self.sel_mes.setCurrentIndex(max(self.sel_mes.findData(mes), 0))

    # --- refresco general ---
    def refrescar(self):
        pagos.cerrar_turnos_vencidos(self.conn)        # turnos de más de 12 h se cierran antes de mostrar
        self._emp.cargar(pagos.listar_empleados(self.conn))
        self._rec.cargar(pagos.listar_recargos(self.conn))
        opciones = [(f"{e['codigo']} - {e['nombre']}", e["id"]) for e in pagos.listar_empleados(self.conn)]
        self.filtro.set_opciones(opciones)
        self._cargar_registros()
        self.filtro_tur.set_opciones(opciones)
        self._cargar_turnos()

        actual = self.sel_mes.currentData()
        self.sel_mes.blockSignals(True)
        self.sel_mes.clear()
        for c in pagos.listar_cierres(self.conn):
            self.sel_mes.addItem(c["nombre"], c["mes"])
        self.sel_mes.setCurrentIndex(max(self.sel_mes.findData(actual), 0))
        self.sel_mes.blockSignals(False)
        # por trabajador: también los inactivos que tienen meses archivados
        archivados = {(f["codigo"], f["trabajador"], f["empleado_id"]) for f in pagos.turnos_mensuales(self.conn)}
        ids = {v for _, v in opciones}
        self.sel_trab.set_opciones(opciones + sorted((f"{c} - {n} (inactivo)", i) for c, n, i in archivados
                                                     if i not in ids))
        self._cargar_mensuales()
