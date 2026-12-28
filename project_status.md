# Project Status - sandbox-Python v0.1.1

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
