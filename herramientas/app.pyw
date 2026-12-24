"""ESP32 Orb: elige que video se ve en la pantalla ESP32-S3.

Vive junto al reloj de Windows. Clic en el icono: panel rapido. Doble clic o
"Abrir": ventana completa. --oculto arranca sin mostrar la ventana.
--instalar crea los accesos del escritorio y del inicio de Windows.
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import time
import traceback
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QLibraryInfo, QLocale, QObject, QPointF, QRectF, QRunnable,
                            QSize, QStandardPaths, Qt, QThreadPool, QTimer,
                            QTranslator, Signal)
from PySide6.QtGui import (QAction, QColor, QCursor, QGuiApplication, QIcon, QImage,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDialog,
                               QFileDialog, QFrame,
                               QHBoxLayout, QListWidget, QListWidgetItem,
                               QMenu, QSlider, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

import idioma
from editor import Editor, ajustes
from editor_reloj import EditorReloj
from idioma import IDIOMAS, tr
from motor import Clip, Motor
from piezas import ACENTO, boton, etiqueta, tiempo
from placa import SIN_VENTANA, ErrorVideo, filtro_imagen
from relojes import PLANTILLAS, FuenteReloj, completar, dibujar

NOMBRE = "ESP32 Orb"
RAIZ = Path(__file__).resolve().parent.parent
DATOS = Path(os.environ.get("MINIPANTALLA_DATOS", RAIZ / "datos"))
MINIATURAS = DATOS / "miniaturas"
EXTENSIONES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".gif", ".wmv",
               ".mjpeg", ".png", ".jpg", ".jpeg", ".webp", ".bmp"}
BRILLO = 80  # en %, como lo percibe el ojo
GESTOS = {"deslizar": 22, "doble": 550, "vertical": False}  # pixeles, ms y direccion
MM_POR_PIXEL = 32.5 / 240
# video y hora: fijo, el doble toque no lo cambia; toque: el doble toque alterna
MODOS = ("video", "hora", "toque")
ESTILO = f"""
* {{ font-family: 'Segoe UI'; font-size: 13px; color: #e8edf2; }}
#fondo, QDialog {{ background: #14181d; }}
#panel {{ background: #1a1f25; border: 1px solid #2c343d; border-radius: 12px; }}
#lateral {{ background: #1a1f25; border-radius: 12px; }}
QLabel#titulo {{ font-size: 15px; font-weight: 600; }}
QLabel#suave {{ color: #9aa7b4; }}
QPushButton {{ background: #28303a; border: 0; border-radius: 7px; padding: 8px 14px; }}
QPushButton:hover {{ background: #333e4a; }}
QPushButton:pressed {{ background: #222932; }}
QPushButton:focus {{ outline: 0; border: 1px solid {ACENTO}; }}
QPushButton#principal {{ background: {ACENTO}; color: #06222e; font-weight: 600; }}
QPushButton#principal:hover {{ background: #62d5ff; }}
QPushButton#modo {{ padding: 8px 0; }}
QPushButton#modo:checked {{ background: #1d5a73; color: #fff; }}
QPushButton:disabled {{ color: #66727e; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid #55626f; border-radius: 4px; background: #20272f; }}
QCheckBox::indicator:checked {{ background: {ACENTO}; border-color: {ACENTO}; }}
QSlider::groove:horizontal {{ height: 6px; background: #2c353f; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACENTO}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -5px 0; border-radius: 8px; background: #fff; }}
QScrollArea, #dentro {{ background: transparent; border: 0; }}
QPushButton#pestana {{ background: transparent; font-size: 15px; padding: 7px 14px; color: #9aa7b4; }}
QPushButton#pestana:hover {{ color: #fff; }}
QPushButton#pestana:checked {{ background: #1d3a48; color: #fff; font-weight: 600; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QLineEdit, QComboBox {{ background: #20272f; border: 1px solid #333d47; border-radius: 6px; padding: 5px 8px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACENTO}; }}
QComboBox QAbstractItemView {{ background: #1f252c; border: 1px solid #333d47; selection-background-color: #2d3843; }}
QColorDialog {{ background: #1a1f25; }}
QSpinBox {{ background: #20272f; border: 1px solid #333d47; padding: 3px; }}
QMessageBox {{ background: #1a1f25; }}
QListWidget {{ background: transparent; border: 0; outline: 0; }}
QListWidget::item {{ border-radius: 10px; padding: 6px; color: #c6d0da; }}
QListWidget::item:hover {{ background: #20272f; }}
QListWidget::item:selected {{ background: #1d3a48; color: #fff; }}
QMenu {{ background: #1f252c; border: 1px solid #333d47; padding: 5px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: #2d3843; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: transparent; width: 9px; height: 9px; }}
QScrollBar::handle {{ background: #3a4652; border-radius: 4px; min-height: 30px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
  background: transparent; width: 0; height: 0; }}
"""


# ---------- Inicio con Windows y accesos directos ----------
def crear_acceso(destino, argumentos=""):
    """Crea un .lnk con PowerShell; las rutas van por entorno, no en el codigo."""
    pyw = RAIZ / ".venv" / "Scripts" / "pythonw.exe"
    entorno = dict(os.environ, L_DEST=str(destino), L_EXE=str(pyw),
                   L_ARGS=f'"{Path(__file__).resolve()}" {argumentos}'.strip(),
                   L_DIR=str(RAIZ), L_ICO=str(DATOS / "icono.ico"))
    guion = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:L_DEST);"
             "$s.TargetPath=$env:L_EXE;$s.Arguments=$env:L_ARGS;"
             "$s.WorkingDirectory=$env:L_DIR;$s.IconLocation=$env:L_ICO;$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", guion], env=entorno,
                   check=True, timeout=30, creationflags=SIN_VENTANA)


def acceso_inicio():
    return (Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
            / "Startup" / f"{NOMBRE}.lnk")


# ---------- Biblioteca ----------
class Biblioteca:
    def __init__(self):
        MINIATURAS.mkdir(parents=True, exist_ok=True)
        self.archivo = DATOS / "biblioteca.json"
        self.videos, self.actual, self.modo = [], None, "toque"
        self.gestos = dict(GESTOS)
        self.brillo = BRILLO
        self.idioma = "es" if QLocale.system().language() == QLocale.Spanish else "en"
        self.relojes, self.reloj = None, None  # el segundo es el id del elegido
        self.pila = []  # rutas que se recorren deslizando, en orden
        try:
            d = json.loads(self.archivo.read_text("utf8"))
            self.videos, self.actual = d["videos"], d.get("actual")
            if d.get("modo") in MODOS:
                self.modo = d["modo"]
            for k, x in d.get("gestos", {}).items():
                if k in GESTOS and isinstance(x, int):
                    self.gestos[k] = x
            if isinstance(d.get("brillo"), int):
                self.brillo = min(max(d["brillo"], 10), 100)
            if isinstance(d.get("relojes"), list):
                self.relojes = [x for x in map(completar, d["relojes"]) if x]
                self.reloj = d.get("reloj")
            # las listas de antes de que se pudiera elegir estaban en espanol
            self.idioma = d["idioma"] if d.get("idioma") in IDIOMAS else "es"
            # listas de antes de que existiera la pila: van todos
            pila = d.get("pila", [v["ruta"] for v in self.videos])
            self.pila = [r for r in pila if self.buscar(r)]
        except FileNotFoundError:
            pass
        except (ValueError, KeyError):  # danado: apartarlo sin perderlo
            self.archivo.replace(self.archivo.with_suffix(".danado.json"))

        idioma.poner(self.idioma)
        if self.relojes is None:  # la primera vez, unos cuantos de muestra
            self.relojes = [f() for n, f in PLANTILLAS.items() if n != "En blanco"]
        if not self.reloj_actual() and self.relojes:
            self.reloj = self.relojes[0]["id"]

    def buscar_reloj(self, i):
        return next((x for x in self.relojes if x["id"] == i), None)

    def reloj_actual(self):
        return self.buscar_reloj(self.reloj)

    def guardar(self):
        tmp = self.archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps({"videos": self.videos, "actual": self.actual,
                                   "modo": self.modo, "pila": self.pila,
                                   "gestos": self.gestos, "brillo": self.brillo,
                                   "relojes": self.relojes, "reloj": self.reloj,
                                   "idioma": self.idioma},
                                  ensure_ascii=False, indent=1), "utf8")
        for intento in range(4):
            try:
                tmp.replace(self.archivo)
                return
            except PermissionError:  # el antivirus lo tiene abierto un instante
                time.sleep(0.03)

    def buscar(self, ruta):
        return next((v for v in self.videos if v["ruta"] == ruta), None)

    def agregar(self, ruta):
        ruta = str(Path(ruta).resolve())
        if self.buscar(ruta):
            return ruta, False
        self.videos.append({"ruta": ruta, "duracion": None, "inicio": 0, "fin": None})
        return ruta, True


def miniatura(ruta):
    return MINIATURAS / (hashlib.sha1(ruta.encode()).hexdigest() + ".jpg")


class Avisos(QObject):
    conectar = Signal(bool, str)
    estado = Signal(dict)
    cuadro = Signal(bytes)
    error = Signal(str)
    analizado = Signal(str, float)


class Analizar(QRunnable):
    """Saca duracion y miniatura en segundo plano."""

    def __init__(self, video, avisos):
        super().__init__()
        self.ruta, self.avisos, self.aj = video["ruta"], avisos, ajustes(video)

    def run(self):
        dur = 0.0
        try:
            r = subprocess.run(
                ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                 "-of", "csv=p=0", self.ruta], capture_output=True, text=True,
                timeout=30, creationflags=SIN_VENTANA)
            try:
                dur = float(r.stdout.strip())
            except ValueError:
                pass
            aj = self.aj
            # Una imagen «dura» un cuadro, y ffmpeg lo descarta con cualquier -ss
            t = aj["inicio"] or (0 if aj["fin"] or dur < 1 else dur * 0.2)
            subprocess.run(
                ["ffmpeg", "-v", "quiet", "-nostdin", "-y",
                 *(["-ss", f"{t:.3f}"] if t else []), "-i", self.ruta, "-frames:v", "1", "-vf",
                 filtro_imagen(aj["cx"], aj["cy"], aj["lado"], aj["aspecto"],
                               aj["desfoques"]),
                 str(miniatura(self.ruta))], timeout=60, creationflags=SIN_VENTANA)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.avisos.analizado.emit(self.ruta, dur)


# ---------- Piezas de la interfaz ----------
def dibujar_icono(activo):
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(ACENTO if activo else "#7d8893"), 6))
    p.setBrush(QColor("#11161b"))
    p.drawEllipse(5, 5, 54, 54)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffffff" if activo else "#7d8893"))
    p.drawPolygon([QPointF(26, 20), QPointF(26, 44), QPointF(46, 32)])
    p.end()
    return pix


def con_marca(pix, puesta):
    """Miniatura con el boton de la esquina: + para llevarla a la pantalla."""
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    c = QPointF(pix.width() - 17, 17)
    p.setPen(QPen(QColor("#14181d"), 3))
    p.setBrush(QColor(ACENTO if puesta else "#3a4652"))
    p.drawEllipse(c, 14, 14)
    p.setPen(QPen(QColor("#06222e" if puesta else "#ffffff"), 2.4, Qt.SolidLine,
                  Qt.RoundCap, Qt.RoundJoin))
    if puesta:
        p.drawPolyline([c + QPointF(-5, 0), c + QPointF(-1.5, 4), c + QPointF(5.5, -4)])
    else:
        p.drawLine(c + QPointF(-5.5, 0), c + QPointF(5.5, 0))
        p.drawLine(c + QPointF(0, -5.5), c + QPointF(0, 5.5))
    p.end()
    return pix


def redonda(pix, lado):
    out = QPixmap(lado, lado)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    camino = QPainterPath()
    camino.addEllipse(QRectF(1, 1, lado - 2, lado - 2))
    p.setClipPath(camino)
    p.fillRect(out.rect(), QColor("#0b0e11"))
    if not pix.isNull():
        p.drawPixmap(out.rect(), pix)
    p.end()
    return out


class VistaVivo(QWidget):
    """Lo que se esta enviando ahora, recortado en circulo como la pantalla."""

    def __init__(self, lado):
        super().__init__()
        self.setFixedSize(lado, lado)
        self.pix, self.texto = QPixmap(), ""

    def poner(self, jpg):
        if self.isVisible():
            self.pix.loadFromData(jpg, "JPG")
            self.texto = ""
            self.update()

    def mensaje(self, texto):
        self.pix, self.texto = QPixmap(), texto
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing)
        p.drawPixmap(0, 0, redonda(self.pix, self.width()))
        p.setPen(QPen(QColor("#2f3943"), 3))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(2, 2, self.width() - 4, self.height() - 4))
        if self.texto:
            p.setPen(QColor("#9aa7b4"))
            p.drawText(self.rect().adjusted(24, 24, -24, -24),
                       Qt.AlignCenter | Qt.TextWordWrap, self.texto)


def fila_pasar(app, pausa):
    fila = QHBoxLayout()
    fila.setSpacing(6)
    antes, sigue = boton("‹", lambda: app.pasar(-1)), boton("›", lambda: app.pasar(1))
    for b, ayuda in ((antes, "Video anterior"), (sigue, "Video siguiente")):
        b.setToolTip(tr(ayuda))
        b.setAccessibleName(tr(ayuda))
    fila.addWidget(antes)
    fila.addWidget(pausa, 1)
    fila.addWidget(sigue)
    return fila


class Brillo(QWidget):
    """Deslizador del brillo de la pantalla."""

    def __init__(self, accion):
        super().__init__()
        fila = QHBoxLayout(self)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(10)
        self.d = QSlider(Qt.Horizontal, minimum=10, maximum=100)
        self.d.setAccessibleName(tr("Brillo de la pantalla"))
        self.valor = etiqueta()
        self.valor.setFixedWidth(38)
        self.valor.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        fila.addWidget(etiqueta("Brillo"))
        fila.addWidget(self.d, 1)
        fila.addWidget(self.valor)
        self.d.valueChanged.connect(accion)

    def poner(self, x):
        self.d.blockSignals(True)
        self.d.setValue(x)
        self.d.blockSignals(False)
        self.valor.setText(f"{x} %")


class Interruptor(QCheckBox):
    """Casilla con forma de interruptor."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y = self.height() / 2
        p.setPen(QPen(QColor(ACENTO), 1.5) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(ACENTO if self.isChecked() else "#3a4652"))
        p.drawRoundedRect(QRectF(1, y - 9, 34, 18), 9, 9)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(26 if self.isChecked() else 10, y), 6.5, 6.5)
        p.setPen(QColor("#e8edf2"))
        p.drawText(self.rect().adjusted(44, 0, 0, 0), Qt.AlignVCenter, self.text())

    def sizeHint(self):
        return QSize(48 + self.fontMetrics().horizontalAdvance(self.text()), 24)

    def hitButton(self, punto):
        return self.rect().contains(punto)


class SelectorModo(QWidget):
    """Que se ve ahora (y se cambia con un clic) y si el doble toque alterna."""

    def __init__(self, app):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        fila = QHBoxLayout()
        fila.setSpacing(6)
        self.grupo, self.botones = QButtonGroup(self), {}
        for hora, texto in ((False, "Video"), (True, "Reloj")):
            b = boton(texto, lambda h=hora: app.ver_hora(h))
            b.setObjectName("modo")
            b.setCheckable(True)
            self.grupo.addButton(b)
            self.botones[hora] = b
            fila.addWidget(b, 1)
        v.addLayout(fila)
        self.toque = Interruptor(tr("Cambiar con doble toque"))
        self.toque.setCursor(Qt.PointingHandCursor)
        self.toque.toggled.connect(app.permitir_toque)
        v.addWidget(self.toque)
        self.ayuda = etiqueta()
        v.addWidget(self.ayuda)

    def marcar(self, modo, en_hora, conectada):
        libre = modo == "toque"
        hora = en_hora if libre else modo == "hora"
        self.botones[hora].setChecked(True)
        for b in self.botones.values():
            b.setEnabled(conectada)
        self.toque.blockSignals(True)
        self.toque.setChecked(libre)
        self.toque.blockSignals(False)
        ahora, otro = ("reloj", "al video") if hora else ("video", "al reloj")
        self.ayuda.setText(tr(f"Activado: doble toque para ir {otro}" if libre else
                              f"Desactivado: siempre se ve el {ahora}"))


class Galeria(QListWidget):
    """Miniaturas. Como `tira` es una sola fila que se ordena arrastrando; si no,
    es una cuadricula con un boton en cada una para ponerla en la pantalla."""
    alternar = Signal(str)
    ordenado = Signal(list)

    def __init__(self, lado, tira=False):
        super().__init__()
        self.lado, self.tira = lado, tira
        self.en_marca = self.movido = self.con_marcas = False
        self.arrastrado = None
        self.setViewMode(QListWidget.IconMode)
        self.setMovement(QListWidget.Static)
        self.setResizeMode(QListWidget.Adjust)
        self.setIconSize(QSize(lado, lado))
        self.setGridSize(QSize(lado + 26, lado + (16 if tira else 46)))
        self.setUniformItemSizes(True)
        self.setTextElideMode(Qt.ElideRight)
        if tira:
            self.setWrapping(False)
            self.setFlow(QListWidget.LeftToRight)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setFixedHeight(lado + 30)

    def llenar(self, videos, actual, pila=()):
        self._poner([(v["ruta"], QPixmap(str(miniatura(v["ruta"]))),
                      Path(v["ruta"]).stem) for v in videos], actual, pila)

    def llenar_relojes(self, filas, actual):
        self._poner(filas, actual, None)

    def _poner(self, filas, actual, pila):
        """filas: (clave, dibujo, nombre). Sin pila no hay boton en la esquina."""
        self.con_marcas = pila is not None and not self.tira
        barra = self.horizontalScrollBar() if self.tira else self.verticalScrollBar()
        antes = barra.value()
        self.clear()
        for clave, dibujo, nombre in filas:
            pix = redonda(dibujo, self.lado)
            if self.con_marcas:
                con_marca(pix, clave in pila)
            icono = QIcon(pix)
            icono.addPixmap(pix, QIcon.Selected)  # sin el tinte de seleccion
            it = QListWidgetItem(icono, "" if self.tira else nombre)
            it.setData(Qt.UserRole, clave)
            it.setToolTip(nombre)
            it.setSizeHint(self.gridSize() - QSize(8, 6))
            self.addItem(it)
        self.doItemsLayout()
        self.marcar(actual)
        barra.setValue(antes)

    def rutas(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def marcar(self, ruta):
        rutas = self.rutas()
        if ruta in rutas:
            self.setCurrentRow(rutas.index(ruta))
        else:
            self.setCurrentRow(-1)
            self.clearSelection()

    def _marca_en(self, punto):
        it = self.itemAt(punto) if self.con_marcas else None
        if it:
            r = self.visualItemRect(it)
            borde = r.center().x() + self.lado // 2
            if borde - 36 <= punto.x() <= borde + 6 and punto.y() <= r.top() + 42:
                return it.data(Qt.UserRole)

    def mousePressEvent(self, e):
        punto = e.position().toPoint()
        ruta = self._marca_en(punto) if e.button() == Qt.LeftButton else None
        self.en_marca = bool(ruta)
        if ruta:
            self.alternar.emit(ruta)
            return
        self.movido = False
        self.arrastrado = self.itemAt(punto) if (
            self.tira and e.button() == Qt.LeftButton) else None
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self._marca_en(e.position().toPoint()):
            self.mousePressEvent(e)
        else:
            super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e):
        if self.en_marca:
            return
        if self.arrastrado is None:
            super().mouseMoveEvent(e)
            return
        destino = self.itemAt(e.position().toPoint())
        if destino and destino is not self.arrastrado:
            fila = self.row(destino)
            it = self.takeItem(self.row(self.arrastrado))
            self.insertItem(fila, it)
            self.setCurrentItem(it)
            self.movido = True

    def mouseReleaseEvent(self, e):
        if self.en_marca:
            self.en_marca = False
            return
        self.arrastrado = None
        if not self.movido:
            super().mouseReleaseEvent(e)
            return
        self.movido = False
        self.blockSignals(True)  # soltar tras ordenar no es elegir
        super().mouseReleaseEvent(e)
        self.blockSignals(False)
        self.ordenado.emit(self.rutas())

    def wheelEvent(self, e):
        if self.tira:
            barra = self.horizontalScrollBar()
            barra.setValue(barra.value() - e.angleDelta().y())
        else:
            super().wheelEvent(e)


# ---------- Ventana y panel ----------
class Ventana(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("fondo")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle(NOMBRE)
        self.resize(980, 780)
        self.setMinimumSize(780, 700)
        self.setAcceptDrops(True)

        self.vivo = VistaVivo(240)
        self.nombre = etiqueta("", "titulo")
        self.nombre.setAlignment(Qt.AlignCenter)
        self.nombre.setWordWrap(True)
        self.estado = etiqueta()
        self.estado.setAlignment(Qt.AlignCenter)
        self.estado.setWordWrap(True)
        self.tramo = etiqueta()
        self.tramo.setWordWrap(True)
        self.editar = boton("Editar video", app.editar_actual, True)
        self.brillo = Brillo(app.poner_brillo)
        self.pausa = boton("Pausar", app.alternar_pausa)
        self.modo = SelectorModo(app)
        self.inicio = QCheckBox(tr("Iniciar con Windows"))
        self.inicio.setChecked(acceso_inicio().exists())
        self.inicio.toggled.connect(app.poner_inicio)

        lateral = QFrame(objectName="lateral")
        lateral.setFixedWidth(290)
        izq = QVBoxLayout(lateral)
        izq.setContentsMargins(24, 24, 24, 18)
        izq.setSpacing(10)
        izq.addWidget(self.vivo, 0, Qt.AlignHCenter)
        izq.addWidget(self.nombre)
        izq.addWidget(self.estado)
        izq.addWidget(self.modo)
        izq.addLayout(fila_pasar(app, self.pausa))
        izq.addWidget(self.brillo)
        izq.addSpacing(8)
        izq.addWidget(self.editar)
        izq.addWidget(self.tramo)
        izq.addStretch()
        izq.addWidget(boton("Ajustes de gestos", app.abrir_ajustes))
        izq.addWidget(self.inicio)

        self.tira = Galeria(84, tira=True)
        self.tira.itemClicked.connect(lambda i: app.elegir(i.data(Qt.UserRole)))
        self.tira.ordenado.connect(app.ordenar)
        self.tira.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tira.customContextMenuRequested.connect(lambda p: self._menu(self.tira, p))
        self.tira_vacia = etiqueta("Pulsa + en un video de la galería para llevarlo aquí.")
        self.tira_vacia.setAlignment(Qt.AlignCenter)
        self.tira_vacia.setFixedHeight(self.tira.height())

        cab = QHBoxLayout()
        cab.addWidget(etiqueta("Galería", "titulo"))
        cab.addStretch()
        cab.addWidget(boton("Añadir", app.pedir_videos, True))
        self.galeria = Galeria(130)
        self.galeria.itemClicked.connect(lambda i: app.elegir(i.data(Qt.UserRole)))
        self.galeria.itemActivated.connect(lambda i: app.editar(i.data(Qt.UserRole)))
        self.galeria.setContextMenuPolicy(Qt.CustomContextMenu)
        self.galeria.customContextMenuRequested.connect(
            lambda p: self._menu(self.galeria, p))
        self.galeria.alternar.connect(app.alternar_en_pantalla)
        self.vacio = etiqueta("Arrastra aquí tus videos, GIF o imágenes,\no usa «Añadir».")
        self.vacio.setAlignment(Qt.AlignCenter)
        videos = QWidget()
        der = QVBoxLayout(videos)
        der.setContentsMargins(0, 0, 0, 0)
        der.addWidget(etiqueta("En mi pantalla", "titulo"))
        der.addWidget(etiqueta("Desliza en la pantalla para cambiar. Arrastra para ordenar."))
        der.addWidget(self.tira)
        der.addWidget(self.tira_vacia)
        der.addSpacing(6)
        der.addLayout(cab)
        der.addWidget(self.galeria, 1)
        der.addWidget(self.vacio, 1)

        self.relojes = Galeria(130)
        self.relojes.itemClicked.connect(
            lambda i: app.elegir_reloj(i.data(Qt.UserRole)))
        self.relojes.itemActivated.connect(
            lambda i: app.editar_reloj(i.data(Qt.UserRole)))
        self.relojes.setContextMenuPolicy(Qt.CustomContextMenu)
        self.relojes.customContextMenuRequested.connect(self._menu_reloj)
        b_nuevo = boton("Nuevo reloj", lambda: None, True)
        m = QMenu(b_nuevo)
        for n in PLANTILLAS:
            m.addAction(tr(n), lambda n=n: app.nuevo_reloj(PLANTILLAS[n]()))
        b_nuevo.setMenu(m)
        cab = QHBoxLayout()
        cab.addWidget(etiqueta("Mis relojes", "titulo"))
        cab.addStretch()
        cab.addWidget(b_nuevo)
        relojes = QWidget()
        r = QVBoxLayout(relojes)
        r.setContentsMargins(0, 0, 0, 0)
        r.addLayout(cab)
        r.addWidget(etiqueta("Clic para verlo, doble clic para editarlo. Con la hora en "
                             "pantalla, desliza para cambiar."))
        r.addWidget(self.relojes, 1)

        self.paginas = QStackedWidget()
        pestanas, grupo = QHBoxLayout(), QButtonGroup(self)
        for i, (texto, pagina) in enumerate((("Videos e imágenes", videos),
                                             ("Relojes", relojes))):
            self.paginas.addWidget(pagina)
            b = boton(texto, lambda i=i: self.paginas.setCurrentIndex(i))
            b.setObjectName("pestana")
            b.setCheckable(True)
            b.setChecked(i == 0)
            grupo.addButton(b, i)
            pestanas.addWidget(b)
        self.pestanas = grupo
        pestanas.addStretch()
        lengua = QComboBox()
        lengua.setAccessibleName(tr("Idioma"))
        lengua.setToolTip(tr("Idioma"))
        for codigo, texto in IDIOMAS.items():
            lengua.addItem(texto, codigo)
        lengua.setCurrentIndex(lengua.findData(idioma.actual))
        lengua.activated.connect(lambda i: app.poner_idioma(lengua.itemData(i)))
        self.lengua = lengua
        pestanas.addWidget(lengua)
        derecha = QVBoxLayout()
        derecha.setSpacing(12)
        derecha.addLayout(pestanas)
        derecha.addWidget(self.paginas, 1)

        todo = QHBoxLayout(self)
        todo.setContentsMargins(16, 16, 16, 16)
        todo.setSpacing(18)
        todo.addWidget(lateral)
        todo.addLayout(derecha, 1)

    def _menu_reloj(self, punto):
        it = self.relojes.itemAt(punto)
        if not it:
            return
        i, app = it.data(Qt.UserRole), self.app
        m = QMenu(self)
        m.addAction(tr("Ver en la pantalla"), lambda: app.elegir_reloj(i))
        m.addAction(tr("Editar"), lambda: app.editar_reloj(i))
        m.addAction(tr("Duplicar"), lambda: app.duplicar_reloj(i))
        m.addSeparator()
        m.addAction(tr("Eliminar"), lambda: app.quitar_reloj(i)).setEnabled(
            len(app.bib.relojes) > 1)
        m.exec(self.relojes.viewport().mapToGlobal(punto))

    def _menu(self, lista, punto):
        it = lista.itemAt(punto)
        if not it:
            return
        ruta = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(tr("Reproducir"), lambda: self.app.elegir(ruta))
        m.addAction(tr("Editar"), lambda: self.app.editar(ruta))
        m.addAction(tr("Quitar de mi pantalla" if ruta in self.app.bib.pila
                       else "Llevar a mi pantalla"),
                    lambda: self.app.alternar_en_pantalla(ruta))
        m.addAction(tr("Abrir ubicación"), lambda: subprocess.Popen(
            f'explorer /select,"{ruta}"'))
        m.addSeparator()
        m.addAction(tr("Quitar de la galería"), lambda: self.app.quitar(ruta))
        m.exec(lista.viewport().mapToGlobal(punto))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.app.agregar([u.toLocalFile() for u in e.mimeData().urls()])

    def closeEvent(self, e):  # la X solo esconde; se sale desde el icono
        e.ignore()
        self.hide()
        self.app.avisar_oculta()


class Panel(QFrame):
    """Panel rapido que se abre al hacer clic en el icono junto al reloj."""

    def __init__(self, app):
        super().__init__(None, Qt.Popup | Qt.FramelessWindowHint
                         | Qt.NoDropShadowWindowHint)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        caja = QFrame(self, objectName="panel")
        fuera = QVBoxLayout(self)
        fuera.setContentsMargins(0, 0, 0, 0)
        fuera.addWidget(caja)
        self.setFixedWidth(330)

        self.vivo = VistaVivo(150)
        self.nombre = etiqueta("", "titulo")
        self.nombre.setAlignment(Qt.AlignCenter)
        self.estado = etiqueta()
        self.estado.setAlignment(Qt.AlignCenter)
        self.pausa = boton("Pausar", app.alternar_pausa)
        self.modo = SelectorModo(app)
        self.brillo = Brillo(app.poner_brillo)
        self.galeria = Galeria(58, tira=True)
        self.galeria.itemClicked.connect(lambda i: app.elegir(i.data(Qt.UserRole)))

        pie = QHBoxLayout()
        pie.addWidget(boton("Añadir", lambda: (self.hide(), app.pedir_videos())))
        pie.addWidget(boton("Abrir", lambda: (self.hide(), app.mostrar())))
        v = QVBoxLayout(caja)
        v.setContentsMargins(16, 16, 16, 14)
        v.setSpacing(9)
        v.addWidget(self.vivo, 0, Qt.AlignHCenter)
        v.addWidget(self.nombre)
        v.addWidget(self.estado)
        v.addWidget(self.modo)
        v.addLayout(fila_pasar(app, self.pausa))
        v.addWidget(self.brillo)
        v.addWidget(self.galeria)
        v.addLayout(pie)

    def abrir(self):
        self.adjustSize()
        cursor = QCursor.pos()
        pantalla = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        r = pantalla.availableGeometry()
        x = min(max(cursor.x() - self.width() // 2, r.left() + 8),
                r.right() - self.width() - 8)
        y = min(max(cursor.y() - self.height() - 12, r.top() + 8),
                r.bottom() - self.height() - 8)
        self.move(x, y)
        self.show()
        self.activateWindow()


class Ajustes(QDialog):
    """Sensibilidad de los gestos, con lo que la placa va detectando."""

    def __init__(self, app, padre):
        super().__init__(padre)
        self.app = app
        self.setWindowTitle(tr("Ajustes de gestos"))
        self.setFixedWidth(430)
        self.vistos = None

        self.d_deslizar = QSlider(Qt.Horizontal, minimum=-80, maximum=-10)
        self.d_doble = QSlider(Qt.Horizontal, minimum=200, maximum=1000, pageStep=50)
        self.t_deslizar, self.t_doble = etiqueta(), etiqueta()
        self.ultimo = etiqueta("Prueba un gesto en la pantalla.", "titulo")
        self.ultimo.setWordWrap(True)
        self.d_deslizar.setValue(-app.bib.gestos["deslizar"])
        self.d_doble.setValue(app.bib.gestos["doble"])
        self.d_deslizar.valueChanged.connect(self._cambio)
        self.d_doble.valueChanged.connect(self._cambio)

        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(9)
        v.addWidget(etiqueta("Dirección para cambiar", "titulo"))
        fila, self.grupo, self.ejes = QHBoxLayout(), QButtonGroup(self), {}
        for vertical, texto in ((False, "↔  A los lados"), (True, "↕  Arriba y abajo")):
            b = boton(texto, self._cambio)
            b.setObjectName("modo")
            b.setCheckable(True)
            b.setChecked(vertical == app.bib.gestos["vertical"])
            self.grupo.addButton(b)
            self.ejes[vertical] = b
            fila.addWidget(b, 1)
        v.addLayout(fila)
        self.t_eje = etiqueta()
        v.addWidget(self.t_eje)
        v.addSpacing(10)
        for titulo, d, texto in (
                ("Sensibilidad al deslizar", self.d_deslizar, self.t_deslizar),
                ("Tiempo para el doble toque", self.d_doble, self.t_doble)):
            v.addWidget(etiqueta(titulo, "titulo"))
            v.addWidget(d)
            v.addWidget(texto)
            v.addSpacing(10)
        v.addWidget(etiqueta("Último gesto detectado"))
        v.addWidget(self.ultimo)
        v.addSpacing(10)
        self._textos()
        pie = QHBoxLayout()
        pie.addWidget(boton("Valores normales", lambda: self._poner(GESTOS)))
        pie.addStretch()
        pie.addWidget(boton("Listo", self.accept, True))
        v.addLayout(pie)

    def _poner(self, g):
        self.d_deslizar.setValue(-g["deslizar"])
        self.d_doble.setValue(g["doble"])

    def _textos(self):
        self.t_eje.setText(tr(
            "Hacia arriba, el siguiente; hacia abajo, el anterior"
            if self.ejes[True].isChecked() else
            "A la izquierda, el siguiente; a la derecha, el anterior"))
        px = -self.d_deslizar.value()
        self.t_deslizar.setText(tr("Basta con mover el dedo {mm:.1f} mm",
                                   mm=px * MM_POR_PIXEL))
        self.t_doble.setText(
            tr("El segundo toque puede tardar hasta {s:.2f} s",
                                s=self.d_doble.value() / 1000))

    def _cambio(self):
        self._textos()
        self.app.poner_gestos({"deslizar": -self.d_deslizar.value(),
                               "doble": self.d_doble.value(),
                               "vertical": self.ejes[True].isChecked()})

    def estado(self, d):
        """Describe el ultimo gesto cuando la placa cuenta uno nuevo."""
        try:
            n, que = int(d["gestos"]), d["que"]
            dx, dy, ms = map(int, d["gesto"].split(","))
        except (KeyError, ValueError):
            return
        antes, self.vistos = self.vistos, n
        if antes is None or antes == n or que == "R":  # R: rebote, no cuenta
            return
        if abs(dx) >= abs(dy):
            hacia, largo = "la izquierda" if dx < 0 else "la derecha", abs(dx)
        else:
            hacia, largo = "arriba" if dy < 0 else "abajo", abs(dy)
        mm = f"{largo * MM_POR_PIXEL:.1f} mm"
        self.ultimo.setText({
            "2": tr("Doble toque"),
            "D": tr("Deslizar hacia {hacia} ({mm})", hacia=tr(hacia), mm=mm),
            "T": tr("Un toque (se movió {mm})", mm=mm)}.get(
                que, tr("No reconocido: {mm} hacia {hacia} en {s:.1f} s", mm=mm,
                        hacia=tr(hacia), s=ms / 1000)))


# ---------- Aplicacion ----------
class Aplicacion(QObject):
    def __init__(self):
        super().__init__()
        self.bib = Biblioteca()
        self.pausado = self.en_hora = self.conectada = self.aviso_oculta = False
        self.texto_conexion, self.fps = "Buscando la pantalla", None
        self.editor = self.ajustes = None
        self.espera_gestos = QTimer(singleShot=True, interval=250)
        self.espera_gestos.timeout.connect(self._mandar_ajustes)
        self.espera_guardar = QTimer(singleShot=True, interval=600)
        self.espera_guardar.timeout.connect(self.bib.guardar)
        self.espera_brillo = QTimer(singleShot=True, interval=60)
        self.espera_brillo.timeout.connect(self._mandar_brillo)
        self.pos = None  # contador de deslices de la placa

        ico = QIcon(dibujar_icono(True))
        if not (DATOS / "icono.ico").exists():
            dibujar_icono(True).save(str(DATOS / "icono.ico"), "ICO")
        QApplication.setWindowIcon(ico)
        self.icono_si, self.icono_no = ico, QIcon(dibujar_icono(False))

        self.avisos = Avisos()
        self.motor = Motor(self.avisos.conectar.emit, self.avisos.estado.emit,
                           self.avisos.cuadro.emit, self.avisos.error.emit)
        self.traductor = QTranslator(self)
        self.bandeja = QSystemTrayIcon(self.icono_no)
        self.bandeja.activated.connect(self._bandeja)
        self._construir()
        self.avisos.conectar.connect(self._conexion)
        self.avisos.estado.connect(self._estado)
        self.avisos.error.connect(self._error)
        self.avisos.analizado.connect(self._analizado)
        self.bandeja.show()
        self.motor.start()
        for v in self.bib.videos:
            if v["duracion"] is None or not miniatura(v["ruta"]).exists():
                self._analizar(v)
        if self.bib.actual:
            self._reproducir(self.bib.actual)

    def _construir(self):
        """Ventana, panel y menu, en el idioma actual."""
        QApplication.removeTranslator(self.traductor)  # botones y dialogos de Qt
        if self.traductor.load(f"qtbase_{idioma.actual}",
                               QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            QApplication.installTranslator(self.traductor)
        self.ventana, self.panel = Ventana(self), Panel(self)
        self.vistas = (self.ventana, self.panel)
        for v in self.vistas:
            self.avisos.cuadro.connect(v.vivo.poner)
            v.brillo.poner(self.bib.brillo)

        self.menu = QMenu()
        self.menu.setStyleSheet(ESTILO)
        self.menu.addAction(tr("Abrir"), self.mostrar)
        self.menu.addAction(tr("Añadir videos o imágenes"), self.pedir_videos)
        self.menu.addAction(tr("Ajustes de gestos"), self.abrir_ajustes)
        self.accion_pausa = QAction(tr("Pausar"), self.menu,
                                    triggered=self.alternar_pausa)
        self.menu.addAction(self.accion_pausa)
        self.menu.addSeparator()
        self.menu.addAction(tr("Salir"), QApplication.quit)
        self.bandeja.setContextMenu(self.menu)
        self._listas()
        self._listar_relojes()
        self._refrescar()

    def poner_idioma(self, codigo):
        if codigo == idioma.actual:
            return
        self.bib.idioma = codigo
        idioma.poner(codigo)
        self.bib.guardar()
        self._mandar_idioma()
        # despues del clic: la lista que lo recibe tambien se rehace
        QTimer.singleShot(0, self._rehacer)

    def _rehacer(self):
        viejas = [self.ventana, self.panel, self.menu]
        visible, forma = self.ventana.isVisible(), self.ventana.saveGeometry()
        pagina = self.ventana.paginas.currentIndex()
        for v in self.vistas:
            self.avisos.cuadro.disconnect(v.vivo.poner)
        self.ajustes = None  # es hija de la ventana
        self._construir()
        self.ventana.pestanas.button(pagina).click()
        self.ventana.restoreGeometry(forma)
        if visible:
            self.ventana.show()
        for v in viejas:
            v.hide()
            v.deleteLater()

    # --- videos ---
    def pedir_videos(self):
        self.agregar(self._pedir_archivos(
            self.ventana if self.ventana.isVisible() else None))

    @staticmethod
    def _pedir_archivos(padre):
        patron = " ".join("*" + e for e in sorted(EXTENSIONES))
        rutas, _ = QFileDialog.getOpenFileNames(
            padre, tr("Añadir videos o imágenes"),
            str(Path.home() / "Videos"), f"{tr('Videos e imágenes')} ({patron})")
        return rutas

    def agregar(self, rutas):
        ultima = self._incorporar(rutas)
        if ultima:
            self.elegir(ultima)

    def _incorporar(self, rutas):
        """Los mete en la galeria y devuelve el ultimo valido."""
        ultima = None
        for r in rutas:
            if Path(r).suffix.lower() in EXTENSIONES and Path(r).is_file():
                ultima, nueva = self.bib.agregar(r)
                if nueva:
                    self._analizar(self.bib.buscar(ultima))
        if ultima:
            self.bib.guardar()
            self._listas()
        return ultima

    def _analizar(self, video):
        QThreadPool.globalInstance().start(Analizar(video, self.avisos))

    def _analizado(self, ruta, dur):
        v = self.bib.buscar(ruta)
        if v:
            v["duracion"] = dur
            self.bib.guardar()
            self._listas()
            self._refrescar()
            if any(x["fondo"] == ruta for x in self.bib.relojes):
                self._listar_relojes()

    def elegir(self, ruta):
        """El usuario pide ver este video: si esta en hora, pasa a video."""
        if self.bib.buscar(ruta) and Path(ruta).is_file():
            if self.bib.modo == "hora":
                self.poner_modo("video")
            elif self.en_hora:
                self.motor.mostrar_hora(False)
        self._reproducir(ruta)

    def _reproducir(self, ruta):
        v = self.bib.buscar(ruta)
        if not v:
            return
        self.bib.actual = ruta
        self.espera_guardar.start()  # al deslizar mucho, un solo guardado
        self.pausado = False
        self.motor.pausar(False)
        if not Path(ruta).is_file():
            self.motor.poner(None)
            self._error("no encuentro el archivo")
        else:
            self.motor.poner(Clip(ruta, **ajustes(v)))
        self._marcar()
        self._refrescar()

    def quitar(self, ruta):
        self.bib.videos = [v for v in self.bib.videos if v["ruta"] != ruta]
        self.bib.pila = [r for r in self.bib.pila if r != ruta]
        if self.bib.actual == ruta:
            self.bib.actual = None
            self.motor.poner(None)
        self.bib.guardar()
        miniatura(ruta).unlink(missing_ok=True)
        self._listas()
        self._refrescar()

    # --- en mi pantalla ---
    def alternar_en_pantalla(self, ruta):
        if ruta in self.bib.pila:
            self.bib.pila.remove(ruta)
        else:
            self.bib.pila.append(ruta)
        self.bib.guardar()
        self._listas()

    def ordenar(self, rutas):
        self.bib.pila = rutas
        self.bib.guardar()
        self._listas()

    def pasar(self, saltos):
        """Avanza (o retrocede) en «En mi pantalla», o en los relojes."""
        if self.editor:  # mientras se edita, la pantalla muestra ese video
            return
        if self.en_hora:
            ids = [x["id"] for x in self.bib.relojes]
            if len(ids) > 1:
                i = ids.index(self.bib.reloj) if self.bib.reloj in ids else 0
                self.elegir_reloj(ids[(i + saltos) % len(ids)])
            return
        pila = [r for r in self.bib.pila if Path(r).is_file()]
        if not pila:
            return
        if self.bib.actual in pila:
            i = (pila.index(self.bib.actual) + saltos) % len(pila)
        else:
            i = 0 if saltos > 0 else -1
        if pila[i] != self.bib.actual or self.pausado:
            self._reproducir(pila[i])

    # --- edicion ---
    def editar(self, ruta=None):
        ruta = ruta or self.bib.actual
        if self.editor or not self.bib.buscar(ruta):
            return
        self.elegir(ruta)
        if not Path(ruta).is_file():
            return
        self.editor = Editor(self.bib.buscar(ruta), self.ventana)
        self.editor.probar.connect(lambda d: self.motor.poner(Clip(ruta, **d)))
        self.editor.guardado.connect(lambda d: self._editado(ruta, d))
        self.editor.cancelado.connect(lambda: self._editado(ruta, None))
        self.editor.showMaximized()

    def _editado(self, ruta, cambios):
        self.editor = None
        v = self.bib.buscar(ruta)
        if v and cambios:
            v.update(cambios)
            self.bib.guardar()
            self._analizar(v)
        self._reproducir(ruta)

    # --- relojes ---
    def _fondo_clip(self, ruta):
        """El fondo de un reloj sale como se ve en la galeria: con sus recortes."""
        return Clip(ruta, **ajustes(self.bib.buscar(ruta) or {})) if ruta else None

    def _mostrar_reloj(self, reloj=None):
        reloj = reloj or self.bib.reloj_actual()
        self.motor.poner_reloj(FuenteReloj(reloj, self._fondo_clip(reloj["fondo"]))
                               if self.en_hora and reloj else None)

    def imagen_fondo(self, ruta):
        if not ruta:
            return None
        img = QImage(str(miniatura(ruta)))
        if img.isNull() and Path(ruta).is_file():  # recien anadido
            try:
                with closing(self._fondo_clip(ruta).cuadros()) as cuadros:
                    img = QImage.fromData(next(cuadros), "JPG")
            except ErrorVideo:
                pass
        return None if img.isNull() else img

    def fondos(self):
        return [(v["ruta"], img) for v in self.bib.videos
                if (img := self.imagen_fondo(v["ruta"]))]

    def pedir_fondo(self, padre):
        return self._incorporar(self._pedir_archivos(padre))

    def _listar_relojes(self):
        t = datetime.now()
        self.ventana.relojes.llenar_relojes(
            [(x["id"], QPixmap.fromImage(dibujar(x, t, self.imagen_fondo(x["fondo"]))),
              x["nombre"]) for x in self.bib.relojes], self.bib.reloj)

    def elegir_reloj(self, i):
        """El usuario pide ver este reloj: si esta en video, pasa a la hora."""
        if not self.bib.buscar_reloj(i):
            return
        self.bib.reloj = i
        self.espera_guardar.start()
        if self.bib.modo == "video":
            self.poner_modo("hora")
        elif not self.en_hora:
            self.motor.mostrar_hora(True)
        self._mostrar_reloj()
        self.ventana.relojes.marcar(i)
        self._refrescar()

    def nuevo_reloj(self, reloj):
        nombres = {x["nombre"] for x in self.bib.relojes}
        base, n = reloj["nombre"], 2
        while reloj["nombre"] in nombres:
            reloj["nombre"], n = f"{base} {n}", n + 1
        antes = self.bib.reloj
        self.bib.relojes.append(reloj)
        self._listar_relojes()
        self.editar_reloj(reloj["id"], al_cancelar=lambda: (
            self.quitar_reloj(reloj["id"]), self.elegir_reloj(antes)))

    def duplicar_reloj(self, i):
        self.nuevo_reloj(dict(copy.deepcopy(self.bib.buscar_reloj(i)),
                              id=uuid.uuid4().hex))

    def quitar_reloj(self, i):
        self.bib.relojes = [x for x in self.bib.relojes if x["id"] != i]
        if self.bib.reloj == i:
            self.bib.reloj = self.bib.relojes[0]["id"]
            self._mostrar_reloj()
        self.bib.guardar()
        self._listar_relojes()
        self._refrescar()

    def editar_reloj(self, i, al_cancelar=None):
        if self.editor or not self.bib.buscar_reloj(i):
            return
        self.elegir_reloj(i)
        self.editor = EditorReloj(self.bib.buscar_reloj(i), self, self.ventana)
        self.editor.probar.connect(self._mostrar_reloj)
        self.editor.guardado.connect(lambda d: self._reloj_editado(i, d))
        self.editor.cancelado.connect(lambda: self._reloj_editado(i, None, al_cancelar))
        self.editor.showMaximized()

    def _reloj_editado(self, i, cambios, al_cancelar=None):
        self.editor = None
        if cambios:
            self.bib.buscar_reloj(i).update(cambios)
            self.bib.guardar()
            self._listar_relojes()
        elif al_cancelar:
            al_cancelar()
        self._mostrar_reloj()
        self._refrescar()

    def editar_actual(self):
        if self.en_hora:
            self.editar_reloj(self.bib.reloj)
        else:
            self.editar()

    # --- botones ---
    def alternar_pausa(self):
        self.pausado = not self.pausado
        self.motor.pausar(self.pausado)
        self._refrescar()

    def ver_hora(self, si):
        """Cambia lo que se ve sin tocar si el doble toque esta permitido."""
        if self.bib.modo == "toque":
            self.motor.mostrar_hora(si)
        else:
            self.poner_modo("hora" if si else "video")

    def permitir_toque(self, si):
        # al quitarlo, se queda fijo lo que se este viendo
        self.poner_modo("toque" if si else "hora" if self.en_hora else "video")

    def poner_modo(self, modo):
        self.bib.modo = modo
        self.bib.guardar()
        if modo != "toque":
            self.motor.mostrar_hora(modo == "hora")
        self._refrescar()

    def abrir_ajustes(self):
        if self.editor:
            return
        if not self.ajustes:
            self.ajustes = Ajustes(self, self.ventana)
        self.mostrar()
        self.ajustes.show()
        self.ajustes.raise_()

    def poner_gestos(self, g):
        self.bib.gestos = g
        self.espera_gestos.start()  # no guardar en cada paso del deslizador

    def _mandar_ajustes(self):
        """Guarda y manda lo que la placa no recuerda al apagarse."""
        self.bib.guardar()
        g = self.bib.gestos
        self.motor.ordenar(f"G {g['deslizar']} {g['doble']} "
                           f"{int(g['vertical'])}")
        self.motor.ordenar("R 1")  # el reloj lo dibuja la PC
        self._mandar_brillo()
        self._mandar_idioma()

    def _mandar_idioma(self):
        self.motor.ordenar(f"I {list(IDIOMAS).index(idioma.actual)}")

    def poner_brillo(self, x):
        self.bib.brillo = x
        for v in self.vistas:
            v.brillo.poner(x)
        if not self.espera_brillo.isActive():
            self.espera_brillo.start()
        self.espera_gestos.start()  # guardar al soltar

    def _mandar_brillo(self):
        # el ojo nota mas los cambios con poca luz: de ahi el cuadrado
        self.motor.ordenar(f"B {round(255 * (self.bib.brillo / 100) ** 2)}")

    def poner_inicio(self, si):
        try:
            if si:
                crear_acceso(acceso_inicio(), "--oculto")
            else:
                acceso_inicio().unlink(missing_ok=True)
        except (OSError, subprocess.SubprocessError):
            casilla = self.ventana.inicio
            casilla.blockSignals(True)
            casilla.setChecked(not si)
            casilla.blockSignals(False)
            self.bandeja.showMessage(NOMBRE, tr(
                "No se pudo cambiar el inicio con Windows."))

    def mostrar(self):
        self.ventana.showNormal()
        self.ventana.raise_()
        self.ventana.activateWindow()

    def avisar_oculta(self):
        if not self.aviso_oculta:
            self.aviso_oculta = True
            self.bandeja.showMessage(NOMBRE, tr(
                "Sigo funcionando aquí, junto al reloj."),
                                     self.icono_si, 3000)

    def _bandeja(self, motivo):
        if motivo == QSystemTrayIcon.Trigger:
            self.panel.hide() if self.panel.isVisible() else self.panel.abrir()
        elif motivo == QSystemTrayIcon.DoubleClick:
            self.panel.hide()
            self.mostrar()

    # --- avisos del motor ---
    def _conexion(self, si, texto):
        self.conectada, self.texto_conexion, self.fps = si, texto, None
        self.pos = None
        if si:  # la placa no los guarda
            self._mandar_ajustes()
            if self.en_hora:  # si se reinicio, volver a lo que se veia
                self.motor.mostrar_hora(True)
        self.bandeja.setIcon(self.icono_si if si else self.icono_no)
        self._refrescar()

    def _estado(self, d):
        try:
            pos = int(d["pos"])
        except (KeyError, ValueError):
            pos = self.pos
        if self.ajustes:
            self.ajustes.estado(d)
        saltos = pos - self.pos if self.pos is not None else 0
        self.pos = pos
        antes, self.en_hora = self.en_hora, d.get("modo") == "hora"
        if antes != self.en_hora:
            if isinstance(self.editor, EditorReloj):
                self._mostrar_reloj(self.editor.actuales())
            else:
                self._mostrar_reloj()
        if saltos:
            self.pasar(saltos)
        # modo fijo: deshace un toque y lo recupera al reconectar la placa
        if self.bib.modo != "toque" and self.en_hora != (self.bib.modo == "hora"):
            self.motor.mostrar_hora(self.bib.modo == "hora")
        self.fps = (d.get("fps") if d.get("origen") == "usb" and not self.motor.quieta
                    else None)
        self._refrescar()

    def _error(self, texto):
        texto = tr(texto)
        for v in self.vistas:
            v.vivo.mensaje(texto[0].upper() + texto[1:])

    # --- pintar ---
    def _listas(self):
        b = self.bib
        en_pantalla = [b.buscar(r) for r in b.pila]
        self.ventana.galeria.llenar(b.videos, b.actual, b.pila)
        self.ventana.tira.llenar(en_pantalla, b.actual)
        self.panel.galeria.llenar(en_pantalla or b.videos, b.actual)
        hay = bool(b.videos)
        self.ventana.galeria.setVisible(hay)
        self.ventana.vacio.setVisible(not hay)
        self.ventana.tira.setVisible(bool(b.pila))
        self.ventana.tira_vacia.setVisible(not b.pila)
        self.panel.galeria.setVisible(hay)

    def _marcar(self):
        for g in (self.ventana.galeria, self.ventana.tira, self.panel.galeria):
            g.marcar(self.bib.actual)

    def _refrescar(self):
        v = self.bib.buscar(self.bib.actual) if self.bib.actual else None
        reloj = self.bib.reloj_actual() if self.en_hora else None
        nombre = (reloj["nombre"] if reloj else
                  Path(v["ruta"]).stem if v else tr("Ningún video elegido"))
        if not self.conectada:
            estado = tr(self.texto_conexion)
        elif self.en_hora:
            estado = tr("Reloj en pantalla")
        elif self.pausado or not v:
            estado = tr("Loop interno de la pantalla")
        else:
            estado = (tr("Video en pantalla · {fps:.0f} fps", fps=float(self.fps))
                      if self.fps else tr("Conectada"))
        for w in self.vistas:
            w.nombre.setText(w.nombre.fontMetrics().elidedText(
                nombre, Qt.ElideRight, 235))
            w.nombre.setToolTip(nombre)
            w.estado.setText(estado)
            w.pausa.setText(tr("Reanudar" if self.pausado else "Pausar"))
            w.pausa.setEnabled(bool(v) and not self.en_hora)
            w.modo.marcar(self.bib.modo, self.en_hora, self.conectada)
        self.accion_pausa.setText(tr("Reanudar" if self.pausado else "Pausar"))
        self.accion_pausa.setEnabled(bool(v))
        self.bandeja.setToolTip(f"{NOMBRE}\n{nombre}\n{estado}")

        self.ventana.editar.setText(tr("Editar reloj" if reloj else "Editar video"))
        self.ventana.editar.setEnabled(bool(v or reloj))
        partes = []
        if v and not reloj:
            aj, dur = ajustes(v), v["duracion"] or 0
            if aj["inicio"] or aj["fin"]:
                partes.append(f"{tiempo(aj['inicio'])} – {tiempo(aj['fin'] or dur)}")
            if aj["lado"] != 1:
                partes.append(f"zoom {1 / aj['lado']:.2f}×")
            if aj["velocidad"] != 1:
                partes.append(tr("velocidad {v:g}×", v=aj["velocidad"]))
            if n := len(aj["desfoques"]):
                partes.append(tr("{n} desenfoques" if n > 1 else "{n} desenfoque", n=n))
        self.ventana.tramo.setText(
            "  ·  ".join(partes) or (tr("Sin recortes") if v and not reloj else ""))


def anotar_error(*error):
    """Sin consola los errores no se ven: quedan en datos/errores.log."""
    try:
        archivo = DATOS / "errores.log"
        if archivo.exists() and archivo.stat().st_size > 200_000:
            archivo.unlink()
        with archivo.open("a", encoding="utf8") as f:
            f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            traceback.print_exception(*error, file=f)
    except OSError:
        pass


def main():
    sys.excepthook = anotar_error
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qt = QApplication(sys.argv)
    qt.setApplicationName(NOMBRE)
    qt.setStyle("Fusion")
    qt.setStyleSheet(ESTILO)
    qt.setQuitOnLastWindowClosed(False)

    if "--instalar" in sys.argv:
        DATOS.mkdir(parents=True, exist_ok=True)
        dibujar_icono(True).save(str(DATOS / "icono.ico"), "ICO")
        escritorio = Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation))
        for acceso, args in ((escritorio / f"{NOMBRE}.lnk", ""),
                             (acceso_inicio(), "--oculto")):
            crear_acceso(acceso, args)
            print("Creado:", acceso)
        return 0

    canal = "MiniPantallaESP32"
    otra = QLocalSocket()  # si ya esta abierta, solo mostrar esa ventana
    otra.connectToServer(canal)
    if otra.waitForConnected(300):
        otra.write(b"mostrar")
        otra.waitForBytesWritten(500)
        return 0
    servidor = QLocalServer()
    servidor.setSocketOptions(QLocalServer.UserAccessOption)
    servidor.listen(canal)

    app = Aplicacion()
    servidor.newConnection.connect(
        lambda: (servidor.nextPendingConnection().deleteLater(), app.mostrar()))
    qt.aboutToQuit.connect(app.motor.cerrar)
    qt.aboutToQuit.connect(app.bib.guardar)
    qt.aboutToQuit.connect(lambda: app.editor and app.editor.soltar())
    if "--oculto" not in sys.argv:
        app.mostrar()
    return qt.exec()


if __name__ == "__main__":
    sys.exit(main())
