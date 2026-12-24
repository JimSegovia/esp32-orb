"""Idioma de la interfaz. Los textos se escriben en espanol y aqui estan en ingles.

tr("Guardar") da el texto en el idioma elegido; tr("{n} cuadros", n=3) lo rellena.
"""
IDIOMAS = {"es": "Español", "en": "English"}
actual = "es"

DIAS = {
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
MESES = {
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
           "septiembre", "octubre", "noviembre", "diciembre"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
}

EN = {
    # ventana principal, panel y bandeja
    "Video anterior": "Previous",
    "Video siguiente": "Next",
    "Brillo": "Brightness",
    "Brillo de la pantalla": "Screen brightness",
    "Reloj": "Clock",
    "Cambiar con doble toque": "Switch with a double tap",
    "Activado: doble toque para ir al video": "On: double tap to go to the video",
    "Activado: doble toque para ir al reloj": "On: double tap to go to the clock",
    "Desactivado: siempre se ve el video": "Off: always shows the video",
    "Desactivado: siempre se ve el reloj": "Off: always shows the clock",
    "Editar": "Edit",
    "Editar video": "Edit video",
    "Editar reloj": "Edit clock",
    "Pausar": "Pause",
    "Reanudar": "Resume",
    "Iniciar con Windows": "Start with Windows",
    "Ajustes de gestos": "Gesture settings",
    "Idioma": "Language",
    "Pulsa + en un video de la galería para llevarlo aquí.":
        "Press + on a video in the gallery to bring it here.",
    "Galería": "Gallery",
    "Añadir": "Add",
    "Arrastra aquí tus videos, GIF o imágenes,\no usa «Añadir».":
        "Drop your videos, GIFs or images here,\nor use “Add”.",
    "En mi pantalla": "On my screen",
    "Desliza en la pantalla para cambiar. Arrastra para ordenar.":
        "Swipe on the screen to switch. Drag to reorder.",
    "Nuevo reloj": "New clock",
    "Mis relojes": "My clocks",
    "Clic para verlo, doble clic para editarlo. Con la hora en pantalla, desliza "
    "para cambiar.":
        "Click to show it, double-click to edit it. While a clock is showing, swipe "
        "to switch.",
    "Videos e imágenes": "Videos and images",
    "Relojes": "Clocks",
    "Ver en la pantalla": "Show on the screen",
    "Duplicar": "Duplicate",
    "Eliminar": "Delete",
    "Reproducir": "Play",
    "Quitar de mi pantalla": "Remove from my screen",
    "Llevar a mi pantalla": "Add to my screen",
    "Abrir ubicación": "Open file location",
    "Quitar de la galería": "Remove from the gallery",
    "Abrir": "Open",
    "Salir": "Quit",
    "Añadir videos o imágenes": "Add videos or images",
    "Sigo funcionando aquí, junto al reloj.": "Still running here, next to the clock.",
    "No se pudo cambiar el inicio con Windows.": "Could not change the Windows startup.",
    "Ningún video elegido": "No video selected",
    "Reloj en pantalla": "Showing the clock",
    "Loop interno de la pantalla": "Playing the built-in loop",
    "Video en pantalla · {fps:.0f} fps": "Showing the video · {fps:.0f} fps",
    "Conectada": "Connected",
    "Buscando la pantalla": "Looking for the screen",
    "USB ocupado por otro programa": "USB is in use by another program",
    "velocidad {v:g}×": "speed {v:g}×",
    "{n} desenfoque": "{n} blur",
    "{n} desenfoques": "{n} blurs",
    "Sin recortes": "No edits",
    "no encuentro el archivo": "file not found",
    "no encuentro ffmpeg": "ffmpeg not found",
    "no se pudo leer el video": "could not read the video",
    # gestos
    "Prueba un gesto en la pantalla.": "Try a gesture on the screen.",
    "Dirección para cambiar": "Swipe direction",
    "↔  A los lados": "↔  Sideways",
    "↕  Arriba y abajo": "↕  Up and down",
    "Sensibilidad al deslizar": "Swipe sensitivity",
    "Tiempo para el doble toque": "Double-tap time",
    "Último gesto detectado": "Last gesture detected",
    "Valores normales": "Defaults",
    "Listo": "Done",
    "Hacia arriba, el siguiente; hacia abajo, el anterior": "Up for next, down for previous",
    "A la izquierda, el siguiente; a la derecha, el anterior":
        "Left for next, right for previous",
    "Basta con mover el dedo {mm:.1f} mm": "Moving your finger {mm:.1f} mm is enough",
    "El segundo toque puede tardar hasta {s:.2f} s":
        "The second tap can take up to {s:.2f} s",
    "la izquierda": "left",
    "la derecha": "right",
    "arriba": "up",
    "abajo": "down",
    "Doble toque": "Double tap",
    "Deslizar hacia {hacia} ({mm})": "Swipe {hacia} ({mm})",
    "Un toque (se movió {mm})": "Single tap (moved {mm})",
    "No reconocido: {mm} hacia {hacia} en {s:.1f} s":
        "Not recognized: {mm} {hacia} in {s:.1f} s",
    # editores
    "¿Guardar los cambios?": "Save your changes?",
    "Cancelar": "Cancel",
    "Guardar": "Save",
    "Supr": "Del",
    "Cargando el video…": "Loading the video…",
    "Este archivo se repite completo": "This file loops as a whole",
    "Inicio": "Start",
    "Final": "End",
    "Llenar": "Fill",
    "Ver completo": "Fit",
    "El círculo llena el lado corto del video": "The circle fills the video's short side",
    "Cabe el video entero, con bordes negros": "The whole video fits, with black borders",
    "Arrastra el círculo para moverlo y su borde o la rueda para el zoom.":
        "Drag the circle to move it; drag its edge or use the wheel to zoom.",
    "Velocidad": "Speed",
    "1,5": "1.5",
    "1,5×": "1.5×",
    "Desenfoque": "Blur",
    "Añadir rectángulo": "Add rectangle",
    "Intensidad": "Strength",
    "Borde suave": "Soft edge",
    "Esquinas redondas": "Rounded corners",
    "Eliminar rectángulo": "Delete rectangle",
    "Haz clic en un rectángulo para ajustarlo.": "Click a rectangle to adjust it.",
    "Pausa": "Pause",
    "Espacio": "Space",
    "Cuadro anterior (←)": "Previous frame (←)",
    "Cuadro siguiente (→)": "Next frame (→)",
    "Empieza aquí": "Start here",
    "Termina aquí": "End here",
    "Tecla I": "I key",
    "Tecla O": "O key",
    "Alejar": "Zoom out",
    "Ampliar": "Zoom in",
    "Ampliar tramo": "Zoom to loop",
    "Ver todo": "View all",
    "Usar todo": "Use all",
    "El loop es el video entero": "Loop the whole video",
    "Editar · {nombre}": "Edit · {nombre}",
    "Cada vuelta dura {s:.2f} s": "Each loop lasts {s:.2f} s",
    "Loop: {t1} – {t2}  ·  cuadros {a} a {b} ({n})  ·  rueda del ratón: ampliar  ·  "
    "Mayús + rueda: desplazar":
        "Loop: {t1} – {t2}  ·  frames {a} to {b} ({n})  ·  mouse wheel: zoom  ·  "
        "Shift + wheel: scroll",
    "{t}  ·  cuadro {n} de {total}": "{t}  ·  frame {n} of {total}",
    # editor de relojes
    "Editar reloj · {nombre}": "Edit clock · {nombre}",
    "Nombre": "Name",
    "Nombre del reloj": "Clock name",
    "Fondo": "Background",
    "Añadir imagen o video": "Add image or video",
    "Color cuando no hay imagen": "Color when there is no image",
    "Oscurecer el fondo": "Darken background",
    "Elementos": "Elements",
    "Haz clic en un elemento para cambiarlo. Arrástralo para moverlo y usa sus "
    "esquinas para el tamaño.":
        "Click an element to change it. Drag it to move it and use its corners to "
        "resize it.",
    "Nada": "None",
    "Solo color": "Color only",
    "Texto": "Text",
    "Formato": "Format",
    "Letra": "Font",
    "Negrita": "Bold",
    "Sombra": "Shadow",
    "Segundero": "Second hand",
    "Color del segundero": "Second hand color",
    "Tamaño": "Size",
    "Grosor": "Thickness",
    "Opacidad": "Opacity",
    "Traer al frente": "Bring to front",
    # elementos, formatos y plantillas
    "Hora": "Time",
    "Fecha": "Date",
    "Agujas": "Hands",
    "Marcas y números": "Marks and numbers",
    "Anillo de avance": "Progress ring",
    "Hola": "Hello",
    "24 h con segundos": "24 h with seconds",
    "12 h con a. m. / p. m.": "12 h with AM / PM",
    "Solo horas": "Hours only",
    "Solo horas (12 h)": "Hours only (12 h)",
    "Solo minutos": "Minutes only",
    "Solo segundos": "Seconds only",
    "Solo AM / PM": "AM / PM only",
    "24 dic 2026": "Dec 24, 2026",
    "24 de diciembre": "December 24",
    "24/12/2026": "24/12/2026 (day first)",
    "jueves": "Thursday",
    "JUEVES": "THURSDAY",
    "JUE 24": "THU 24",
    "jueves 24": "Thursday 24",
    "Solo día (24)": "Day only (24)",
    "Solo mes": "Month only",
    "60 rayas": "60 ticks",
    "12 rayas": "12 ticks",
    "Puntos": "Dots",
    "Números": "Numbers",
    "Segundos": "Seconds",
    "Minutos": "Minutes",
    "Horas": "Hours",
    "Clásico": "Classic",
    "Gigante": "Giant",
    "Elegante": "Elegant",
    "Minimalista": "Minimalist",
    "En blanco": "Blank",
    "Mi reloj": "My clock",
}


def tr(texto, **datos):
    if actual == "en":
        texto = EN.get(texto, texto)
    return texto.format(**datos) if datos else texto


def poner(codigo):
    global actual
    actual = codigo


def dia(t):
    return DIAS[actual][t.weekday()]


def mes(t):
    return MESES[actual][t.month - 1]
