"""Editor de un reloj: fondo, elementos, tipografia, colores y posiciones."""
import copy
import math
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFontComboBox,
                               QFrame, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QScrollArea,
                               QSlider, QVBoxLayout, QWidget)

from idioma import tr
from piezas import ACENTO, VentanaEdicion, boton, etiqueta
from relojes import (FORMATOS, REDONDOS, TIPOS, dibujar, elemento, rectangulo,
                     texto_de)

TAM_MIN, TAM_MAX = 3, 100


class LienzoReloj(QWidget):
    """El reloj en grande. Los elementos se arrastran y se estiran encima."""
    cambiado = Signal()
    seleccionado = Signal()

    def __init__(self, reloj):
        super().__init__()
        self.setMinimumSize(320, 320)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.reloj, self.fondo = reloj, None
        self.sel = self.agarre = None
        self.guias = (False, False)

    def _marco(self):
        lado = min(self.width(), self.height()) - 28
        return QRectF((self.width() - lado) / 2, (self.height() - lado) / 2, lado, lado)

    def _en_pantalla(self, e):
        m = self._marco()
        return rectangulo(e, datetime.now(), m.width()).translated(m.topLeft())

    @staticmethod
    def _esquinas(q):
        return (q.topLeft(), q.topRight(), q.bottomLeft(), q.bottomRight())

    def seleccionar(self, i):
        if i != self.sel:
            self.sel = i
            self.update()
            self.seleccionado.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#0b0e11"))
        m = self._marco()
        circulo = QPainterPath()
        circulo.addEllipse(m)
        densidad = self.devicePixelRatioF()
        img = dibujar(self.reloj, datetime.now(), self.fondo,
                      round(m.width() * densidad))
        p.save()
        p.setClipPath(circulo)
        p.drawImage(m, img)
        p.restore()
        p.setPen(QPen(QColor("#3a4652"), 2))
        p.drawEllipse(m)
        p.setPen(QPen(QColor(ACENTO), 1, Qt.DashLine))
        if self.guias[0]:
            p.drawLine(QPointF(m.center().x(), m.top()), QPointF(m.center().x(), m.bottom()))
        if self.guias[1]:
            p.drawLine(QPointF(m.left(), m.center().y()), QPointF(m.right(), m.center().y()))
        if self.sel is not None:
            q = self._en_pantalla(self.reloj["elementos"][self.sel])
            p.setPen(QPen(QColor(ACENTO), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(q)
            p.setPen(QPen(QColor("#0b0e11"), 1))
            p.setBrush(QColor(ACENTO))
            for t in self._esquinas(q):
                p.drawRect(QRectF(t.x() - 5, t.y() - 5, 10, 10))

    def _bajo(self, punto):
        """El elemento bajo el raton; gana el mas pequeno, porque las agujas y
        los anillos cubren todo el reloj."""
        hay = []
        for i, e in enumerate(self.reloj["elementos"]):
            q = self._en_pantalla(e)
            if q.contains(punto):
                hay.append((q.width() * q.height(), -i))
        return -min(hay)[1] if hay else None

    def _en_esquina(self, punto):
        if self.sel is None:
            return False
        q = self._en_pantalla(self.reloj["elementos"][self.sel])
        return any(math.hypot(punto.x() - t.x(), punto.y() - t.y()) <= 12
                   for t in self._esquinas(q))

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        punto = ev.position()
        if self._en_esquina(punto):
            e = self.reloj["elementos"][self.sel]
            d = punto - self._en_pantalla(e).center()
            self.agarre = ("tam", e["tam"], max(math.hypot(d.x(), d.y()), 1))
            return
        self.seleccionar(self._bajo(punto))
        if self.sel is not None:
            e, m = self.reloj["elementos"][self.sel], self._marco()
            self.agarre = ("mover", punto.x() - m.left() - e["x"] * m.width(),
                           punto.y() - m.top() - e["y"] * m.height())

    def mouseMoveEvent(self, ev):
        punto = ev.position()
        if not self.agarre:
            self.setCursor(Qt.SizeFDiagCursor if self._en_esquina(punto) else
                           Qt.SizeAllCursor if self._bajo(punto) is not None else
                           Qt.ArrowCursor)
            return
        e, m = self.reloj["elementos"][self.sel], self._marco()
        if self.agarre[0] == "tam":
            d = punto - self._en_pantalla(e).center()
            tam = self.agarre[1] * math.hypot(d.x(), d.y()) / self.agarre[2]
            e["tam"] = round(min(max(tam, TAM_MIN), TAM_MAX), 1)
        else:
            x = (punto.x() - self.agarre[1] - m.left()) / m.width()
            y = (punto.y() - self.agarre[2] - m.top()) / m.height()
            # el centro atrae un poco, para alinear sin esfuerzo
            self.guias = (abs(x - 0.5) < 0.012, abs(y - 0.5) < 0.012)
            e["x"] = 0.5 if self.guias[0] else round(min(max(x, 0), 1), 4)
            e["y"] = 0.5 if self.guias[1] else round(min(max(y, 0), 1), 4)
        self.update()
        self.cambiado.emit()

    def mouseReleaseEvent(self, _):
        self.agarre, self.guias = None, (False, False)
        self.update()

    def eliminar(self):
        if self.sel is not None:
            i = self.sel
            self.seleccionar(None)
            del self.reloj["elementos"][i]
            self.update()
            self.cambiado.emit()

    def keyPressEvent(self, ev):
        paso = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1),
                Qt.Key_Down: (0, 1)}.get(ev.key())
        if self.sel is not None and ev.key() == Qt.Key_Delete:
            self.eliminar()
        elif self.sel is not None and paso:
            e = self.reloj["elementos"][self.sel]
            for eje, d in zip("xy", paso):
                e[eje] = round(min(max(e[eje] + d * 0.005, 0), 1), 4)
            self.update()
            self.cambiado.emit()
        else:
            super().keyPressEvent(ev)


