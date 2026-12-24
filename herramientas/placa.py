"""Controla la pantalla ESP32-S3 por USB.

  python placa.py transmitir VIDEO [--inicio 0] [--fin N] [--calidad 7]
  python placa.py hora | ver-video | ver-hora | estado | gestos
"""
import argparse
import calendar
import struct
import subprocess
import sys
import threading
import time
from contextlib import closing

import serial
from serial.tools import list_ports

FPS = 25
MAX_CUADRO = 28 * 1024
SIN_CONFIRMAR = 2  # la placa solo tiene sitio garantizado para 2 cuadros
MEMORIA_LOOP = 64 * 1024 * 1024  # loops de hasta unos 5 min se repiten sin ffmpeg
# El corte empieza un poco antes del cuadro pedido: si se redondea hacia arriba,
# ffmpeg se lo salta.
MARGEN_CORTE = 0.004
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ErrorVideo(Exception):
    pass


def orden_hora():
    return f"T {calendar.timegm(time.localtime())}"


def abrir():
    puerto = next((p.device for p in list_ports.comports()
                   if (p.vid, p.pid) == (0x303A, 0x1001)), None)
    if not puerto:
        raise serial.SerialException("no encuentro la placa por USB")
    s = serial.Serial()
    s.port, s.baudrate, s.timeout, s.write_timeout = puerto, 115200, 0.2, 2
    s.dtr = s.rts = False  # no reiniciar la placa al abrir
    s.open()
    return s


def medidas(aspecto):
    """Ancho y alto del video en unidades de su lado corto."""
    return max(aspecto, 1), max(1 / aspecto, 1)


def medidas_desfoque(d, aspecto):
    """De los ajustes de un rectangulo (0 a 100) a unidades del lado corto:
    x, y, ancho, alto, sigma, borde suave y radio de las esquinas."""
    ancho, alto = medidas(aspecto)
    w, h = d["w"] * ancho, d["h"] * alto
    return (d["x"] * ancho, d["y"] * alto, w, h, max(d["intensidad"], 1) * 0.0012,
            d["borde"] * 0.0015, d["esquinas"] / 200 * min(w, h))


def _filtro_desfoques(cx, cy, lado, aspecto, desfoques):
    """Desenfoca cada rectangulo sobre la imagen ya recortada a 240x240."""
    def origen(centro, largo):
        if lado > largo:
            return (largo - lado) / 2
        return min(max(centro * largo - lado / 2, 0), largo - lado)

    ancho, alto = medidas(aspecto)
    x0, y0, e = origen(cx, ancho), origen(cy, alto), 240 / lado
    partes = ["format=gbrp"]
    for i, d in enumerate(desfoques):
        x, y, w, h, sigma, borde, radio = medidas_desfoque(d, aspecto)
        # Distancia al rectangulo redondeado: 0 en el borde, positiva por fuera.
        # Dentro el efecto es completo y se desvanece hacia fuera.
        qx = f"(abs(X+0.5-{(x + w / 2 - x0) * e:.3f})-{(w / 2 - radio) * e:.3f})"
        qy = f"(abs(Y+0.5-{(y + h / 2 - y0) * e:.3f})-{(h / 2 - radio) * e:.3f})"
        dist = (f"hypot(max({qx},0),max({qy},0))+min(max({qx},{qy}),0)"
                f"-{radio * e:.3f}")
        m = f"255*clip(1-({dist})/{max(borde * e, 1):.3f},0,1)"
        partes.append(
            f"split[a{i}][b{i}];[b{i}]gblur=sigma={sigma * e:.3f}:steps=3[c{i}];"
            f"color=black:s=240x240:r=25,trim=end_frame=1,format=gbrp,"
            f"geq=r='{m}':g='{m}':b='{m}'[m{i}];[a{i}][c{i}][m{i}]maskedmerge")
    return ",".join(partes)


def filtro_imagen(cx, cy, lado, aspecto=1.0, desfoques=()):
    filtro = filtro_encuadre(cx, cy, lado)
    if desfoques:
        filtro += "," + _filtro_desfoques(cx, cy, lado, aspecto, desfoques)
    return filtro


