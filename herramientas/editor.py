"""Editor de un video: tramo del loop cuadro a cuadro, encuadre y velocidad."""
import json
import math
import subprocess
import threading
import time
from collections import OrderedDict
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QShortcut)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QScrollArea, QSlider,
                               QVBoxLayout, QWidget)

from idioma import tr
from piezas import ACENTO, VentanaEdicion, boton, etiqueta, tiempo
from placa import (MARGEN_CORTE, SIN_VENTANA, ErrorVideo, leer_jpegs, medidas,
                   medidas_desfoque)

SIN_TIEMPO = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".mjpeg"}  # imagenes, o sin saltos
NEUTRO = {"inicio": 0, "fin": None, "cx": 0.5, "cy": 0.5, "lado": 1.0,
          "velocidad": 1.0, "aspecto": 1.0, "desfoques": []}
DESFOQUE = {"intensidad": 35, "borde": 0, "esquinas": 0}  # de 0 a 100
LADO_MIN = 0.1
VEL_MIN, VEL_MAX = 0.25, 4.0


def ajustes(v):
    """Los ajustes de un video de la biblioteca, con valores por defecto."""
    d = {k: v.get(k, x) for k, x in NEUTRO.items()}
    d["desfoques"] = [dict(x) for x in d["desfoques"]]  # copia: se editan
    return d


