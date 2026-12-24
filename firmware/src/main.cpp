// Video + reloj para la Spotpear ESP32-S3 1.28 BOX.
// El video llega en vivo por USB; sin senal se reproduce el loop guardado.
// Doble toque (o boton BOOT): alterna entre video y hora.
// Deslizar a la izquierda (o hacia arriba, segun el ajuste): video siguiente; al
// reves, el anterior. En vivo lo cambia la PC, que se entera por el contador `pos` del estado.
// Videos: *.mjpeg de 240x240 a 25 fps en la raiz de la microSD; si no hay
// ninguno, se usan los de la memoria interna.
//
// Ordenes por USB, una por linea:
//   T <segundos>  hora local (segundos desde 1970, ya con zona horaria)
//   V / H         mostrar video / hora
//   S             estado
//   G <px> <ms> <eje>  gestos: recorrido minimo para deslizar, tiempo maximo
//                 entre los dos toques de un doble toque y direccion en que se
//                 desliza (0 horizontal, 1 vertical)
//   I <0|1>       idioma: 0 espanol, 1 ingles; se recuerda al apagar
//   L             ultimos gestos: que:dx,dy,ms,pausa previa
//   B <1-255>     brillo
//   X <dx> <dy> <ms>  simula un gesto, para pruebas
//   R <0|1>       1: en modo hora se muestra lo que envia la PC, que dibuja el
//                 reloj; el interno queda para cuando no hay senal
// Cuadro en vivo: A5 5A, numero y tamano (uint32 LE) y un JPEG de hasta 28 KB.
// La placa contesta "K <numero>" al mostrarlo y lo repite por si se pierde. La
// PC no debe tener mas de 2 sin confirmar, porque el USB descarta datos si se
// llena el buffer de recepcion.
#include <Arduino.h>
#include <FS.h>
#include <JPEGDEC.h>
#include <LittleFS.h>
#include <Preferences.h>
#include <SD_MMC.h>
#include <Wire.h>
#include <HWCDC.h>
#include <sys/time.h>
#include <time.h>
#include <algorithm>
#include <vector>
#include "pantalla.h"

constexpr int SD_CLK = 17, SD_CMD = 18, SD_D0 = 21, SD_CS = 13;
constexpr int TP_SDA = 11, TP_SCL = 7, TP_RST = 6, TP_INT = 12;
constexpr int PIN_BOOT = 0, PIN_AMPLIFICADOR = 46, PIN_ENERGIA = 3;
constexpr uint8_t TP_DIR = 0x15;
constexpr uint32_t US_POR_CUADRO = 1000000 / 25;
constexpr size_t MAX_CUADRO = 128 * 1024, TAM_LECTURA = 16 * 1024;
constexpr int PIXELES_DMA = 4096;
constexpr size_t MAX_VIVO = 28 * 1024, BUFER_USB = 64 * 1024;
constexpr uint32_t SIN_SENAL_MS = 1500;

Pantalla tft;
LGFX_Sprite reloj(&tft);
JPEGDEC jpeg;

fs::FS *disco = nullptr;
const char *origen = "ninguno";
std::vector<String> videos;
size_t videoActual = 0;
File archivo;

uint8_t *cuadro, *lectura;
size_t lecturaLen = 0, lecturaPos = 0;
uint16_t *bufDma[2];
int turnoDma = 0;

bool relojPC = false, ingles = false;
Preferences memoria;
bool modoVideo = true, redibujar = true, horaLista = false, tactilOk = false;
volatile uint32_t toques = 0;
volatile int32_t deslices = 0;  // siguientes menos anteriores
volatile int gestoDx = 0, gestoDy = 0, gestoMs = 0;
volatile char gestoQue = '-';
volatile uint32_t gestos = 0;
uint32_t gestosVistos = 0;
volatile int minDeslizar = 22, maxDoble = 550;
volatile bool deslizarVertical = false;

