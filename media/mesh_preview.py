"""Preview picture of a 3D object (GLB, OBJ or STL) for the gallery: a small software renderer with numpy and Pillow, so the
web shows what the object is without downloading it (a GLB weighs megabytes) or rendering it in the browser.

Flat-shaded, orthographic, seen from the front-right and above. Small meshes are drawn triangle by triangle, far ones first;
dense ones (a generated mesh has hundreds of thousands of triangles) with a depth buffer filled by their vertices and by
the pixels inside their small triangles, so the picture has no gaps however the vertices are spread.

A dense mesh is drawn in pieces and one at a time, in a process with a memory limit: the server may have less than 1 GB."""
import array
import json
import logging
import math
import os
import re
import struct
import threading
from pathlib import Path

SIZE = 360
SUPERSAMPLE = 2
BACKGROUND = (236, 241, 238)
BASE_COLOR = (150, 172, 196)
DENSE_TRIANGLES = 30000
# A triangle whose box is at most this many (supersampled) pixels is filled by numpy; a bigger one is drawn first with Pillow.
RASTER_MAX = 8
MAX_FILE_BYTES = 80 * 1024 * 1024
# Triangles or vertices handled at once in a dense mesh.
CHUNK = 50000
# Private memory of the drawing process (Linux): over it the preview fails, not the server.
MEMORY_LIMIT = 240 * 1024 * 1024
# Longest wait for another drawing to end; with the drawing itself it stays under the 60 s most proxies allow.
WAIT_SECONDS = 15

_log = logging.getLogger(__name__)
# One drawing at a time in the whole server.
_slot = threading.BoundedSemaphore(1)
AZIMUTH, ELEVATION = math.radians(35), math.radians(22)
LIGHT = (0.4, 0.6, 0.7)

GLB_COMPONENTS = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
GLB_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def accessor(doc: dict, blob: bytes, index: int):
	"""The values of a glTF accessor as an (count, width) array (normalized integers as 0-1 floats)."""
	import numpy
	info = doc["accessors"][index]
	view = doc["bufferViews"][info["bufferView"]]
	dtype = numpy.dtype(GLB_COMPONENTS[info["componentType"]])
	width, count = GLB_WIDTHS[info["type"]], info["count"]
	offset = view.get("byteOffset", 0) + info.get("byteOffset", 0)
	row = dtype.itemsize * width
	stride = view.get("byteStride") or row
	if stride == row:
		data = numpy.frombuffer(blob, dtype=dtype, count=count * width, offset=offset).reshape(count, width)
	else:
		raw = bytearray(blob[offset:offset + stride * count])
		raw.extend(b"\0" * (stride * count - len(raw)))
		data = numpy.frombuffer(bytes(raw), dtype=numpy.uint8).reshape(count, stride)[:, :row].copy().view(dtype).reshape(count, width)
	if info.get("normalized") and dtype.kind in "ui":
		data = data.astype(numpy.float32) / float(numpy.iinfo(dtype).max)
	return data


