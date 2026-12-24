# ESP32 Orb

[English](README.md) · **Español**

Visor USB de videos y relojes para la Spotpear ESP32-S3 1.28 BOX.

La PC transmite un video en loop por USB a la pantalla redonda. Si no hay
señal durante 1,5 s, la placa reproduce el loop guardado en su memoria.
Un doble toque (o el botón BOOT) alterna entre el video y la hora. Deslizar a la
izquierda pasa al video siguiente; a la derecha, al anterior.

## Instalar

Hace falta Windows, Python 3.11 o posterior y `ffmpeg` en el PATH. Desde esta carpeta:

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Graba la placa (más abajo) y crea los accesos del escritorio y del inicio de Windows:

```powershell
.\.venv\Scripts\python.exe herramientas\app.pyw --instalar
```

## Programa

Se abre desde el escritorio y arranca oculto con Windows.

- **Icono junto al reloj:** un clic abre el panel rápido; doble clic, la ventana.
- **Ventana:** añade videos, GIF o imágenes (también arrastrando) y elige cuál se ve.
  Clic derecho para quitar uno.
- **Editar video** (o doble clic en la galería): abre el editor. Cada video guarda lo suyo.
  - *Tramo:* arrastra los dos tiradores azules. La rueda amplía la línea de tiempo y la
    fila de abajo muestra los cuadros uno a uno. Teclas: espacio reproduce, ← → un cuadro
    (con Mayús, diez), I empieza aquí, O termina aquí.
  - *Encuadre:* lo claro es lo que se verá. Arrastra el círculo, o su borde para el zoom.
  - *Velocidad:* de 0,25× a 4×.
  - *Desenfoque:* añade rectángulos con desenfoque gaussiano, muévelos y estíralos sobre
    el video. Cada uno tiene intensidad, borde suave y esquinas. Supr elimina el elegido.
    Se quedan fijos durante todo el loop; no siguen a lo que se mueve.
- **En mi pantalla:** la fila de arriba son los videos que se recorren deslizando. Pulsa
  el + de una miniatura para llevarla ahí (✓ para quitarla) y arrastra para ordenar.
- **Relojes:** la otra pestaña es la galería de relojes. Se crean desde una plantilla y se
  editan con doble clic: fondo (color, o una imagen o video de la galería con sus propios
  recortes), hora, fecha, texto, agujas, marcas y anillo, cada uno con su letra, color,
  tamaño y posición. Con la hora en pantalla, deslizar cambia de reloj. Los dibuja la PC;
  sin ella, la placa muestra su reloj sencillo.
- **Brillo:** el de la pantalla, en la ventana y en el panel rápido.
- **Video / Reloj:** marca lo que se ve ahora; un clic lo cambia.
- **Cambiar con doble toque:** si está activado, el doble toque alterna entre los dos. Si
  no, la pantalla se queda en el que esté marcado. Se recuerda al reiniciar.
- **Ajustes de gestos:** si se desliza a los lados o de arriba abajo, cuánto
  hay que mover el dedo y cuánto puede tardar el segundo toque. Muestra lo que la placa detecta mientras pruebas.
- **Idioma:** español o inglés, arriba a la derecha.
- Cerrar la ventana solo la oculta. Para salir: clic derecho en el icono > Salir.
- La lista se guarda en `datos/`. Los videos no se copian: si mueves uno, añádelo otra vez.

Si mueves esta carpeta, vuelve a crear los accesos con `--instalar`.

## Por línea de órdenes

El USB solo admite un programa a la vez: sal antes de ESP32 Orb (también para
grabar el firmware).

```powershell
.\.venv\Scripts\python.exe herramientas\placa.py transmitir "C:\ruta\video.mp4" --inicio 2 --fin 8
```

Otras órdenes: `hora`, `ver-video`, `ver-hora`, `estado` y `gestos` (los últimos 32 que vio la
placa: D deslizar, T toque, 2 doble toque, R rebote ignorado). Los fallos de la app quedan en
`datos/errores.log`.

## Cambiar el loop de reserva

Borra `firmware\data\prueba.mjpeg`, convierte tu video y graba. Caben unos 12 MB.

```powershell
.\herramientas\convertir-video.ps1 "C:\ruta\video.mp4" firmware\data\loop.mjpeg
```

```powershell
.\.venv\Scripts\pio.exe run -d firmware -t uploadfs
```

## Compilar y grabar el firmware

Esto reemplaza el firmware original. Si quieres poder volver a él, guarda antes una copia de
la flash con [esptool](https://github.com/espressif/esptool), y no la compartas: puede
contener la clave de tu WiFi.

```powershell
.\.venv\Scripts\pio.exe run -d firmware -t upload
```

## Notas

- microSD (opcional, sin probar): si al arrancar hay archivos `.mjpeg` en la raíz,
  se usan como loop de reserva en lugar de los internos. Pines: CLK 17, CMD 18, D0 21, CS 13.
- Medido por USB: 25 fps con video sencillo; 20-23 fps con uno muy cargado de ruido.
- No usar el controlador `usb_serial_jtag` de IDF 4.4: aquí dejaba de enviar tras el
  arranque. Se usa `HWCDC`.

## Licencia

[MIT](LICENSE) © 2026 Jim Segovia