struct Gesto {
  char que;  // D deslizar, T toque, 2 doble toque, R rebote, ? otra cosa
  int16_t dx, dy;
  uint16_t ms, pausa;
};
constexpr int N_GESTOS = 32;
Gesto historial[N_GESTOS];  // para averiguar que paso cuando un gesto falla
int32_t deslicesVistos = 0, posicion = 0;
uint32_t toquesVistos = 0, cuadros = 0, errores = 0, trabajoUs = 0;
uint32_t fpsCuadros = 0, fpsInicio = 0;
float fps = 0;

struct CuadroVivo {
  uint8_t *datos;
  size_t n;
  uint32_t numero;
};
CuadroVivo vivos[2];
QueueHandle_t vivosLibres, vivosListos, ordenes;
uint32_t ultimoVivo = 0;
bool enVivo = false;
volatile uint32_t vivosRotos = 0;

// ---------- Tactil y boton ----------
bool leerTactil(int &x, int &y) {
  uint8_t d[5];  // dedos, X alta, X baja, Y alta, Y baja
  Wire.beginTransmission(TP_DIR);
  Wire.write(0x02);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)TP_DIR, 5) != 5) return false;
  for (auto &b : d) b = Wire.read();
  if (d[0] == 0xFF || (d[0] & 0x0F) == 0) return false;
  x = (d[1] & 0x0F) << 8 | d[2];
  y = (d[3] & 0x0F) << 8 | d[4];
  return true;
}

// Al levantar el dedo decide que gesto fue.
char clasificar(int dx, int dy, uint32_t ms, uint32_t pausa) {
  static uint32_t toqueAnterior = 0;
  static char anterior = 0;
  int limite = minDeslizar;
  int largo = deslizarVertical ? dy : dx, ancho = deslizarVertical ? dx : dy;
  bool esperaSegundo = toqueAnterior && millis() - toqueAnterior < (uint32_t)maxDoble;
  bool quieto = abs(dx) < 25 && abs(dy) < 25 && ms < 400;

  // El tactil rebota: tras soltar puede ver otro toque brevisimo. Contarlo
  // convertiria un toque en doble y desordenaria los siguientes.
  if (quieto && (ms < 8 || pausa < 35 ||
                 (pausa < 120 && (anterior == 'D' || anterior == '2'))))
    return 'R';

  // El segundo toque de un doble suele arrastrarse un poco: no es deslizar.
  bool segundo = quieto && esperaSegundo && pausa < 300;
  if (!segundo && abs(largo) >= limite && abs(largo) > abs(ancho) && ms < 1200) {
    deslices = deslices + (largo < 0 ? 1 : -1);
    toqueAnterior = 0;
    return anterior = 'D';
  }
  if (!quieto) {
    toqueAnterior = 0;
    return anterior = '?';
  }
  if (esperaSegundo) {
    toques = toques + 1;
    toqueAnterior = 0;
    return anterior = '2';
  }
  toqueAnterior = millis();
  return anterior = 'T';
}

void terminarGesto(int dx, int dy, uint32_t ms) {
  static uint32_t finAnterior = 0;
  uint32_t ahora = millis(), pausa = ahora - ms - finAnterior;
  finAnterior = ahora;
  char que = clasificar(dx, dy, ms, pausa);
  historial[gestos % N_GESTOS] = {que, (int16_t)dx, (int16_t)dy, (uint16_t)ms,
                                  (uint16_t)std::min<uint32_t>(pausa, 65535)};
  gestoDx = dx;
  gestoDy = dy;
  gestoMs = ms;
  gestoQue = que;
  gestos = gestos + 1;  // al final: loop() avisa a la PC cuando cambia
}