def filtro_encuadre(cx=0.5, cy=0.5, lado=1.0):
    """Recorte cuadrado alrededor del circulo, a 240x240.

    `lado` es el diametro respecto al lado corto del video: menos de 1 acerca, mas
    de 1 aleja y rellena con negro. cx y cy son el centro, de 0 a 1.
    """
    d = f"{lado:.5f}*min(iw,ih)"
    ancho, alto = f"min(iw,{d})", f"min(ih,{d})"
    x = f"max(0,min(iw-ow,{cx:.5f}*iw-ow/2))"
    y = f"max(0,min(ih-oh,{cy:.5f}*ih-oh/2))"
    filtro = f"scale=trunc(iw*sar/2)*2:ih,setsar=1,crop='{ancho}':'{alto}':'{x}':'{y}',"
    if lado <= 1:
        return filtro + "scale=240:240:flags=lanczos"
    return filtro + ("scale=240:240:force_original_aspect_ratio=decrease:flags=lanczos,"
                     "pad=240:240:(ow-iw)/2:(oh-ih)/2:black")


def _una_pasada(video, inicio, fin, calidad, velocidad, encuadre):
    inicio = inicio or 0
    desde = max(0, inicio - MARGEN_CORTE)
    orden = ["-ss", f"{desde:.6f}"] if desde else []
    if fin:
        orden += ["-t", f"{fin - MARGEN_CORTE - desde:.6f}"]
    ritmo = f"setpts=PTS/{velocidad:.4f}," if velocidad != 1 else ""
    return leer_jpegs(orden + [
        "-i", str(video), "-an", "-vf",
        f"{ritmo}fps={FPS}:start_time=0,{filtro_imagen(*encuadre)}",
        "-q:v", str(calidad)])


def leer_jpegs(argumentos):
    """Ejecuta ffmpeg con esos argumentos y entrega cada cuadro como JPEG."""
    orden = ["ffmpeg", "-hide_banner", "-loglevel", "quiet", "-nostdin", *argumentos,
             "-pix_fmt", "yuvj420p", "-c:v", "mjpeg", "-huffman", "default",
             "-f", "mjpeg", "-"]
    try:
        p = subprocess.Popen(orden, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, creationflags=SIN_VENTANA)
    except FileNotFoundError:
        raise ErrorVideo("no encuentro ffmpeg") from None
    try:
        resto = b""
        while datos := p.stdout.read1(65536):
            resto += datos
            while (corte := resto.find(b"\xff\xd9")) >= 0:
                yield resto[:corte + 2]
                resto = resto[corte + 2:]
    finally:
        p.kill()
        p.stdout.close()
        p.wait()


def cuadros_en_loop(video, inicio=0, fin=None, calidad=7, velocidad=1.0,
                    encuadre=(0.5, 0.5, 1.0)):
    """Entrega los JPEG del tramo [inicio, fin] una y otra vez, sin fin."""
    guardados, peso = [], 0
    while True:
        hubo = False
        with closing(_una_pasada(video, inicio, fin, calidad, velocidad,
                                 encuadre)) as pasada:
            for jpg in pasada:
                hubo = True
                if guardados is not None:
                    guardados.append(jpg)
                    peso += len(jpg)
                    if peso > MEMORIA_LOOP:
                        guardados = None
                yield jpg
        if not hubo:
            raise ErrorVideo("no se pudo leer el video")
        while guardados:
            yield from guardados


class Ritmo:
    """Mantiene la velocidad; toca() es False si hay que saltarse el cuadro."""

    def __init__(self):
        self.proximo = time.perf_counter()

    def toca(self):
        espera = self.proximo - time.perf_counter()
        if espera < -1:  # pausa larga: no intentar recuperarla
            self.proximo = time.perf_counter()
            espera = 0
        self.proximo += 1 / FPS
        if espera < -1 / FPS:
            return False
        if espera > 0:
            time.sleep(espera)
        return True


def entera(linea):
    """El USB de la placa pierde a veces un trozo; la suma lo delata."""
    datos, _, suma = linea.partition(b" suma=")
    return suma.isdigit() and int(suma) == sum(datos)


