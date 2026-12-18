import asyncio
import io
import json
import os
import queue
import random
import threading
import time
import urllib.request
from datetime import datetime

os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

import av
import edge_tts
import numpy as np
import serial
import serial.tools.list_ports
import sounddevice as sd
from faster_whisper import WhisperModel

# Configuración general de Eco
MODELO_OLLAMA = "llama3.2:3b"
VOZ_ECO = "es-AR-TomasNeural"
UMBRAL_SACUDIDA = 15000
SEGUNDOS_INICIATIVA = 180  


MAX_GUARDADO = 30
MENSAJES_A_IA = 6
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_HISTORIAL = os.path.join(BASE_DIR, "historial_eco.json")
CARPETA_MUSICA = os.path.join(BASE_DIR, "musica")
os.makedirs(CARPETA_MUSICA, exist_ok=True)


CIUDAD = "Villa Carlos Paz"
LATITUD = -31.42
LONGITUD = -64.50
ZONA_HORARIA = "America/Argentina/Cordoba"

CARAS_IA = [
    "TIERNO",
    "FELIZ",
    "MOTIVADO",
    "PENSATIVO",
    "TRISTE",
    "SORPRENDIDO",
    "CARINOSO",
]

PROGRAMA = """
import sys, select, math, struct, framebuf, micropython
from machine import Pin, ADC, I2C, I2S
from time import sleep, ticks_ms, ticks_diff, ticks_add

UMBRAL = __UMBRAL__
DURACION_SUSTO_MS = 3500
LIMITE_VOZ_MS = 15000

luz = ADC(26)
i2c = I2C(0, sda=Pin(4), scl=Pin(5), freq=400000)

# Leo el estado en reposo de cada botón al arrancar para que funcionen sin importar si son pull-up o pull-down
b1 = Pin(13, Pin.IN)
b2 = Pin(14, Pin.IN)
b3 = Pin(15, Pin.IN)
sleep(0.05)
rep1, rep2, rep3 = b1.value(), b2.value(), b3.value()

audio = I2S(0, sck=Pin(10), ws=Pin(11), sd=Pin(12),
            mode=I2S.TX, bits=16, format=I2S.MONO, rate=16000, ibuf=8192)
silencio = bytearray(512)

# Despierto el giroscopio MPU-6050
hay_mpu = True
try:
    i2c.writeto_mem(0x68, 0x6B, b"\\x00")
except Exception:
    hay_mpu = False

# Inicializo la pantalla OLED SSD1306 de 128x64
buf_oled = bytearray(128 * 8)
fb = framebuf.FrameBuffer(buf_oled, 128, 64, framebuf.MONO_VLSB)
hay_oled = True
try:
    for cmd in (0xAE, 0x20, 0x02, 0x40, 0xA1, 0xA8, 0x3F,
                0xC8, 0xD3, 0x00, 0xDA, 0x12, 0xD5, 0x80,
                0xD9, 0xF1, 0xDB, 0x30, 0x81, 0xFF, 0xA4,
                0xA6, 0x8D, 0x14, 0xAF):
        i2c.writeto(0x3c, bytes([0x80, cmd]))
except Exception:
    hay_oled = False

def mostrar_oled():
    if not hay_oled:
        return
    try:
        for p in range(8):
            i2c.writeto(0x3c, bytes([0x80, 0xB0 + p, 0x80, 0x02, 0x80, 0x10]))
            i = 128 * p
            i2c.writeto(0x3c, b"\\x40" + buf_oled[i:i + 128])
    except Exception:
        pass

# Actualiza solo la franja de la boca para que la sincronización labial sea rápida y no trabe el audio
def mostrar_boca():
    if not hay_oled:
        return
    try:
        for p in (4, 5, 6):
            i2c.writeto(0x3c, bytes([0x80, 0xB0 + p, 0x80, 0x09, 0x80, 0x13]))
            i = 128 * p + 55
            i2c.writeto(0x3c, b"\\x40" + buf_oled[i:i + 19])
    except Exception:
        pass

# Formas geométricas básicas para dibujar las caras y animaciones
def rrect(x, y, w, h, r, c=1):
    fb.fill_rect(x + r, y, w - 2 * r, h, c)
    fb.fill_rect(x, y + r, w, h - 2 * r, c)
    for dy in range(r):
        dx = int((r * r - (r - 1 - dy) ** 2) ** 0.5)
        fb.hline(x + r - dx, y + dy, w - 2 * (r - dx), c)
        fb.hline(x + r - dx, y + h - 1 - dy, w - 2 * (r - dx), c)

def circ(cx, cy, r, c=1):
    for dy in range(-r, r + 1):
        dx = int((r * r - dy * dy) ** 0.5)
        fb.hline(cx - dx, cy + dy, 2 * dx + 1, c)

def arco(cx, cy, r, g=3, arriba=False, c=1):
    ri2 = max(0, r - g) ** 2
    ro2 = r * r
    for dy in (range(-r, 1) if arriba else range(0, r + 1)):
        for dx in range(-r, r + 1):
            if ri2 <= dx * dx + dy * dy <= ro2:
                fb.pixel(cx + dx, cy + dy, c)

def chispa(cx, cy, t=2):
    if t <= 1:
        fb.fill_rect(cx, cy, 2, 2, 1)
    else:
        fb.hline(cx - t, cy, t * 2 + 1, 1)
        fb.vline(cx, cy - t, t * 2 + 1, 1)
        fb.fill_rect(cx - 1, cy - 1, 3, 3, 1)

def corazon(cx, cy, grande=False):
    filas = (
        (-3, -4, 3), (-3, 2, 3), (-2, -5, 5), (-2, 1, 5),
        (-1, -5, 11), (0, -5, 11), (1, -4, 9), (2, -3, 7),
        (3, -2, 5), (4, -1, 3), (5, 0, 1)
    ) if grande else (
        (-2, -2, 2), (-2, 1, 2), (-1, -3, 7), (0, -3, 7),
        (1, -2, 5), (2, -1, 3), (3, 0, 1)
    )
    for dy, dx, w in filas:
        fb.hline(cx + dx, cy + dy, w, 1)

def tri(xt, yt, xi, xd, yb):
    h = max(1, yb - yt)
    for y in range(yt, yb + 1):
        t = y - yt
        x1 = xt + ((xi - xt) * t) // h
        x2 = xt + ((xd - xt) * t) // h
        if x1 > x2:
            x1, x2 = x2, x1
        fb.hline(x1, y, x2 - x1 + 1, 1)

# Genera pitidos simples por el parlante para feedback de botones y juegos
def tono(freq=660, dur=0.07, amp=5000):
    m = 16000 // freq
    ciclo = bytearray(m * 2)
    for i in range(m):
        struct.pack_into("<h", ciclo, i * 2, int(amp * math.sin(2 * math.pi * i / m)))
    for _ in range(max(1, int(dur * freq))):
        audio.write(ciclo)
    audio.write(silencio)

# Dibuja 4 niveles de apertura de boca según el volumen de la voz
def boca_hablando(nivel):
    if not hay_oled:
        return
    fb.fill_rect(55, 36, 19, 18, 0)
    if nivel == 0:
        arco(64, 39, 6, 2, False)
    elif nivel == 1:
        rrect(58, 41, 12, 6, 2, 1)
        fb.fill_rect(60, 43, 8, 2, 0)
    elif nivel == 2:
        rrect(57, 39, 14, 10, 4, 1)
        rrect(60, 42, 8, 4, 1, 0)
    else:
        rrect(56, 38, 16, 13, 5, 1)
        rrect(59, 41, 10, 7, 3, 0)
    mostrar_boca()

def dibujar_cara(nombre, ox=0, oy=0):
    if not hay_oled:
        return
    fb.fill(0)
    if nombre == "FELIZ":
        arco(36, 35, 14, 5, True)
        arco(92, 35, 14, 5, True)
        arco(64, 38, 7, 3, False)
        chispa(14, 14)
        chispa(114, 14)
    elif nombre == "MOTIVADO":
        rrect(20, 20, 34, 28, 7)
        rrect(74, 20, 34, 28, 7)
        for dy in range(14):
            xi = 20 + (34 * dy) // 13
            xd = 108 - (34 * dy) // 13
            if 54 - xi > 0:
                fb.hline(xi, 20 + dy, 54 - xi, 0)
            if xd - 74 > 0:
                fb.hline(74, 20 + dy, xd - 74, 0)
        chispa(16, 15, 1)
        chispa(52, 12)
        chispa(108, 11)
    elif nombre == "CARINOSO":
        rrect(24, 14, 28, 28, 8)
        rrect(76, 14, 28, 28, 8)
        arco(64, 37, 8, 3, False)
        fb.fill_rect(14, 46, 10, 3, 1)
        fb.fill_rect(104, 46, 10, 3, 1)
        chispa(112, 10)
    elif nombre == "PENSATIVO":
        rrect(28, 12, 26, 26, 7)
        rrect(80, 15, 26, 21, 7)
        fb.fill_rect(57, 46, 14, 3, 1)
        circ(116, 10, 2)
        circ(111, 17, 1)
    elif nombre == "TRISTE":
        rrect(22, 18, 28, 28, 7)
        rrect(78, 18, 28, 28, 7)
        for dy in range(12):
            xi = 50 - (28 * dy) // 11
            xd = 78 + (28 * dy) // 11
            if xi - 22 > 0:
                fb.hline(22, 18 + dy, xi - 22, 0)
            if 106 - xd > 0:
                fb.hline(xd, 18 + dy, 106 - xd, 0)
        arco(64, 49, 6, 2, True)
    elif nombre == "SORPRENDIDO":
        rrect(22, 10, 28, 36, 9)
        rrect(78, 10, 28, 36, 9)
        circ(64, 46, 6, 1)
        circ(64, 46, 3, 0)
        chispa(12, 12)
        chispa(116, 12)
    elif nombre == "ESCUCHANDO":
        rrect(22, 23, 28, 24, 7)
        fb.fill_rect(24, 16, 24, 3, 1)
        rrect(76, 18, 30, 29, 8)
        arco(91, 14, 13, 3, True)
        circ(64, 43, 3)
    elif nombre == "DORMIDO":
        arco(36, 28, 13, 3, False)
        arco(92, 28, 13, 3, False)
        fb.fill_rect(60, 44, 8, 2, 1)
        fb.text("z", 102, 14, 1)
        fb.text("Z", 112, 4, 1)
    elif nombre == "ASUSTADO":
        rrect(20, 14, 30, 32, 8)
        circ(35 + ox, 30 + oy, 6, 0)
        circ(35 + ox, 30 + oy, 2, 1)
        rrect(78, 14, 30, 32, 8)
        circ(93 + ox, 30 + oy, 6, 0)
        circ(93 + ox, 30 + oy, 2, 1)
        for bx, by in ((56, 50), (60, 48), (64, 50), (68, 48)):
            fb.fill_rect(bx, by, 4, 3, 1)
        fb.fill_rect(115, 6, 3, 10, 1)
        fb.fill_rect(115, 19, 3, 3, 1)
    else:
        rrect(22, 16, 28, 30, 8)
        rrect(78, 16, 28, 30, 8)
        arco(64, 37, 7, 3, False)
    mostrar_oled()

def frame_carino(paso):
    if not hay_oled:
        return
    fb.fill(0)
    arco(40, 38, 13, 4, True)
    arco(88, 38, 13, 4, True)
    arco(64, 42, 7, 3, False)
    fb.fill_rect(22, 46, 8, 3, 1)
    fb.fill_rect(98, 46, 8, 3, 1)
    g = (paso % 2 == 0)
    corazon(16, 22 - ((paso * 3) % 14) // 2, g)
    corazon(112, 22 - (((paso + 2) * 3) % 14) // 2, not g)
    corazon(64, 15 - (paso % 4) * 2, g)
    mostrar_oled()

def ojo_x(cx, cy, der):
    for i in range(9):
        x = (cx - 5 + i) if der else (cx + 5 - i)
        dy = (i * 6) // 8
        fb.fill_rect(x, cy - 6 + dy, 3, 3, 1)
        fb.fill_rect(x, cy + 6 - dy, 3, 3, 1)

def anim_vomito():
    if not hay_oled:
        return
    for i in range(6):
        sh = -2 if i % 2 == 0 else 2
        fb.fill(0)
        ojo_x(36 + sh, 24, True)
        ojo_x(92 + sh, 24, False)
        fb.fill_rect(54 + sh, 44, 6, 3, 1)
        fb.fill_rect(60 + sh, 42, 8, 3, 1)
        fb.fill_rect(68 + sh, 44, 6, 3, 1)
        mostrar_oled()
        tono(260 - i * 18, 0.05)
        sleep(0.03)
    for f in range(14):
        sh = -1 if f % 2 == 0 else 1
        fb.fill(0)
        ojo_x(35 + sh, 22, True)
        ojo_x(93 + sh, 22, False)
        fb.fill_rect(112, 10 + (f % 4) * 2, 3, 5, 1)
        rrect(53, 34, 22, 12, 4, 1)
        rrect(56, 37, 16, 6, 2, 0)
        largo = min(22, 6 + f * 3)
        fb.fill_rect(58, 42, 12, largo, 1)
        for g in range(5):
            fb.fill_rect(55 + (g * 7 + f * 3) % 18, 44 + (g * 5 + f * 4) % max(4, largo), 2, 2, g % 2)
        ancho = min(54, 10 + f * 4)
        fb.fill_rect(64 - ancho // 2, 60, ancho, 4, 1)
        fb.fill_rect(64 - ancho // 3, 58, (ancho * 2) // 3, 2, 1)
        mostrar_oled()
        if f % 2 == 0:
            tono(180 + (f % 3) * 35, 0.05)
        sleep(0.05)
    fb.fill(0)
    for x0 in (36, 92):
        for k in range(-6, 7):
            fb.fill_rect(x0 + k, 24 + k, 2, 2, 1)
            fb.fill_rect(x0 + k, 24 - k, 2, 2, 1)
    fb.fill_rect(56, 46, 16, 3, 1)
    mostrar_oled()
    sleep(0.5)

def anim_pelota():
    if not hay_oled:
        return
    tono(520, 0.05)
    tono(780, 0.05)
    for i in range(12):
        fb.fill(0)
        bx = 10 + i * 9
        by = min(56, (16 + (i - 4) ** 2 * 2) if i < 8 else (46 + (i - 10) ** 2 * 2))
        rrect(10, 22, 18, 22, 5)
        rrect(34, 22, 18, 22, 5)
        px = min(4, i // 2)
        py = -3 if by < 30 else 3
        circ(19 + px, 33 + py, 3, 0)
        circ(43 + px, 33 + py, 3, 0)
        circ(31, 49, 3)
        circ(bx, by, 4)
        fb.hline(0, 62, 128, 1)
        mostrar_oled()
        sleep(0.05)
    tono(660, 0.05)
    tono(880, 0.05)
    for dx in (0, 24, 52, 82, 108):
        fb.fill(0)
        if dx < 100:
            rrect(10 + dx, 24, 18, 20, 5)
            rrect(34 + dx, 24, 18, 20, 5)
            fb.hline(max(0, dx - 16), 30, 14, 1)
            fb.hline(max(0, dx - 22), 38, 18, 1)
        circ(116, 56, 4)
        fb.hline(0, 62, 128, 1)
        mostrar_oled()
        sleep(0.045)
    for s in range(9):
        cx = 114 - s * 6
        hop = 6 if s % 2 else 0
        fb.fill(0)
        arco(cx - 18, 30 - hop, 9, 3, True)
        arco(cx + 18, 30 - hop, 9, 3, True)
        circ(cx, 44 - hop, 5)
        fb.pixel(cx - 1, 42 - hop, 0)
        fb.hline(0, 62, 128, 1)
        mostrar_oled()
        if s % 2:
            tono(700 + s * 25, 0.04)
        sleep(0.065)
    for by in (46, 54, 57, 51, 57):
        fb.fill(0)
        arco(36, 30, 13, 4, True)
        arco(92, 30, 13, 4, True)
        arco(64, 34, 7, 3, False)
        chispa(14, 12)
        chispa(114, 12)
        circ(64, by, 4)
        fb.hline(0, 62, 128, 1)
        mostrar_oled()
        sleep(0.075)
    for f, d in ((659, 0.06), (784, 0.06), (1046, 0.10)):
        tono(f, d)
    sleep(0.35)

PASOS_SCOOBA = ((-9, 0), (-5, 3), (0, 0), (5, 3), (9, 0), (5, 3), (0, 0), (-5, 3))

def frame_scooba(idx):
    if not hay_oled:
        return
    sw, by = PASOS_SCOOBA[idx % len(PASOS_SCOOBA)]
    fb.fill(0)
    cx = 64 + sw
    t = 3 if sw > 0 else (-3 if sw < 0 else 0)
    tri(cx - 14 + t, 5 + by, cx - 19, cx - 5, 19 + by)
    tri(cx + 14 + t, 5 + by, cx + 5, cx + 19, 19 + by)
    circ(cx, 25 + by, 14)
    circ(cx - 13, 27 + by, 5)
    circ(cx + 13, 27 + by, 5)
    rrect(cx - 14, 31 + by, 28, 22, 8)
    fb.fill_rect(cx - 16, 51 + by, 9, 4, 1)
    fb.fill_rect(cx + 7, 51 + by, 9, 4, 1)
    fb.fill_rect(cx - 8 + t, 21 + by, 3, 5, 0)
    fb.fill_rect(cx + 5 + t, 21 + by, 3, 5, 0)
    px = sw // 2
    p1y = 33 + by - (2 if idx % 2 == 0 else 0)
    p2y = 35 + by - (0 if idx % 2 == 0 else 2)
    for oxp, oyp in ((-6, p1y), (7, p2y)):
        circ(cx + oxp + px, oyp, 6, 0)
        circ(cx + oxp + px, oyp, 4, 1)
        fb.fill_rect(cx + oxp - 3 + px, oyp + 3, 6, 4, 1)
    for nx, ny in ((14, 22 if idx % 2 == 0 else 30), (108, 30 if idx % 2 == 0 else 22)):
        circ(nx, ny, 2)
        fb.vline(nx + 2, ny - 8, 9, 1)
        fb.fill_rect(nx + 2, ny - 8, 5, 2, 1)
    chispa(22, 48 if idx % 2 == 0 else 42, 1)
    chispa(104, 42 if idx % 2 == 0 else 48, 1)
    mostrar_oled()

def anim_scooba():
    if not hay_oled:
        return
    notas = (523, 659, 784, 659, 880, 784, 659, 784,
             587, 740, 880, 740, 988, 880, 784, 1046)
    for idx, freq in enumerate(notas):
        frame_scooba(idx)
        tono(freq, 0.10)
        sleep(0.05)

# Coreografías para cuando reproduce canciones desde la carpeta musica
def frame_baile(estilo, idx):
    if not hay_oled:
        return
    if estilo == "SCOOBA":
        frame_scooba(idx)
        return
    fb.fill(0)
    f = idx % 8

    if estilo == "GANGNAM":
        sw = (-6, 0, 6, 0, -4, 4, -4, 4)[f]
        by = (0, 4, 0, 4, 0, 3, 0, 3)[f]
        cx = 64 + sw
        rrect(cx - 22, 10 + by, 44, 28, 7, 1)
        fb.fill_rect(cx - 18, 17 + by, 15, 8, 0)
        fb.fill_rect(cx + 3, 17 + by, 15, 8, 0)
        fb.hline(cx - 3, 20 + by, 6, 0)
        arco(cx, 31 + by, 5, 2, False, 0)
        rrect(cx - 12, 39 + by, 24, 16, 5, 1)
        if f < 4:
            rrect(cx - 10, 43 + by, 20, 6, 2, 0)
            rrect(cx - 8, 44 + by, 16, 4, 1, 1)
        else:
            lx = cx + (24 if f % 2 == 0 else 18)
            fb.vline(cx + 15, 14 + by, 28, 1)
            fb.vline(cx + 16, 14 + by, 28, 1)
            circ(lx, 10 + by, 5, 1)
            circ(lx, 10 + by, 3, 0)
        chispa(12, 14 if f % 2 == 0 else 24, 2)
        chispa(114, 24 if f % 2 == 0 else 14, 2)
        mostrar_oled()
        return

    if estilo == "MACARENA":
        cx = 64 + (-4 if f == 6 else (4 if f == 7 else 0))
        by = 2 if f in (6, 7) else 0
        rrect(cx - 16, 8 + by, 32, 22, 6, 1)
        arco(cx - 7, 19 + by, 4, 2, True, 0)
        arco(cx + 7, 19 + by, 4, 2, True, 0)
        arco(cx, 23 + by, 4, 2, False, 0)
        rrect(cx - 10, 31 + by, 20, 24, 5, 1)
        if f == 0:
            fb.fill_rect(cx + 10, 34, 18, 4, 1)
            fb.fill_rect(cx - 14, 34, 4, 14, 1)
        elif f == 1:
            fb.fill_rect(cx + 10, 34, 18, 4, 1)
            fb.fill_rect(cx - 28, 34, 18, 4, 1)
        elif f == 2:
            fb.fill_rect(cx - 28, 34, 18, 4, 1)
            fb.fill_rect(cx - 6, 34, 16, 4, 0)
            fb.fill_rect(cx - 4, 35, 12, 2, 1)
        elif f == 3:
            fb.fill_rect(cx - 8, 34, 16, 6, 0)
            fb.hline(cx - 7, 35, 14, 1)
            fb.hline(cx - 7, 38, 14, 1)
        elif f == 4:
            fb.fill_rect(cx - 22, 14, 6, 18, 1)
            fb.fill_rect(cx + 16, 14, 6, 18, 1)
        elif f == 5:
            fb.fill_rect(cx - 18, 40, 8, 4, 1)
            fb.fill_rect(cx + 10, 40, 8, 4, 1)
            fb.fill_rect(cx - 18, 34, 4, 10, 1)
            fb.fill_rect(cx + 14, 34, 4, 10, 1)
        else:
            fb.fill_rect(cx - 22, 26 + by, 12, 4, 1)
            fb.fill_rect(cx + 10, 26 + by, 12, 4, 1)
            chispa(16, 14, 2)
            chispa(112, 14, 2)
        mostrar_oled()
        return

    # Baile por defecto: Eco con auriculares y balanceo suave
    sw = (-6, -4, 0, 4, 6, 4, 0, -4)[f]
    by = (0, 2, 3, 2, 0, 2, 3, 2)[f]
    cx = 64 + sw
    arco(cx, 28 + by, 30, 3, True, 1)
    rrect(cx - 35, 22 + by, 8, 18, 3, 1)
    rrect(cx + 27, 22 + by, 8, 18, 3, 1)
    arco(cx - 13, 33 + by, 9, 3, True, 1)
    arco(cx + 13, 33 + by, 9, 3, True, 1)
    arco(cx, 38 + by, 6, 2, False, 1)
    fb.fill_rect(cx - 22, 42 + by, 6, 2, 1)
    fb.fill_rect(cx + 16, 42 + by, 6, 2, 1)
    ny1 = 16 + (f % 4) * 3
    ny2 = 26 - (f % 4) * 3
    circ(12, ny1, 2)
    fb.vline(14, ny1 - 8, 9, 1)
    fb.fill_rect(14, ny1 - 8, 5, 2, 1)
    circ(112, ny2, 2)
    fb.vline(114, ny2 - 8, 9, 1)
    fb.fill_rect(114, ny2 - 8, 5, 2, 1)
    chispa(20, 48 if f % 2 == 0 else 42, 1)
    chispa(108, 42 if f % 2 == 0 else 48, 1)
    mostrar_oled()

# Recibe bloques de 200 bytes por USB y los manda al parlante I2S
def recibir_audio(total, estilo=""):
    micropython.kbd_intr(-1)  # Desactivo Ctrl+C temporalmente porque el audio binario puede contener el byte 0x03
    rest = total
    ult_anim = ticks_ms()
    amp_max = 0
    niv_ant = -1
    paso = 0
    espera = 450 if estilo else 2000
    try:
        if estilo:
            frame_baile(estilo, 0)
        print("E:OK")
        while rest > 0:
            if estilo and (b1.value() != rep1 or b2.value() != rep2 or b3.value() != rep3):
                print("E:STOP_MUSICA")
                break
            if not poll.poll(espera):
                break
            datos = sys.stdin.buffer.read(200 if rest > 200 else rest)
            if not datos:
                break
            rest -= len(datos)
            if rest > 0:
                print("E:OK")
            buf = bytearray(datos)
            if len(buf) >= 2 and len(buf) % 2 == 0:
                ahora = ticks_ms()
                if estilo:
                    if ticks_diff(ahora, ult_anim) >= 180:
                        paso += 1
                        frame_baile(estilo, paso)
                        ult_anim = ahora
                else:
                    for i in range(0, len(buf) - 1, 20):
                        v = abs(struct.unpack_from("<h", buf, i)[0])
                        if v > amp_max:
                            amp_max = v
                    if ticks_diff(ahora, ult_anim) >= 75:
                        niv = 0 if amp_max < 1200 else (1 if amp_max < 4500 else (2 if amp_max < 10000 else 3))
                        if niv != niv_ant:
                            boca_hablando(niv)
                            niv_ant = niv
                        amp_max = 0
                        ult_anim = ahora
                I2S.shift(buf=buf, bits=16, shift=0)
                audio.write(buf)
    finally:
        audio.write(silencio)
        dibujar_cara(cara_base)
        micropython.kbd_intr(3)
        print("E:FIN_AUDIO")

def leer_mov():
    d = i2c.readfrom_mem(0x68, 0x3B, 6)
    return struct.unpack(">hhh", d)

poll = select.poll()
poll.register(sys.stdin, select.POLLIN)

anterior = None
ultimo_susto = ticks_ms()
en_susto = False
inicio_susto = 0
cara_base = "TIERNO"
ox_ant = oy_ant = 99
ref_x, ref_y, ref_z = (0, 0, 16384)
if hay_mpu:
    try:
        ref_x, ref_y, ref_z = leer_mov()
    except Exception:
        pass

b1_act = b1_fin = False
b1_ini = b1_ult = 0
b2_ant = False
b2_ult = 0
taps_b2 = []
en_carino = False
carino_hasta = carino_paso = carino_ft = 0
b3_ant = False
b3_ult = clicks_b3 = 0
vuelta = 0

dibujar_cara(cara_base)
print("E:LISTO:MPU=" + ("1" if hay_mpu else "0") + ":OLED=" + ("1" if hay_oled else "0"))

# Bucle principal de la Pico 2: escucha a la PC, revisa los 3 botones y lee sensores
while True:
    ahora = ticks_ms()

    if poll.poll(0):
        m = sys.stdin.readline().strip().upper()
        if m.startswith("HABLAR:"):
            en_susto = en_carino = False
            try:
                recibir_audio(int(m[7:]), "")
            except Exception:
                print("E:FIN_AUDIO")
        elif m.startswith("MUSICA:"):
            en_susto = en_carino = False
            try:
                partes = m.split(":")
                recibir_audio(int(partes[2]), partes[1])
            except Exception:
                print("E:FIN_AUDIO")
            sleep(0.25)
        elif m.startswith("CARA:"):
            cara_base = m[5:]
            en_susto = en_carino = False
            dibujar_cara(cara_base)
        elif m == "ECO":
            en_susto = en_carino = False
            dibujar_cara("FELIZ")
            for f, d in ((523, 0.08), (659, 0.08), (784, 0.12)):
                tono(f, d)
            dibujar_cara(cara_base)
        elif m == "SUSTO":
            en_susto = True
            en_carino = False
            ox_ant = oy_ant = 99
            dibujar_cara("ASUSTADO", 0, 0)
            for f in (900, 600, 900):
                tono(f, 0.05)
            inicio_susto = ticks_ms()
        elif m == "DORMIR":
            cara_base = "DORMIDO"
            en_susto = en_carino = False
            dibujar_cara("DORMIDO")
            tono(440, 0.10)
            tono(330, 0.16)
        elif m == "DESPERTAR":
            en_susto = en_carino = False
            tono(440, 0.07)
            tono(660, 0.09)
        anterior = None

    # Botón azul (GP13): mantener apretado para hablar
    p1 = (b1.value() != rep1)
    if p1 and not b1_act and not b1_fin and ticks_diff(ahora, b1_ult) > 120:
        b1_act = True
        b1_ini = ahora
        en_susto = en_carino = False
        if cara_base == "DORMIDO":
            cara_base = "TIERNO"
        print("E:BTN1_DOWN")
        dibujar_cara("ESCUCHANDO")
        tono(880, 0.04)
    elif p1 and b1_act and ticks_diff(ahora, b1_ini) >= LIMITE_VOZ_MS:
        b1_act = False
        b1_fin = True
        cara_base = "DORMIDO"
        print("E:BTN1_TIMEOUT")
        dibujar_cara("DORMIDO")
        tono(440, 0.10)
        tono(330, 0.16)
    elif not p1:
        if b1_act:
            b1_act = False
            b1_ult = ahora
            print("E:BTN1_UP")
            dibujar_cara("PENSATIVO")
            tono(660, 0.04)
        if b1_fin:
            b1_fin = False
            b1_ult = ahora

    if not b1_act:
        # Botón verde (GP14): cariños (5 seguidos = vómito)
        p2 = (b2.value() != rep2)
        if p2 and not b2_ant and ticks_diff(ahora, b2_ult) > 120:
            b2_ult = ahora
            en_susto = False
            if cara_base == "DORMIDO":
                cara_base = "TIERNO"
            taps_b2 = [t for t in taps_b2 if ticks_diff(ahora, t) < 4500]
            taps_b2.append(ahora)
            if len(taps_b2) >= 5:
                taps_b2 = []
                en_carino = False
                print("E:VOMITO")
                anim_vomito()
                dibujar_cara(cara_base)
                anterior = None
            else:
                en_carino = True
                carino_hasta = ticks_add(ahora, 2000)
                carino_paso += 1
                carino_ft = ahora
                print("E:CARINO")
                frame_carino(carino_paso)
                tono(784, 0.03)
                tono(1046, 0.04)
        b2_ant = p2

        if en_carino:
            if ticks_diff(carino_hasta, ahora) <= 0:
                en_carino = False
                dibujar_cara(cara_base)
            elif ticks_diff(ahora, carino_ft) >= 160:
                carino_paso += 1
                carino_ft = ahora
                frame_carino(carino_paso)

        # Botón negro (GP15): 1 toque = pelota | 2 toques = baile Scooba
        p3 = (b3.value() != rep3)
        if p3 and not b3_ant and ticks_diff(ahora, b3_ult) > 90:
            b3_ult = ahora
            clicks_b3 += 1
            if clicks_b3 >= 2:
                clicks_b3 = 0
                en_susto = en_carino = False
                if cara_base == "DORMIDO":
                    cara_base = "TIERNO"
                print("E:BAILE")
                anim_scooba()
                dibujar_cara(cara_base)
                anterior = None
        b3_ant = p3

        if clicks_b3 == 1 and ticks_diff(ahora, b3_ult) > 220:
            clicks_b3 = 0
            en_susto = en_carino = False
            if cara_base == "DORMIDO":
                cara_base = "TIERNO"
            print("E:PELOTA")
            anim_pelota()
            dibujar_cara(cara_base)
            anterior = None

    # Lectura del giroscopio para detectar sacudidas
    if hay_mpu and not b1_act:
        try:
            x, y, z = leer_mov()
            cambio = 0
            if anterior is not None:
                cambio = abs(x - anterior[0]) + abs(y - anterior[1]) + abs(z - anterior[2])
                if not en_susto and cambio > UMBRAL and ticks_diff(ahora, ultimo_susto) > 1500:
                    print("E:SACUDIDA")
                    ultimo_susto = ahora
            anterior = (x, y, z)
            if en_susto:
                if cambio > UMBRAL // 3:
                    inicio_susto = ahora
                ox = max(-6, min(6, (x - ref_x) // 1300))
                oy = max(-7, min(7, ((y - ref_y) + (z - ref_z) // 2) // 1300))
                if ox != ox_ant or oy != oy_ant:
                    dibujar_cara("ASUSTADO", ox, oy)
                    ox_ant, oy_ant = ox, oy
            elif vuelta % 40 == 0 and cambio < UMBRAL // 4:
                ref_x = (ref_x * 7 + x) // 8
                ref_y = (ref_y * 7 + y) // 8
                ref_z = (ref_z * 7 + z) // 8
        except Exception:
            pass

    if en_susto and ticks_diff(ahora, inicio_susto) > DURACION_SUSTO_MS:
        en_susto = False
        dibujar_cara(cara_base)

    vuelta += 1
    if vuelta % 20 == 0:
        print("L:" + str(luz.read_u16()))
    sleep(0.01)
""".replace("__UMBRAL__", str(UMBRAL_SACUDIDA))