void tareaEntrada(void *) {
  bool dedo = false, botonAntes = false;
  int x = 0, y = 0, x0 = 0, y0 = 0;
  uint32_t inicio = 0, ultimo = 0, botonMs = 0;
  for (;;) {
    bool boton = digitalRead(PIN_BOOT) == LOW;
    if (boton && !botonAntes && millis() - botonMs > 250) toques = toques + 1;
    if (boton) botonMs = millis();
    botonAntes = boton;

    if (tactilOk && leerTactil(x, y)) {
      if (!dedo) {
        dedo = true;
        x0 = x;
        y0 = y;
        inicio = millis();
      }
      ultimo = millis();
    } else if (dedo && millis() - ultimo >= 20) {
      // Una lectura fallida no es soltar, pero esperar mas juntaria en uno los
      // dos toques de un doble toque rapido.
      dedo = false;
      terminarGesto(x - x0, y - y0, ultimo - inicio);
    }
    vTaskDelay(pdMS_TO_TICKS(5));
  }
}

void iniciarTactil() {
  pinMode(TP_INT, INPUT_PULLUP);
  pinMode(TP_RST, OUTPUT);
  digitalWrite(TP_RST, LOW);
  delay(10);
  digitalWrite(TP_RST, HIGH);
  delay(60);
  Wire.begin(TP_SDA, TP_SCL, 400000);
  Wire.setTimeOut(20);
  Wire.beginTransmission(TP_DIR);
  tactilOk = Wire.endTransmission() == 0;
  if (tactilOk) {  // que no se duerma solo
    Wire.beginTransmission(TP_DIR);
    Wire.write(0xFE);
    Wire.write(0x01);
    Wire.endTransmission();
  }
}

// ---------- Video ----------
bool buscarVideos(fs::FS &fs, const char *nombre) {
  videos.clear();
  File raiz = fs.open("/");
  if (!raiz) return false;
  for (File f = raiz.openNextFile(); f; f = raiz.openNextFile()) {
    String n = f.name(), min = n;
    min.toLowerCase();
    if (!f.isDirectory() && !n.startsWith(".") && min.endsWith(".mjpeg"))
      videos.push_back("/" + n);
  }
  if (videos.empty()) return false;
  std::sort(videos.begin(), videos.end());
  disco = &fs;
  origen = nombre;
  return true;
}

void iniciarVideos() {
  pinMode(SD_CS, INPUT_PULLUP);
  SD_MMC.setPins(SD_CLK, SD_CMD, SD_D0);
  if (SD_MMC.begin("/sd", true) && buscarVideos(SD_MMC, "microSD")) return;
  if (LittleFS.begin(false, "/interna", 5, "videos"))
    buscarVideos(LittleFS, "interna");
}

int leerByte() {
  if (lecturaPos >= lecturaLen) {
    lecturaLen = archivo.read(lectura, TAM_LECTURA);
    lecturaPos = 0;
    if (lecturaLen == 0 || lecturaLen > TAM_LECTURA) {
      lecturaLen = 0;
      return -1;
    }
  }
  return lectura[lecturaPos++];
}

// Copia el siguiente JPEG (FFD8 ... FFD9) a `cuadro`. 0 = fin del archivo.
size_t siguienteCuadro() {
  int previo = 0, c;
  while ((c = leerByte()) >= 0) {
    if (previo == 0xFF && c == 0xD8) break;
    previo = c;
  }
  if (c < 0) return 0;
  cuadro[0] = 0xFF;
  cuadro[1] = 0xD8;
  size_t n = 2;
  previo = 0;
  while ((c = leerByte()) >= 0) {
    if (n < MAX_CUADRO) cuadro[n++] = c;
    if (previo == 0xFF && c == 0xD9) return n;
    previo = c;
  }
  return 0;
}

int dibujarBloque(JPEGDRAW *d) {
  int total = d->iWidth * d->iHeight;
  if (total > PIXELES_DMA) return 0;
  uint16_t *b = bufDma[turnoDma];
  turnoDma ^= 1;
  memcpy(b, d->pPixels, total * 2);
  tft.pushImageDMA(d->x, d->y, d->iWidth, d->iHeight, (lgfx::swap565_t *)b);
  return 1;
}