def node_matrix(node: dict):
	import numpy
	if "matrix" in node:
		return numpy.array(node["matrix"], dtype=numpy.float64).reshape(4, 4).T
	x, y, z, w = node.get("rotation", (0, 0, 0, 1))
	rotation = numpy.array([
		[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
		[2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
		[2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
	matrix = numpy.eye(4)
	matrix[:3, :3] = rotation * numpy.array(node.get("scale", (1, 1, 1)))
	matrix[:3, 3] = node.get("translation", (0, 0, 0))
	return matrix


def load_glb(data: bytes):
	"""(vertices, faces, colors or None) of every triangle primitive of a binary glTF, with its nodes' transforms."""
	import numpy
	if data[:4] != b"glTF":
		raise ValueError("no es un GLB")
	doc, blob, at, view = None, b"", 12, memoryview(data)
	while at + 8 <= len(data):
		length, kind = struct.unpack_from("<II", data, at)
		chunk = view[at + 8:at + 8 + length]
		if kind == 0x4E4F534A:
			doc = json.loads(bytes(chunk).decode("utf-8"))
		elif kind == 0x004E4942 and not blob:
			blob = chunk
		at += 8 + length
	if doc is None:
		raise ValueError("GLB sin JSON")
	nodes = doc.get("nodes") or []
	roots = (doc.get("scenes") or [{}])[doc.get("scene", 0)].get("nodes") if doc.get("scenes") else None
	parts = []

	def visit(index, parent):
		node = nodes[index]
		matrix = parent @ node_matrix(node)
		if "mesh" in node:
			for primitive in doc["meshes"][node["mesh"]]["primitives"]:
				if primitive.get("mode", 4) != 4 or "POSITION" not in primitive["attributes"]:
					continue
				points = accessor(doc, blob, primitive["attributes"]["POSITION"]).astype(numpy.float32)
				points = points @ matrix[:3, :3].T.astype(numpy.float32) + matrix[:3, 3].astype(numpy.float32)
				faces = accessor(doc, blob, primitive["indices"]).reshape(-1, 3).astype(numpy.int32) if "indices" in primitive \
					else numpy.arange(len(points), dtype=numpy.int32).reshape(-1, 3)
				colors = None
				if "COLOR_0" in primitive["attributes"]:
					colors = accessor(doc, blob, primitive["attributes"]["COLOR_0"])[:, :3].astype(numpy.float32)
				parts.append((points, faces, colors))
		for child in node.get("children") or []:
			visit(child, matrix)

	for root in (roots if roots is not None else range(len(nodes))):
		visit(root, numpy.eye(4))
	if not parts:
		raise ValueError("GLB sin triángulos")
	return join(parts)


def join(parts):
	"""One mesh from several primitives (their faces renumbered); colors only if every part has them."""
	import numpy
	if len(parts) == 1:
		return parts[0]
	offset, faces = 0, []
	for points, part_faces, _colors in parts:
		faces.append(part_faces + offset)
		offset += len(points)
	colors = numpy.concatenate([c for _p, _f, c in parts]) if all(c is not None for _p, _f, c in parts) else None
	return numpy.concatenate([p for p, _f, _c in parts]), numpy.concatenate(faces), colors


def load_obj(data: bytes):
	import io
	import numpy
	# Flat arrays: a list of lists of numbers takes ten times more memory.
	points, colors, faces = array.array("f"), array.array("f"), array.array("i")
	for line in io.BytesIO(data):
		fields = line.split()
		if not fields:
			continue
		if fields[0] == b"v" and len(fields) >= 4:
			points.extend(float(n) for n in fields[1:4])
			if len(fields) >= 7:
				colors.extend(float(n) for n in fields[4:7])
		elif fields[0] == b"f" and len(fields) >= 4:
			ids = [int(f.split(b"/")[0]) for f in fields[1:]]
			ids = [i - 1 if i > 0 else len(points) // 3 + i for i in ids]
			for k in range(1, len(ids) - 1):
				faces.extend((ids[0], ids[k], ids[k + 1]))
	if not points or not faces:
		raise ValueError("OBJ vacío")
	table = lambda values, dtype: numpy.frombuffer(values, dtype=dtype).reshape(-1, 3)
	return table(points, numpy.float32), table(faces, numpy.int32), (table(colors, numpy.float32) if len(colors) == len(points) else None)


def load_stl(data: bytes):
	import numpy
	count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
	if len(data) == 84 + 50 * count and count:
		records = numpy.frombuffer(data, dtype=numpy.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=count, offset=84)
		points = records["v"].reshape(-1, 3).astype(numpy.float32)
	else:
		values = array.array("f")
		for found in re.finditer(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data):
			values.extend(float(n) for n in found.groups())
		points = numpy.array(values, dtype=numpy.float32).reshape(-1, 3)
	if len(points) < 3:
		raise ValueError("STL vacío")
	return points, numpy.arange(len(points) // 3 * 3, dtype=numpy.int32).reshape(-1, 3), None


def load_mesh(path: Path):
	"""(vertices, faces, colors, up axis) of a GLB, OBJ or STL file; the CAD files (OBJ, STL) have z up, a GLB y up."""
	if path.stat().st_size > MAX_FILE_BYTES:
		raise ValueError("fichero demasiado grande")
	data = path.read_bytes()
	extension = path.suffix.lower()
	if extension == ".glb":
		return (*load_glb(data), "y")
	if extension == ".obj":
		return (*load_obj(data), "z")
	if extension == ".stl":
		return (*load_stl(data), "z")
	raise ValueError("formato no admitido")


def view_space(vertices, up: str):
	"""Vertices centred, scaled into the unit sphere and turned to the view: x right, y up, z towards the camera."""
	import numpy
	v = vertices
	if up == "z":
		v = numpy.stack([v[:, 0], v[:, 2], -v[:, 1]], axis=1)
	low, high = v.min(axis=0), v.max(axis=0)
	v = ((v - (low + high) / 2) / max(float(numpy.linalg.norm(high - low)) / 2, 1e-9)).astype(numpy.float32)
	ca, sa, ce, se = math.cos(AZIMUTH), math.sin(AZIMUTH), math.cos(ELEVATION), math.sin(ELEVATION)
	turn_y = numpy.array([[ca, 0, sa], [0, 1, 0], [-sa, 0, ca]])
	tilt_x = numpy.array([[1, 0, 0], [0, ce, se], [0, -se, ce]])
	return v @ (turn_y.T @ tilt_x.T).astype(numpy.float32)


def shade(normals):
	"""Light of each normal (turned to face the camera): a key light and an ambient part."""
	import numpy
	light = numpy.array(LIGHT) / numpy.linalg.norm(LIGHT)
	flipped = numpy.where(normals[:, 2:3] < 0, -normals, normals)
	return numpy.clip(0.32 + 0.68 * numpy.clip(flipped @ light, 0, 1), 0, 1)


def triangle_samples(px, py, depth, faces, size):
	"""(x, y, depth, face) of every pixel centre inside the small triangles; the numbers of the triangles too big for it."""
	import numpy
	tx, ty = px[faces], py[faces]
	x0 = numpy.floor(tx.min(axis=1)).astype(numpy.int64)
	y0 = numpy.floor(ty.min(axis=1)).astype(numpy.int64)
	width = numpy.floor(tx.max(axis=1)).astype(numpy.int64) - x0 + 1
	height = numpy.floor(ty.max(axis=1)).astype(numpy.int64) - y0 + 1
	small = (width <= RASTER_MAX) & (height <= RASTER_MAX)
	face_depth = depth[faces].mean(axis=1)
	found = []
	rows = numpy.nonzero(small)[0]
	for i in range(RASTER_MAX):
		rows_i = rows[width[rows] > i]
		if not len(rows_i):
			break
		for j in range(RASTER_MAX):
			sel = rows_i[height[rows_i] > j]
			if not len(sel):
				break
			cx, cy = x0[sel] + i + 0.5, y0[sel] + j + 0.5
			ax, ay, bx, by, qx, qy = tx[sel, 0], ty[sel, 0], tx[sel, 1], ty[sel, 1], tx[sel, 2], ty[sel, 2]
			d = (by - qy) * (ax - qx) + (qx - bx) * (ay - qy)
			valid = d != 0
			d = numpy.where(valid, d, 1.0)
			l1 = ((by - qy) * (cx - qx) + (qx - bx) * (cy - qy)) / d
			l2 = ((qy - ay) * (cx - qx) + (ax - qx) * (cy - qy)) / d
			inside = valid & (l1 >= -1e-9) & (l2 >= -1e-9) & (1 - l1 - l2 >= -1e-9)
			hit = sel[inside]
			found.append((x0[hit] + i, y0[hit] + j, face_depth[hit], hit))
	big = numpy.nonzero(~small)[0]
	if not found:
		empty = numpy.zeros(0, dtype=numpy.int64)
		return empty, empty, numpy.zeros(0), empty, big
	x, y, z, face = (numpy.concatenate(part) for part in zip(*found))
	return x, y, z, face, big


def face_normals(v, faces):
	"""Unit normal of each triangle (zero for one without area)."""
	import numpy
	first = v[faces[:, 0]]
	normals = numpy.cross(v[faces[:, 1]] - first, v[faces[:, 2]] - first)
	norms = numpy.linalg.norm(normals, axis=1, keepdims=True)
	return normals / numpy.where(norms == 0, 1, norms)


def pieces(count: int):
	return (slice(at, min(at + CHUNK, count)) for at in range(0, count, CHUNK))


def draw_triangles(image, v, px, py, faces, colors, base):
	"""A small mesh: each triangle with its flat colour, far ones first."""
	import numpy
	from PIL import ImageDraw
	face_light = shade(face_normals(v, faces))
	face_color = (colors[faces].mean(axis=1) if colors is not None else numpy.tile(base, (len(faces), 1))) * face_light[:, None]
	draw = ImageDraw.Draw(image)
	for f in numpy.argsort(v[faces][:, :, 2].mean(axis=1)):
		rgb = tuple(int(x) for x in numpy.clip(face_color[f] * 255, 0, 255))
		draw.polygon([(px[i], py[i]) for i in faces[f]], fill=rgb)


def vertex_colors(v, faces, colors, base):
	"""Lit colour (0-255) of each vertex, from the normals of the triangles around it."""
	import numpy
	normals = numpy.zeros((len(v), 3), dtype=numpy.float32)
	for piece in pieces(len(faces)):
		part = faces[piece]
		weights = face_normals(v, part)
		low = int(part.min())
		flat = part.ravel() - low
		for k in range(3):
			added = numpy.bincount(flat, weights=numpy.repeat(weights[:, k], 3))
			normals[low:low + len(added), k] += added
	found = numpy.empty((len(v), 3), dtype=numpy.uint8)
	for piece in pieces(len(v)):
		length = numpy.linalg.norm(normals[piece], axis=1, keepdims=True)
		light = shade(normals[piece] / numpy.where(length == 0, 1, length))
		found[piece] = numpy.clip((colors[piece] if colors is not None else base) * light[:, None] * 255, 0, 255)
	return found


class DepthBuffer:
	"""The picture of a dense mesh, built piece by piece: each pixel keeps the colour of the nearest point that fell on it."""

	def __init__(self, picture):
		import numpy
		self.size = picture.shape[0]
		self.picture = picture.reshape(-1, 3)
		self.depth = numpy.full(self.size * self.size, -numpy.inf, dtype=numpy.float32)

	def add(self, x, y, z, rgb):
		import numpy
		keep = numpy.nonzero((x >= 0) & (x < self.size) & (y >= 0) & (y < self.size))[0]
		pixel = y[keep].astype(numpy.int64) * self.size + x[keep]
		z = z[keep].astype(numpy.float32)
		nearer = z >= self.depth[pixel]
		pixel, z, keep = pixel[nearer], z[nearer], keep[nearer]
		# Far first, near last: where several fall on one pixel the last assigned is the nearest.
		order = numpy.argsort(z, kind="stable")
		pixel = pixel[order]
		self.depth[pixel] = z[order]
		self.picture[pixel] = rgb[keep[order]]


def draw_dense(image, v, px, py, faces, colors, base):
	"""A dense mesh: one depth buffer filled by the vertices (3 x 3 squares) and by the pixels inside the small triangles."""
	import numpy
	from PIL import Image, ImageDraw
	size = image.width
	color = vertex_colors(v, faces, colors, base)
	face_color = lambda part: color[part].astype(numpy.float32).mean(axis=1).astype(numpy.uint8)
	big = []
	for piece in pieces(len(faces)):
		tx, ty = px[faces[piece]], py[faces[piece]]
		spans = [numpy.floor(t.max(axis=1)) - numpy.floor(t.min(axis=1)) + 1 for t in (tx, ty)]
		big.append(numpy.nonzero((spans[0] > RASTER_MAX) | (spans[1] > RASTER_MAX))[0] + piece.start)
	big = numpy.concatenate(big)
	if len(big):
		draw = ImageDraw.Draw(image)
		rgbs = face_color(faces[big])
		for at in numpy.argsort(v[faces[big]][:, :, 2].mean(axis=1)):
			draw.polygon([(px[i], py[i]) for i in faces[big[at]]], fill=tuple(int(x) for x in rgbs[at]))
	buffer = DepthBuffer(numpy.array(image))
	for piece in pieces(len(faces)):
		x, y, z, face, _big = triangle_samples(px, py, v[:, 2], faces[piece], size)
		buffer.add(x, y, z, face_color(faces[piece])[face])
	for piece in pieces(len(v)):
		x, y = px[piece].astype(numpy.int32), py[piece].astype(numpy.int32)
		for dx in (-1, 0, 1):
			for dy in (-1, 0, 1):
				buffer.add(x + dx, y + dy, v[piece, 2], color[piece])
	return Image.fromarray(buffer.picture.reshape(size, size, 3))


def render(vertices, faces, colors, up: str = "y"):
	"""The preview as a Pillow image of SIZE x SIZE."""
	import numpy
	from PIL import Image
	v = view_space(vertices, up)
	size = SIZE * SUPERSAMPLE
	scale = size * 0.46
	px = v[:, 0] * scale + size / 2
	py = size / 2 - v[:, 1] * scale
	base = numpy.array(BASE_COLOR, dtype=numpy.float32) / 255.0
	image = Image.new("RGB", (size, size), BACKGROUND)
	if len(faces) <= DENSE_TRIANGLES:
		draw_triangles(image, v, px, py, faces, colors, base)
	else:
		image = draw_dense(image, v, px, py, faces, colors, base)
	return image.resize((SIZE, SIZE), Image.LANCZOS)


def write_preview(source: Path, target: Path) -> None:
	"""Writes the preview of the 3D file source to target (WebP); raises when it cannot be read or drawn."""
	vertices, faces, colors, up = load_mesh(source)
	if not len(faces) or faces.max() >= len(vertices):
		raise ValueError("triángulos no válidos")
	image = render(vertices, faces, colors, up)
	target.parent.mkdir(parents=True, exist_ok=True)
	# One temporary file per thread: the gallery and the popup may ask for the same preview at once.
	part = target.with_name(f"{target.name}.{threading.get_ident()}.part")
	image.save(part, "WEBP", quality=85)
	part.replace(target)


def preview(source: Path, target: Path) -> bool:
	"""write_preview(), but False instead of an error."""
	try:
		write_preview(source, target)
		return True
	except Exception:
		return False


def limit_process() -> None:
	"""This process gets a memory limit and becomes the first one Linux ends if memory runs out, before the database or the web."""
	try:
		Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")
	except OSError:
		pass
	try:
		import resource
		resource.setrlimit(resource.RLIMIT_DATA, (MEMORY_LIMIT, MEMORY_LIMIT))
	except (ImportError, OSError, ValueError):
		pass


def preview_isolated(source: Path, target: Path, timeout: int = 40) -> bool:
	"""write_preview() in a child process with limits: a mesh that crashes the renderer or eats the memory kills only that process,
	never the web server. A failure is written in the log and leaves nothing behind: the next request tries again."""
	import subprocess
	import sys
	if not _slot.acquire(timeout=WAIT_SECONDS):
		_log.warning("3D preview of %s: another one is still being drawn", source.name)
		return False
	try:
		target.parent.mkdir(parents=True, exist_ok=True)
		# Each thread of the maths library reserves its own memory.
		environment = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
		done = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(source), str(target)], env=environment,
			capture_output=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
		if done.returncode == 0 and target.is_file():
			return True
		reason = done.stderr.decode("utf-8", "replace").strip()[-300:] or f"exit {done.returncode}"
	except (OSError, subprocess.TimeoutExpired) as error:
		reason = str(error)
	finally:
		_slot.release()
	_log.warning("3D preview of %s failed: %s", source.name, reason)
	return False


if __name__ == "__main__":
	import sys
	limit_process()
	try:
		write_preview(Path(sys.argv[1]), Path(sys.argv[2]))
	except Exception as error:
		sys.exit(f"{type(error).__name__}: {error}")
