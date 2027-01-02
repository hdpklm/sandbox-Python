"""Benchmark groups this Sandbox can measure, and how each kind of group is run.

A group is a JSON file in config/benchmarks/. Adding a benchmark = adding a file (and the matching group in HackLM):
- kind "exec": the engine's own program does the work. It is started inside the sandbox as
  `<program> -m <model file> --benchmark <group> --task <task>` and prints one line
  `[METRICS_OUTPUT] {"rate": 1.2, ...}` with numeric metrics. "required" lists the metrics that must be present.
  The program is `bench_<group>.py` or `benchmark.py` (run with Python) or the engine's executable, in the engine folder.
- kind "quiz": questions asked to the model served by Ollama; the share of right answers is the "pass" metric.
- kind "cad": the Ollama model builds "objects" from basic solids; they are exported to STL and scored (cad_runner.py).
"""
import base64
import json
import os
import re
import shutil
import sys

DEFS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmarks")
SPEED_GROUP = "speed"
KINDS = ("exec", "quiz", "cad")


# Ollama endpoint; override with SANDBOX_OLLAMA_URL to use a dedicated instance
OLLAMA_URL = os.environ.get("SANDBOX_OLLAMA_URL", "http://localhost:11434").rstrip("/")

def definitions(defs_dir=None):
	"""Valid group definitions keyed by group slug; broken files are skipped."""
	found = {}
	folder = defs_dir or DEFS_DIR
	if not os.path.isdir(folder):
		return found
	for name in sorted(os.listdir(folder)):
		if not name.endswith(".json"):
			continue
		try:
			with open(os.path.join(folder, name), "r", encoding="utf-8") as file:
				item = json.load(file)
		except (OSError, ValueError):
			continue
		group = item.get("group") if isinstance(item, dict) else None
		if not isinstance(group, str) or group == SPEED_GROUP or item.get("kind") not in KINDS:
			continue
		if item["kind"] == "quiz" and not item.get("questions"):
			continue
		if item["kind"] == "cad" and not item.get("objects"):
			continue
		found[group] = item
	return found


def definition(group, defs_dir=None):
	return definitions(defs_dir).get(group)


def advertised_groups(defs_dir=None):
	"""Groups sent to HackLM in the hello message (speed is always there)."""
	return [SPEED_GROUP] + sorted(definitions(defs_dir))


RUNNERS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runners")
RUNNER_MARK = "# sandbox-bundled-runner"


# Quality groups reuse the program of their speed group (same engine, same model, another metric).
RUNNER_FOR = {"sttq": "stt"}


def runner_folder(engine):
	"""Folder of an engine's own runners: the shared files only allow letters, digits, _ and - in folder names."""
	return re.sub(r"[^A-Za-z0-9_-]", "_", str(engine or "").lower())


def install_bundled_runner(engine_dir, group, runners_dir=None):
	"""Copies the runner shipped with the Sandbox for `group` into the engine folder; None when there is none.

	A program the engine brought itself is never overwritten: only copies carrying RUNNER_MARK are refreshed."""
	runner = RUNNER_FOR.get(group, group)
	source = os.path.join(runners_dir or RUNNERS_DIR, f"bench_{runner}.py")
	# An engine with its own way of running the group (runners/<engine>/, "sd.cpp" -> "sd_cpp") is never handed the generic runner.
	own = os.path.join(runners_dir or RUNNERS_DIR, runner_folder(os.path.basename(os.path.normpath(engine_dir))), f"bench_{runner}.py")
	if os.path.isfile(own):
		source = own
	target = os.path.join(engine_dir, f"bench_{runner}.py")
	# An engine that is not installed never gets a folder here: a folder holding only the runner and its samples looked
	# like an installed engine (Hunyuan3D announced without its code, "No module named 'hy3dgen'").
	if not os.path.isfile(source) or not os.path.isdir(engine_dir):
		return None
	try:
		with open(source, "rb") as file:
			data = file.read()
		if os.path.isfile(target):
			with open(target, "rb") as file:
				if RUNNER_MARK.encode() not in file.read(200):
					return target
		with open(target, "wb") as file:
			file.write(data)
		# Sample inputs some runners need (audio clips), next to the copied program.
		samples = os.path.join(runners_dir or RUNNERS_DIR, "samples")
		if os.path.isdir(samples):
			shutil.copytree(samples, os.path.join(engine_dir, "samples"), dirs_exist_ok=True)
		# The 3D input pictures live in the shared updates/samples_3D folder (next to runners/): copied as samples_3D/.
		pictures = os.path.join(os.path.dirname(os.path.normpath(runners_dir or RUNNERS_DIR)), "updates", "samples_3D")
		if os.path.isdir(pictures):
			shutil.copytree(pictures, os.path.join(engine_dir, "samples_3D"), dirs_exist_ok=True)
	except OSError:
		return None
	return target