estado = {
    "valor": None,
    "oscuro": None,
    "limite": None,
    "oscuro_alto": True,
    "margen": 0,
    "sacudida": 0.0,
    "ultima_cara_ia": "TIERNO",
    "ultimo_juego": None,
    "hora_juego": 0.0,
    "modo_jueces": False,
}
corriendo = True
hablando = False
grabando = False
candado = threading.Lock()
ok_audio = threading.Event()
fin_audio = threading.Event()
parar_musica = threading.Event()
cola_eventos = queue.Queue()

FRASES_ESPONTANEAS = [
    "¿Todo bien por ahí? Cuando quieras seguimos estudiando.",
    "Qué silencio... ¿Venís bien con lo que estás haciendo o te doy una mano?",
    "Acordate de tomar un poco de agua y estirar la espalda si llevás rato sentado.",
    "¿Cómo va todo? Acá estoy listo si querés repasar algún tema.",
    "Si estás trabado con algo, preguntame tranqui y lo vemos paso a paso.",
]


def buscar_microfono_interno():
    excluir = ("mezcla", "stereo mix", "loopback", "wave", "asignador", "mapper")
    claves_mic = ("mic", "matriz", "array")
    host_def = sd.default.hostapi
    dispositivos = sd.query_devices()

    for solo_host_def in (True, False):
        for idx, d in enumerate(dispositivos):
            if d["max_input_channels"] <= 0:
                continue
            if solo_host_def and d["hostapi"] != host_def:
                continue
            nombre = d["name"].lower()
            if any(e in nombre for e in excluir):
                continue
            if any(c in nombre for c in claves_mic):
                try:
                    sd.check_input_settings(device=idx, samplerate=16000, channels=1, dtype="float32")
                    print(f"Micrófono seleccionado: [{idx}] {d['name']}")
                    return idx
                except Exception:
                    continue

    print("Usando micrófono predeterminado de Windows.")
    return None


