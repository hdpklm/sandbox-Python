"""Small versions of a generated file, made once and kept beside it, so a page shows what it is without downloading it:
a WebP picture (image, video frame, 3D object, first PDF page) and a few facts (size, duration, waveform, first lines).

Everything is best effort: a missing tool (ffmpeg, pypdfium2) or a damaged file gives no preview, never an error."""
import base64
import io
import json
import re
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path

from . import docs, mesh_preview
from .kinds import extension_of, kind_of

THUMB_SIZE = 360
# Full-screen version: enough for a big monitor at a fraction of a PNG's weight.
VIEW_SIZE = 1600
PAGE_WIDTH = 1100
BLUR_SIZE = 12
PEAKS = 96
PEAK_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
AUDIO_RATE = 8000
MAX_AUDIO_SECONDS = 1200
INFO_VERSION = 1
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Opening a gallery asks for dozens of previews at once: only two are made at a time, and each one only once.
_slots = threading.BoundedSemaphore(2)
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
# When each file last failed: requests that were already waiting for it share that answer, a later one tries again.
_failed: dict[str, float] = {}
# pdfium is not thread-safe.
_pdf_lock = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
	with _locks_guard:
		if len(_locks) > 2000:
			_locks.clear()
		return _locks.setdefault(str(path), threading.Lock())


def ffmpeg_program() -> str:
	"""ffmpeg of the imageio-ffmpeg package (requirements.txt), else one on the PATH; "" when there is none."""
	try:
		import imageio_ffmpeg
		return imageio_ffmpeg.get_ffmpeg_exe()
	except Exception:
		return shutil.which("ffmpeg") or ""


def _ffmpeg(*arguments, timeout: int = 40):
	program = ffmpeg_program()
	if not program:
		return None
	try:
		return subprocess.run([program, "-hide_banner", "-nostdin", *arguments], capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
	except (OSError, subprocess.TimeoutExpired):
		return None


def _write(target: Path, data: bytes) -> None:
	target.parent.mkdir(parents=True, exist_ok=True)
	part = target.with_name(f"{target.name}.{threading.get_ident()}.part")
	part.write_bytes(data)
	part.replace(target)


def _webp(image, size: int, quality: int = 80) -> bytes:
	frame = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
	frame.thumbnail((size, size))
	out = io.BytesIO()
	frame.save(out, "WEBP", quality=quality)
	return out.getvalue()


# ---------------------------------------------------------------- facts of each kind of file

def video_facts(source: Path) -> dict:
	"""{"dur", "w", "h"} as ffmpeg prints them."""
	done = _ffmpeg("-i", str(source))
	text = done.stderr.decode("utf-8", "replace") if done else ""
	facts = {}
	found = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
	if found:
		facts["dur"] = round(int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]), 2)
	found = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
	if found:
		facts.update(w=int(found[1]), h=int(found[2]))
	return facts