# ---------- Lectura de cuadros ----------
class Cuadros(QObject):
    """Decodifica en segundo plano, por bloques de un segundo, lo que se mira."""
    listo = Signal()
    miniatura = Signal(int, bytes)
    MAX_BLOQUES = 90

    def __init__(self, ruta):
        super().__init__()
        self.ruta = ruta
        self.tasa, self.fps, self.total = "25", 25.0, 1
        if Path(ruta).suffix.lower() not in SIN_TIEMPO:
            self._medir()
        self.por_bloque = max(1, math.ceil(self.fps))
        self.n_tira = min(60, self.total)
        self.bloques = OrderedDict()
        self.deseados = []
        self.fin = False
        self.hay = threading.Event()
        threading.Thread(target=self._trabajar, daemon=True).start()
        if self.total > 1:
            threading.Thread(target=self._tira, daemon=True).start()

    def _medir(self):
        try:
            r = subprocess.run(
                ["ffprobe", "-v", "quiet", "-select_streams", "v:0", "-show_entries",
                 "stream=avg_frame_rate,duration:format=duration", "-of", "json",
                 self.ruta], capture_output=True, text=True, timeout=15,
                creationflags=SIN_VENTANA)
            d = json.loads(r.stdout)
            flujo = d["streams"][0]
            num, den = map(int, flujo["avg_frame_rate"].split("/"))
            if num and den:
                self.tasa, self.fps = f"{num}/{den}", num / den
            if self.fps > 60:
                self.tasa, self.fps = "60", 60.0
            dur = float(flujo.get("duration") or d["format"]["duration"])
            self.total = max(1, round(dur * self.fps))
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError):
            pass  # sin duracion conocida se trata como imagen

    def cuadro(self, i):
        """JPEG del cuadro i, o None si aun no esta leido."""
        bloque = self.bloques.get(i // self.por_bloque)
        if not bloque:
            return None
        return bloque[min(i % self.por_bloque, len(bloque) - 1)]

    def pedir(self, indices):
        """Cuadros que hacen falta, del mas urgente al menos."""
        orden = dict.fromkeys(i // self.por_bloque for i in indices
                              if 0 <= i < self.total)
        self.deseados = [b for b in orden if b not in self.bloques]
        for b in orden:
            if b in self.bloques:
                self.bloques.move_to_end(b)
        if self.deseados:
            self.hay.set()

    def cerrar(self):
        self.fin = True
        self.hay.set()

    def _trabajar(self):
        while not self.fin:
            self.hay.wait()
            self.hay.clear()
            while not self.fin:
                b = next((x for x in self.deseados if x not in self.bloques), None)
                if b is None:
                    break
                self._leer(b)

    def _leer(self, b):
        t = max(0, b * self.por_bloque / self.fps - MARGEN_CORTE)
        orden = (["-ss", f"{t:.6f}"] if t else []) + [
            "-i", self.ruta, "-an", "-vf",
            f"fps={self.tasa}:start_time=0,scale=trunc(iw*sar/2)*2:ih,"
            "scale=640:640:force_original_aspect_ratio=decrease",
            "-frames:v", str(self.por_bloque if self.total > 1 else 1), "-q:v", "4"]
        cuadros = []
        try:
            with closing(leer_jpegs(orden)) as lector:
                for jpg in lector:
                    if self.fin or b not in self.deseados:
                        return
                    cuadros.append(jpg)
        except ErrorVideo:
            pass
        self.bloques[b] = cuadros  # vacio tambien, para no reintentar sin fin
        while len(self.bloques) > self.MAX_BLOQUES:
            self.bloques.popitem(last=False)
        self._emitir(self.listo)

    def _tira(self):
        dur = self.total / self.fps
        saltar = ["-skip_frame", "nokey"] if dur > 60 else []
        try:
            with closing(leer_jpegs(saltar + [
                    "-i", self.ruta, "-an", "-vf",
                    f"fps={self.n_tira}/{dur:.6f}:start_time=0,"
                    "scale=trunc(iw*sar/2)*2:ih,scale=-2:72",
                    "-frames:v", str(self.n_tira), "-q:v", "5"])) as lector:
                for i, jpg in enumerate(lector):
                    if self.fin:
                        return
                    self._emitir(self.miniatura, i, jpg)
        except ErrorVideo:
            pass

    def _emitir(self, senal, *datos):
        try:
            if not self.fin:
                senal.emit(*datos)
        except RuntimeError:  # la ventana se cerro mientras tanto
            pass


# ---------- Desenfoque ----------
def gaussiano(img, sigma):
    """Desenfoque gaussiano con QPainter: la media ponderada de copias
    desplazadas. Con sigma grande se hace sobre la imagen reducida."""
    k = max(1.0, sigma / 2)
    chica = img.scaled(max(1, round(img.width() / k)), max(1, round(img.height() / k)),
                       Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    s = sigma / k
    n = math.ceil(3 * s)
    for dx, dy in ((1, 0), (0, 1)):
        suma, total = QImage(chica), 1.0
        p = QPainter(suma)
        for i in range(1, n + 1):
            for j in (-i, i):
                peso = math.exp(-i * i / (2 * s * s))
                total += peso
                p.setOpacity(peso / total)
                p.drawImage(dx * j, dy * j, chica)
        p.end()
        chica = suma
    return chica.scaled(img.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def desenfocar(img, desfoques):
    """Aplica los rectangulos; equivale a placa._filtro_desfoques."""
    aspecto, corto = img.width() / img.height(), min(img.width(), img.height())
    for d in desfoques:
        x, y, w, h, sigma, borde, radio = (
            corto * n for n in medidas_desfoque(d, aspecto))
        aire = math.ceil(borde + 3 * sigma) + 1
        zona = QRectF(x, y, w, h).adjusted(-aire, -aire, aire, aire).toAlignedRect()
        zona = zona.intersected(img.rect())
        if zona.isEmpty():
            continue
        parche = gaussiano(img.copy(zona), sigma).convertToFormat(
            QImage.Format_ARGB32_Premultiplied)
        mascara = QImage(zona.size(), QImage.Format_ARGB32_Premultiplied)
        mascara.fill(Qt.transparent)
        p = QPainter(mascara)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        base = QRectF(x - zona.x(), y - zona.y(), w, h)
        pasos = math.ceil(borde)
        for i in range(pasos, -1, -1):  # de fuera adentro, cada vez mas opaco
            t = borde * i / pasos if pasos else 0
            p.setCompositionMode(QPainter.CompositionMode_Source if t else
                                 QPainter.CompositionMode_SourceOver)
            p.setBrush(QColor(0, 0, 0, round(255 * (1 - t / borde)) if t else 255))
            p.drawRoundedRect(base.adjusted(-t, -t, t, t), radio + t, radio + t)
        p.end()
        p = QPainter(parche)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mascara)
        p.end()
        p = QPainter(img)
        p.drawImage(zona.topLeft(), parche)
        p.end()
    return img


# ---------- Encuadre ----------
class Lienzo(QWidget):
    """El video completo oscurecido, con el circulo que se vera en claro y los
    rectangulos de desenfoque, que se mueven y estiran encima."""
    cambiado = Signal()
    seleccionado = Signal()
    MINIMO = 0.02

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 220)
        self.setMouseTracking(True)
        self.pix = QPixmap()
        self.vista = None  # pix con los desenfoques ya aplicados
        self.desfoques, self.sel = [], None
        self.cx = self.cy = 0.5
        self.lado = 1.0
        self.agarre = None
        self.escala_fija = None

    def poner(self, jpg):
        self.pix.loadFromData(jpg, "JPG")
        self.vista = None
        self._limitar()
        self.update()

    def aspecto(self):
        return 1.0 if self.pix.isNull() else self.pix.width() / self.pix.height()

    def _medidas(self):
        return medidas(self.aspecto())

    # --- rectangulos ---
    def rectangulo_cambiado(self):
        self.vista = None
        self.update()
        self.cambiado.emit()

    def seleccionar(self, i):
        if i != self.sel:
            self.sel = i
            self.update()
            self.seleccionado.emit()

    def agregar(self):
        """Uno nuevo en el centro del circulo, igual de ajustado que el ultimo."""
        if self.pix.isNull():
            return
        ancho, alto = self._medidas()
        w, h = min(self.lado * 0.45 / ancho, 1), min(self.lado * 0.25 / alto, 1)
        paso = 0.04 * (len(self.desfoques) % 5)  # que no se tapen entre si
        base = self.desfoques[-1] if self.desfoques else DESFOQUE
        self.desfoques.append({
            "x": min(max(self.cx - w / 2 + paso, 0), 1 - w),
            "y": min(max(self.cy - h / 2 + paso, 0), 1 - h),
            "w": w, "h": h, **{k: base[k] for k in DESFOQUE}})
        self.seleccionar(len(self.desfoques) - 1)
        self.rectangulo_cambiado()

    def eliminar(self):
        if self.sel is not None:
            del self.desfoques[self.sel]
            self.seleccionar(None)
            self.rectangulo_cambiado()

    def _en_pantalla(self, d):
        r = self._geometria()[0]
        return QRectF(r.left() + d["x"] * r.width(), r.top() + d["y"] * r.height(),
                      d["w"] * r.width(), d["h"] * r.height())

    @staticmethod
    def _tiradores(q):
        """{(lado x, lado y): punto}; -1 es izquierda o arriba, 0 el medio."""
        return {(i, j): QPointF(q.center().x() + i * q.width() / 2,
                                q.center().y() + j * q.height() / 2)
                for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j}

    def _estirar(self, d, i, j, x, y):
        """Lleva a (x, y) los bordes i, j; el opuesto se queda quieto."""
        for eje, largo, lado, v in (("x", "w", i, x), ("y", "h", j, y)):
            a, b = d[eje], d[eje] + d[largo]
            if lado < 0:
                a = min(max(v, 0), b - self.MINIMO)
            elif lado > 0:
                b = max(min(v, 1), a + self.MINIMO)
            d[eje], d[largo] = a, b - a

    def lado_max(self):
        return max(self._medidas())

    def _limitar(self):
        w, h = self._medidas()
        self.lado = min(max(self.lado, LADO_MIN), max(w, h))
        mx, my = self.lado / 2 / w, self.lado / 2 / h
        self.cx = min(max(self.cx, mx), 1 - mx) if mx < 0.5 else 0.5
        self.cy = min(max(self.cy, my), 1 - my) if my < 0.5 else 0.5

    def encuadrar(self, lado, cx=None, cy=None):
        self.lado = lado
        self.cx = self.cx if cx is None else cx
        self.cy = self.cy if cy is None else cy
        self._limitar()
        self.update()
        self.cambiado.emit()

    def _geometria(self):
        """Rectangulo del video, centro y radio del circulo, y escala."""
        w, h = self._medidas()
        e = self.escala_fija or min((self.width() - 24) / max(w, self.lado),
                                    (self.height() - 24) / max(h, self.lado))
        r = QRectF(0, 0, w * e, h * e)
        r.moveCenter(QPointF(self.width() / 2, self.height() / 2))
        centro = QPointF(r.left() + self.cx * r.width(), r.top() + self.cy * r.height())
        return r, centro, self.lado * e / 2, e

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#0b0e11"))
        if self.pix.isNull():
            p.setPen(QColor("#9aa7b4"))
            p.drawText(self.rect(), Qt.AlignCenter, tr("Cargando el video…"))
            return
        r, c, radio, _ = self._geometria()
        if self.vista is None:
            self.vista = self.pix
            if self.desfoques:
                self.vista = QPixmap.fromImage(desenfocar(
                    self.pix.toImage().convertToFormat(QImage.Format_RGB32),
                    self.desfoques))
        p.drawPixmap(r, self.vista, QRectF(self.vista.rect()))
        sombra = QPainterPath()
        sombra.addRect(QRectF(self.rect()))
        sombra.addEllipse(c, radio, radio)  # regla par-impar: deja el hueco
        p.fillPath(sombra, QColor(8, 11, 14, 175))
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, radio, radio)
        p.setPen(QPen(QColor("#0b0e11"), 1))
        p.setBrush(QColor("#ffffff"))
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            p.drawEllipse(c + QPointF(sx, sy) * radio * math.sqrt(0.5), 6, 6)
        for i, d in enumerate(self.desfoques):
            q = self._en_pantalla(d)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(11, 14, 17, 160), 3))
            p.drawRect(q)
            p.setPen(QPen(QColor(ACENTO), 2) if i == self.sel else
                     QPen(QColor("#ffffff"), 1.3, Qt.DashLine))
            p.drawRect(q)
            if i == self.sel:
                p.setPen(QPen(QColor("#0b0e11"), 1))
                p.setBrush(QColor(ACENTO))
                for t in self._tiradores(q).values():
                    p.drawRect(QRectF(t.x() - 5, t.y() - 5, 10, 10))

    def _zona_rect(self, punto):
        """(indice, tirador o None) del rectangulo bajo el raton."""
        if self.sel is not None:
            cerca = [(math.hypot(punto.x() - t.x(), punto.y() - t.y()), k) for k, t in
                     self._tiradores(self._en_pantalla(self.desfoques[self.sel])).items()]
            dist, k = min(cerca)
            if dist <= 11:
                return self.sel, k
        orden = list(range(len(self.desfoques)))[::-1]
        if self.sel is not None:  # el elegido gana si se solapan
            orden.remove(self.sel)
            orden.insert(0, self.sel)
        for i in orden:
            if self._en_pantalla(self.desfoques[i]).contains(punto):
                return i, None

    def _zona(self, punto):
        _, c, radio, _ = self._geometria()
        d = math.hypot(punto.x() - c.x(), punto.y() - c.y())
        if abs(d - radio) <= 12:
            return "borde"
        return "mover" if d < radio else None

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or self.pix.isNull():
            return
        r, c, _, escala = self._geometria()
        rect = self._zona_rect(e.position())
        self.seleccionar(rect[0] if rect else None)
        if rect:
            q = self._en_pantalla(self.desfoques[rect[0]])
            ancla = self._tiradores(q)[rect[1]] if rect[1] else q.topLeft()
            self.agarre = ("rect", (rect[1], e.position() - ancla))
            self.escala_fija = escala
            return
        zona = self._zona(e.position())
        if zona:
            self.agarre = (zona, e.position() - c)
            self.escala_fija = escala  # que no baile mientras se arrastra

    def mouseMoveEvent(self, e):
        if not self.agarre:
            rect = self._zona_rect(e.position())
            if rect:
                self.setCursor({(1, 1): Qt.SizeFDiagCursor, (-1, -1): Qt.SizeFDiagCursor,
                                (1, -1): Qt.SizeBDiagCursor, (-1, 1): Qt.SizeBDiagCursor,
                                (0, 1): Qt.SizeVerCursor, (0, -1): Qt.SizeVerCursor,
                                (1, 0): Qt.SizeHorCursor, (-1, 0): Qt.SizeHorCursor}
                               .get(rect[1], Qt.SizeAllCursor))
                return
            self.setCursor({"borde": Qt.SizeFDiagCursor, "mover": Qt.SizeAllCursor}
                           .get(self._zona(e.position()), Qt.ArrowCursor))
            return
        zona, desfase = self.agarre
        r, c, _, escala = self._geometria()
        if zona == "rect":
            tirador, desfase = desfase
            q = e.position() - desfase
            x, y = (q.x() - r.left()) / r.width(), (q.y() - r.top()) / r.height()
            d = self.desfoques[self.sel]
            if tirador:
                self._estirar(d, *tirador, x, y)
            else:
                d["x"] = min(max(x, 0), 1 - d["w"])
                d["y"] = min(max(y, 0), 1 - d["h"])
            self.rectangulo_cambiado()
        elif zona == "borde":
            d = e.position() - c
            self.encuadrar(2 * math.hypot(d.x(), d.y()) / escala)
        else:
            q = e.position() - desfase
            self.encuadrar(self.lado, (q.x() - r.left()) / r.width(),
                           (q.y() - r.top()) / r.height())

    def mouseReleaseEvent(self, _):
        self.agarre = self.escala_fija = None
        self.update()

    def wheelEvent(self, e):
        if not self.pix.isNull():
            self.encuadrar(self.lado * 0.9 ** (e.angleDelta().y() / 120))