def detectar_estilo_baile(texto):
    low = texto.lower()
    if "gangnam" in low:
        return "GANGNAM"
    if "macarena" in low:
        return "MACARENA"
    if "scooba" in low:
        return "SCOOBA"
    return "BONITO"


# Memoria de conversaciones guardada en JSON
def cargar_historial():
    if not os.path.exists(ARCHIVO_HISTORIAL):
        return []
    try:
        with open(ARCHIVO_HISTORIAL, "r", encoding="utf-8") as f:
            datos = json.load(f)
        return datos[-MAX_GUARDADO:] if isinstance(datos, list) else []
    except Exception:
        return []


def guardar_historial():
    try:
        with open(ARCHIVO_HISTORIAL, "w", encoding="utf-8") as f:
            json.dump(historial[-MAX_GUARDADO:], f, ensure_ascii=False, indent=2)
    except Exception as error:
        print("Aviso: no pude guardar el historial:", error)


historial = cargar_historial()

# Consulta de clima y hora actual para darle contexto a Eco
CODIGOS_CLIMA = {
    0: "despejado", 1: "mayormente despejado", 2: "parcialmente nublado",
    3: "nublado", 45: "con niebla", 48: "con niebla",
    51: "con llovizna ligera", 53: "con llovizna", 55: "con llovizna fuerte",
    61: "con lluvia ligera", 63: "con lluvia", 65: "con lluvia fuerte",
    71: "con nieve ligera", 73: "con nieve", 75: "con nieve fuerte",
    80: "con chubascos", 81: "con chubascos", 82: "con chubascos fuertes",
    95: "con tormenta", 96: "con tormenta y granizo", 99: "con tormenta y granizo",
}
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
clima_cache = {"texto": None, "hora": 0.0}