def video_frame(source: Path, duration: float = 0):
	"""A frame a little after the start (the first one is often black) as a Pillow image, or None."""
	from PIL import Image
	for at in ([min(1.0, duration * 0.2)] if duration else []) + [0]:
		done = _ffmpeg("-ss", f"{at:.2f}", "-i", str(source), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")
		if done and done.stdout:
			return Image.open(io.BytesIO(done.stdout))
	return None


def _samples(source: Path):
	"""(mono samples between -1 and 1, seconds of the whole recording), or None."""
	import numpy
	if extension_of(source.name) == "wav":
		try:
			with wave.open(str(source), "rb") as recording:
				rate, frames, channels = recording.getframerate(), recording.getnframes(), recording.getnchannels()
				if recording.getsampwidth() == 2 and rate:
					data = recording.readframes(min(frames, rate * MAX_AUDIO_SECONDS))
					values = numpy.frombuffer(data[:len(data) // (2 * channels) * 2 * channels], dtype="<i2").reshape(-1, channels)
					return values[:, 0].astype(numpy.float32) / 32768, frames / rate
		except (OSError, EOFError, wave.Error):
			pass
	done = _ffmpeg("-t", str(MAX_AUDIO_SECONDS), "-i", str(source), "-ac", "1", "-ar", str(AUDIO_RATE), "-f", "s16le", "-")
	if not done or not done.stdout:
		return None
	values = numpy.frombuffer(done.stdout[:len(done.stdout) // 2 * 2], dtype="<i2").astype(numpy.float32) / 32768
	return values, video_facts(source).get("dur") or len(values) / AUDIO_RATE


def audio_facts(source: Path) -> dict:
	"""{"dur", "peaks"}: peaks is the waveform, one character (0-z) per bar, loudest bar = z."""
	import numpy
	read = _samples(source)
	if read is None:
		return {}
	values, seconds = read
	facts = {"dur": round(seconds, 2)}
	if len(values) >= PEAKS:
		bars = numpy.array([float(numpy.abs(part).max()) for part in numpy.array_split(values, PEAKS)])
		top = float(bars.max())
		levels = numpy.round(bars / top * 35).astype(int) if top > 0.001 else numpy.zeros(PEAKS, dtype=int)
		facts["peaks"] = "".join(PEAK_DIGITS[level] for level in levels)
	return facts


def pdf_pages(source: Path) -> int:
	try:
		import pypdfium2
		with _pdf_lock:
			document = pypdfium2.PdfDocument(str(source))
			try:
				return len(document)
			finally:
				document.close()
	except Exception:
		return 0


def pdf_page(source: Path, number: int, width: int = PAGE_WIDTH):
	"""Page number (from 1) as a Pillow image, or None."""
	try:
		import pypdfium2
		with _pdf_lock:
			document = pypdfium2.PdfDocument(str(source))
			try:
				if not 1 <= number <= len(document):
					return None
				page = document[number - 1]
				# A page may declare a huge or tiny size: the picture is always about this wide, never taller than four times that.
				scale = min(width / max(page.get_width(), 1), width * 4 / max(page.get_height(), 1))
				return page.render(scale=scale).to_pil().convert("RGB")
			finally:
				document.close()
	except Exception:
		return None


# ---------------------------------------------------------------- previews kept beside the file

def _fresh(target: Path, source: Path) -> bool:
	return target.is_file() and target.stat().st_mtime >= source.stat().st_mtime


def expects_picture(name: str) -> bool:
	"""Whether a file of this kind should have a thumbnail."""
	return extension_of(name) == "pdf" or kind_of(name) in ("video", "model3d") or (kind_of(name) == "image" and extension_of(name) != "svg")


def _picture(source: Path):
	"""(Pillow image that represents the file, facts), either may be empty."""
	from PIL import Image
	kind, extension = kind_of(source.name), extension_of(source.name)
	if extension == "pdf":
		return pdf_page(source, 1, THUMB_SIZE * 2), {"pages": pdf_pages(source)}
	if kind == "video":
		facts = video_facts(source)
		return video_frame(source, facts.get("dur") or 0), facts
	if kind == "image" and extension != "svg":
		image = Image.open(source)
		facts = {"w": image.width, "h": image.height}
		if getattr(image, "n_frames", 1) > 1:
			facts["frames"] = image.n_frames
		return image, facts
	return None, {}


def _build(source: Path, folder: Path) -> dict:
	"""Makes the thumbnail and the facts of a file. The facts say if there is a thumbnail ("thumb")."""
	target = folder / (source.name + ".webp")
	kind = kind_of(source.name)
	facts: dict = {}
	try:
		if kind == "model3d":
			if _fresh(target, source) or mesh_preview.preview_isolated(source, target):
				from PIL import Image
				with Image.open(target) as image:
					facts = _blurred(image, {})
		elif kind == "audio":
			facts = audio_facts(source)
		else:
			image, facts = _picture(source)
			if image is not None:
				_write(target, _webp(image, THUMB_SIZE))
				facts = _blurred(image, facts)
				image.close()
			if kind in ("document", "text"):
				facts.update(docs.summary(source))
	except Exception:
		pass
	facts = {key: value for key, value in facts.items() if value not in (None, "", 0)}
	if _fresh(target, source):
		facts["thumb"] = 1
	return facts


def _blurred(image, facts: dict) -> dict:
	"""Adds a tiny copy (about 100 bytes) that travels in the list and fills the box until the thumbnail arrives."""
	data = base64.b64encode(_webp(image, BLUR_SIZE, 40)).decode("ascii")
	return {**facts, "blur": data} if len(data) < 600 else facts


def _info_file(source: Path, folder: Path) -> Path:
	return folder / (source.name + ".json")


def cached_info(source: Path, folder: Path) -> dict | None:
	"""The facts of a file if they were already made; never makes them (for lists of hundreds of files)."""
	path = _info_file(source, folder)
	try:
		if not _fresh(path, source):
			return None
		data = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	if not isinstance(data, dict) or data.get("version") != INFO_VERSION or not isinstance(data.get("info"), dict):
		return None
	# A file without the thumbnail it should have is a failed attempt, to be made again.
	return None if expects_picture(source.name) and not data["info"].get("thumb") else data["info"]


def info(source: Path, folder: Path) -> dict:
	"""The facts of a file, made (with its thumbnail) the first time."""
	source, folder = Path(source), Path(folder)
	found = cached_info(source, folder)
	if found is not None:
		return found
	key, asked = str(_info_file(source, folder)), time.monotonic()
	with _lock_for(_info_file(source, folder)):
		found = cached_info(source, folder)
		if found is not None:
			return found
		if _failed.get(key, 0) > asked:
			return {}
		if kind_of(source.name) == "model3d":
			# It has its own queue (mesh_preview): waiting there does not hold back the other kinds.
			facts = _build(source, folder)
		else:
			with _slots:
				facts = _build(source, folder)
		if expects_picture(source.name) and not facts.get("thumb"):
			if len(_failed) > 2000:
				_failed.clear()
			_failed[key] = time.monotonic()
			return facts
		try:
			_write(_info_file(source, folder), json.dumps({"version": INFO_VERSION, "info": facts}).encode("utf-8"))
		except OSError:
			pass
		return facts


def thumbnail(source: Path, folder: Path) -> Path | None:
	"""The WebP thumbnail of a file, made the first time; None for a file that has none."""
	source, folder = Path(source), Path(folder)
	target = folder / (source.name + ".webp")
	if _fresh(target, source):
		return target
	facts = cached_info(source, folder)
	if facts is not None and facts.get("thumb"):
		# Its picture was deleted (the cache has a maximum size): both are made again.
		_info_file(source, folder).unlink(missing_ok=True)
	info(source, folder)
	return target if _fresh(target, source) else None


def view(source: Path, folder: Path) -> Path | None:
	"""A still image at screen size. None when the original is already light, animated or not an image."""
	source, folder = Path(source), Path(folder)
	if kind_of(source.name) != "image" or extension_of(source.name) in ("svg", "gif") or source.stat().st_size < 200 * 1024:
		return None
	target = folder / (source.name + ".view.webp")
	if _fresh(target, source):
		return target
	with _lock_for(target):
		if _fresh(target, source):
			return target
		try:
			from PIL import Image
			with _slots, Image.open(source) as image:
				if getattr(image, "n_frames", 1) > 1:
					return None
				data = _webp(image, VIEW_SIZE, 86)
			if len(data) >= source.stat().st_size:
				return None
			_write(target, data)
			return target
		except Exception:
			return None


def page(source: Path, folder: Path, number: int) -> Path | None:
	"""One page of a PDF as WebP: a long document only costs the pages that are looked at."""
	source, folder = Path(source), Path(folder)
	if extension_of(source.name) != "pdf" or not 1 <= number <= 2000:
		return None
	target = folder / f"{source.name}.p{number}.webp"
	if _fresh(target, source):
		return target
	with _lock_for(target):
		if _fresh(target, source):
			return target
		with _slots:
			image = pdf_page(source, number)
		if image is None:
			return None
		_write(target, _webp(image, PAGE_WIDTH * 4, 82))
		return target


def gif_to_mp4(source: Path, target: Path, program: str) -> Path | None:
	"""An animated GIF as MP4 (H.264), made once: it plays with controls and weighs far less. None when it cannot be made."""
	if _fresh(target, source):
		return target
	if not program:
		return None
	target.parent.mkdir(parents=True, exist_ok=True)
	part = target.with_suffix(".part.mp4")
	try:
		res = subprocess.run([program, "-y", "-loglevel", "error", "-i", str(source), "-movflags", "+faststart", "-pix_fmt", "yuv420p",
			"-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", str(part)], capture_output=True, timeout=120, creationflags=NO_WINDOW)
	except (OSError, subprocess.TimeoutExpired):
		return None
	if res.returncode != 0 or not part.is_file():
		part.unlink(missing_ok=True)
		return None
	part.replace(target)
	return target


def forget(source: Path, folder: Path) -> None:
	"""Deletes every preview of a file that is being deleted."""
	name = Path(source).name
	for path in Path(folder).glob("*"):
		if path.name.startswith(name + ".") and path.is_file():
			path.unlink(missing_ok=True)


def number(value) -> int:
	try:
		return int(value)
	except (TypeError, ValueError):
		return 0


def variant(source: Path, folder: Path, query: dict):
	"""The light version of a file its URL asks for: ("file", path, media type), ("json", data) ("none",) when the picture it asks for cannot be made, or None for the file itself.
	?thumb=1 small picture · ?view=1 screen size · ?page=N of a PDF · ?info=1 its facts · ?doc=1 its text or tables."""
	source, folder = Path(source), Path(folder)
	if number(query.get("info")):
		return "json", info(source, folder)
	if number(query.get("doc")):
		return "json", docs.content(source)
	made = None
	if number(query.get("page")):
		made = page(source, folder, number(query.get("page")))
	elif number(query.get("thumb")):
		made = thumbnail(source, folder)
	elif number(query.get("view")):
		made = view(source, folder)
	if made is not None:
		return "file", made, "image/webp"
	# Never the whole file instead of its picture: a 3D object weighs megabytes and an <img> cannot show it.
	return ("none",) if number(query.get("thumb")) or number(query.get("page")) else None
