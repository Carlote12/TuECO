# Eco

I built Eco to have a study buddy on my desk. It chats with me, helps me review, and keeps me company while I do homework.

## What it does

* **Talks and makes faces:** changes expressions based on the topic. Its mouth moves along with the sound.
* **Sleeps in the dark:** checks the room's brightness. When I turn off the lights, it rests; once the room gets bright again, it wakes up.
* **Feels shakes:** moving it too fast scares it, and its eyes follow the tilt.
* **Plays music:** plays tracks from the `musica` folder (mp3, wav, ogg, m4a, or flac). If the file name has *Gangnam*, *Macarena*, or *Scooba*, it does a different dance.
* **Starts chats on its own:** after 3 minutes of quiet, it shares a quick pep talk.
* **Remembers things:** saves our talks in `historial_eco.json` to keep the flow going.
* **Judge mode:** switches to a technical profile for robotics contests.

## How I wired everything

| Part | Pico 2 Pins 
| :--- | :--- 
| 128x64 OLED screen | GP4 (SDA), GP5 (SCL) 
| MPU-6050 sensor | GP4 (SDA), GP5 (SCL) 
| MAX98357A amp | GP10 (SCK), GP11 (WS), GP12 (SD) 
| Light sensor | GP26 
| Buttons | GP13, GP14, and GP15 

## Controls

### Physical buttons

* **Blue (GP13):** hold it down while speaking (up to 15 seconds).
* **Green (GP14):** tap to pet it. Five quick taps in a row make it feel sick and throw up.
* **Black (GP15):** one tap plays fetch. Two fast taps start the Scooba dance.

While a song is playing, pressing any button stops it right away.

### Console commands

* `musica` or `musica <name>`: starts a song (also works by saying *"poné música"*).
* `parar`: stops the current track.
* `jueces`: turns contest mode on or off (triggers automatically if you mention the judges).
* `saludar`: plays its official intro speech.
* `borrar`: wipes old chat history.
* `salir`: shuts everything down cleanly.

## What you need

1. Python 3.10 or newer.
2. A Raspberry Pi Pico 2 with MicroPython installed.
3. **Ollama** running on your PC with this model:

```bash
ollama pull llama3.2:3b
```

4. Install the Python packages:

```bash
pip install av edge-tts faster-whisper numpy pyserial sounddevice
```

Internet is only needed for voice and weather. The AI runs completely offline.

## How I start it

1. Plug the Pico 2 into USB and close Thonny or MicroLab so the port stays free.
2. Drop some songs into the `musica` folder if I want to see it dance.
3. Run the script:

```bash
python eco.py
```

4. Calibrate the light sensor in two steps: first uncovered, then covered with my hand.
5. Once `--- ECO LISTO ---` shows up, it is ready to go.

---

## How I built the code inside

I split the job between two devices linked by USB. My computer handles the heavy work (AI, voice, and web) while the Pico 2 controls the hardware live. Everything lives in a single file.

### 1. Settings and folders

I put the main settings at the top. That way I can swap the model, voice, city, or shake limit in seconds. It also creates the `musica` folder if it is missing.

```python
MODELO_OLLAMA = "llama3.2:3b"
VOZ_ECO = "es-AR-TomasNeural"
UMBRAL_SACUDIDA = 15000
SEGUNDOS_INICIATIVA = 180

MAX_GUARDADO = 30
MENSAJES_A_IA = 6
ARCHIVO_HISTORIAL = os.path.join(BASE_DIR, "historial_eco.json")
CARPETA_MUSICA = os.path.join(BASE_DIR, "musica")
os.makedirs(CARPETA_MUSICA, exist_ok=True)
```

### 2. The Pico 2 firmware (`PROGRAMA`)

The `PROGRAMA` variable holds all the MicroPython code as plain text. As soon as my script starts, it pushes this code straight to the board.

#### Hardware and smart buttons
I set up the light pin, the I2C bus (screen and motion sensor), and the I2S speaker. On boot, I read each button's resting state (`rep1`, `rep2`, `rep3`). That lets them work no matter how I wired them.

```python
luz = ADC(26)
i2c = I2C(0, sda=Pin(4), scl=Pin(5), freq=400000)

b1 = Pin(13, Pin.IN)
b2 = Pin(14, Pin.IN)
b3 = Pin(15, Pin.IN)
sleep(0.05)
rep1, rep2, rep3 = b1.value(), b2.value(), b3.value()

audio = I2S(0, sck=Pin(10), ws=Pin(11), sd=Pin(12),
            mode=I2S.TX, bits=16, format=I2S.MONO, rate=16000, ibuf=8192)
```

#### Drawings and smooth lip-sync
I wrote basic shape helpers (`rrect`, `circ`, `arco`, `corazon`) to draw faces and animations.

Refreshing the whole screen while Eco speaks would make the sound stutter. Instead, `mostrar_boca()` only redraws the tiny box around the mouth.