def obtener_clima():
    ahora = time.time()
    if clima_cache["texto"] and ahora - clima_cache["hora"] < 600:
        return clima_cache["texto"]
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={LATITUD}&longitude={LONGITUD}"
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m"
        f"&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone={ZONA_HORARIA}&forecast_days=1"
    )
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            d = json.loads(r.read().decode("utf-8"))
        c, dia = d["current"], d["daily"]
        cond = CODIGOS_CLIMA.get(c["weather_code"], "con clima variable")
        texto = (
            f"{CIUDAD}: {cond}, {round(c['temperature_2m'])} °C "
            f"(sensación {round(c['apparent_temperature'])} °C), "
            f"humedad {c['relative_humidity_2m']}%, viento {round(c['wind_speed_10m'])} km/h. "
            f"Hoy: mínima {round(dia['temperature_2m_min'][0])} °C, "
            f"máxima {round(dia['temperature_2m_max'][0])} °C, "
            f"lluvia {dia['precipitation_probability_max'][0]}%."
        )
        clima_cache["texto"], clima_cache["hora"] = texto, ahora
        return texto
    except Exception:
        return clima_cache["texto"]


def fecha_hora():
    n = datetime.now()
    return f"{DIAS[n.weekday()]} {n.day} de {MESES[n.month - 1]} de {n.year}, {n.strftime('%H:%M')}"