# ---------- Linea de tiempo ----------
class Linea(QWidget):
    """Todo el video a lo ancho. a y b son cuadros; b queda fuera del loop."""
    movido = Signal(int)          # cursor
    tramo = Signal()              # cambio a o b
    vista_cambiada = Signal()
    BORDE, REGLA, TIRA, MAPA = 20, 24, 72, 14

    def __init__(self, cuadros):
        super().__init__()
        self.c = cuadros
        self.setFixedHeight(self.REGLA + self.TIRA + self.MAPA + 12)
        self.setMouseTracking(True)
        self.n = cuadros.total
        self.a, self.b, self.pos = 0, self.n, 0
        self.va, self.vb = 0.0, float(self.n)
        self.minis = {}
        self.agarre = None
        self.setEnabled(self.n > 1)

    def mini(self, i, jpg):
        pix = QPixmap()
        pix.loadFromData(jpg, "JPG")
        self.minis[i] = pix
        self.update()

    def _x(self, f):
        return self.BORDE + (self.width() - 2 * self.BORDE) * (
            f - self.va) / (self.vb - self.va)

    def _f(self, x):
        return self.va + (x - self.BORDE) / (self.width() - 2 * self.BORDE) * (
            self.vb - self.va)

    def ver(self, va, vb):
        ancho = min(max(vb - va, min(12, self.n)), self.n)
        va = min(max((va + vb - ancho) / 2, 0), self.n - ancho)
        self.va, self.vb = va, va + ancho
        self.update()
        self.vista_cambiada.emit()

    def ampliar(self, factor, centro=None):
        centro = self.pos if centro is None else centro
        ancho = min(max((self.vb - self.va) / factor, min(12, self.n)), self.n)
        va = centro - (centro - self.va) * ancho / (self.vb - self.va)
        self.ver(va, va + ancho)

    def ver_tramo(self):
        aire = max(2, (self.b - self.a) * 0.15)
        self.ver(self.a - aire, self.b + aire)

    def seguir(self):
        """Mueve la vista si el cursor se sale de ella."""
        if not self.va <= self.pos < self.vb:
            mitad = (self.vb - self.va) / 2
            self.ver(self.pos - mitad, self.pos + mitad)

    def poner_tramo(self, a, b):
        self.a, self.b = a, b
        self.update()
        self.tramo.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        izq, der = self.BORDE, self.width() - self.BORDE
        zona = QRectF(izq, self.REGLA, der - izq, self.TIRA)
        p.fillRect(zona, QColor("#20272f"))
        if not self.isEnabled():
            p.setPen(QColor("#9aa7b4"))
            p.drawText(zona, Qt.AlignCenter, tr("Este archivo se repite completo"))
            return
        # miniaturas
        p.save()
        p.setClipRect(zona)
        muestra = next(iter(self.minis.values()), None)
        if muestra:
            w = max(24, muestra.width() * self.TIRA / muestra.height())
            x = izq
            while x < der:
                f = min(max(self._f(x + w / 2), 0), self.n - 1)
                i = round(f / self.n * self.c.n_tira)
                pix = self.minis.get(min(i, len(self.minis) - 1))
                if pix:
                    p.drawPixmap(QRectF(x, self.REGLA, w, self.TIRA), pix,
                                 QRectF(pix.rect()))
                x += w
        xa, xb = self._x(self.a), self._x(self.b)
        oscuro = QColor(10, 13, 16, 190)
        if xa > izq:
            p.fillRect(QRectF(izq, self.REGLA, min(xa, der) - izq, self.TIRA), oscuro)
        if xb < der:
            p.fillRect(QRectF(max(xb, izq), self.REGLA, der - max(xb, izq), self.TIRA),
                       oscuro)
        p.restore()
        # regla
        por_seg = (der - izq) / (self.vb - self.va) * self.c.fps
        pasos = [1 / self.c.fps, 0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300,
                 600, 1800, 3600]
        paso = next((s for s in pasos if s * por_seg >= 74), pasos[-1])
        k = math.ceil(self.va / self.c.fps / paso)
        while (x := self._x(k * paso * self.c.fps)) <= der:
            p.setPen(QColor("#46525e"))
            p.drawLine(QPointF(x, self.REGLA - 5), QPointF(x, self.REGLA))
            p.setPen(QColor("#9aa7b4"))
            p.drawText(QRectF(x - 40, 0, 80, self.REGLA - 6), Qt.AlignCenter,
                       tiempo(k * paso))
            k += 1
        # tramo: los tiradores van por fuera, asi nunca se tapan entre si
        p.setClipRect(QRectF(0, 0, self.width(), self.height()))
        p.setPen(QPen(QColor(ACENTO), 3))
        ca, cb = max(xa, izq), min(xb, der)
        if ca < cb:
            for y in (self.REGLA, self.REGLA + self.TIRA):
                p.drawLine(QPointF(ca, y), QPointF(cb, y))
        for x, sentido in ((xa, -1), (xb, 1)):
            if izq - 1 <= x <= der + 1:
                t = QRectF(min(x, x + sentido * 14), self.REGLA - 2, 14, self.TIRA + 4)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(ACENTO))
                p.drawRoundedRect(t, 4, 4)
                p.setPen(QPen(QColor("#06222e"), 2))
                m = t.center()
                p.drawLine(m - QPointF(0, 9), m + QPointF(0, 9))
        # cursor: en el centro de su cuadro
        x = self._x(self.pos + 0.5)
        if izq <= x <= der:
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(QPointF(x, self.REGLA - 4), QPointF(x, self.REGLA + self.TIRA + 3))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawPolygon(QPolygonF([QPointF(x - 6, self.REGLA - 9),
                                     QPointF(x + 6, self.REGLA - 9),
                                     QPointF(x, self.REGLA)]))
        # mapa: que parte del video se esta viendo
        y = self.REGLA + self.TIRA + 10
        ancho = der - izq
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#20272f"))
        p.drawRoundedRect(QRectF(izq, y, ancho, 8), 4, 4)
        p.setBrush(QColor(51, 199, 255, 110))
        p.drawRect(QRectF(izq + ancho * self.a / self.n, y + 2,
                          max(2, ancho * (self.b - self.a) / self.n), 4))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#c6d0da"), 1.5))
        p.drawRoundedRect(QRectF(izq + ancho * self.va / self.n, y,
                                 max(8, ancho * (self.vb - self.va) / self.n), 8), 4, 4)

    def _zona(self, q):
        x, y = q.x(), q.y()
        if y > self.REGLA + self.TIRA + 5:
            return "mapa"
        xa, xb = self._x(self.a), self._x(self.b)
        if xa - 18 <= x <= xa + 3:
            return "a"
        if xb - 3 <= x <= xb + 18:
            return "b"
        return "cursor"

    def _ir(self, f):
        self.pos = int(min(max(f, 0), self.n - 1))
        self.update()
        self.movido.emit(self.pos)

    def _arrastrar(self, x):
        if self.agarre == "mapa":
            centro = (x - self.BORDE) / (self.width() - 2 * self.BORDE) * self.n
            mitad = (self.vb - self.va) / 2
            self.ver(centro - mitad, centro + mitad)
            return
        f = self._f(x)
        if self.agarre == "cursor":
            self._ir(math.floor(f))
        elif self.agarre == "a":
            self.a = min(max(round(f), 0), self.b - min(2, self.n))
            self._ir(self.a)
            self.tramo.emit()
        elif self.agarre == "b":
            self.b = max(min(round(f), self.n), self.a + min(2, self.n))
            self._ir(self.b - 1)
            self.tramo.emit()
        self.seguir()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.agarre = self._zona(e.position())
            if self.agarre in ("a", "b"):  # solo tocarlo no debe moverlo
                self._ir(self.a if self.agarre == "a" else self.b - 1)
            else:
                self._arrastrar(e.position().x())

    def mouseMoveEvent(self, e):
        if self.agarre:
            self._arrastrar(e.position().x())
        else:
            self.setCursor({"a": Qt.SizeHorCursor, "b": Qt.SizeHorCursor}
                           .get(self._zona(e.position()), Qt.PointingHandCursor))

    def mouseReleaseEvent(self, _):
        self.agarre = None

    def wheelEvent(self, e):
        d = e.angleDelta()
        if d.x() or e.modifiers() & Qt.ShiftModifier:
            paso = -(d.x() or d.y()) / 120 * (self.vb - self.va) * 0.1
            self.ver(self.va + paso, self.vb + paso)
        else:
            self.ampliar(1.25 ** (d.y() / 120), self._f(e.position().x()))


