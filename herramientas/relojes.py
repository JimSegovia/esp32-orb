"""Relojes: sus elementos, como se dibujan y como se envian a la pantalla.

Las posiciones van de 0 a 1 y los tamanos en % del diametro, asi el mismo reloj se
dibuja igual a 240 px en la placa y en grande en el editor.
"""
import copy
import math
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter, QPen)

import idioma
from idioma import dia, mes, tr
from placa import MAX_CUADRO, ErrorVideo


def _segun(es, en):
    """En ingles el mes va delante del dia."""
    return lambda t: (en if idioma.actual == "en" else es)(t)


def _hora12(t):
    return t.hour % 12 or 12


FORMATOS = {
    "hora": {
        "24 h": lambda t: f"{t:%H:%M}",
        "24 h con segundos": lambda t: f"{t:%H:%M:%S}",
        "12 h": lambda t: f"{_hora12(t)}:{t:%M}",
        "12 h con a. m. / p. m.":
            lambda t: f"{_hora12(t)}:{t:%M} {'AM' if t.hour < 12 else 'PM'}",
        "Solo horas": lambda t: f"{t:%H}",
        "Solo horas (12 h)": lambda t: f"{_hora12(t)}",
        "Solo minutos": lambda t: f"{t:%M}",
        "Solo segundos": lambda t: f"{t:%S}",
        "Solo AM / PM": lambda t: "AM" if t.hour < 12 else "PM",
    },
    "fecha": {
        "24 dic 2026": _segun(lambda t: f"{t.day} {mes(t)[:3]} {t.year}",
                              lambda t: f"{mes(t)[:3]} {t.day}, {t.year}"),
        "24 de diciembre": _segun(lambda t: f"{t.day} de {mes(t)}",
                                  lambda t: f"{mes(t)} {t.day}"),
        "24/12/2026": lambda t: f"{t:%d/%m/%Y}",
        "jueves": dia,
        "JUEVES": lambda t: dia(t).upper(),
        "JUE 24": lambda t: f"{dia(t)[:3].upper()} {t.day}",
        "jueves 24": lambda t: f"{dia(t)} {t.day}",
        "Solo día (24)": lambda t: str(t.day),
        "Solo mes": mes,
    },
    "marcas": dict.fromkeys(("60 rayas", "12 rayas", "Puntos", "Números",
                             "12 · 3 · 6 · 9")),
    "anillo": dict.fromkeys(("Segundos", "Minutos", "Horas")),
}
_LETRA = {"fuente": "Bahnschrift", "negrita": False, "sombra": False}
TIPOS = {  # nombre y valores iniciales; el editor muestra los ajustes que existan
    "hora": ("Hora", {"formato": "24 h", **_LETRA, "tam": 30}),
    "fecha": ("Fecha", {"formato": "24 dic 2026", **_LETRA, "tam": 9}),
    "texto": ("Texto", {"texto": "Hola", **_LETRA, "tam": 10}),
    "agujas": ("Agujas", {"tam": 80, "grosor": 40, "segundero": True,
                          "color2": "#33c7ff", "sombra": False}),
    "marcas": ("Marcas y números", {"formato": "60 rayas", "fuente": "Bahnschrift",
                                    "tam": 94, "grosor": 40}),
    "anillo": ("Anillo de avance", {"formato": "Segundos", "tam": 97, "grosor": 40}),
}
REDONDOS = ("agujas", "marcas", "anillo")


def elemento(tipo, **cambios):
    e = {"tipo": tipo, "x": 0.5, "y": 0.5, "color": "#ffffff", "opacidad": 100,
         **TIPOS[tipo][1], **cambios}
    if "texto" in e and "texto" not in cambios:
        e["texto"] = tr(e["texto"])
    return e


def nuevo(nombre, elementos=(), **cambios):
    return {"id": uuid.uuid4().hex, "nombre": nombre, "fondo": None,
            "color_fondo": "#000000", "oscurecer": 0,
            "elementos": [dict(e) for e in elementos], **cambios}


