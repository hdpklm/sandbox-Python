"""3D benchmark: a model served by Ollama builds objects from basic solids; each one is exported to STL and scored.

Run inside the sandbox: benchmark_kinds.build_cad_runner appends the `main(config)` call to this source.
Quality: the requested pieces are there (40 %) and each one is where the recipe says (60 %);
single-piece objects are checked against their expected dimensions instead.
"""
import json
import math
import os
import re
import time
import urllib.request

SEGMENTS = 32
TOUCH_TOLERANCE = 1.0
SHAPES = ("box", "cylinder", "sphere", "cone", "pyramid", "prism")
FORMAT = """Devuelve SOLO un JSON con esta forma: {"parts": [ ... ]}.
Formatos de pieza (el campo "name" es el nombre de la lista):
{"name": "...", "shape": "box" | "pyramid" | "prism", "size": [x, y, z], "position": [x, y, z]}
{"name": "...", "shape": "cylinder" | "cone", "radius": r, "height": h, "axis": "x" | "y" | "z", "position": [x, y, z]}
{"name": "...", "shape": "sphere", "radius": r, "position": [x, y, z]}
Coordenadas en milímetros: z es la altura y el suelo está en z=0; "delante" es +x; los lados son +y y -y.
"position" es el CENTRO de la pieza, no su base. Una pieza de alto H apoyada en el suelo tiene z = H/2.
Para poner la pieza B encima de la pieza A: z de B = z de A + alto de A / 2 + alto de B / 2.
Las piezas deben tocarse formando un solo objeto."""


def prompt_for(item):
	pieces = "\n".join(f'- {count} x {shape} llamado "{name}" ({dims}): {hint}' for shape, count, name, dims, _rule, hint in item["parts"])
	return f"Construye {item['name']} usando exactamente estas piezas:\n{pieces}\n\n{FORMAT}"


def positive(value):
	if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 10000:
		raise ValueError("bad dimension")
	return float(value)


def vector(value):
	if not isinstance(value, list) or len(value) != 3 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or abs(v) > 10000 for v in value):
		raise ValueError("bad vector")
	return [float(v) for v in value]


def parse_parts(text):
	"""Valid pieces of the answer; broken ones are dropped (and so lower the score)."""
	found = re.search(r"\{.*\}", text or "", re.DOTALL)
	if not found:
		return []
	try:
		raw = json.loads(found.group(0)).get("parts")
	except (ValueError, AttributeError):
		return []
	parts = []
	for part in raw[:60] if isinstance(raw, list) else []:
		try:
			shape = str(part["shape"]).lower()
			if shape not in SHAPES:
				continue
			clean = {"name": str(part.get("name") or "").strip().lower()[:40], "shape": shape, "position": vector(part["position"])}
			if shape in ("box", "pyramid", "prism"):
				clean["size"] = [positive(v) for v in vector(part["size"])]
			else:
				clean["radius"] = positive(part["radius"])
				if shape != "sphere":
					clean["height"] = positive(part["height"])
					clean["axis"] = str(part.get("axis") or "z").lower()
					if clean["axis"] not in ("x", "y", "z"):
						clean["axis"] = "z"
			parts.append(clean)
		except (KeyError, TypeError, ValueError):
			continue
	return parts


def bounds(part):
	if "size" in part:
		half = [s / 2 for s in part["size"]]
	elif part["shape"] == "sphere":
		half = [part["radius"]] * 3
	else:
		half = [part["radius"]] * 3
		half["xyz".index(part["axis"])] = part["height"] / 2
	return [(c - h, c + h) for c, h in zip(part["position"], half)]


def touching(a, b):
	return all(a[i][0] <= b[i][1] + TOUCH_TOLERANCE and b[i][0] <= a[i][1] + TOUCH_TOLERANCE for i in range(3))


def follows(rule, a, b):
	"""Whether the piece with bounds `a` is placed as `rule` says relative to the piece with bounds `b`."""
	if not touching(a, b):
		return False
	center = [(low + high) / 2 for low, high in a]
	other = [(low + high) / 2 for low, high in b]
	if rule == "on":
		return a[2][0] >= b[2][1] - 2 * TOUCH_TOLERANCE
	if rule == "under":
		return a[2][1] <= b[2][0] + 2 * TOUCH_TOLERANCE
	if rule == "above":
		return center[2] > other[2]
	if rule == "front":
		return center[0] > other[0] and abs(center[1] - other[1]) <= (b[1][1] - b[1][0]) / 2
	if rule == "back":
		return center[0] < other[0] and abs(center[1] - other[1]) <= (b[1][1] - b[1][0]) / 2
	if rule == "side":
		return abs(center[1] - other[1]) >= (b[1][1] - b[1][0]) / 4
	if rule == "base":
		return center[2] < other[2] and (abs(center[0] - other[0]) > 1 or abs(center[1] - other[1]) > 1)
	return True