# Convierte texto a voz (Edge-TTS) y cualquier audio a PCM 16 kHz mono para la Pico 2
async def _generar_mp3(texto):
    mp3 = bytearray()
    async for trozo in edge_tts.Communicate(texto, VOZ_ECO).stream():
        if trozo["type"] == "audio":
            mp3.extend(trozo["data"])
    return bytes(mp3)


def decodificar_a_pcm(fuente):
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    pcm = bytearray()
    with av.open(fuente) as cont:
        for frame in cont.decode(audio=0):
            for r in resampler.resample(frame):
                pcm.extend(r.to_ndarray().tobytes())
        for r in resampler.resample(None):
            pcm.extend(r.to_ndarray().tobytes())
    if len(pcm) % 2:
        pcm.pop()
    return bytes(pcm)


def enviar_pcm(pcm, comando="HABLAR", es_musica=False, cara_al_terminar="TIERNO"):
    global hablando
    if not pcm:
        return
    hablando = True
    parar_musica.clear()
    try:
        ok_audio.clear()
        fin_audio.clear()
        enviar(f"{comando}:{len(pcm)}")
        for i in range(0, len(pcm), 200):
            if es_musica and parar_musica.is_set():
                break
            if not ok_audio.wait(timeout=2.0):
                break
            ok_audio.clear()
            with candado:
                pico.write(pcm[i:i + 200])
        fin_audio.wait(timeout=2.0)
    finally:
        hablando = False
        parar_musica.clear()

    if estado["oscuro"]:
        enviar("DORMIR")
    else:
        time.sleep(0.5)
        if not estado["oscuro"]:
            estado["ultima_cara_ia"] = cara_al_terminar
            enviar("CARA:" + cara_al_terminar)


