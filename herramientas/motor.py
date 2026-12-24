"""Hilo que mantiene la conexion con la placa y transmite el clip elegido."""
import sys
import threading
import time
from contextlib import closing
from dataclasses import dataclass

import serial

import placa


# Una imagen quieta se repite solo para que la placa no crea que se corto la senal
# (espera 1,5 s) y para tapar un cuadro que llegara danado.
REPETIR = 0.3


@dataclass(frozen=True)
class Clip:
    ruta: str
    inicio: float = 0
    fin: float | None = None
    velocidad: float = 1.0
    cx: float = 0.5
    cy: float = 0.5
    lado: float = 1.0
    aspecto: float = 1.0
    desfoques: list | tuple = ()

    def cuadros(self):
        return placa.cuadros_en_loop(
            self.ruta, self.inicio, self.fin, velocidad=self.velocidad,
            encuadre=(self.cx, self.cy, self.lado, self.aspecto, self.desfoques))


class Motor(threading.Thread):
    """Los avisos se llaman desde otros hilos:
    al_conectar(bool, texto), al_estado(dict), al_cuadro(bytes), al_error(texto)
    """

    def __init__(self, al_conectar, al_estado, al_cuadro, al_error):
        super().__init__(daemon=True)
        self.al_conectar, self.al_estado = al_conectar, al_estado
        self.al_cuadro, self.al_error = al_cuadro, al_error
        self._clip, self._pausa, self._fin = None, False, False
        self._reloj = None
        self._cambio = threading.Event()
        self._enlace = None
        self.quieta = False  # se esta mostrando una imagen que no cambia

    # --- ordenes desde la interfaz ---
    def poner(self, clip):
        self._clip = clip
        self._cambio.set()

    def poner_reloj(self, fuente):
        """Algo con cuadros() que se ve en lugar del clip, o None."""
        self._reloj = fuente
        self._cambio.set()

    def pausar(self, si):
        self._pausa = si
        self._cambio.set()

    def mostrar_hora(self, si):
        self.ordenar("H" if si else "V")

    def ordenar(self, texto):
        enlace = self._enlace
        if enlace:
            try:
                enlace.linea(texto)
                enlace.proximo_estado = 0
            except (serial.SerialException, OSError):
                pass  # el hilo detecta el corte y reconecta

    def cerrar(self):
        self._fin = True
        self._cambio.set()
        self.join(4)

    # --- hilo ---
    def run(self):
        while not self._fin:
            self._cambio.clear()
            clip, pausa, reloj = self._clip, self._pausa, self._reloj
            try:
                if self._enlace is None:
                    self._enlace = placa.Enlace(self.al_estado)
                    self.al_conectar(True, "Conectada")
                if reloj:
                    self._reproducir(reloj)
                elif clip and not pausa:
                    self._reproducir(clip)
                else:
                    self._esperar()
            except placa.ErrorVideo as e:
                if self._clip is clip:
                    self._clip = None
                    self.al_error(str(e))
            except (serial.SerialException, OSError) as e:
                ocupada = "PermissionError" in str(e)
                self._soltar()
                self.al_conectar(False, "USB ocupado por otro programa" if ocupada
                                 else "Buscando la pantalla")
                self._cambio.wait(1.5)
            except Exception:  # un reloj o video raro no debe apagar la pantalla
                sys.excepthook(*sys.exc_info())
                self._cambio.wait(0.5)
        self._soltar()

    def _soltar(self):
        if self._enlace:
            self._enlace.cerrar()
        self._enlace = None

    def _esperar(self):
        while not self._cambio.is_set():
            self._enlace.mantener()
            self._cambio.wait(0.2)

    def _reproducir(self, fuente):
        ritmo, anterior, cuando = placa.Ritmo(), None, 0
        with closing(fuente.cuadros()) as cuadros:
            for jpg in cuadros:
                if self._cambio.is_set():
                    return
                if not ritmo.toca() or len(jpg) > placa.MAX_CUADRO:
                    continue
                self._enlace.mantener()
                ahora = time.monotonic()
                self.quieta = jpg == anterior
                if self.quieta and ahora - cuando < REPETIR:
                    continue
                anterior, cuando = jpg, ahora
                self._enlace.cuadro(jpg)
                self.al_cuadro(jpg)