def placement(item, parts):
	"""Share of the requested pieces that are where the recipe says (matched by name and shape)."""
	free = list(parts)
	chosen = {}
	for shape, count, name, _dims, _rule, _hint in item["parts"]:
		mine = [p for p in free if p["shape"] == shape and p.get("name", "").startswith(name)][:count]
		chosen[name] = mine
		for p in mine:
			free.remove(p)
	good = 0
	for _shape, _count, name, _dims, rule, _hint in item["parts"]:
		if not rule:
			good += len(chosen[name])
			continue
		kind, target = rule.split(":")
		# The target may be repeated (one roof per tower): any of them counts.
		targets = [bounds(t) for t in chosen.get(target, [])]
		good += sum(any(follows(kind, bounds(p), t) for t in targets) for p in chosen[name])
	return good / sum(entry[1] for entry in item["parts"])


def dimensions(expected, parts):
	"""Share of the three outer dimensions within 5 % of the requested ones."""
	if not parts:
		return 0.0
	boxes = [bounds(p) for p in parts]
	size = [max(b[i][1] for b in boxes) - min(b[i][0] for b in boxes) for i in range(3)]
	return sum(abs(size[i] - expected[i]) <= expected[i] * 0.05 for i in range(3)) / 3


def score(item, parts):
	wanted = {}
	for entry in item["parts"]:
		wanted[entry[0]] = wanted.get(entry[0], 0) + entry[1]
	have = {}
	for part in parts:
		have[part["shape"]] = have.get(part["shape"], 0) + 1
	matched = sum(min(count, have.get(shape, 0)) for shape, count in wanted.items())
	composition = matched / max(sum(wanted.values()), len(parts), 1)
	shape_ok = dimensions(item["bbox"], parts) if item.get("bbox") else placement(item, parts)
	return round(100 * (0.4 * composition + 0.6 * shape_ok), 1)