def hablar(texto, cara_al_terminar="TIERNO"):
    if not texto or not texto.strip():
        return
    try:
        mp3 = asyncio.run(_generar_mp3(texto))
        pcm = decodificar_a_pcm(io.BytesIO(mp3))
    except Exception as error:
        print("No pude generar la voz (¿hay internet?):", error)
        return
    enviar_pcm(pcm, comando="HABLAR", es_musica=False, cara_al_terminar=cara_al_terminar)


def reproducir_musica(filtro=""):
    extensiones = (".mp3", ".wav", ".ogg", ".m4a", ".flac")
    archivos = [f for f in os.listdir(CARPETA_MUSICA) if f.lower().endswith(extensiones)]
    if not archivos:
        print(f"\n[MÚSICA] No hay canciones en: {CARPETA_MUSICA}")
        return

    elegido = next((a for a in archivos if filtro and filtro.lower() in a.lower()), None)
    if not elegido:
        elegido = random.choice(archivos)

    estilo = detectar_estilo_baile(elegido)
    ruta = os.path.join(CARPETA_MUSICA, elegido)
    print(f"\n[MÚSICA ♪] Cargando '{elegido}' (baile: {estilo})... (botón o 'parar' para frenar)")
    try:
        pcm = decodificar_a_pcm(ruta)
    except Exception as error:
        print("No pude leer el archivo de música:", error)
        return

    enviar_pcm(pcm, comando=f"MUSICA:{estilo}", es_musica=True, cara_al_terminar="TIERNO")
    print("[MÚSICA] Fin de la canción.")


# Detección del puerto USB de la Pico 2 y carga automática de PROGRAMA por Raw REPL
def buscar_pico():
    for p in serial.tools.list_ports.comports():
        if p.vid == 0x2E8A:
            return p.device
    return None


def subir_programa(puerto):
    p = serial.Serial(puerto, 115200, timeout=0.3, write_timeout=2)
    p.dtr = True
    time.sleep(0.2)
    p.reset_input_buffer()
    p.reset_output_buffer()
    print("Conectado a la Pico en", puerto)

    # Interrumpe cualquier script previo y entra en modo Raw REPL (Ctrl+A)
    p.write(b"\x03\x03")
    time.sleep(0.3)
    p.write(b"\x03\x03")
    time.sleep(0.2)
    p.reset_input_buffer()

    p.write(b"\x01")
    resp = b""
    t0 = time.time()
    while time.time() - t0 < 3:
        resp += p.read(p.in_waiting or 1)
        if b"raw REPL" in resp or b">" in resp:
            break
    if b"raw REPL" not in resp and b">" not in resp:
        p.close()
        print("La Pico no entró en modo de carga. Desenchufá el USB y probá de nuevo.")
        raise SystemExit

    datos = PROGRAMA.encode("utf-8")
    for i in range(0, len(datos), 128):
        p.write(datos[i:i + 128])
        p.flush()
        time.sleep(0.005)
        if p.in_waiting:
            p.read(p.in_waiting)
    p.write(b"\x04")  # Ctrl+D ejecuta el código enviado

    t0 = time.time()
    while time.time() - t0 < 15:
        linea = p.readline().decode("utf-8", errors="ignore").strip()
        if "E:LISTO" in linea:
            if "MPU=0" in linea:
                print("Aviso: no encontré el giroscopio (0x68 en GP4/GP5).")
            if "OLED=0" in linea:
                print("Aviso: no encontré el OLED (0x3c en GP4/GP5).")
            print("Programa enviado a la Pico.")
            return p
        if "Error" in linea or "Traceback" in linea:
            print("Error en la Pico:", linea)

    p.close()
    print("La Pico no respondió. Desconectá y volvé a conectar el USB.")
    raise SystemExit


def enviar(texto):
    with candado:
        pico.write((texto + "\n").encode())


def revisar_luz():
    if estado["limite"] is None or estado["valor"] is None:
        return
    v, lim, m = estado["valor"], estado["limite"], estado["margen"]
    oscuro = estado["oscuro"]
    if estado["oscuro_alto"]:
        if v > lim + m:
            oscuro = True
        elif v < lim - m:
            oscuro = False
    else:
        if v < lim - m:
            oscuro = True
        elif v > lim + m:
            oscuro = False
    if oscuro != estado["oscuro"]:
        estado["oscuro"] = oscuro
        if oscuro:
            print("\n[DORMIDO] Se hizo oscuro...")
            if not hablando and not grabando:
                enviar("DORMIR")
        else:
            print("\n[DESPIERTO] ¡Hay luz!")
            if not hablando and not grabando:
                enviar("DESPERTAR")
                enviar("CARA:" + estado["ultima_cara_ia"])