def find_exec(engine_dir, motor, group, fallback=None):
	"""The program of an engine that knows `group`: a script named for the group, a generic one, its executable or the bundled runner."""
	for name in (f"bench_{group}.py", "benchmark.py"):
		path = os.path.join(engine_dir, name)
		if os.path.isfile(path):
			return install_bundled_runner(engine_dir, group) if name != "benchmark.py" and _is_bundled(path) else path
	# The run.bat an install recipe leaves behind starts the engine and ignores the benchmark arguments.
	if fallback and os.path.basename(fallback).lower() in ("run.bat", "run.sh"):
		return install_bundled_runner(engine_dir, group) or fallback
	return fallback or install_bundled_runner(engine_dir, group)


# What the Sandbox itself puts in an engine folder next to the engine's own files: folders of the copied runner...
BUNDLED_ENTRIES = ("samples", "samples_3D", "__pycache__")
# ...and the files of its install recipe (config/recipes/engines/<engine>). On keitoai engines/hunyuan3d held only the
# runner, its samples and recipe.json, never the engine's code, and was announced as installed ("No module named 'hy3dgen'").
RECIPE_FILES = ("recipe.json", "setup.sh", "run.sh", "setup.bat", "run.bat")


def only_bundled(engine_dir):
	"""True when the folder holds nothing of the engine: only copied runners and their samples (or nothing at all)."""
	try:
		names = os.listdir(engine_dir)
	except OSError:
		return False
	for name in names:
		path = os.path.join(engine_dir, name)
		if name in BUNDLED_ENTRIES and os.path.isdir(path):
			continue
		if name in RECIPE_FILES and os.path.isfile(path):
			continue
		if name.startswith("bench_") and name.endswith(".py") and _is_bundled(path):
			continue
		return False
	return True


def _is_bundled(path):
	try:
		with open(path, "rb") as file:
			return RUNNER_MARK.encode() in file.read(200)
	except OSError:
		return False


# The sandbox wrapper starts programs with an empty environment: Python scripts get their package folders and cache
# locations injected by this launcher (a base64 JSON argument) before the script runs.
LAUNCHER = ("import base64,json,os,runpy,sys;c=json.loads(base64.b64decode(sys.argv[1]));os.environ.update(c['env']);"
	"i=next((k for k,x in enumerate(sys.path) if x.lower().endswith(('site-packages','dist-packages'))),len(sys.path));"
	"sys.path[i:i]=[p for p in c['paths'] if p not in sys.path];sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name='__main__')")