def triangles(part):
	cx, cy, cz = part["position"]
	shape = part["shape"]
	if shape in ("box", "pyramid", "prism"):
		x, y, z = (s / 2 for s in part["size"])
		base = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z)]
		if shape == "box":
			points = base + [(px, py, z) for px, py, _ in base]
			faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
		elif shape == "pyramid":
			points = base + [(0, 0, z)]
			faces = [(0, 2, 1), (0, 3, 2), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
		else:
			# Triangular prism: ridge along y.
			points = base + [(0, -y, z), (0, y, z)]
			faces = [(0, 2, 1), (0, 3, 2), (0, 1, 4), (2, 3, 5), (1, 2, 5), (1, 5, 4), (3, 0, 4), (3, 4, 5)]
		return [[(cx + points[i][0], cy + points[i][1], cz + points[i][2]) for i in face] for face in faces]

	radius = part["radius"]
	out = []
	if shape == "sphere":
		def point(i, j):
			lat = math.pi * i / (SEGMENTS // 2) - math.pi / 2
			lon = 2 * math.pi * j / SEGMENTS
			return (cx + radius * math.cos(lat) * math.cos(lon), cy + radius * math.cos(lat) * math.sin(lon), cz + radius * math.sin(lat))

		for i in range(SEGMENTS // 2):
			for j in range(SEGMENTS):
				a, b, c, d = point(i, j), point(i, j + 1), point(i + 1, j + 1), point(i + 1, j)
				if i > 0:
					out.append([a, b, c])
				if i < SEGMENTS // 2 - 1:
					out.append([a, c, d])
		return out

	half = part["height"] / 2

	def place(u, v, w):
		# Cyclic permutation of the local axes, so the triangles keep facing outwards.
		x, y, z = {"z": (u, v, w), "x": (w, u, v), "y": (v, w, u)}[part["axis"]]
		return (cx + x, cy + y, cz + z)

	for j in range(SEGMENTS):
		a0, a1 = 2 * math.pi * j / SEGMENTS, 2 * math.pi * (j + 1) / SEGMENTS
		p0 = (radius * math.cos(a0), radius * math.sin(a0))
		p1 = (radius * math.cos(a1), radius * math.sin(a1))
		out.append([place(0, 0, -half), place(*p1, -half), place(*p0, -half)])
		if shape == "cone":
			out.append([place(*p0, -half), place(*p1, -half), place(0, 0, half)])
		else:
			out.append([place(*p0, -half), place(*p1, -half), place(*p1, half)])
			out.append([place(*p0, -half), place(*p1, half), place(*p0, half)])
			out.append([place(0, 0, half), place(*p0, half), place(*p1, half)])
	return out


def export_stl(path, name, parts):
	with open(path, "w", encoding="ascii") as f:
		f.write(f"solid {name}\n")
		for part in parts:
			for a, b, c in triangles(part):
				u = [b[i] - a[i] for i in range(3)]
				v = [c[i] - a[i] for i in range(3)]
				n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
				length = math.sqrt(sum(x * x for x in n)) or 1.0
				f.write("facet normal %.5f %.5f %.5f\nouter loop\n" % tuple(x / length for x in n))
				for point in (a, b, c):
					f.write("vertex %.4f %.4f %.4f\n" % point)
				f.write("endloop\nendfacet\n")
		f.write(f"endsolid {name}\n")


def keep_output(folder, name, kind, caption, write):
	"""Keeps one generated sample so the user can judge its quality: saved in folder (given by the Sandbox) and listed
	in its outputs.json. Never fails the benchmark."""
	if not folder:
		return
	try:
		os.makedirs(folder, exist_ok=True)
		write(os.path.join(folder, name))
		manifest = os.path.join(folder, "outputs.json")
		items = []
		if os.path.isfile(manifest):
			with open(manifest, encoding="utf-8") as f:
				items = json.load(f)
		items.append({"file": name, "kind": kind, "caption": caption})
		with open(manifest, "w", encoding="utf-8") as f:
			json.dump(items, f, ensure_ascii=False)
	except Exception as exc:
		print("[WARN] No se pudo guardar " + name + ": " + str(exc), flush=True)


def write_live(cfg, percent, status):
	tmp = cfg["live_file"] + ".tmp"
	try:
		with open(tmp, "w", encoding="utf-8") as f:
			json.dump({"percent": percent, "status": status}, f)
		os.replace(tmp, cfg["live_file"])
	except OSError:
		pass


def ask(cfg, prompt, num_predict):
	body = json.dumps({"model": cfg["model"], "prompt": prompt, "stream": False, "format": "json", "think": False,
		"options": {"temperature": 0, "num_predict": num_predict}}).encode()
	req = urllib.request.Request(cfg["url"] + "/api/generate", data=body, headers={"Content-Type": "application/json"})
	with urllib.request.urlopen(req, timeout=cfg["timeout"]) as res:
		data = json.loads(res.read().decode("utf-8"))
	return str(data.get("response", "")), int(data.get("eval_count") or 0)


def main(cfg):
	print("[START] 3D | Model=" + cfg["model"], flush=True)
	write_live(cfg, 1, "Cargando el modelo")
	try:
		ask(cfg, 'Responde {"ok": true}', 8)
	except Exception as exc:
		print("[ERROR] Cannot load the model: " + str(exc), flush=True)
		raise SystemExit(2)
	folder = os.path.join("3d_outputs", re.sub(r"[^A-Za-z0-9._-]", "-", cfg["model"]))
	os.makedirs(folder, exist_ok=True)
	items = cfg["objects"]
	scores, times, exported, errors, tokens = [], [], 0, 0, 0
	started = time.time()
	for index, item in enumerate(items):
		write_live(cfg, max(2, int(100 * index / len(items))), f"Construyendo {item['id']} ({index + 1} de {len(items)})")
		begin = time.time()
		try:
			answer, count = ask(cfg, prompt_for(item), cfg["num_predict"])
		except Exception as exc:
			errors += 1
			scores.append(0.0)
			print(f"[WARN] {item['id']}: {exc}", flush=True)
			continue
		tokens += count
		parts = parse_parts(answer)
		if parts:
			export_stl(os.path.join(folder, item["id"] + ".stl"), item["id"], parts)
			exported += 1
		times.append(time.time() - begin)
		scores.append(score(item, parts))
		if parts:
			keep_output(cfg.get("output_dir"), item["id"] + ".stl", "model3d", f"{item['id']} · calidad {scores[-1]}",
				lambda path: export_stl(path, item["id"], parts))
		print(f"[OBJECT] {item['id']} quality={scores[-1]} pieces={len(parts)} seconds={times[-1]:.1f}", flush=True)
	if errors == len(items):
		print("[ERROR] Every object failed", flush=True)
		raise SystemExit(3)
	write_live(cfg, 100, "Finalizado")
	spent = sum(times)
	metrics = {
		# Only exported objects count for the speed: an unreadable answer is not an object.
		"rate": round(exported / spent * 60, 2) if spent else 0.0,
		"pass": round(sum(scores) / len(scores), 1),
		"objects": len(items),
		"exported": exported,
		"seconds_per_object": round(spent / max(1, len(times)), 1),
		"tokens_per_second": round(tokens / max(0.001, spent), 1),
	}
	print(f"[DONE] 3D finished in {time.time() - started:.1f}s | STL en {folder}", flush=True)
	print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)
