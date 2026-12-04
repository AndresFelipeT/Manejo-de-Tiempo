"""Widgets reutilizables: tabla de solo lectura, diálogo de formulario y buscador de trabajador."""
from PySide6.QtCore import QDate, Qt, QTime
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QCompleter, QDateEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem,
                               QTimeEdit, QVBoxLayout)

TAMANO_LETRA_TABLA = 12  # puntos; súbelo o bájalo para cambiar el tamaño de todas las tablas


def fmt(v, kind="num"):
    if v is None:
        return ""
    if kind == "money":
        return f"$ {v:,.0f}"
    if kind == "num":
        return f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else f"{v:,}"
    if kind == "pct":
        return f"{v:.0%}"
    return str(v)


class Tabla(QTableWidget):
    """Tabla de solo lectura. columnas = [(titulo, clave, tipo)], tipo: txt|num|money|pct.
    resaltar(fila) -> color de la fila: "rojo" (o True; ej. turno cerrado automáticamente), "amarillo"
    (ej. jornada corta) o None/False para dejarla normal.
    nota(fila) -> texto que se ve al pasar el mouse por cualquier celda de la fila (ej. observaciones)."""

    COLORES = {  # (fondo, texto)
        "rojo": (QColor("#e53935"), QColor("#ffffff")),
        "amarillo": (QColor("#fdd835"), QColor("#000000")),
    }

    def __init__(self, columnas, resaltar=None, nota=None):
        super().__init__(0, len(columnas))
        self.columnas = columnas
        self.resaltar = resaltar
        self.nota = nota
        self.setHorizontalHeaderLabels([c[0] for c in columnas])
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.horizontalHeader().setStretchLastSection(True)
        self.verticalHeader().setVisible(False)
        letra = self.font()
        letra.setPointSize(TAMANO_LETRA_TABLA)
        self.setFont(letra)
        self.horizontalHeader().setFont(letra)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 12)

    def cargar(self, filas):
        self.setRowCount(len(filas))
        for i, f in enumerate(filas):
            color = self.resaltar(f) if self.resaltar else None
            alerta = self.COLORES["rojo" if color is True else color] if color else None
            nota = (self.nota(f) or "").strip() if self.nota else ""
            for j, (_, clave, tipo) in enumerate(self.columnas):
                it = QTableWidgetItem(fmt(f[clave], tipo))
                if tipo != "txt":
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if nota:
                    it.setToolTip(nota)
                elif tipo == "txt" and it.text():
                    it.setToolTip(it.text())              # texto completo si la columna lo recorta
                if alerta:
                    it.setBackground(alerta[0])
                    it.setForeground(alerta[1])
                if j == 0:
                    it.setData(Qt.UserRole, f["id"] if "id" in f.keys() else None)
                self.setItem(i, j, it)
        self.resizeColumnsToContents()
        self.horizontalHeader().setStretchLastSection(True)

    def id_seleccionado(self):
        fila = self.currentRow()
        if fila < 0:
            return None
        return self.item(fila, 0).data(Qt.UserRole)


class FormDialog(QDialog):
    """campos = [(clave, etiqueta, tipo, extra)]
    tipo: txt | num | date | time (extra = 'HH:MM' por defecto) | combo (extra = [(texto, valor)])
    | buscar (como combo, pero se escribe y sugiere coincidencias; ver Buscador).
    valores = dict inicial."""

    def __init__(self, titulo, campos, valores=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(titulo)
        self.setMinimumWidth(360)
        valores = valores or {}
        self._w = {}
        form = QFormLayout()
        for clave, etiqueta, tipo, extra in campos:
            v = valores.get(clave)
            if tipo == "num":
                w = QDoubleSpinBox()
                w.setRange(0, 1e12)
                w.setDecimals(2)
                w.setGroupSeparatorShown(True)
                w.setValue(float(v or 0))
            elif tipo == "date":
                w = QDateEdit(QDate.currentDate() if v is None else QDate.fromString(str(v), Qt.ISODate))
                w.setCalendarPopup(True)
                w.setDisplayFormat("yyyy-MM-dd")
            elif tipo == "time":
                w = QTimeEdit(QTime.fromString(str(v or extra or "00:00"), "HH:mm"))
                w.setDisplayFormat("HH:mm")
            elif tipo == "combo":
                w = QComboBox()
                for texto, valor in extra:
                    w.addItem(texto, valor)
                if v is not None:
                    w.setCurrentIndex(max(w.findData(v), 0))
            elif tipo == "buscar":
                w = Buscador()
                w.set_opciones(extra)
                w.setCurrentIndex(w.findData(v) if v is not None else -1)
            else:
                w = QLineEdit("" if v is None else str(v))
            self._w[clave] = (w, tipo)
            form.addRow(etiqueta, w)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(botones)

    def datos(self):
        out = {}
        for clave, (w, tipo) in self._w.items():
            if tipo == "num":
                out[clave] = w.value()
            elif tipo == "date":
                out[clave] = w.date().toString(Qt.ISODate)
            elif tipo == "time":
                out[clave] = w.time().toString("HH:mm")
            elif tipo == "combo":
                out[clave] = w.currentData()
            elif tipo == "buscar":
                out[clave] = w.valor()
            else:
                out[clave] = w.text().strip()
        return out


class Buscador(QComboBox):
    """Combo editable: se escribe el ID (o parte del nombre) y sugiere las opciones que lo contienen.
    Opciones con texto 'ID - Nombre'. valor() devuelve el dato de la opción elegida o None."""

    def __init__(self, placeholder="Escriba el ID o el nombre…"):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMinimumWidth(240)
        self.lineEdit().setPlaceholderText(placeholder)
        self.lineEdit().setClearButtonEnabled(True)
        comp = self.completer()
        comp.setCompletionMode(QCompleter.PopupCompletion)
        comp.setFilterMode(Qt.MatchContains)
        comp.setCaseSensitivity(Qt.CaseInsensitive)

    def set_opciones(self, opciones):
        """Reemplaza las opciones [(texto, valor)] conservando lo escrito."""
        texto = self.currentText()
        self.blockSignals(True)
        self.clear()
        for t, v in opciones:
            self.addItem(t, v)
        self.setCurrentIndex(-1)
        self.setEditText(texto)
        self.blockSignals(False)

    def texto(self):
        return self.currentText().strip()

    def valor(self):
        """Texto exacto ('001 - Ana'), solo el ID ('001') o una coincidencia única ('luis').
        Vacío, ambiguo o sin coincidencias -> None."""
        txt = self.texto().lower()
        if not txt:
            return None
        textos = [self.itemText(i) for i in range(self.count())]
        for criterio in (lambda t: t.lower() == txt,
                         lambda t: t.split(" - ")[0].strip().lower() == txt,
                         lambda t: txt in t.lower()):
            hallados = [i for i, t in enumerate(textos) if criterio(t)]
            if len(hallados) == 1:
                return self.itemData(hallados[0])
        return None


def pedir(parent, titulo, campos, valores=None):
    dlg = FormDialog(titulo, campos, valores, parent)
    return dlg.datos() if dlg.exec() == QDialog.Accepted else None


def aviso(parent, texto):
    QMessageBox.warning(parent, "Aviso", texto)


def intentar(parent, fn, *args, **kw):
    """Ejecuta fn y muestra el ValueError del núcleo como mensaje. Devuelve (ok, resultado)."""
    try:
        return True, fn(*args, **kw)
    except ValueError as e:
        aviso(parent, str(e))
        return False, None


def confirmar(parent, texto):
    return QMessageBox.question(parent, "Confirmar", texto) == QMessageBox.Yes
