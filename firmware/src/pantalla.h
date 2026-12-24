// Pantalla GC9A01 de la Spotpear ESP32-S3 1.28 BOX
#pragma once
#include <LovyanGFX.hpp>

class Pantalla : public lgfx::LGFX_Device {
  lgfx::Panel_GC9A01 panel_;
  lgfx::Bus_SPI bus_;
  lgfx::Light_PWM luz_;

 public:
  Pantalla() {
    auto b = bus_.config();
    b.spi_host = SPI3_HOST;
    b.freq_write = 40000000;
    b.pin_sclk = 4;
    b.pin_mosi = 2;
    b.pin_miso = -1;
    b.pin_dc = 47;
    b.dma_channel = SPI_DMA_CH_AUTO;
    bus_.config(b);
    panel_.setBus(&bus_);

    auto p = panel_.config();
    p.pin_cs = 5;
    p.pin_rst = 38;
    p.panel_width = p.memory_width = 240;
    p.panel_height = p.memory_height = 240;
    p.invert = true;
    p.readable = false;
    panel_.config(p);

    auto l = luz_.config();
    l.pin_bl = 42;
    l.invert = true;
    l.freq = 20000;
    l.pwm_channel = 7;
    luz_.config(l);
    panel_.setLight(&luz_);
    setPanel(&panel_);
  }
};