PLANTILLAS = {
    "Clásico": lambda: nuevo(tr("Clásico"), [
        elemento("anillo", color="#33c7ff"), elemento("hora"),
        elemento("fecha", formato="jueves", y=0.29, tam=10, color="#33c7ff"),
        elemento("fecha", y=0.71, tam=8, color="#b8c4d0")]),
    "Agujas": lambda: nuevo(tr("Agujas"), [
        elemento("marcas"), elemento("fecha", formato="JUE 24", y=0.7, tam=7,
                                     color="#9aa7b4"),
        elemento("agujas")], color_fondo="#10161c"),
    "Gigante": lambda: nuevo(tr("Gigante"), [
        elemento("hora", formato="Solo horas", y=0.31, tam=48, negrita=True),
        elemento("hora", formato="Solo minutos", y=0.69, tam=48, negrita=True,
                 color="#ffb133")]),
    "Elegante": lambda: nuevo(tr("Elegante"), [
        elemento("marcas", formato="12 · 3 · 6 · 9", fuente="Georgia", tam=90,
                 color="#e8d9b5"),
        elemento("agujas", color="#e8d9b5", color2="#c8553d", grosor=22)],
        color_fondo="#1b1712"),
    "Minimalista": lambda: nuevo(tr("Minimalista"), [
        elemento("hora", fuente="Segoe UI Light", tam=32),
        elemento("fecha", formato="jueves 24", fuente="Segoe UI Light", y=0.7, tam=8)]),
    "En blanco": lambda: nuevo(tr("Mi reloj"), [elemento("hora")]),
}


def completar(r):
    """Reloj guardado con lo que le falte; None si no se puede usar."""
    try:
        base = nuevo(tr("Reloj"))
        base.update({k: r[k] for k in base if k in r})
        base["elementos"] = [elemento(e["tipo"], **{k: x for k, x in e.items()
                                                    if k != "tipo"})
                             for e in r["elementos"] if e["tipo"] in TIPOS]
        return base
    except (KeyError, TypeError, AttributeError):
        return None


# ---------- Dibujo ----------
def _fuente(e, px):
    f = QFont(e["fuente"])
    f.setPixelSize(max(4, round(px)))
    f.setBold(e.get("negrita", False))
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def texto_de(e, t):
    if e["tipo"] == "texto":
        return e["texto"]
    formatos = FORMATOS[e["tipo"]]
    return formatos.get(e["formato"], next(iter(formatos.values())))(t)


def rectangulo(e, t, lado):
    """Lo que ocupa el elemento, para elegirlo y moverlo."""
    if e["tipo"] in REDONDOS:
        w = h = e["tam"] / 100 * lado
    else:
        m = QFontMetricsF(_fuente(e, e["tam"] / 100 * lado))
        w = max(m.horizontalAdvance(texto_de(e, t)), 8) + lado * 0.02
        h = m.capHeight() * 1.5
    return QRectF(e["x"] * lado - w / 2, e["y"] * lado - h / 2, w, h)


def _escribir(p, fuente, centro, texto, sombra=0):
    """Centra por la altura de las mayusculas, no por la caja de la letra."""
    m = QFontMetricsF(fuente)
    q = QPointF(centro.x() - m.horizontalAdvance(texto) / 2,
                centro.y() + m.capHeight() / 2)
    p.setFont(fuente)
    if sombra:
        color = p.pen().color()
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(q + QPointF(sombra, sombra), texto)
        p.setPen(color)
    p.drawText(q, texto)


def _polar(c, r, vuelta):
    a = vuelta * 2 * math.pi
    return QPointF(c.x() + r * math.sin(a), c.y() - r * math.cos(a))


def _agujas(p, e, t, c, r, lado):
    ancho = max(1.0, e["grosor"] / 100 * 0.07 * lado)
    minutos = t.minute + t.second / 60
    agujas = [(0.55, (t.hour % 12 + minutos / 60) / 12, ancho, e["color"]),
              (0.84, minutos / 60, ancho * 0.7, e["color"])]
    if e["segundero"]:
        agujas.append((0.92, t.second / 60, max(1.0, ancho * 0.25), e["color2"]))
    for capa in ((1, 0) if e["sombra"] else (0,)):
        d = QPointF(capa, capa) * lado * 0.01
        for largo, vuelta, w, color in agujas:
            p.setPen(QPen(QColor(0, 0, 0, 130) if capa else QColor(color), w,
                          Qt.SolidLine, Qt.RoundCap))
            p.drawLine(_polar(c, -r * 0.1, vuelta) + d, _polar(c, r * largo, vuelta) + d)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(e["color2"] if e["segundero"] else e["color"]))
    p.drawEllipse(c, ancho * 0.75, ancho * 0.75)