class Lupa(QWidget):
    """Cuadros sueltos alrededor del cursor, para elegir el exacto."""
    elegido = Signal(int)
    ALTO = 74

    def __init__(self, cuadros, linea):
        super().__init__()
        self.c, self.linea = cuadros, linea
        self.setFixedHeight(self.ALTO + 20)
        self.setCursor(Qt.PointingHandCursor)
        self.pix = OrderedDict()
        self.aspecto = 1.0

    def _ancho(self):
        return min(max(self.ALTO * self.aspecto, 42), 132) + 4

    def visibles(self):
        """(cuadro, x) de los que caben, con el cursor en el centro."""
        w, pos = self._ancho(), self.linea.pos
        lados = int(self.width() / w / 2) + 1
        return [(i, self.width() / 2 - w / 2 + (i - pos) * w)
                for i in range(pos - lados, pos + lados + 1) if 0 <= i < self.c.total]

    def _pixmap(self, i):
        if i in self.pix:
            self.pix.move_to_end(i)
            return self.pix[i]
        jpg = self.c.cuadro(i)
        if not jpg:
            return None
        pix = QPixmap()
        pix.loadFromData(jpg, "JPG")
        self.aspecto = pix.width() / max(1, pix.height())
        self.pix[i] = pix.scaledToHeight(self.ALTO * 2, Qt.SmoothTransformation)
        while len(self.pix) > 150:
            self.pix.popitem(last=False)
        return self.pix[i]

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self._pixmap(self.linea.pos)  # fija el aspecto antes de repartir
        w = self._ancho()
        for i, x in self.visibles():
            r = QRectF(x + 2, 2, w - 4, self.ALTO)
            dentro = self.linea.a <= i < self.linea.b
            p.fillRect(r, QColor("#20272f"))
            pix = self._pixmap(i)
            if pix:
                p.save()
                p.setClipRect(r)
                ancho = self.ALTO * self.aspecto
                p.drawPixmap(QRectF(r.center().x() - ancho / 2, r.top(), ancho,
                                    self.ALTO), pix, QRectF(pix.rect()))
                p.restore()
            if not dentro:
                p.fillRect(r, QColor(10, 13, 16, 175))
            else:
                p.fillRect(QRectF(x, self.ALTO - 1, w, 3), QColor(ACENTO))
            if i == self.linea.pos:
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)
            marca = ("Inicio" if i == self.linea.a else
                     "Final" if i == self.linea.b - 1 else str(i + 1))
            p.setPen(QColor(ACENTO if marca in ("Inicio", "Final") else "#9aa7b4"))
            p.drawText(QRectF(x, self.ALTO + 3, w, 16), Qt.AlignCenter, tr(marca))

    def mousePressEvent(self, e):
        w = self._ancho()
        for i, x in self.visibles():
            if x <= e.position().x() < x + w:
                self.elegido.emit(i)
                return

    def wheelEvent(self, e):
        paso = -1 if e.angleDelta().y() > 0 else 1
        self.elegido.emit(min(max(self.linea.pos + paso, 0), self.c.total - 1))