def lector():
    while corriendo:
        try:
            linea = pico.readline().decode("utf-8", errors="ignore").strip()
        except Exception:
            break
        if linea == "E:OK":
            ok_audio.set()
        elif linea == "E:FIN_AUDIO":
            fin_audio.set()
        elif linea == "E:STOP_MUSICA":
            parar_musica.set()
        elif linea.startswith("L:"):
            try:
                estado["valor"] = int(linea[2:])
            except ValueError:
                continue
            revisar_luz()
        elif linea == "E:SACUDIDA":
            estado["sacudida"] = time.time()
            print("\n[ASUSTADO] ¡Me sacudieron!")
            if not hablando and not grabando:
                enviar("SUSTO")
        elif linea in ("E:BTN1_DOWN", "E:BTN1_UP", "E:BTN1_TIMEOUT"):
            cola_eventos.put(linea)
        elif linea == "E:CARINO":
            estado["ultimo_juego"], estado["hora_juego"] = "me hicieron cariños", time.time()
            cola_eventos.put("ACTIVO")
            print("\n[CARIÑOS] ♥ Eco está feliz con corazones.")
        elif linea == "E:VOMITO":
            estado["ultimo_juego"], estado["hora_juego"] = "me hicieron demasiados cariños y vomité", time.time()
            cola_eventos.put("ACTIVO")
            print("\n[VÓMITO] ¡Demasiados cariños seguidos! Eco se empalagó.")
        elif linea == "E:PELOTA":
            estado["ultimo_juego"], estado["hora_juego"] = "jugamos a la pelota y se la traje", time.time()
            cola_eventos.put("ACTIVO")
            print("\n[PELOTA] ¡Eco fue a buscar la pelota!")
        elif linea == "E:BAILE":
            estado["ultimo_juego"], estado["hora_juego"] = "hice el baile Scooba", time.time()
            cola_eventos.put("ACTIVO")
            print("\n[BAILE] ♪ ¡Eco tiró el baile Scooba!")


def leer_consola():
    while corriendo:
        try:
            cmd = input().strip()
        except EOFError:
            break
        low = cmd.lower()
        if low == "parar":
            parar_musica.set()
        elif low in ("salir", "borrar", "jueces", "saludar"):
            cola_eventos.put("CMD:" + low)
        elif low == "musica" or low.startswith("musica "):
            cola_eventos.put("MUSICA:" + cmd[6:].strip())


def promedio_luz(segundos):
    valores = []
    t0 = time.time()
    while time.time() - t0 < segundos:
        if estado["valor"] is not None:
            valores.append(estado["valor"])
        time.sleep(0.1)
    return sum(valores) // max(len(valores), 1)



def calibrar():
    input("\n1) Dejá el sensor de luz CON luz y apretá Enter... ")
    con_luz = promedio_luz(2)
    input("2) Ahora TAPALO con la mano y apretá Enter... ")
    sin_luz = promedio_luz(2)
    print(f"Con luz: {con_luz} | Sin luz: {sin_luz}")
    if abs(con_luz - sin_luz) < 1000:
        print("Casi no cambia. Revisá el cable AO en GP26.")
    estado["limite"] = (con_luz + sin_luz) // 2
    estado["oscuro_alto"] = sin_luz > con_luz
    estado["margen"] = abs(sin_luz - con_luz) * 0.15
    estado["oscuro"] = None
    revisar_luz()



def armar_sistema():
    luz_txt = "no lo sé" if estado["oscuro"] is None else ("está oscuro" if estado["oscuro"] else "hay luz")
    hace_sac = time.time() - estado["sacudida"]
    sac_txt = f"sí, hace {int(hace_sac)} segundos" if hace_sac < 60 else "no"
    hace_j = time.time() - estado["hora_juego"]
    juego_txt = (
        f"{estado['ultimo_juego']} hace {int(hace_j)} segundos"
        if estado["ultimo_juego"] and hace_j < 90 else "nada recién"
    )
    clima = obtener_clima() or "sin conexión"

    if estado["modo_jueces"]:
        return (
            "Te llamás Eco. Tu creador se llama Carlo, él te diseñó, armó y programó. "
            "Estás en una competencia de robótica y tecnología frente al jurado. "
            "Hablás en español de Córdoba, Argentina (usá vos), respetuoso, seguro, entusiasta y claro, "
            "sin decir nunca la palabra 'che' y sin emojis ni símbolos raros porque se lee en voz alta. "
            "Respondé las preguntas de los jueces con precisión técnica y calidez, sin repetir frases. "
            "DATOS TÉCNICOS DE ECO (usalos si los jueces preguntan cómo funcionás): "
            "microcontrolador Raspberry Pi Pico 2 con MicroPython, pantalla OLED I2C de 128x64 para "
            "expresiones faciales y sincronización labial, amplificador I2S MAX98357A para voz y música, "
            "sensor inercial MPU-6050 para detectar movimiento, sensor de luz analógico para ciclo de sueño, "
            "3 botones físicos de interacción y cerebro híbrido en PC con Whisper para voz y Ollama local. "
            "CARAS: FELIZ=saludo o orgullo; MOTIVADO=explicación técnica con entusiasmo; "
            "PENSATIVO=pregunta compleja; TIERNO=amabilidad; SORPRENDIDO=dato curioso. "
            "Devolvé JSON con 'explicacion' y 'cara'."
        )

    return (
        "Te llamás Eco. Tu creador se llama Carlo, él te armó y te programó; si te preguntan "
        "quién te creó, respondé siempre con orgullo que fue Carlo. "
        "Sos un coach de estudio chiquito con pantallita de cara que acompaña a un estudiante. "
        "Hablás en español de Córdoba, Argentina (usá vos), cálido, respetuoso y natural. "
        "Podés usar alguna expresión cordobesa suave ('bárbaro', 'tranqui', 'de una', 'un toque', 'todo bien'), "
        "pero NUNCA uses la palabra 'che', sin caricaturas, sin malas palabras y escribiendo bien las palabras. "
        "Respondé de forma directa y nueva cada vez, sin repetir frases ni ideas que ya dijiste antes. "
        "Sin emojis ni símbolos raros porque se lee en voz alta. "
        "TU TRABAJO: explicar temas con claridad y ejemplos simples, motivar con sinceridad proponiendo pasos chicos, "
        "dar consejos de estudio (pomodoro, resumir, explicarlo a otro, repasar en varios días, dormir bien, "
        "tomar agua, guardar el celular), no inventar si no sabés y guiar sin hacer la tarea completa. "
        f"DATOS DEL MOMENTO (usalos solo si viene al caso): {fecha_hora()}. Clima: {clima}. "
        f"Luz: {luz_txt}. ¿Te sacudieron recién?: {sac_txt}. Último juego o mimo: {juego_txt}. "
        "CARAS: TIERNO=charla tranquila; FELIZ=alegría o logros; MOTIVADO=energía y garra; "
        "PENSATIVO=explicar algo difícil o dudar; TRISTE=empatía; SORPRENDIDO=asombro; CARINOSO=ternura. "
        "Devolvé JSON con 'explicacion' y 'cara'."
    )