def runtime_context(workdir):
	"""Package folders and environment the engine runners need but the empty sandbox environment does not provide."""
	import site
	paths = []
	candidates = []
	try:
		# Python's own order: the user site comes before the interpreter's site-packages.
		candidates += [site.getusersitepackages()] + site.getsitepackages()
	except Exception:
		pass
	candidates.append(os.path.join(getattr(sys, "base_prefix", sys.prefix), "Lib", "site-packages"))
	for path in candidates:
		# Inserted where site-packages normally sit, only package folders: never shadow the interpreter's own modules.
		if path and os.path.basename(path).lower() in ("site-packages", "dist-packages") and os.path.isdir(path) and path not in paths:
			paths.append(path)
	temp = os.path.join(workdir, "tmp")
	os.makedirs(temp, exist_ok=True)
	# Libraries that cache next to their own files (numba, used by rembg/pymatting and librosa; matplotlib) fail when the
	# Python packages are read-only inside the box: their caches go to the writable temp folder instead.
	caches = {"NUMBA_CACHE_DIR": os.path.join(temp, "numba"), "MPLCONFIGDIR": os.path.join(temp, "matplotlib")}
	for folder in caches.values():
		os.makedirs(folder, exist_ok=True)
	env = {"TEMP": temp, "TMP": temp, "HF_HOME": hf_home(), "PYTHONIOENCODING": "utf-8", **caches}
	return {"paths": paths, "env": env}


def hf_home():
	return os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface")


def sandbox_python(platform=None, base_prefix=None, executable=None):
	"""Interpreter to start inside the sandbox."""
	if (platform or sys.platform) == "darwin":
		# In macOS framework builds python3 is a stub that spawns this binary, and the sandbox only allows the program it starts.
		real = os.path.join(base_prefix or sys.base_prefix, "Resources", "Python.app", "Contents", "MacOS", "Python")
		if os.path.isfile(real):
			return real
	return executable or sys.executable


def exec_command(program, python, model_file, group, task, context=None):
	# The chosen prompts reach the runner as BENCH_PROMPTS (JSON list); --task keeps only the group's own task.
	task, numbers = split_task(task)
	items = prompts_of(definition(group), group) if group != SPEED_GROUP else []
	if items:
		context = context or {"paths": [], "env": {}}
		context.setdefault("env", {})["BENCH_PROMPTS"] = json.dumps(chosen_prompts(items, numbers), ensure_ascii=False)
	if program.lower().endswith(".py"):
		command = [python, "-c", LAUNCHER, base64.b64encode(json.dumps(context or {"paths": [], "env": {}}).encode()).decode(), program]
	else:
		command = [program]
	command += ["-m", model_file, "--benchmark", group]
	if task:
		command += ["--task", task]
	return command


def required_present(definition, metrics):
	required = definition.get("required") or (["pass"] if definition["kind"] == "quiz" else [])
	return bool(metrics) and all(isinstance(metrics.get(key), (int, float)) and not isinstance(metrics.get(key), bool) for key in required)


def hf_complete(cache_dir):
	"""A Hugging Face cache folder counts as an installed model only when no download was cut short (*.incomplete blobs)."""
	blobs = os.path.join(cache_dir, "blobs")
	try:
		if any(name.endswith(".incomplete") for name in os.listdir(blobs)):
			return False
		return any(os.scandir(os.path.join(cache_dir, "snapshots")))
	except OSError:
		return False


HEAVY_DUPLICATES = (".ckpt", ".bin", ".onnx", ".msgpack", ".h5", ".pt", ".pth", ".ot")


def hf_download_files(files):
	"""Files worth downloading from a Hugging Face repo: a diffusers repo keeps one copy of its weights (fp16 variants
	when they exist) and skips single-file checkpoints and other formats; any other repo is downloaded whole."""
	names = list(files)
	if "model_index.json" not in names:
		return names
	has_fp16 = {n.replace(".fp16.", ".") for n in names if ".fp16." in n}
	# Some repos only have their weights as .bin: without them the download looks complete and nothing can be loaded.
	light = {os.path.dirname(n) for n in names if n.endswith(".safetensors") and "/" in n}
	keep = []
	for name in names:
		if "/" not in name and name.endswith(".safetensors"):
			continue
		if name.endswith(HEAVY_DUPLICATES) and not (name.endswith(".bin") and "/" in name and os.path.dirname(name) not in light):
			continue
		if name in has_fp16:
			continue
		keep.append(name)
	return keep