# ---------- Ventana ----------
class Editor(VentanaEdicion):
    TITULO = "Editar video"

    def __init__(self, video, padre=None):
        super().__init__(padre)
        self.setWindowTitle(tr("Editar · {nombre}", nombre=Path(video["ruta"]).stem))
        self.resize(1180, 780)
        self.setMinimumSize(1180, 680)

        self.c = Cuadros(video["ruta"])
        self.lienzo, self.linea = Lienzo(), Linea(self.c)
        self.lupa = Lupa(self.c, self.linea)
        self.mostrado = None
        self.velocidad = 1.0
        self._armar()
        self._cargar(ajustes(video))
        self.original = self.actuales()

        self.espera = QTimer(self, singleShot=True, interval=450)
        self.espera.timeout.connect(lambda: self.probar.emit(self.actuales()))
        self.reloj = QTimer(self, interval=15, timerType=Qt.PreciseTimer)
        self.reloj.timeout.connect(self._avanzar)

        self.c.listo.connect(self._llego)
        self.c.miniatura.connect(self.linea.mini)
        self.linea.movido.connect(self._cursor)
        self.linea.tramo.connect(self._cambio)
        self.lupa.elegido.connect(self.ir)
        self.lienzo.cambiado.connect(self._encuadre)
        self.lienzo.seleccionado.connect(self._seleccion)
        for tecla, accion in (
                ("Space", self.alternar), ("Left", lambda: self.paso(-1)),
                ("Right", lambda: self.paso(1)), ("Shift+Left", lambda: self.paso(-10)),
                ("Shift+Right", lambda: self.paso(10)), ("I", self.marcar_inicio),
                ("O", self.marcar_final), ("Esc", self.close),
                ("Delete", self.lienzo.eliminar),
                ("Ctrl+S", self.guardar)):
            QShortcut(QKeySequence(tecla), self, activated=accion)
        self.ir(self.linea.a)

    # --- construccion ---
    def _armar(self):
        def deslizador(minimo, maximo, accion):
            s = QSlider(Qt.Horizontal, minimum=minimo, maximum=maximo)
            s.valueChanged.connect(accion)
            return s

        # Los dos deslizadores son logaritmicos: el centro se siente natural
        self.d_zoom = deslizador(0, 1000, self._zoom_deslizado)
        self.t_zoom = etiqueta()
        self.d_vel = deslizador(-200, 200, lambda x: self.poner_velocidad(2 ** (x / 100)))
        self.t_vel = etiqueta()
        self.t_dura = etiqueta()

        lateral = QFrame(objectName="lateral")
        lateral.setFixedWidth(280)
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
        v.setSpacing(10)

        def seccion(titulo, valor, v=v):
            fila = QHBoxLayout()
            fila.addWidget(etiqueta(titulo, "titulo"))
            fila.addStretch()
            fila.addWidget(valor)
            v.addLayout(fila)

        seccion("Zoom", self.t_zoom)
        v.addWidget(self.d_zoom)
        fila = QHBoxLayout()
        fila.addWidget(boton("Llenar", lambda: self.lienzo.encuadrar(1, 0.5, 0.5),
                             ayuda="El círculo llena el lado corto del video"))
        fila.addWidget(boton("Ver completo", lambda: self.lienzo.encuadrar(99, 0.5, 0.5),
                             ayuda="Cabe el video entero, con bordes negros"))
        v.addLayout(fila)
        ayuda = etiqueta("Arrastra el círculo para moverlo y su borde o la rueda "
                         "para el zoom.")
        ayuda.setWordWrap(True)
        v.addWidget(ayuda)
        v.addSpacing(16)
        seccion("Velocidad", self.t_vel)
        v.addWidget(self.d_vel)
        fila = QHBoxLayout()
        fila.setSpacing(5)
        for x, texto in ((0.25, "¼"), (0.5, "½"), (1, "1"), (1.5, "1,5"), (2, "2"),
                         (4, "4")):
            b = boton(texto, lambda x=x: self.poner_velocidad(x), ayuda=f"{texto}×")
            b.setObjectName("modo")
            b.setMinimumWidth(10)
            fila.addWidget(b, 1)
        v.addLayout(fila)
        v.addWidget(self.t_dura)
        v.addSpacing(16)
        self.t_desfoques = etiqueta()
        seccion("Desenfoque", self.t_desfoques)
        v.addWidget(boton("Añadir rectángulo", self.lienzo.agregar))
        self.caja_desfoque = QWidget(objectName="dentro")
        c = QVBoxLayout(self.caja_desfoque)
        c.setContentsMargins(0, 4, 0, 0)
        c.setSpacing(8)
        self.d_desfoque = {}
        for clave, titulo in (("intensidad", "Intensidad"), ("borde", "Borde suave"),
                              ("esquinas", "Esquinas redondas")):
            valor = etiqueta()
            fila = QHBoxLayout()
            fila.addWidget(etiqueta(titulo))
            fila.addStretch()
            fila.addWidget(valor)
            c.addLayout(fila)
            d = deslizador(1 if clave == "intensidad" else 0, 100,
                           lambda x, k=clave: self._desfoque(k, x))
            c.addWidget(d)
            self.d_desfoque[clave] = (d, valor)
        c.addWidget(boton("Eliminar rectángulo", self.lienzo.eliminar, ayuda="Supr"))
        v.addWidget(self.caja_desfoque)
        self.ayuda_desfoque = etiqueta("Haz clic en un rectángulo para ajustarlo.")
        self.ayuda_desfoque.setWordWrap(True)
        v.addWidget(self.ayuda_desfoque)
        v.addStretch()
        fila = QHBoxLayout()
        fila.setContentsMargins(14, 0, 20, 0)
        fila.addWidget(boton("Cancelar", self.cancelar))
        fila.addWidget(boton("Guardar", self.guardar, True), 1)
        fuera.addLayout(fila)

        self.b_play = boton("Reproducir", self.alternar, ayuda="Espacio")
        self.b_play.setMinimumWidth(104)
        self.t_pos = etiqueta("", "titulo")
        self.t_tramo = etiqueta()
        mandos = QHBoxLayout()
        mandos.setSpacing(6)
        for w in (self.b_play,
                  boton("‹", lambda: self.paso(-1), ayuda="Cuadro anterior (←)"),
                  boton("›", lambda: self.paso(1), ayuda="Cuadro siguiente (→)"),
                  boton("Empieza aquí", self.marcar_inicio, ayuda="Tecla I"),
                  boton("Termina aquí", self.marcar_final, ayuda="Tecla O")):
            mandos.addWidget(w)
        mandos.addSpacing(10)
        mandos.addWidget(self.t_pos)
        mandos.addStretch()
        for w in (boton("−", lambda: self.linea.ampliar(1 / 1.6), ayuda="Alejar"),
                  boton("+", lambda: self.linea.ampliar(1.6), ayuda="Ampliar"),
                  boton("Ampliar tramo", self.linea.ver_tramo),
                  boton("Ver todo", lambda: self.linea.ver(0, self.linea.n)),
                  boton("Usar todo", self.usar_todo, ayuda="El loop es el video entero")):
            mandos.addWidget(w)

        arriba = QHBoxLayout()
        arriba.setSpacing(16)
        arriba.addWidget(self.lienzo, 1)
        arriba.addWidget(lateral)
        todo = QVBoxLayout(self)
        todo.setContentsMargins(16, 16, 16, 12)
        todo.setSpacing(10)
        todo.addLayout(arriba, 1)
        todo.addLayout(mandos)
        todo.addWidget(self.linea)
        todo.addWidget(self.lupa)
        todo.addWidget(self.t_tramo)
        if self.c.total == 1:
            self.lupa.hide()
            for i in range(mandos.count()):
                if mandos.itemAt(i).widget():
                    mandos.itemAt(i).widget().hide()

    def _cargar(self, d):
        n, fps = self.c.total, self.c.fps
        minimo = min(2, n)
        a = min(max(round(d["inicio"] * fps), 0), n - minimo)
        b = n if d["fin"] is None else min(round(d["fin"] * fps), n)
        self.linea.a, self.linea.b = a, max(b, a + minimo)
        self.lienzo.lado, self.lienzo.cx, self.lienzo.cy = d["lado"], d["cx"], d["cy"]
        self.lienzo.desfoques = d["desfoques"]
        self._seleccion()
        self.poner_velocidad(d["velocidad"])
        self._textos()

    def actuales(self):
        a, b, n, fps = self.linea.a, self.linea.b, self.c.total, self.c.fps
        z = self.lienzo
        return {"inicio": round(a / fps, 6), "fin": None if b >= n else round(b / fps, 6),
                "cx": round(z.cx, 5), "cy": round(z.cy, 5), "lado": round(z.lado, 5),
                "velocidad": self.velocidad, "aspecto": round(z.aspecto(), 5),
                "desfoques": [{k: round(x, 5) for k, x in d.items()}
                              for d in z.desfoques]}

    def sin_cambios(self):
        # la forma del video se conoce al leerlo; no es un cambio de la persona
        return dict(self.actuales(), aspecto=0) == dict(self.original, aspecto=0)

    # --- cambios ---
    def _cambio(self):
        self._textos()
        self.lupa.update()
        if hasattr(self, "espera"):
            self.espera.start()

    def _encuadre(self):
        self._textos()
        self.espera.start()

    def _seleccion(self):
        z = self.lienzo
        self.caja_desfoque.setVisible(z.sel is not None)
        self.ayuda_desfoque.setVisible(z.sel is None and bool(z.desfoques))
        if z.sel is not None:
            for k, (d, valor) in self.d_desfoque.items():
                d.blockSignals(True)
                d.setValue(z.desfoques[z.sel][k])
                d.blockSignals(False)
                valor.setText(f"{z.desfoques[z.sel][k]} %")

    def _desfoque(self, clave, x):
        z = self.lienzo
        if z.sel is not None:
            z.desfoques[z.sel][clave] = x
            self.d_desfoque[clave][1].setText(f"{x} %")
            z.rectangulo_cambiado()

    def _zoom_deslizado(self, x):
        maximo = self.lienzo.lado_max()
        self.lienzo.encuadrar(maximo * (LADO_MIN / maximo) ** (x / 1000))

    def poner_velocidad(self, x):
        self.velocidad = min(max(round(x * 20) / 20, VEL_MIN), VEL_MAX)
        self.d_vel.blockSignals(True)
        self.d_vel.setValue(round(math.log2(self.velocidad) * 100))
        self.d_vel.blockSignals(False)
        self._fijar_reloj()
        self._cambio()

    def _textos(self):
        maximo, lado = self.lienzo.lado_max(), self.lienzo.lado
        self.d_zoom.blockSignals(True)
        self.d_zoom.setValue(round(1000 * math.log(lado / maximo)
                                   / math.log(LADO_MIN / maximo)))
        self.d_zoom.blockSignals(False)
        self.t_zoom.setText(f"{1 / lado:.2f}×")
        self.t_desfoques.setText(str(len(self.lienzo.desfoques) or ""))
        self.t_vel.setText(f"{self.velocidad:g}×")
        a, b, fps = self.linea.a, self.linea.b, self.c.fps
        if self.c.total > 1:
            self.t_dura.setText(tr("Cada vuelta dura {s:.2f} s",
                                   s=(b - a) / fps / self.velocidad))
            self.t_tramo.setText(
                tr("Loop: {t1} – {t2}  ·  cuadros {a} a {b} ({n})  ·  rueda del ratón: "
                   "ampliar  ·  Mayús + rueda: desplazar", t1=tiempo(a / fps),
                   t2=tiempo(b / fps), a=a + 1, b=b, n=b - a))
        self.t_pos.setText(tr("{t}  ·  cuadro {n} de {total}",
                              t=tiempo(self.linea.pos / fps), n=self.linea.pos + 1,
                              total=self.c.total))

    def _tramo(self, a, b):
        self.linea.poner_tramo(a, b)

    def marcar_inicio(self):
        if self.c.total > 1:
            a = min(self.linea.pos, self.c.total - 2)
            b = self.linea.b if self.linea.b >= a + 2 else self.c.total
            self._tramo(a, b)

    def marcar_final(self):
        if self.c.total > 1:
            b = max(self.linea.pos + 1, 2)
            a = self.linea.a if self.linea.a <= b - 2 else 0
            self._tramo(a, b)

    def usar_todo(self):
        self._tramo(0, self.c.total)
        self.linea.ver(0, self.c.total)

    # --- cursor y reproduccion ---
    def ir(self, i):
        self.pausar()
        self.linea.pos = min(max(i, 0), self.c.total - 1)
        self.linea.seguir()
        self.linea.update()
        self._mostrar()

    def paso(self, d):
        self.ir(self.linea.pos + d)

    def _cursor(self, _):
        self.pausar()
        self._mostrar()

    def _pedir(self):
        pos, ln = self.linea.pos, self.linea
        cerca = [i for i, _ in self.lupa.visibles()]
        if self.reloj.isActive():  # seguir leyendo por delante, y la vuelta
            adelante = pos + self.c.por_bloque
            cerca = [adelante if adelante < ln.b else ln.a, ln.a] + cerca
        self.c.pedir([pos] + cerca)

    def _mostrar(self):
        self._pedir()
        jpg = self.c.cuadro(self.linea.pos)
        if jpg:
            self.lienzo.poner(jpg)
            if self.mostrado is None:
                self._textos()  # ya se conoce la forma del video
            self.mostrado = self.linea.pos
        self.lupa.update()
        self._textos()

    def _llego(self):
        if self.mostrado != self.linea.pos:
            self._mostrar()
        self.lupa.update()

    def alternar(self):
        if self.reloj.isActive():
            self.pausar()
        elif self.c.total > 1:
            if not self.linea.a <= self.linea.pos < self.linea.b - 1:
                self.linea.pos = self.linea.a
            self.reloj.start()
            self._fijar_reloj()
            self.b_play.setText(tr("Pausa"))

    def pausar(self):
        self.reloj.stop()
        self.b_play.setText(tr("Reproducir"))

    def _fijar_reloj(self):
        self.desde = (time.perf_counter(), self.linea.pos)

    def _avanzar(self):
        t0, pos0 = self.desde
        a, b = self.linea.a, self.linea.b
        i = pos0 + int((time.perf_counter() - t0) * self.c.fps * self.velocidad)
        if i >= b or i < a:
            i = a + (i - a) % (b - a)
        if i == self.linea.pos:
            return
        if self.c.cuadro(i) is None:  # aun no leido: esperar sin saltarselo
            self.c.pedir([i, self.linea.pos])
            self._fijar_reloj()
            return
        self.linea.pos = i
        self.linea.seguir()
        self.linea.update()
        self._mostrar()

    def soltar(self):
        self.espera.stop()
        self.reloj.stop()
        self.c.cerrar()