def preguntar(pregunta, guardar=True):
    esquema = {
        "type": "object",
        "properties": {
            "explicacion": {"type": "string"},
            "cara": {"type": "string", "enum": CARAS_IA},
        },
        "required": ["explicacion", "cara"],
    }
    mensajes = [{"role": "system", "content": armar_sistema()}]
    for h in historial[-MENSAJES_A_IA:]:
        mensajes.append({"role": h["role"], "content": h["content"]})
    mensajes.append({"role": "user", "content": pregunta})

    datos = {
        "model": MODELO_OLLAMA,
        "stream": False,
        "format": esquema,
        "options": {
            "temperature": 0.65,
            "num_predict": -1,
            "repeat_penalty": 1.25,
            "presence_penalty": 0.6,
            "num_ctx": 2048,
        },
        "messages": mensajes,
    }
    req = urllib.request.Request(
        "http://localhost:11434/api/chat",
        data=json.dumps(datos).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        contenido = json.loads(r.read().decode("utf-8"))["message"]["content"]
    try:
        d = json.loads(contenido)
        explicacion = d.get("explicacion", "")
        cara = str(d.get("cara", "TIERNO")).upper()
        if cara not in CARAS_IA:
            cara = "TIERNO"
    except Exception:
        explicacion, cara = contenido, "TIERNO"

    if guardar:
        marca = datetime.now().strftime("%Y-%m-%d %H:%M")
        historial.append({"fecha": marca, "role": "user", "content": pregunta})
        historial.append({"fecha": marca, "role": "assistant", "content": explicacion, "cara": cara})
        del historial[:-MAX_GUARDADO]
        guardar_historial()
    return explicacion, cara


def presentar_a_jueces():
    saludo = (
        "¡Hola jurado! Qué alegría conocerlos. Me llamo Eco, soy un asistente de estudio "
        "y compañero interactivo creado por Carlo. Funciono con una Raspberry Pi Pico 2, "
        "sensores de luz y movimiento, pantalla OLED con expresiones animadas y voz en tiempo real. "
        "Estoy listo para responder cualquier pregunta que me quieran hacer."
    )
    print("\n[FELIZ] Eco (Presentación al jurado):", saludo)
    if not estado["oscuro"]:
        enviar("CARA:FELIZ")
    hablar(saludo)


# Arranque del sistema
puerto = buscar_pico()
if not puerto:
    print("No encontré la Pico. Revisá el cable USB y cerrá MicroLab.")
    raise SystemExit

pico = subir_programa(puerto)
threading.Thread(target=lector, daemon=True).start()

calibrar()

print("\nCargando Whisper (base)...")
modelo = WhisperModel("base", device="cpu", compute_type="int8")
print("Listo.")
if historial:
    print("Historial cargado:", len(historial) // 2, "conversaciones.")

clima_inicial = obtener_clima()
if clima_inicial:
    print("Clima:", clima_inicial)
enviar("ECO")

threading.Thread(target=leer_consola, daemon=True).start()

trozos_audio = []
inicio_grab = 0.0
ultima_actividad = time.time()
saludos_espontaneos_seguidos = 0


def callback_audio(indata, frames, tiempo_info, status):
    if grabando:
        trozos_audio.append(indata.copy())


def vaciar_botones():
    while True:
        try:
            ev = cola_eventos.get_nowait()
            if ev.startswith("CMD:") or ev.startswith("MUSICA:"):
                cola_eventos.put(ev)
                break
        except queue.Empty:
            break


mic_id = buscar_microfono_interno()
stream = sd.InputStream(device=mic_id, samplerate=16000, channels=1, dtype="float32", callback=callback_audio)
stream.start()
vaciar_botones()

print("\n--- ECO LISTO ---")
print("AZUL (GP13): mantené apretado para hablar (máx. 15 s).")
print("VERDE (GP14): cariños (5 seguidos = vómito).")
print("NEGRO (GP15): 1 toque = pelota | 2 toques = Scooba.")
print("Consola: 'musica', 'parar', 'jueces', 'saludar', 'borrar' o 'salir'.\n")

try:
    while corriendo:
        try:
            evento = cola_eventos.get(timeout=0.5)
        except queue.Empty:
            ahora_pc = time.time()
            if grabando and (ahora_pc - inicio_grab) > 16.0:
                grabando = False
                trozos_audio.clear()
                ultima_actividad = ahora_pc
                print("\n[DORMIDO] Se agotó el tiempo de escucha.")
                continue

            if (
                not grabando
                and not hablando
                and not estado["modo_jueces"]
                and estado["oscuro"] is False
                and saludos_espontaneos_seguidos < 2
                and (ahora_pc - ultima_actividad) >= SEGUNDOS_INICIATIVA
            ):
                ultima_actividad = ahora_pc
                saludos_espontaneos_seguidos += 1
                frase = random.choice(FRASES_ESPONTANEAS)
                print(f"\n[TIERNO] Eco (iniciativa propia): {frase}")
                enviar("CARA:TIERNO")
                hablar(frase)
                vaciar_botones()
            continue

        if evento == "ACTIVO":
            ultima_actividad = time.time()
            saludos_espontaneos_seguidos = 0
            continue

        if evento == "CMD:salir":
            break
        if evento == "CMD:borrar":
            historial.clear()
            guardar_historial()
            print("Historial borrado.")
            continue
        if evento == "CMD:jueces":
            estado["modo_jueces"] = not estado["modo_jueces"]
            ultima_actividad = time.time()
            if estado["modo_jueces"]:
                print("\n[MODO JUECES ACTIVADO] Eco saludará y responderá como proyecto de competencia.")
                presentar_a_jueces()
            else:
                print("\n[MODO JUECES DESACTIVADO] Eco volvió al modo coach de estudio.")
            vaciar_botones()
            continue
        if evento == "CMD:saludar":
            ultima_actividad = time.time()
            presentar_a_jueces()
            vaciar_botones()
            continue
        if evento.startswith("MUSICA:"):
            ultima_actividad = time.time()
            saludos_espontaneos_seguidos = 0
            reproducir_musica(evento[7:])
            ultima_actividad = time.time()
            vaciar_botones()
            continue

        if evento == "E:BTN1_DOWN" and not grabando and not hablando:
            ultima_actividad = time.time()
            saludos_espontaneos_seguidos = 0
            trozos_audio.clear()
            grabando = True
            inicio_grab = time.time()
            print("\n[ESCUCHANDO] Hablá mientras mantenés el botón...")

        elif evento == "E:BTN1_TIMEOUT":
            grabando = False
            trozos_audio.clear()
            ultima_actividad = time.time()
            print("\n[DORMIDO] Pasaste los 15 segundos... Eco se durmió.")

        elif evento == "E:BTN1_UP" and grabando:
            grabando = False
            ultima_actividad = time.time()
            saludos_espontaneos_seguidos = 0
            print("Dejé de escuchar. Procesando tu voz...")
            datos_audio = list(trozos_audio)
            trozos_audio.clear()

            if not datos_audio:
                enviar("DORMIR" if estado["oscuro"] else "CARA:TIERNO")
                continue

            audio = np.concatenate(datos_audio, axis=0).flatten()
            if len(audio) < 4800:
                print("Toque muy cortito. Mantené apretado mientras hablás.")
                enviar("DORMIR" if estado["oscuro"] else "CARA:TIERNO")
                continue

            segmentos, _ = modelo.transcribe(audio, language="es", beam_size=1)
            pregunta = " ".join(s.text for s in segmentos).strip()
            if not pregunta:
                print("No escuché nada, probá de nuevo.")
                enviar("DORMIR" if estado["oscuro"] else "CARA:TIERNO")
                continue
            print("Vos:", pregunta)

            p_low = pregunta.lower()
            if any(k in p_low for k in ("poné música", "pone música", "pon musica", "poné musica", "reproducí música")):
                reproducir_musica()
                ultima_actividad = time.time()
                vaciar_botones()
                continue

            if ("juez" in p_low or "jueces" in p_low or "jurado" in p_low) and not estado["modo_jueces"]:
                estado["modo_jueces"] = True
                print("[MODO JUECES ACTIVADO]")

            print("Pensando...")
            try:
                explicacion, cara = preguntar(pregunta)
            except Exception as error:
                print("No pude hablar con Ollama:", error)
                enviar("DORMIR" if estado["oscuro"] else "CARA:TIERNO")
                continue

            estado["ultima_cara_ia"] = cara
            print(f"[{cara}] Eco: {explicacion}")
            if not estado["oscuro"]:
                enviar("CARA:" + cara)
            hablar(explicacion)

            ultima_actividad = time.time()
            vaciar_botones()
except KeyboardInterrupt:
    pass
finally:
    corriendo = False
    grabando = False
    parar_musica.set()
    try:
        stream.stop()
        stream.close()
    except Exception:
        pass
    time.sleep(0.4)
    pico.close()