def source_kind(url):
	"""How an engine source is installed: "zip" and "exe" are downloads even on github.com; the rest of github.com or *.git is cloned."""
	path = str(url or "").split("?", 1)[0].lower()
	if path.endswith(".zip"):
		return "zip"
	if path.endswith(".exe"):
		return "exe"
	if path.endswith(".git") or "github.com" in path:
		return "git"
	return ""


def python_read_paths():
	"""Folders the engine runners import their packages from (venv, base install, user site): the sandbox must be able to read them."""
	import site
	found = []
	candidates = [sys.prefix, getattr(sys, "base_prefix", sys.prefix), hf_home()]
	try:
		candidates += site.getsitepackages() + [site.getusersitepackages()]
	except Exception:
		pass
	for path in candidates:
		path = os.path.abspath(path) if path else ""
		if path and os.path.isdir(path) and path not in found:
			found.append(path)
	return found


def error_tail(stderr, limit=400):
	"""Last meaningful line(s) of a failed runner's stderr, short enough for the HackLM job list."""
	lines = [line.strip() for line in str(stderr or "").splitlines() if line.strip()]
	marks = [i for i, line in enumerate(lines) if line.startswith("ERROR:")]
	if marks:
		# The runner's message may span several lines (the real cause often follows the first one).
		text = " | ".join([lines[marks[-1]][len("ERROR:"):].strip()] + lines[marks[-1] + 1:])
	else:
		text = " | ".join(lines[-3:])
	return text[:limit]


def group_metrics(captured, total_time):
	"""Numeric metrics as reported by the run, plus its real duration."""
	numbers = {k: float(v) for k, v in (captured or {}).items()
		if isinstance(k, str) and 0 < len(k) <= 40 and isinstance(v, (int, float)) and not isinstance(v, bool) and v == v}
	numbers["total_time_seconds"] = total_time
	return numbers


# The prompts chosen in HackLM travel in the task, after the group's own task: "imagen|p:0,2,5" (numbers in the group's
# prompt list, prompts_of). Short on purpose: a Sandbox accepts at most 80 characters of task.
PICK_RE = re.compile(r"^p:([0-9]{1,3}(?:,[0-9]{1,3}){0,24})$")
QUIZ_PREFIX = "Responde solo con la respuesta corta, sin explicación. "
# Prompts of the text speed benchmark (the engine itself measures it; a Sandbox from 0.1.160 sends the chosen ones).
SPEED_PROMPTS = [
	{"title": "CAD y elementos finitos", "prompt": "Explica los principios fundamentales del diseno CAD mecanico y elementos finitos.", "default": True},
	{"title": "Compiladores", "prompt": "Describe la arquitectura de un compilador de codigo y fases de optimizacion AST.", "default": True},
	{"title": "Octree frente a BVH", "prompt": "Compara el rendimiento de algoritmos de busqueda espacial Octree vs BVH.", "default": True},
	{"title": "Tolerancias GD&T", "prompt": "Redacta un analisis tecnico de tolerancia geometrica y dimensionamiento GDT.", "default": True},
	{"title": "Código", "prompt": "Escribe una función en Python que lea un CSV, agrupe las filas por la columna 'cliente' y devuelva el total de la columna 'importe' de cada uno. Incluye comentarios y un ejemplo de uso.", "system": "Eres un programador senior. Responde con código correcto y bien explicado."},
	{"title": "Documento", "prompt": "Redacta un informe de una página sobre los riesgos de seguridad de conectar dispositivos IoT a la red de una empresa, con introducción, riesgos, medidas y conclusión.", "system": "Eres un consultor de seguridad. Escribe en un tono profesional y claro."},
	{"title": "Resumen", "prompt": "Resume en cinco puntos las ventajas y los inconvenientes de ejecutar modelos de lenguaje en local frente a usarlos en la nube."},
	{"title": "Conversación", "prompt": "Hola, quiero organizar un viaje de tres días a Lisboa con poco presupuesto. ¿Qué me recomiendas visitar cada día?", "system": "Eres un asistente amable y práctico."},
]