class BotonColor(QPushButton):
    elegido = Signal(str)

    def __init__(self, color):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self._poner(color)
        self.clicked.connect(self._abrir)

    def _poner(self, color):
        self.color = color
        pix = QPixmap(18, 18)
        pix.fill(QColor(color))
        self.setIcon(QIcon(pix))
        self.setText(color)

    def _abrir(self):
        d = QColorDialog(QColor(self.color), self.window())
        antes = self.color
        d.currentColorChanged.connect(lambda c: self.elegir(c.name()))
        if not d.exec():
            self.elegir(antes)

    def elegir(self, color):
        self._poner(color)
        self.elegido.emit(color)


class EditorReloj(VentanaEdicion):
    TITULO = "Editar reloj"

    def __init__(self, reloj, app, padre=None):
        """`app` da los fondos: fondos(), imagen_fondo(ruta) y pedir_fondo()."""
        super().__init__(padre)
        self.app = app
        self.reloj = copy.deepcopy(reloj)
        self.setWindowTitle(tr("Editar reloj · {nombre}", nombre=reloj["nombre"]))
        self.resize(1080, 760)
        self.setMinimumSize(860, 560)
        self.lienzo = LienzoReloj(self.reloj)
        self.lienzo.fondo = app.imagen_fondo(self.reloj["fondo"])
        self._armar()
        self.original = self.actuales()
        self.espera = QTimer(self, singleShot=True, interval=250)
        self.espera.timeout.connect(lambda: self.probar.emit(self.actuales()))
        self.segundero = QTimer(self, interval=250)
        self.segundero.timeout.connect(self.lienzo.update)
        self.segundero.start()
        self.lienzo.cambiado.connect(self._desde_lienzo)
        self.lienzo.seleccionado.connect(self._seleccion)
        self._llenar_elementos()
        self._seleccion()

    # --- construccion ---
    def _armar(self):
        lateral = QFrame(objectName="lateral")
        lateral.setFixedWidth(340)
        fuera = QVBoxLayout(lateral)
        fuera.setContentsMargins(6, 8, 0, 16)
        dentro = QWidget(objectName="dentro")
        rollo = QScrollArea(widgetResizable=True)
        rollo.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rollo.viewport().setAutoFillBackground(False)
        rollo.setWidget(dentro)
        fuera.addWidget(rollo, 1)
        v = QVBoxLayout(dentro)
        v.setContentsMargins(14, 10, 18, 10)
        v.setSpacing(9)

        nombre = QLineEdit(self.reloj["nombre"], maxLength=40)
        nombre.setAccessibleName(tr("Nombre del reloj"))
        nombre.textChanged.connect(lambda t: self._reloj("nombre", t))
        v.addWidget(etiqueta("Nombre", "titulo"))
        v.addWidget(nombre)

        v.addSpacing(8)
        v.addWidget(etiqueta("Fondo", "titulo"))
        self.fondos = QListWidget()
        self.fondos.setViewMode(QListWidget.IconMode)
        self.fondos.setMovement(QListWidget.Static)
        self.fondos.setWrapping(False)
        self.fondos.setIconSize(QSize(56, 56))
        self.fondos.setGridSize(QSize(72, 70))
        self.fondos.setFixedHeight(88)
        self.fondos.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.fondos.itemClicked.connect(lambda i: self.poner_fondo(i.data(Qt.UserRole)))
        v.addWidget(self.fondos)
        self._llenar_fondos()
        fila = QHBoxLayout()
        fila.addWidget(boton("Añadir imagen o video", self._pedir_fondo), 1)
        color = BotonColor(self.reloj["color_fondo"])
        color.setToolTip(tr("Color cuando no hay imagen"))
        color.elegido.connect(lambda c: self._reloj("color_fondo", c))
        fila.addWidget(color)
        v.addLayout(fila)
        self.caja_oscurecer = QWidget(objectName="dentro")
        c = QVBoxLayout(self.caja_oscurecer)
        c.setContentsMargins(0, 0, 0, 0)
        self._deslizador(c, "Oscurecer el fondo", self.reloj["oscurecer"], 0, 90,
                         lambda x: self._reloj("oscurecer", x))
        self.caja_oscurecer.setVisible(bool(self.reloj["fondo"]))
        v.addWidget(self.caja_oscurecer)

        v.addSpacing(8)
        cab = QHBoxLayout()
        cab.addWidget(etiqueta("Elementos", "titulo"))
        cab.addStretch()
        self.b_agregar = QPushButton(tr("Añadir"))
        menu = QMenu(self.b_agregar)
        for tipo, (texto, _) in TIPOS.items():
            menu.addAction(tr(texto), lambda t=tipo: self.agregar(t))
        self.b_agregar.setMenu(menu)
        cab.addWidget(self.b_agregar)
        v.addLayout(cab)
        self.lista = QListWidget()
        self.lista.currentRowChanged.connect(
            lambda i: self.lienzo.seleccionar(i if i >= 0 else None))
        v.addWidget(self.lista)

        self.caja = QWidget(objectName="dentro")
        self.props = QVBoxLayout(self.caja)
        self.props.setContentsMargins(0, 4, 0, 0)
        v.addWidget(self.caja)
        self.ayuda = etiqueta("Haz clic en un elemento para cambiarlo. Arrástralo para "
                              "moverlo y usa sus esquinas para el tamaño.")
        self.ayuda.setWordWrap(True)
        v.addWidget(self.ayuda)
        v.addStretch()

        pie = QHBoxLayout()
        pie.setContentsMargins(14, 0, 20, 0)
        pie.addWidget(boton("Cancelar", self.cancelar))
        pie.addWidget(boton("Guardar", self.guardar, True), 1)
        fuera.addLayout(pie)
        todo = QHBoxLayout(self)
        todo.setContentsMargins(16, 16, 16, 16)
        todo.setSpacing(16)
        todo.addWidget(self.lienzo, 1)
        todo.addWidget(lateral)

    def _deslizador(self, caja, titulo, valor, minimo, maximo, accion):
        fila, texto = QHBoxLayout(), etiqueta(f"{round(valor)} %")
        fila.addWidget(etiqueta(titulo))
        fila.addStretch()
        fila.addWidget(texto)
        d = QSlider(Qt.Horizontal, minimum=minimo, maximum=maximo)
        d.setValue(round(valor))
        d.setAccessibleName(tr(titulo))
        d.valueChanged.connect(lambda x: (texto.setText(f"{x} %"), accion(x)))
        caja.addLayout(fila)
        caja.addWidget(d)
        return d

    # --- fondo ---
    def _llenar_fondos(self):
        self.fondos.clear()
        for ruta, img in [(None, None), *self.app.fondos()]:
            pix = QPixmap(56, 56)
            pix.fill(QColor("#28303a"))
            p = QPainter(pix)
            if ruta is None:
                p.setPen(QColor("#9aa7b4"))
                p.drawText(pix.rect(), Qt.AlignCenter, tr("Nada"))
            else:
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(pix.rect(), img)
            p.end()
            icono = QIcon(pix)
            icono.addPixmap(pix, QIcon.Selected)
            it = QListWidgetItem(icono, "")
            it.setData(Qt.UserRole, ruta)
            it.setToolTip(Path(ruta).name if ruta else tr("Solo color"))
            self.fondos.addItem(it)
            if ruta == self.reloj["fondo"]:
                self.fondos.setCurrentItem(it)

    def poner_fondo(self, ruta):
        self.lienzo.fondo = self.app.imagen_fondo(ruta)
        self.caja_oscurecer.setVisible(bool(ruta))
        self._reloj("fondo", ruta)

    def _pedir_fondo(self):
        ruta = self.app.pedir_fondo(self)
        if ruta:
            self.poner_fondo(ruta)
            self._llenar_fondos()

    # --- elementos ---
    def _llenar_elementos(self):
        self.lista.blockSignals(True)
        self.lista.clear()
        for e in self.reloj["elementos"]:
            self.lista.addItem(self._describir(e))
        self.lista.setCurrentRow(-1 if self.lienzo.sel is None else self.lienzo.sel)
        self.lista.blockSignals(False)
        self.lista.setFixedHeight(min(max(self.lista.count(), 1), 6) * 32 + 6)

    @staticmethod
    def _describir(e):
        nombre = tr(TIPOS[e["tipo"]][0])
        detalle = tr(e.get("formato", "")) if e["tipo"] in REDONDOS else \
            texto_de(e, datetime.now())
        return f"{nombre} · {detalle}" if detalle else nombre

    def agregar(self, tipo):
        e = elemento(tipo)
        if tipo not in REDONDOS:
            usados = [x["y"] for x in self.reloj["elementos"] if x["tipo"] not in REDONDOS]
            e["y"] = next((y for y in (0.5, 0.72, 0.28, 0.85, 0.15)
                           if all(abs(y - u) > 0.08 for u in usados)), 0.5)
        self.reloj["elementos"].append(e)
        self._llenar_elementos()
        self.lienzo.seleccionar(len(self.reloj["elementos"]) - 1)
        self._cambio()

    def _al_frente(self):
        es, i = self.reloj["elementos"], self.lienzo.sel
        es.append(es.pop(i))
        self.lienzo.sel = len(es) - 1
        self._llenar_elementos()
        self._cambio()

    def _seleccion(self):
        i = self.lienzo.sel
        self.lista.blockSignals(True)
        self.lista.setCurrentRow(-1 if i is None else i)
        if i is None:
            self.lista.clearSelection()
        self.lista.blockSignals(False)
        self._ajustes_elemento()

    def _ajustes_elemento(self):
        """Muestra solo los ajustes que tiene el elemento elegido."""
        vieja, i = self.caja, self.lienzo.sel
        self.caja = QWidget(objectName="dentro")
        c = QVBoxLayout(self.caja)
        c.setContentsMargins(0, 4, 0, 0)
        c.setSpacing(8)
        self.controles = {}
        self.ayuda.setVisible(i is None)
        if i is not None:
            self._controles(c, self.reloj["elementos"][i])
        vieja.parentWidget().layout().replaceWidget(vieja, self.caja)
        vieja.hide()
        vieja.deleteLater()

    def _controles(self, c, e):
        k = self.controles

        def fila(titulo, w):
            f = QHBoxLayout()
            f.addWidget(etiqueta(titulo))
            f.addWidget(w, 1)
            c.addLayout(f)

        if "texto" in e:
            k["texto"] = QLineEdit(e["texto"], maxLength=40)
            k["texto"].textChanged.connect(lambda t: self._elemento("texto", t))
            fila("Texto", k["texto"])
        if "formato" in e:
            k["formato"] = QComboBox()
            for f in FORMATOS[e["tipo"]]:  # se guarda siempre el nombre en espanol
                k["formato"].addItem(tr(f), f)
            k["formato"].setCurrentIndex(k["formato"].findData(e["formato"]))
            k["formato"].currentIndexChanged.connect(
                lambda i: self._elemento("formato", k["formato"].itemData(i)))
            fila("Formato", k["formato"])
        if "fuente" in e:
            k["fuente"] = QFontComboBox()
            k["fuente"].setMinimumWidth(60)
            k["fuente"].setCurrentFont(QFont(e["fuente"]))
            k["fuente"].currentFontChanged.connect(
                lambda f: self._elemento("fuente", f.family()))
            fila("Letra", k["fuente"])
        casillas = QHBoxLayout()
        for clave, titulo in (("negrita", "Negrita"), ("sombra", "Sombra"),
                              ("segundero", "Segundero")):
            if clave in e:
                k[clave] = QCheckBox(tr(titulo))
                k[clave].setChecked(e[clave])
                k[clave].toggled.connect(lambda x, q=clave: self._elemento(q, x))
                casillas.addWidget(k[clave])
        casillas.addStretch()
        c.addLayout(casillas)
        for clave, titulo in (("color", "Color"), ("color2", "Color del segundero")):
            if clave in e:
                k[clave] = BotonColor(e[clave])
                k[clave].elegido.connect(lambda x, q=clave: self._elemento(q, x))
                fila(titulo, k[clave])
        for clave, titulo, a, b in (("tam", "Tamaño", TAM_MIN, TAM_MAX),
                                    ("grosor", "Grosor", 1, 100),
                                    ("opacidad", "Opacidad", 5, 100)):
            if clave in e:
                k[clave] = self._deslizador(c, titulo, e[clave], a, b,
                                            lambda x, q=clave: self._elemento(q, x))
        f = QHBoxLayout()
        f.addWidget(boton("Traer al frente", self._al_frente))
        f.addWidget(boton("Eliminar", self.lienzo.eliminar, ayuda="Supr"))
        c.addLayout(f)

    # --- cambios ---
    def _reloj(self, clave, x):
        self.reloj[clave] = x
        self._cambio()

    def _elemento(self, clave, x):
        i = self.lienzo.sel
        if i is None:
            return
        self.reloj["elementos"][i][clave] = x
        self.lista.item(i).setText(self._describir(self.reloj["elementos"][i]))
        self._cambio()

    def _desde_lienzo(self):
        if self.lista.count() != len(self.reloj["elementos"]):
            self._llenar_elementos()
        elif self.lienzo.sel is not None and "tam" in self.controles:
            d = self.controles["tam"]
            tam = self.reloj["elementos"][self.lienzo.sel]["tam"]
            if d.value() != round(tam):
                d.setValue(round(tam))  # deja el valor entero en el elemento
        self._cambio()

    def _cambio(self):
        self.lienzo.update()
        self.espera.start()

    def actuales(self):
        d = copy.deepcopy(self.reloj)
        d["nombre"] = d["nombre"].strip() or tr("Reloj")
        return d

    def sin_cambios(self):
        return self.actuales() == self.original

    def soltar(self):
        self.espera.stop()
        self.segundero.stop()
