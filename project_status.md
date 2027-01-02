# Project Status - sandbox-Python v0.1.4

## Arquitectura: Arquitectura en Capas (biblioteca compartida)
Código común de HackLM (montado en `backend/app/shared`) y del Sandbox (montado en `config/shared`). No conoce cuentas, base de datos ni el servidor que lo usa: cada proyecto pone su propio adaptador.

Reglas: Python ≥ 3.10; `media/` no importa nada de los proyectos; la web usa variables CSS de la página y no depende de `UI`, `I18n` ni de `app.js`.

## Mapeo de Modulos y Responsabilidades
### `common`
- `benchmarks/*.json`, `runners/`, `updates/`, `benchmark_kinds.py`, `cad_runner.py`: Grupos de benchmark y los programas que los ejecutan. HackLM los sirve y el Sandbox los copia en `config/`.
### `data`
- `catalog.json`: Catálogo de motores y modelos.
### `names.py`
- `name_key(name)`, `canonical_model(model)`, `flatten_models(models)`: Reglas para comparar nombres y leer el catálogo.
### `media`
- `kinds.py`: Tipo, MIME y política de seguridad de cada extensión.
- `previews.py::info / cached_info(source, folder)`: Datos de un archivo (forma, duración, forma de onda, páginas, primeras líneas) hechos una vez.
- `previews.py::thumbnail / view / page / gif_to_mp4`: WebP de 360 px, WebP de 1600 px, página de PDF en WebP y GIF en MP4.
- `previews.py::variant(source, folder, query)`: Elige la versión ligera que pide una dirección; `("none",)` si no se pudo hacer (el servidor responde 404).
- `previews.py::forget(source, folder)`: Borra las vistas previas de un archivo.
- `docs.py::content / summary(path)`: CSV, XLSX, DOCX, PPTX, PDF y texto como datos, nunca como HTML.
- `mesh_preview.py::preview_isolated(source, target)`: Dibuja un STL, OBJ o GLB en un proceso aparte, uno a la vez, con límite de tiempo (40 s) y de memoria (240 MB en Linux, que además lo cierra antes que a los demás). Las mallas densas se dibujan por trozos (`draw_dense`, `DepthBuffer`). Un fallo va al log y no se guarda.
- `previews.py::expects_picture(name)`: Si un archivo debe tener miniatura; sin ella no se guardan sus datos y se reintenta la próxima vez.
- `ranges.py::etag_of / parse_range`: `Range` y `ETag` para un servidor que no los tiene.
### `web`
- `media.js::MediaView.card(item, group)`: Tarjeta de un archivo; solo descarga su miniatura.
- `media.js::MediaView.missing(o, kind)`: «Sin vista previa» con el botón «Generar vista previa», que desaparece al conseguirla.
- `media.js::MediaView.open(item, items)`: Visor de tamaño fijo para todos los tipos.
- `viewer3d.js::Viewer3D.mount(stage, url, name, options)`: Visor 3D.
- `media.css`: Estilos `mx-*`.
### `tests`
- `test_media.py`: `python -m unittest discover -s tests`. `samples.py` crea un archivo de cada tipo.

## Dependencias opcionales
`numpy`, `Pillow`, `imageio-ffmpeg` (vídeo y audio comprimido) y `pypdfium2` (PDF). Si falta una, ese tipo se queda sin miniatura, sin error.

### Playground
- `web/playground/core.js` (`Playground.mount(host, config)`): Página, máquinas, modelos, guardado en el navegador y peticiones; cada proyecto le da sus direcciones.
- `web/playground/chat.js`, `code.js`, `documents.js`, `studio.js`: Conversación, editor de proyectos, documentos y generación de imagen, vídeo, 3D y audio.
- `web/playground/formats.js` (`PlaygroundFormats`): Markdown a DOM sin HTML, ZIP, Word, CSV y WAV de 16 kHz.
- `common/runners/bench_playground.py`: Una generación con los cargadores de `bench_<grupo>.py`; lee la petición del JSON de `PLAYGROUND_ITEM` y cuenta cómo va en `PLAYGROUND_LIVE`.
- `media/docs.py::plain_text(path)`: Texto de un documento para un modelo.