def _marcas(p, e, c, r, lado):
    ancho = max(1.0, e["grosor"] / 100 * 0.04 * lado)
    color, formato = QColor(e["color"]), e["formato"]
    if formato in ("Números", "12 · 3 · 6 · 9"):
        p.setPen(color)
        px = r * (0.12 + e["grosor"] / 100 * 0.25)
        fuente = _fuente(e, px)
        for n in range(1, 13):
            if formato == "Números" or n % 3 == 0:
                _escribir(p, fuente, _polar(c, r - px * 0.55, n / 12), str(n))
        return
    if formato == "Puntos":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for n in range(12):
            radio = ancho * (0.95 if n % 3 == 0 else 0.55)
            p.drawEllipse(_polar(c, r - ancho, n / 12), radio, radio)
        return
    for n in range(60):
        larga = n % 5 == 0
        if larga or formato == "60 rayas":
            p.setPen(QPen(color, ancho if larga else max(1.0, ancho * 0.35),
                          Qt.SolidLine, Qt.FlatCap))
            p.drawLine(_polar(c, r, n / 60),
                       _polar(c, r * (0.86 if larga else 0.94), n / 60))


def _anillo(p, e, t, c, r, lado):
    ancho = max(1.0, e["grosor"] / 100 * 0.06 * lado)
    parte = {"Minutos": (t.minute * 60 + t.second) / 3600,
             "Horas": (t.hour % 12 * 60 + t.minute) / 720}.get(e["formato"],
                                                             t.second / 60)
    q = QRectF(c.x() - r + ancho / 2, c.y() - r + ancho / 2, 2 * r - ancho, 2 * r - ancho)
    color = QColor(e["color"])
    p.setBrush(Qt.NoBrush)
    color.setAlpha(50)
    p.setPen(QPen(color, ancho))
    p.drawEllipse(q)
    color.setAlpha(255)
    p.setPen(QPen(color, ancho, Qt.SolidLine, Qt.FlatCap))
    p.drawArc(q, 90 * 16, -round(parte * 360 * 16))


def dibujar(reloj, t, fondo=None, lado=240):
    img = QImage(lado, lado, QImage.Format_RGB32)
    img.fill(QColor(reloj["color_fondo"]))
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing
                     | QPainter.SmoothPixmapTransform)
    if fondo is not None and not fondo.isNull():
        p.drawImage(QRectF(0, 0, lado, lado), fondo)
        p.fillRect(img.rect(), QColor(0, 0, 0, round(reloj["oscurecer"] * 2.55)))
    for e in reloj["elementos"]:
        p.setOpacity(e["opacidad"] / 100)
        c, r = QPointF(e["x"] * lado, e["y"] * lado), e["tam"] / 200 * lado
        if e["tipo"] == "agujas":
            _agujas(p, e, t, c, r, lado)
        elif e["tipo"] == "marcas":
            _marcas(p, e, c, r, lado)
        elif e["tipo"] == "anillo":
            _anillo(p, e, t, c, r, lado)
        else:
            p.setPen(QColor(e["color"]))
            _escribir(p, _fuente(e, e["tam"] / 100 * lado), c, texto_de(e, t),
                      lado * 0.008 if e["sombra"] else 0)
    p.end()
    return img


# ---------- Envio ----------
def a_jpeg(img, animado=False):
    # Con un video detras cada cuadro es nuevo y el USB no da para tanta calidad
    for calidad in (62, 45) if animado else (88, 70, 45):
        b = QBuffer()
        b.open(QIODevice.WriteOnly)
        img.save(b, "JPG", calidad)
        datos = b.data().data()
        if len(datos) <= MAX_CUADRO:
            break
    return datos


class FuenteReloj:
    """Cuadros de un reloj para el motor. `fondo` es el Clip de detras, o None."""

    def __init__(self, reloj, fondo=None):
        self.reloj = copy.deepcopy(reloj)  # el editor sigue cambiando el suyo
        self.fondo = fondo if fondo and Path(fondo.ruta).is_file() else None

    def cuadros(self):
        if self.fondo:
            try:
                with closing(self.fondo.cuadros()) as detras:
                    yield from self._componer(detras)
            except ErrorVideo:
                pass  # sin fondo, pero con hora
        yield from self._componer(iter(lambda: b"", None))

    def _componer(self, detras):
        antes = segundo = img = salida = None
        animado = False
        for jpg in detras:
            t = datetime.now()
            if jpg is not antes:
                animado = antes is not None
                img = QImage.fromData(jpg, "JPG") if jpg else None
            if jpg is not antes or t.second != segundo:
                antes, segundo = jpg, t.second
                salida = a_jpeg(dibujar(self.reloj, t, img), animado)
            yield salida