def split_task(task):
	"""(the group's own task, [chosen prompt numbers] or None) of a task as HackLM sends it."""
	base, chosen = [], None
	for part in str(task or "").split("|"):
		found = PICK_RE.match(part.strip())
		if found:
			chosen = [int(n) for n in found.group(1).split(",")]
		elif part.strip():
			base.append(part.strip())
	return "|".join(base), chosen


def prompts_of(definition, group=None):
	"""Every prompt a group can run, in order: {title, prompt, system?, image?, audio?, lang?, default?}. A quiz's questions,
	a CAD group's objects, the speed benchmark's SPEED_PROMPTS, or the definition's own "prompts"."""
	if (group or (definition or {}).get("group")) == SPEED_GROUP:
		return [dict(item) for item in SPEED_PROMPTS]
	definition = definition or {}
	if definition.get("kind") == "quiz":
		prefix = definition.get("prefix") or QUIZ_PREFIX
		return [{"title": q["q"][:70], "prompt": q["q"], "system": prefix, "default": True} for q in definition.get("questions") or []]
	if definition.get("kind") == "cad":
		prompt_for = cad_prompt_builder()
		return [{"title": o["name"], "prompt": prompt_for(o) if prompt_for else o["name"], "default": True, "object": o["id"]} for o in definition.get("objects") or []]
	return [dict(item) for item in definition.get("prompts") or [] if isinstance(item, dict)]


