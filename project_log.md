### 📝 Registro: [v0.1.0] - Primera versión del código compartido
- **date-time**: 2026-12-28 13:49:43
- **Problema**:
	- HackLM y el Sandbox repetían catálogo, runners, miniaturas y visores.
- **Causa**:
	- No había un repositorio común.
- **Solución**:
	- `common/`, `data/` y `names.py` vienen de HackLM; `media/` y `web/` unifican los visores de los dos proyectos.

### 📝 Registro: [v0.1.1] - Miniaturas 3D con poca memoria y reintento
- **date-time**: 2026-12-28 18:00:52
- **Problema**:
	- Al abrir varios objetos 3D en el VPS (961 MB de RAM) Linux cerró MySQL por falta de memoria.
	- Una miniatura que fallaba una vez no se volvía a intentar nunca.
- **Causa**:
	- El renderizador procesaba la malla entera en `float64` / `int64`: 889 MB con 1.374.000 triángulos, y se dibujaban dos a la vez.
	- El fallo quedaba en un `.failed` y en el `.json` de datos.
- **Solución**:
	- `mesh_preview.py`: dibujo por trozos en 32 bits (889 → 125 MB, misma imagen), uno a la vez, tope de 240 MB y `oom_score_adj` 1000 en Linux.
	- `previews.py`: un fallo no se guarda y se reintenta al volver a pedirlo; `variant` devuelve `("none",)` en vez del archivo entero.
	- `media.js`: botón «Generar vista previa», solo cuando no hay miniatura.
	- Tests: memoria con una malla densa, un dibujo a la vez y reintento tras un fallo.


### 📝 Registro: [v0.1.2] - Playground común de HackLM y el Sandbox
- **date-time**: 2026-12-31 11:43:08
- **Problema**:
	- Las dos webs necesitan el mismo playground sin duplicar código.
- **Causa**:
	- El Sandbox tenía uno propio, solo suyo, y HackLM ninguno.
- **Solución**:
	- `web/playground/` (interfaz), `common/runners/bench_playground.py` (generación) y `media/docs.py::plain_text` (texto de los adjuntos).


### 📝 Registro: [v0.1.3] - Tildes de Whisper, voz en Windows y vídeo con poca tarjeta
- **date-time**: 2027-01-01 18:23:29
- **Problema**:
	- En Windows, las transcripciones salían con las tildes rotas («sÃ¡bados») y Piper no se podía instalar.
	- Algunos modelos se descargaban sin sus pesos y un clip tardaba 9 minutos en una tarjeta de 8 GB.
- **Causa**:
	- La salida de `whisper-cli` se leía con la codificación del sistema; Piper 1.2 no tiene versión para Windows.
	- `hf_download_files` quitaba los `.bin` aunque no hubiera `.safetensors`; Windows presta memoria del equipo a la tarjeta en vez de dar error.
- **Solución**:
	- `bench_stt.py`: la salida se lee en UTF-8. `catalog.json` 2.3.6: `piper-tts` 1.3.0.
	- `hf_download_files`: conserva los `.bin` de las carpetas sin `.safetensors`.
	- `bench_playground.py::make_video`: con menos de 12 GB reparte el modelo entre la tarjeta y el equipo (90 s por clip).


### 📝 Registro: [v0.1.4] - El generador del playground cuenta cómo va
- **date-time**: 2027-01-02 16:36:23
- **Problema**:
	- Una generación no decía por qué paso iba.
- **Causa**:
	- Los programas de cada grupo apagan las barras de progreso, y lo que imprimen no sale de la caja hasta el final.
- **Solución**:
	- `bench_playground.py`: `Live` escribe fase y paso en el archivo `PLAYGROUND_LIVE`; `watch_bars` recoge las barras de tqdm (imagen, vídeo, 3D), `Watched` las de sd-cli y whisper-cli, y `tell_heard` las de faster-whisper. Sin esa variable no escribe nada.