bool mostrarJpeg(uint8_t *datos, size_t n) {
  uint32_t t0 = micros();
  bool ok = false;
  if (jpeg.openRAM(datos, n, dibujarBloque)) {
    int w = jpeg.getWidth(), h = jpeg.getHeight();
    if (w <= 240 && h <= 240) {
      jpeg.setPixelType(RGB565_BIG_ENDIAN);
      tft.startWrite();
      ok = jpeg.decode((240 - w) / 2, (240 - h) / 2, 0);
      tft.waitDMA();
      tft.endWrite();
    }
    jpeg.close();
  }
  if (ok) cuadros++, fpsCuadros++;
  else errores++;
  trabajoUs = micros() - t0;
  if (millis() - fpsInicio >= 2000) {
    fps = fpsCuadros * 1000.0f / (millis() - fpsInicio);
    fpsCuadros = 0;
    fpsInicio = millis();
  }
  return ok;
}

bool abrirVideo() {
  if (archivo) archivo.close();
  lecturaLen = lecturaPos = 0;
  archivo = disco->open(videos[videoActual]);
  return (bool)archivo;
}

void mensaje(const char *a, const char *b) {
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_WHITE);
  tft.setTextDatum(middle_center);
  tft.drawString(a, 120, 108, &fonts::FreeSansBold9pt7b);
  tft.drawString(b, 120, 134, &fonts::FreeSans9pt7b);
}

void pasoVideo() {
  static uint32_t proximo = 0;
  if (videos.empty()) {
    if (redibujar) ingles ? mensaje("No videos", "Copy a .mjpeg file")
                          : mensaje("Sin videos", "Copia un .mjpeg");
    redibujar = false;
    delay(20);
    return;
  }
  if (redibujar) {
    tft.fillScreen(TFT_BLACK);
    redibujar = false;
    proximo = micros();
    fpsCuadros = 0;
    fpsInicio = millis();
  }
  if (!archivo && !abrirVideo()) {
    errores++;
    videoActual = (videoActual + 1) % videos.size();
    delay(100);
    return;
  }

  size_t n = siguienteCuadro();
  if (n == 0) {  // fin: siguiente video, o el mismo si solo hay uno
    videoActual = (videoActual + 1) % videos.size();
    static uint32_t cuadrosAntes = UINT32_MAX;
    if (cuadrosAntes == cuadros) delay(100);  // archivo sin cuadros validos
    cuadrosAntes = cuadros;
    if (!abrirVideo()) errores++;
    return;
  }
  mostrarJpeg(cuadro, n);

  proximo += US_POR_CUADRO;
  int32_t falta = proximo - micros();
  if (falta > 0) {
    delay(falta / 1000);
    delayMicroseconds(falta % 1000);
  } else if (falta < -200000) {
    proximo = micros();
  }
}