def cad_prompt_builder():
	"""cad_runner.prompt_for (the text the model gets for each object); None if cad_runner.py is not next to this file."""
	import importlib.util
	path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cad_runner.py")
	if not os.path.isfile(path):
		return None
	spec = importlib.util.spec_from_file_location("cad_runner_prompts", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return getattr(module, "prompt_for", None)


def chosen_prompts(items, numbers):
	"""The prompts chosen by number (out-of-range ones ignored); the default ones when none is chosen (all if none is)."""
	if numbers:
		picked = [items[n] for n in dict.fromkeys(numbers) if 0 <= n < len(items)]
		if picked:
			return picked
	return [item for item in items if item.get("default")] or list(items)


def pick_questions(definition, task):
	"""Questions for the requested task (area, topic, format), or the ones chosen by number; every question when the task matches none."""
	questions = definition.get("questions") or []
	base, numbers = split_task(task)
	if numbers:
		picked = [questions[n] for n in dict.fromkeys(numbers) if 0 <= n < len(questions)]
		if picked:
			return picked
	wanted = base.strip().lower()
	chosen = [q for q in questions if str(q.get("task", "")).lower() == wanted] if wanted else []
	return chosen or questions


QUIZ_RUNNER = r'''
import json, os, re, time, unicodedata, urllib.request

CFG = json.loads(__CFG__)
URL = CFG["url"]


def write_live(percent, status):
	# Progress is best effort: Windows refuses the swap while the agent is reading the file
	tmp = CFG["live_file"] + ".tmp"
	try:
		with open(tmp, "w", encoding="utf-8") as f:
			json.dump({"percent": percent, "status": status}, f)
		os.replace(tmp, CFG["live_file"])
	except OSError:
		pass


def norm(text):
	text = unicodedata.normalize("NFKD", str(text).lower())
	return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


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


def ask(prompt):
	body = json.dumps({"model": CFG["model"], "prompt": prompt, "stream": False,
		"options": {"temperature": 0, "num_predict": CFG["num_predict"]}}).encode()
	req = urllib.request.Request(URL + "/api/generate", data=body, headers={"Content-Type": "application/json"})
	started = time.time()
	with urllib.request.urlopen(req, timeout=CFG["timeout"]) as res:
		data = json.loads(res.read().decode("utf-8"))
	return str(data.get("response", "")), time.time() - started, int(data.get("eval_count") or 0)


print("[START] Quiz " + CFG["group"] + " | Model=" + CFG["model"], flush=True)
write_live(1, "Cargando el modelo")
try:
	ask("Responde solo OK.")
except Exception as exc:
	print("[ERROR] Cannot load the model: " + str(exc), flush=True)
	raise SystemExit(2)

questions = CFG["questions"]
correct = errors = tokens = 0
latencies = []
# Every question with the model's answer, for the user to read.
transcript = []
started = time.time()
for index, item in enumerate(questions):
	write_live(max(2, int(100 * index / len(questions))), "Pregunta " + str(index + 1) + " de " + str(len(questions)))
	try:
		answer, took, count = ask(CFG["prefix"] + item["q"])
	except Exception as exc:
		errors += 1
		print("[WARN] " + str(exc), flush=True)
		continue
	latencies.append(took)
	tokens += count
	ok = any(norm(a) in norm(answer) for a in item["a"])
	correct += 1 if ok else 0
	transcript.append(("OK" if ok else "MAL") + " · " + item["q"] + "\n  Respuesta del modelo: " + answer.strip() + "\n  Esperado: " + " / ".join(item["a"]))
	print("[QUESTION] " + str(index + 1) + " ok=" + str(ok), flush=True)
total = time.time() - started
if errors == len(questions):
	print("[ERROR] Every question failed", flush=True)
	raise SystemExit(3)
write_live(100, "Finalizado")
keep_output(CFG.get("output_dir"), "respuestas.txt", "text", str(correct) + " de " + str(len(questions)) + " correctas",
	lambda path: open(path, "w", encoding="utf-8").write("\n\n".join(transcript) + "\n"))
metrics = {
	"pass": round(100.0 * correct / len(questions), 1),
	"correct": correct,
	"questions": len(questions),
	"errors": errors,
	"latency": round(sum(latencies) / max(1, len(latencies)), 2),
	"tokens_per_second": round(tokens / max(0.001, sum(latencies)), 1),
}
print("[DONE] Quiz finished in " + format(total, ".2f") + "s", flush=True)
print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)
'''


def build_quiz_runner(definition, model, task, live_file, url=None, output_dir=""):
	"""Python source of the quiz runner, run inside the sandbox against the local Ollama API; the answers go to output_dir."""
	url = url or OLLAMA_URL
	config = {
		"group": definition["group"], "model": model, "live_file": live_file, "url": url, "output_dir": output_dir,
		"questions": pick_questions(definition, task), "num_predict": 96, "timeout": 180,
		"prefix": definition.get("prefix") or "Responde solo con la respuesta corta, sin explicación. ",
	}
	return QUIZ_RUNNER.replace("__CFG__", repr(json.dumps(config, ensure_ascii=False)))


def build_cad_runner(definition, model, task, live_file, url=None, output_dir=""):
	"""Python source of the 3D runner; task names one object, any other value runs all of them. The STL go to output_dir."""
	objects = definition["objects"]
	base, numbers = split_task(task)
	chosen = [objects[n] for n in dict.fromkeys(numbers or []) if 0 <= n < len(objects)] or [o for o in objects if o["id"] == base.strip().lower()]
	config = {"model": model, "live_file": live_file, "url": url or OLLAMA_URL, "objects": chosen or objects,
		"num_predict": 1500, "timeout": 600, "output_dir": output_dir}
	with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "cad_runner.py"), encoding="utf-8") as f:
		source = f.read()
	return source + f"\n\nmain(json.loads({json.dumps(config, ensure_ascii=False)!r}))\n"