class Enlace:
    """Conexion con la placa. `al_estado` recibe cada estado como diccionario."""

    def __init__(self, al_estado=None):
        self.s = abrir()
        self.al_estado = al_estado
        self.aviso = threading.Condition()
        self.escritura = threading.Lock()
        # numeracion distinta en cada conexion, para ignorar confirmaciones viejas
        self.enviado = self.confirmado = int(time.time() * 100) & 0x3FFFFFFF
        self.ultima_k = time.monotonic()
        self.viva = True
        self.proxima_hora = self.proximo_estado = 0
        threading.Thread(target=self._leer, daemon=True).start()

    def _leer(self):
        # Por bloques: byte a byte (readline) se atasca si la interfaz esta ocupada
        resto = b""
        try:
            while self.viva:
                resto += self.s.read(self.s.in_waiting or 1)
                *lineas, resto = resto.split(b"\n")
                for linea in lineas:
                    self._recibir(linea.strip())
        except (serial.SerialException, OSError, TypeError, AttributeError):
            self.viva = False

    def _recibir(self, linea):
        if linea.startswith(b"K ") and linea[2:].isdigit():
            n = int(linea[2:])
            with self.aviso:
                self.ultima_k = time.monotonic()
                if self.confirmado < n <= self.enviado:
                    self.confirmado = n
                    self.aviso.notify()
        elif linea.startswith(b"ESTADO") and self.al_estado and entera(linea):
            pares = linea.decode(errors="replace").split()[1:]
            self.al_estado(dict(p.split("=", 1) for p in pares if "=" in p))

    def linea(self, texto):
        with self.escritura:
            self.s.write(f"\n{texto}\n".encode())

    def mantener(self):
        """Llamar a menudo: pone la hora cada minuto y pide el estado."""
        if not self.viva:
            raise serial.SerialException("se perdio la conexion")
        ahora = time.monotonic()
        if ahora >= self.proxima_hora:
            self.linea(orden_hora())
            self.proxima_hora = ahora + 60
        if self.al_estado and ahora >= self.proximo_estado:
            self.linea("S")
            self.proximo_estado = ahora + 1

    def cuadro(self, jpg):
        with self.aviso:
            while not self.aviso.wait_for(
                    lambda: self.enviado - self.confirmado < SIN_CONFIRMAR, 0.5):
                # La placa repite su ultima confirmacion: si se la oye, los cuadros
                # se perdieron por el camino y basta con seguir.
                callada = time.monotonic() - self.ultima_k
                if callada < 0.3:
                    self.confirmado = self.enviado
                elif callada > 2:
                    raise serial.SerialException("la placa dejo de confirmar cuadros")
            self.enviado += 1
        with self.escritura:
            self.s.write(b"\xa5\x5a" + struct.pack("<II", self.enviado, len(jpg)) + jpg)

    def cerrar(self):
        self.viva = False
        try:
            self.s.close()
        except (serial.SerialException, OSError):
            pass


def simple(accion):
    with closing(abrir()) as s:
        orden = {"hora": orden_hora(), "ver-video": "V", "ver-hora": "H",
                 "estado": "S", "gestos": "L"}[accion]
        s.write(f"\n{orden}\n".encode())
        if accion in ("hora", "estado", "gestos"):
            fin = time.time() + 3
            while time.time() < fin:
                linea = s.readline().decode(errors="replace").strip()
                if linea.startswith(("OK", "ESTADO", "GESTOS")):
                    print(linea)
                    return
            sys.exit("La placa no respondio")
        s.flush()
        time.sleep(0.2)


def transmitir(video, inicio, fin, calidad, segundos):
    enlace, enviados, saltados, grandes = None, 0, 0, 0
    t0, ritmo = time.perf_counter(), Ritmo()
    try:
        with closing(cuadros_en_loop(video, inicio, fin, calidad)) as cuadros:
            for jpg in cuadros:
                if segundos and time.perf_counter() - t0 >= segundos:
                    break
                if not ritmo.toca():
                    saltados += 1
                    continue
                if len(jpg) > MAX_CUADRO:
                    grandes += 1
                    continue
                try:
                    if enlace is None:
                        enlace = Enlace()
                        print("Conectado; transmitiendo", flush=True)
                    enlace.mantener()
                    enlace.cuadro(jpg)
                    enviados += 1
                except (serial.SerialException, OSError) as e:
                    print(f"Sin conexion ({e}); reintento", flush=True)
                    if enlace:
                        enlace.cerrar()
                    enlace = None
                    time.sleep(2)
    except KeyboardInterrupt:
        pass
    except ErrorVideo as e:
        sys.exit(f"Error: {e}")
    finally:
        if enlace:
            enlace.cerrar()
    t = time.perf_counter() - t0
    print(f"{enviados} cuadros en {t:.1f}s = {enviados / t:.1f} fps, "
          f"saltados {saltados}, demasiado grandes {grandes}")


def main():
    a = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("accion", choices=["transmitir", "hora", "ver-video",
                                      "ver-hora", "estado", "gestos"])
    a.add_argument("video", nargs="?")
    a.add_argument("--inicio", type=float, default=0, help="segundo inicial del loop")
    a.add_argument("--fin", type=float, help="segundo final del loop")
    a.add_argument("--calidad", type=int, default=7, help="2 mejor, 15 peor")
    a.add_argument("--segundos", type=float, default=0, help="0 = sin fin")
    o = a.parse_args()
    if o.accion == "transmitir":
        if not o.video:
            a.error("falta el video")
        transmitir(o.video, o.inicio, o.fin, o.calidad, o.segundos)
    else:
        try:
            simple(o.accion)
        except serial.SerialException as e:
            sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