// ---------- Reloj ----------
void pasoReloj() {
  static time_t dibujado = -1;
  time_t ahora = time(nullptr);
  if (!redibujar && ahora == dibujado) {
    delay(10);
    return;
  }
  redibujar = false;
  dibujado = ahora;

  static const char *DIAS[2][7] = {
      {"domingo", "lunes", "martes", "miercoles", "jueves", "viernes", "sabado"},
      {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"}};
  static const char *MESES[2][12] = {
      {"ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov",
       "dic"},
      {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
       "Dec"}};
  tm t;
  gmtime_r(&ahora, &t);  // la PC ya envia la hora local
  char hora[8] = "--:--", fecha[24];
  strcpy(fecha, ingles ? "Connect the PC" : "Conecta la PC");
  if (horaLista) {
    snprintf(hora, sizeof hora, "%02d:%02d", t.tm_hour, t.tm_min);
    const char *mes = MESES[ingles][t.tm_mon];
    if (ingles)
      snprintf(fecha, sizeof fecha, "%s %d, %d", mes, t.tm_mday, t.tm_year + 1900);
    else
      snprintf(fecha, sizeof fecha, "%d %s %d", t.tm_mday, mes, t.tm_year + 1900);
  }
  const uint32_t acento = 0x33C7FFU;
  reloj.fillScreen(TFT_BLACK);
  reloj.fillArc(120, 120, 117, 112, 0, 360, (uint32_t)0x1B2530U);
  if (horaLista && t.tm_sec > 0)
    reloj.fillArc(120, 120, 117, 112, 270, 270 + t.tm_sec * 6, acento);
  reloj.setTextDatum(middle_center);
  reloj.setTextColor(TFT_WHITE);
  reloj.drawString(hora, 120, 116, &fonts::Font7);
  reloj.setTextColor(acento);
  if (horaLista) reloj.drawString(DIAS[ingles][t.tm_wday], 120, 66, &fonts::FreeSans12pt7b);
  reloj.setTextColor((uint32_t)0xB8C4D0U);
  reloj.drawString(fecha, 120, 168, &fonts::FreeSans9pt7b);
  reloj.pushSprite(0, 0);
}

// ---------- Gestos ----------
void saltarVideo(int32_t d) {
  posicion += d;
  if (enVivo || videos.size() < 2) return;
  int32_t n = videos.size();
  videoActual = ((int32_t)videoActual + d % n + n) % n;
  if (archivo) archivo.close();
}

// ---------- USB ----------
void ponerModo(bool video) {
  if (video == modoVideo) return;
  modoVideo = video;
  redibujar = true;
}

void responder(const char *texto) {
  USBSerial.write((const uint8_t *)texto, strlen(texto));
}

void estado() {
  char b[360];
  snprintf(b, sizeof b,
           "ESTADO modo=%s origen=%s videos=%u fps=%.1f trabajo_ms=%.1f "
           "cuadros=%lu errores=%lu rotos=%lu tactil=%s toques=%lu sd=%s "
           "hora=%s psram=%u pos=%ld gesto=%d,%d,%d que=%c gestos=%lu",
           modoVideo ? "video" : "hora", enVivo ? "usb" : origen,
           (unsigned)videos.size(), fps, trabajoUs / 1000.0f,
           (unsigned long)cuadros, (unsigned long)errores,
           (unsigned long)vivosRotos, tactilOk ? "si" : "no",
           (unsigned long)toques, SD_MMC.cardType() == CARD_NONE ? "no" : "si",
           horaLista ? "si" : "no", (unsigned)ESP.getPsramSize(),
           (long)posicion, gestoDx, gestoDy, gestoMs, gestoQue,
           (unsigned long)gestos);
  // El USB pierde a veces un trozo: la PC descarta la linea si no cuadra.
  uint32_t suma = 0;
  for (const char *c = b; *c; c++) suma += (uint8_t)*c;
  size_t n = strlen(b);
  snprintf(b + n, sizeof b - n, " suma=%lu\n", (unsigned long)suma);
  responder(b);
}

void ejecutar(const char *s) {
  if (s[0] == 'T') {
    long long seg = atoll(s + 1);
    if (seg < 1700000000LL) return;
    timeval tv = {(time_t)seg, 0};
    settimeofday(&tv, nullptr);
    horaLista = true;
    if (!modoVideo) redibujar = true;
    responder("OK hora\n");
  } else if (s[0] == 'V') {
    ponerModo(true);
  } else if (s[0] == 'H') {
    ponerModo(false);
  } else if (s[0] == 'G') {
    int px, ms, eje = 0;
    if (sscanf(s + 1, "%d %d %d", &px, &ms, &eje) < 2) return;
    deslizarVertical = eje == 1;
    minDeslizar = constrain(px, 8, 120);
    maxDoble = constrain(ms, 150, 1500);
    responder("OK gestos\n");
  } else if (s[0] == 'I') {
    bool si = atoi(s + 1) == 1;
    if (si == ingles) return;  // no gastar la flash
    ingles = si;
    memoria.putBool("ingles", si);
    redibujar = true;
  } else if (s[0] == 'L') {
    char b[48];
    responder("GESTOS");
    for (uint32_t n = gestos, i = n > N_GESTOS ? n - N_GESTOS : 0; i < n; i++) {
      const Gesto &g = historial[i % N_GESTOS];
      snprintf(b, sizeof b, " %c:%d,%d,%u,%u", g.que, g.dx, g.dy, g.ms, g.pausa);
      responder(b);
    }
    responder("\n");
  } else if (s[0] == 'X') {
    int dx, dy, ms;
    if (sscanf(s + 1, "%d %d %d", &dx, &dy, &ms) == 3) terminarGesto(dx, dy, ms);
  } else if (s[0] == 'B') {
    tft.setBrightness(constrain(atoi(s + 1), 1, 255));
  } else if (s[0] == 'R') {
    relojPC = atoi(s + 1) == 1;
    redibujar = true;
  } else if (s[0] == 'S') {
    estado();
  }
}

// Con datos llegando sin parar, la tarea del USB nunca soltaria el nucleo 0 y el
// vigilante reiniciaria la placa a los 5 s. El buffer cubre de sobra la pausa.
void descansar() {
  static uint32_t ultimo = 0;
  if (millis() - ultimo < 50) return;
  vTaskDelay(1);
  ultimo = millis();
}

// Lee exactamente n bytes; false si la PC deja de enviar a medio cuadro.
bool leerExacto(uint8_t *d, size_t n) {
  uint32_t ultimo = millis();
  while (n) {
    size_t k = USBSerial.available();
    if (k == 0) {
      if (millis() - ultimo > 300) return false;
      vTaskDelay(1);
      continue;
    }
    k = USBSerial.read(d, std::min(n, k));
    d += k;
    n -= k;
    ultimo = millis();
    descansar();
  }
  return true;
}

volatile bool usbIniciado = false;

void tareaUsb(void *) {
  // begin() aqui y no en setup(): la interrupcion del USB se queda en este
  // nucleo (0) y no le quita tiempo a la decodificacion, que corre en el 1.
  USBSerial.setTxBufferSize(2048);  // con el de 256 se perdian estados seguidos
  USBSerial.begin();
  USBSerial.setTxTimeoutMs(0);  // no frenar el video si la PC no escucha
  usbIniciado = true;
  char linea[48];
  size_t n = 0;
  uint8_t c;
  for (;;) {
    if (USBSerial.read(&c, 1) != 1) {
      vTaskDelay(1);
      continue;
    }
    descansar();
    if (c == 0xA5) {
      uint8_t cab[9];
      uint32_t numero = 0, tam = 0;
      n = 0;
      bool ok = leerExacto(cab, 9) && cab[0] == 0x5A;
      memcpy(&numero, cab + 1, 4);
      memcpy(&tam, cab + 5, 4);
      if (!ok || tam < 4 || tam > MAX_VIVO) {
        vivosRotos = vivosRotos + 1;
        continue;
      }
      CuadroVivo *v;
      xQueueReceive(vivosLibres, &v, portMAX_DELAY);
      v->n = tam;
      v->numero = numero;
      ok = leerExacto(v->datos, tam) && v->datos[0] == 0xFF && v->datos[1] == 0xD8;
      if (!ok) vivosRotos = vivosRotos + 1;
      xQueueSend(ok ? vivosListos : vivosLibres, &v, portMAX_DELAY);
    } else if (c == '\n' || c == '\r') {
      linea[n] = 0;
      if (n) xQueueSend(ordenes, linea, 0);
      n = 0;
    } else if (c >= 32 && c < 127 && n < sizeof linea - 1) {
      linea[n++] = c;
    }
  }
}

void confirmar(uint32_t numero) {
  char b[16];
  snprintf(b, sizeof b, "K %lu\n", (unsigned long)numero);
  responder(b);
}

// Si lo que llega por USB es lo que toca mostrar.
bool mostrarVivo() { return modoVideo || relojPC; }

// Atiende el video en vivo. true si la PC esta transmitiendo.
bool pasoVivo() {
  static uint32_t ultimoNumero = 0, ultimaK = 0;
  CuadroVivo *v;
  if (xQueueReceive(vivosListos, &v, pdMS_TO_TICKS(enVivo && mostrarVivo() ? 20 : 0))) {
    if (!enVivo) {
      enVivo = true;
      fpsCuadros = 0;
      fpsInicio = millis();
    }
    ultimoVivo = millis();
    if (mostrarVivo()) {
      redibujar = false;
      mostrarJpeg(v->datos, v->n);
    }
    ultimoNumero = v->numero;
    xQueueSend(vivosLibres, &v, 0);
    confirmar(ultimoNumero);
    ultimaK = millis();
  } else if (enVivo && millis() - ultimoVivo > SIN_SENAL_MS) {
    enVivo = false;
    redibujar = true;
  } else if (enVivo && millis() - ultimaK > 60) {
    confirmar(ultimoNumero);
    ultimaK = millis();
  }
  return enVivo;
}

void setup() {
  pinMode(PIN_ENERGIA, OUTPUT);
  digitalWrite(PIN_ENERGIA, HIGH);
  pinMode(PIN_AMPLIFICADOR, OUTPUT);
  digitalWrite(PIN_AMPLIFICADOR, LOW);
  pinMode(PIN_BOOT, INPUT_PULLUP);

  bool usbOk = USBSerial.setRxBufferSize(BUFER_USB) == BUFER_USB;

  memoria.begin("orbe");
  ingles = memoria.getBool("ingles", false);
  tft.init();
  tft.fillScreen(TFT_BLACK);
  tft.setBrightness(160);

  cuadro = (uint8_t *)ps_malloc(MAX_CUADRO);
  lectura = (uint8_t *)heap_caps_malloc(TAM_LECTURA, MALLOC_CAP_DMA);
  for (auto &b : bufDma)
    b = (uint16_t *)heap_caps_malloc(PIXELES_DMA * 2, MALLOC_CAP_DMA);
  reloj.setPsram(true);
  reloj.setColorDepth(16);
  vivosLibres = xQueueCreate(2, sizeof(CuadroVivo *));
  vivosListos = xQueueCreate(2, sizeof(CuadroVivo *));
  ordenes = xQueueCreate(12, 48);
  for (auto &v : vivos) {
    v.datos = (uint8_t *)ps_malloc(MAX_VIVO);
    if (!v.datos) usbOk = false;
    CuadroVivo *p = &v;
    xQueueSend(vivosLibres, &p, 0);
  }
  if (!usbOk || !cuadro || !lectura || !bufDma[0] || !bufDma[1] ||
      !reloj.createSprite(240, 240)) {
    mensaje("Error", ingles ? "Not enough memory" : "Falta memoria");
    for (;;) delay(1000);
  }

  iniciarTactil();
  iniciarVideos();
  xTaskCreatePinnedToCore(tareaEntrada, "entrada", 4096, nullptr, 2, nullptr, 0);
  xTaskCreatePinnedToCore(tareaUsb, "usb", 4096, nullptr, 3, nullptr, 0);
  while (!usbIniciado) delay(1);
  responder("LISTO\n");
}

void loop() {
  char linea[48];
  while (xQueueReceive(ordenes, linea, 0)) ejecutar(linea);
  uint32_t g = gestos;  // antes que lo demas: asi lo de abajo ya lo incluye
  bool avisar = g != gestosVistos;
  gestosVistos = g;
  uint32_t t = toques;
  if (t != toquesVistos) {
    if ((t - toquesVistos) & 1) ponerModo(!modoVideo);
    toquesVistos = t;
    avisar = true;
  }
  int32_t d = deslices;
  if (d != deslicesVistos) {
    if (modoVideo || (relojPC && enVivo)) {
      saltarVideo(d - deslicesVistos);
    }
    deslicesVistos = d;
  }
  // La PC se entera sin esperar a preguntar. Se repite por si se pierde.
  static uint32_t proximoAviso = 0;
  static int avisos = 0;
  if (avisar) avisos = 3;
  if (avisos && (avisar || (int32_t)(millis() - proximoAviso) >= 0)) {
    estado();
    avisos--;
    proximoAviso = millis() + 50;
  }
  bool vivo = pasoVivo();
  if (vivo && mostrarVivo()) return;
  if (modoVideo) pasoVideo();
  else pasoReloj();
}