```python
def mostrar_boca():
    if not hay_oled:
        return
    try:
        for p in (4, 5, 6):
            i2c.writeto(0x3c, bytes([0x80, 0xB0 + p, 0x80, 0x09, 0x80, 0x13]))
            i = 128 * p + 55
            i2c.writeto(0x3c, b"\x40" + buf_oled[i:i + 19])
    except Exception:
        pass
```

#### Getting audio over USB (`recibir_audio`)
The board asks for sound in 200-byte chunks by replying `E:OK`. I pause `Ctrl+C` briefly because raw audio bytes can include `0x03`, which would stop MicroPython by mistake.

When talking, it checks volume every 75 ms to pick how wide the mouth opens. During music, it updates the dance every 180 ms and quits if any key gets pressed.

```python
def recibir_audio(total, estilo=""):
    micropython.kbd_intr(-1)
    ...
    while rest > 0:
        if estilo and (b1.value() != rep1 or b2.value() != rep2 or b3.value() != rep3):
            print("E:STOP_MUSICA")
            break
        datos = sys.stdin.buffer.read(200 if rest > 200 else rest)
        rest -= len(datos)
        if rest > 0:
            print("E:OK")
        ...
        audio.write(buf)
```

#### Main board loop
Every 10 milliseconds it checks PC commands, reads the three buttons, polls the motion sensor, and sends light readings with `L:`. If a sudden move beats the limit, it fires `E:SACUDIDA` and shifts the pupils.

```python
if hay_mpu and not b1_act:
    x, y, z = leer_mov()
    cambio = abs(x - anterior[0]) + abs(y - anterior[1]) + abs(z - anterior[2])
    if not en_susto and cambio > UMBRAL and ticks_diff(ahora, ultimo_susto) > 1500:
        print("E:SACUDIDA")
        ultimo_susto = ahora
```

### 3. Auto-upload over USB

To skip opening extra tools, my script finds the board using Raspberry Pi's official USB ID (`0x2E8A`). Then it stops old scripts with `Ctrl+C`, enters **Raw REPL** with `Ctrl+A`, sends `PROGRAMA`, and runs it with `Ctrl+D`.

```python
def buscar_pico():
    for p in serial.tools.list_ports.comports():
        if p.vid == 0x2E8A:
            return p.device
    return None
```

```python
p.write(b"\x03\x03")   # Stop any old script
p.write(b"\x01")       # Enter Raw REPL
# Send PROGRAMA in 128-byte chunks...
p.write(b"\x04")       # Start the code on the board
```

### 4. Background reader and light calibration

`lector()` runs nonstop in the background listening to the USB cable. Depending on the message, it unlocks audio chunks, flags shakes, or drops button clicks into `cola_eventos`.

```python
def lector():
    while corriendo:
        linea = pico.readline().decode("utf-8", errors="ignore").strip()
        if linea == "E:OK":
            ok_audio.set()
        elif linea.startswith("L:"):
            estado["valor"] = int(linea[2:])
            revisar_luz()
        elif linea in ("E:BTN1_DOWN", "E:BTN1_UP", "E:BTN1_TIMEOUT"):
            cola_eventos.put(linea)
```

In `calibrar()`, I sample light for two seconds uncovered and two seconds covered. I find the midpoint and add a 15% buffer (`margen`). That keeps Eco from flickering awake and asleep over a small shadow.

```python
estado["limite"] = (con_luz + sin_luz) // 2
estado["oscuro_alto"] = sin_luz > con_luz
estado["margen"] = abs(sin_luz - con_luz) * 0.15
```

### 5. Voice, music, and mic

* `buscar_microfono_interno()` skips virtual inputs (like *Stereo Mix*) and picks the real mic.
* `hablar()` builds an MP3 in RAM with **Edge-TTS**.
* `reproducir_musica()` picks a song and matches the dance style from its file name.
* `decodificar_a_pcm()` converts any audio to 16 kHz mono using `av` so the Pico can play it straight away.
* `enviar_pcm()` streams those bytes in 200-byte packets, waiting for `ok_audio` each time.

```python
def decodificar_a_pcm(fuente):
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    pcm = bytearray()
    with av.open(fuente) as cont:
        for frame in cont.decode(audio=0):
            for r in resampler.resample(frame):
                pcm.extend(r.to_ndarray().tobytes())
    return bytes(pcm)
```

### 6. Memory and live weather

I save the last 30 messages in `historial_eco.json`, but only send the latest 6 to the AI so replies stay fast.

With `obtener_clima()`, I pull the forecast from Open-Meteo and cache it for 10 minutes (`600` seconds) to avoid extra web calls.

```python
def obtener_clima():
    ahora = time.time()
    if clima_cache["texto"] and ahora - clima_cache["hora"] < 600:
        return clima_cache["texto"]
    # Fetch Open-Meteo forecast and format it
```

### 7. The AI brain (`armar_sistema` and `preguntar`)

Before every reply, `armar_sistema()` feeds Eco live context: time, weather, light, recent shakes, and games. When `modo_jueces
