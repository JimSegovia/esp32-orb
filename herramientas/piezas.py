"""Piezas de interfaz que comparten la ventana principal y el editor."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton, QWidget

from idioma import tr

ACENTO = "#33c7ff"


def tiempo(s):
    return f"{int(s // 60)}:{s % 60:05.2f}"


def etiqueta(texto="", nombre="suave"):
    """Texto ya traducido, como en boton()."""
    e = QLabel(tr(texto))
    e.setObjectName(nombre)
    return e


def boton(texto, accion, principal=False, ayuda=""):
    b = QPushButton(tr(texto))
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: accion())
    if principal:
        b.setObjectName("principal")
    if ayuda:
        b.setToolTip(tr(ayuda))
        b.setAccessibleName(tr(ayuda))
    return b


class VentanaEdicion(QWidget):
    """Base de los editores: guardar, cancelar y preguntar al cerrar.

    Cada editor define actuales(), sin_cambios() y soltar().
    """
    TITULO = "Editar"
    probar = Signal(dict)    # ajustes en curso, para verlos en la pantalla
    guardado = Signal(dict)
    cancelado = Signal()

    def __init__(self, padre=None):
        super().__init__(padre, Qt.Window)
        self.setWindowModality(Qt.ApplicationModal)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setObjectName("fondo")
        self.terminado = False

    def _terminar(self, guardar):
        self.terminado = True
        self.soltar()
        if guardar:
            self.guardado.emit(self.actuales())
        else:
            self.cancelado.emit()

    def guardar(self):
        self._terminar(True)
        self.close()

    def cancelar(self):
        self._terminar(False)
        self.close()

    def closeEvent(self, e):
        if not self.terminado:
            guardar = False
            if not self.sin_cambios():
                r = QMessageBox.question(
                    self, tr(self.TITULO), tr("¿Guardar los cambios?"),
                    QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
                if r == QMessageBox.Cancel:
                    e.ignore()
                    return
                guardar = r == QMessageBox.Save
            self._terminar(guardar)
        e.accept()
