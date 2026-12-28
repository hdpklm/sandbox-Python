# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""Generative 3D benchmark: models that make the mesh themselves. Usage: bench_gen3d.py -m <model> --benchmark gen3d [--task texto|imagen]

Each family gets what it can start from: Shap-E a text prompt, Hunyuan3D and TripoSR a picture (updates/samples_3D/3d_*.png, objects
on a transparent background). Prints `[METRICS_OUTPUT] {"rate": <objects per minute>, "seconds_per_object": ..., ...}` and
keeps the first objects (.obj / .glb) so the user can look at them in HackLM's 3D viewer.
"""
import argparse
import contextlib
import json
import os
import re
import sys
import time
import types

PROMPTS = ["a red sports car", "a wooden chair", "a ceramic coffee mug"]
IMAGES = ["3d_taza.png", "3d_esfera.png", "3d_casa.png"]
# On a GPU it keeps going for this long (at most MAX_OBJECTS); on a CPU one object already takes minutes.
MIN_SECONDS = 30.0
MAX_OBJECTS = 6
KEEP = 2
OUTPUT_DIR = os.environ.get("BENCH_OUTPUT_DIR", "")
HERE = os.path.dirname(os.path.abspath(__file__))
TRIPOSR_CONFIG_URL = "https://huggingface.co/stabilityai/TripoSR/resolve/main/config.yaml"


def keep_output(folder, name, kind, caption, write):
	"""Keeps one generated sample so the user can judge its quality: saved in folder (BENCH_OUTPUT_DIR, given by the
	Sandbox) and listed in its outputs.json. Never fails the benchmark, and runs outside the measured time."""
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
		print(f"[WARN] No se pudo guardar {name}: {exc}", flush=True)


def repo_id(model):
	"""What the loaders open: the snapshot folder of a Hugging Face cache folder (models--Org--Name, found offline wherever
	it lives), any other folder as is, or the Org/Name repo id taken from the end of a path."""
	if os.path.isdir(model):
		snapshots = os.path.join(model, "snapshots")
		if os.path.isdir(snapshots):
			ref = os.path.join(model, "refs", "main")
			names = sorted(os.listdir(snapshots), key=lambda n: os.path.getmtime(os.path.join(snapshots, n)))
			if os.path.isfile(ref):
				with open(ref, encoding="utf-8") as handle:
					wanted = handle.read().strip()
				if wanted in names:
					return os.path.join(snapshots, wanted)
			if names:
				return os.path.join(snapshots, names[-1])
		return model
	return "/".join(re.split(r"[\\/]", model)[-2:])


def family_of(model):
	name = os.path.basename(model.rstrip("\\/")).lower() + " " + model.lower()
	if "shap" in name:
		return "shap-e"
	if "hunyuan" in name:
		return "hunyuan3d"
	if "tripo" in name:
		return "triposr"
	raise ValueError(f"Este modelo 3D todavía no se puede medir: {model}")


def chosen_items():
	"""The prompts chosen in HackLM, as the Sandbox passes them (BENCH_PROMPTS, a JSON list); [] when none came."""
	try:
		items = json.loads(os.environ.get("BENCH_PROMPTS") or "[]")
	except ValueError:
		return []
	return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def sample_images():
	"""The input pictures (updates/samples_3D of HackLM's shared files): next to this program, where the Sandbox copies
	them as samples_3D/, or in the shared updates/ folder when it runs from the runners folder itself."""
	from PIL import Image
	# The pictures chosen in HackLM, else the usual three.
	names = [os.path.basename(item["image"]) for item in chosen_items() if item.get("image")] or IMAGES
	# samples/: where a Sandbox before 0.1.150 keeps them (HackLM lists them there for it).
	for folder in (os.path.join(HERE, "samples_3D"), os.path.join(HERE, "..", "updates", "samples_3D"),
			os.path.join(HERE, "samples"), os.path.join(HERE, "..", "samples")):
		paths = [os.path.join(folder, name) for name in names]
		if all(os.path.isfile(p) for p in paths):
			return [(name, Image.open(p).convert("RGBA")) for name, p in zip(names, paths)]
	raise RuntimeError("Faltan las imágenes de entrada (updates/samples_3D/3d_*.png): el Sandbox las descarga de HackLM con los runners.")


def obj_writer(verts, faces, colors=None):
	"""Writes a mesh as Wavefront OBJ (vertex colours as the extra numbers some viewers read)."""
	def write(path):
		with open(path, "w", encoding="utf-8") as f:
			for i, v in enumerate(verts):
				extra = "" if colors is None else " %.3f %.3f %.3f" % tuple(colors[i])
				f.write("v %.5f %.5f %.5f%s\n" % (v[0], v[1], v[2], extra))
			for a, b, c in faces:
				f.write("f %d %d %d\n" % (a + 1, b + 1, c + 1))
	return write


def load_shap_e(model, torch, cuda):
	"""Shap-E text-to-3D through diffusers (the openai/shap-e repository); returns (inputs, make)."""
	from diffusers import ShapEPipeline
	pipe = ShapEPipeline.from_pretrained(repo_id(model), torch_dtype=torch.float16 if cuda else torch.float32)
	if cuda:
		pipe.to("cuda")
	pipe.set_progress_bar_config(disable=True)

	def make(prompt):
		mesh = pipe(prompt, guidance_scale=15.0, num_inference_steps=64, frame_size=256, output_type="mesh").images[0]
		verts = mesh.verts.detach().float().cpu().numpy()
		faces = mesh.faces.detach().cpu().numpy()
		channels = getattr(mesh, "vertex_channels", None) or {}
		colors = None
		if all(k in channels for k in "RGB"):
			import numpy
			colors = numpy.stack([channels[k].detach().float().cpu().numpy() for k in "RGB"], axis=1)
		return "obj", obj_writer(verts, faces, colors)
	# The texts chosen in HackLM (the ones without a picture), else the usual three.
	prompts = [item["prompt"] for item in chosen_items() if item.get("prompt") and not item.get("image")] or PROMPTS
	return [(p, p) for p in prompts], make


HUNYUAN_SOURCE_URL = "https://codeload.github.com/Tencent/Hunyuan3D-2/tar.gz/refs/heads/main"
# Import name -> PyPI name, where they differ.
PYPI_NAMES = {"cv2": "opencv-python-headless", "yaml": "pyyaml", "skimage": "scikit-image", "PIL": "pillow",
	"antlr4": "antlr4-python3-runtime", "sklearn": "scikit-learn"}
MAX_PACKAGE_INSTALLS = 40
# Imported by hy3dgen only for mesh clean-ups this benchmark never calls: a stand-in when it does not load (install_unused_stand_ins).
UNUSED_MODULES = ("pymeshlab",)
# Module -> its PyPI build that needs no system library (no display): installed into _pydeps, which comes first.
NO_SYSTEM_LIBRARY_BUILDS = {"cv2": "opencv-python-headless"}


def writable_folder(*candidates):
	"""The first candidate this process can write to; the temporary folder otherwise."""
	import tempfile
	for folder in candidates:
		try:
			os.makedirs(folder, exist_ok=True)
			if os.access(folder, os.W_OK):
				return folder
		except OSError:
			pass
	folder = os.path.join(tempfile.gettempdir(), "hacklm_gen3d")
	os.makedirs(folder, exist_ok=True)
	return folder


def fetch_hy3dgen(dest, url=HUNYUAN_SOURCE_URL, opener=None):
	"""Puts the hy3dgen package of Tencent's Hunyuan3D-2 repository in dest (only that folder of the repository): a
	machine that never installed the engine's code still runs the benchmark."""
	import shutil
	import tarfile
	import urllib.request
	opener = opener or (lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=120))
	part = os.path.join(dest, "hy3dgen.part")
	shutil.rmtree(part, ignore_errors=True)
	print("[INFO] Descargando el código de Hunyuan3D-2 (hy3dgen) de GitHub", flush=True)
	with opener(url) as resp, tarfile.open(fileobj=resp, mode="r|gz") as archive:
		for member in archive:
			parts = member.name.split("/")
			# <repo>-main/hy3dgen/...: only the package, never a path that leaves it.
			if len(parts) < 3 or parts[1] != "hy3dgen" or ".." in parts or not (member.isfile() or member.isdir()):
				continue
			target = os.path.join(part, *parts[2:])
			if member.isdir():
				os.makedirs(target, exist_ok=True)
				continue
			os.makedirs(os.path.dirname(target), exist_ok=True)
			with archive.extractfile(member) as src, open(target, "wb") as out:
				shutil.copyfileobj(src, out)
	if not os.path.isfile(os.path.join(part, "__init__.py")):
		shutil.rmtree(part, ignore_errors=True)
		raise RuntimeError("El repositorio de Hunyuan3D-2 no trae el paquete hy3dgen")
	final = os.path.join(dest, "hy3dgen")
	shutil.rmtree(final, ignore_errors=True)
	os.replace(part, final)


def pip_install(package, target):
	"""One package from PyPI into target, without its dependencies (they are installed the same way when missing);
	--upgrade replaces a version already there that a library refused."""
	import subprocess
	print(f"[INFO] Instalando {package} de PyPI", flush=True)
	res = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps", "--upgrade", "--target", target, package],
		capture_output=True, text=True)
	if res.returncode != 0:
		raise RuntimeError(f"No se pudo instalar {package}: {(res.stderr or res.stdout)[-400:]}")


def missing_module(exc):
	"""What an import lacks, as a pip requirement: the module's top-level name, or the version a library demands.
	transformers raises PackageNotFoundError ("The 'safetensors>=0.8.0' distribution was not found…"), ImportError for a
	wrong version ("tokenizers>=0.23.1,<0.24.0 is required … but found tokenizers==1.0.0"), and its lazy imports hide the
	real error behind "Could not import module 'X'" (no name): it is in the chain."""
	from importlib import metadata
	seen = set()
	while exc is not None and id(exc) not in seen:
		seen.add(id(exc))
		if isinstance(exc, metadata.PackageNotFoundError):
			found = re.search(r"'([A-Za-z0-9][^'\s]*)'", str(exc))
			if found:
				return found.group(1)
		elif isinstance(exc, ModuleNotFoundError) and exc.name:
			return exc.name.split(".")[0]
		elif isinstance(exc, ImportError):
			found = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*[<>=!~]\S*) is required", str(exc))
			if found:
				return found.group(1)
		exc = exc.__cause__ or exc.__context__
	return ""


class UnusedModule(types.ModuleType):
	"""Stand-in for a module the benchmark never calls: any name it is asked for is a class that cannot be used (hy3dgen
	names pymeshlab.MeshSet in its type hints, so the names must exist)."""

	def __getattr__(self, attr):
		if attr.startswith("__"):
			raise AttributeError(attr)
		module = self.__name__

		def unavailable(*_args, **_kwargs):
			raise RuntimeError(f"{module} no está disponible en este equipo y el benchmark no lo usa")
		cls = type(attr, (), {"__init__": unavailable})
		setattr(self, attr, cls)
		return cls


def install_unused_stand_ins():
	"""Each module of UNUSED_MODULES that does not load, for whatever reason (no wheel for this system, or a system
	library missing: keitoai's pymeshlab lacks libGL.so.1), is replaced by UnusedModule."""
	for name in UNUSED_MODULES:
		try:
			__import__(name)
		except (Exception, SystemExit) as error:
			print(f"[WARN] {name} no carga ({error}): se usa un sustituto, el benchmark no lo necesita", flush=True)
			for loaded in [n for n in sys.modules if n == name or n.startswith(name + ".")]:
				del sys.modules[loaded]
			sys.modules[name] = UnusedModule(name)


def ensure_packages(probe, deps_dir, install=pip_install):
	"""Installs from PyPI into deps_dir, one by one, what the imports lack: probe() names the next missing module ("" when
	everything imports)."""
	tried = set()
	while True:
		root = probe()
		if not root:
			return tried
		if root == "hy3dgen" or root in tried or len(tried) >= MAX_PACKAGE_INSTALLS:
			raise RuntimeError(f"Falta el módulo {root} y no se pudo instalar")
		tried.add(root)
		install(PYPI_NAMES.get(root, root), deps_dir)


def import_hunyuan():
	from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
	return Hunyuan3DDiTFlowMatchingPipeline


def without_system_libraries(modules=None):
	"""The PyPI build to install for the first module of NO_SYSTEM_LIBRARY_BUILDS that is there but does not load for
	lack of a system library ("" when they all load or are absent). The Sandbox cannot install system packages:
	keitoai's opencv-python needs libGL.so.1, opencv-python-headless does not."""
	for module, package in (modules or NO_SYSTEM_LIBRARY_BUILDS).items():
		try:
			__import__(module)
		except ModuleNotFoundError:
			continue
		except ImportError as exc:
			if "shared object" in str(exc) or "DLL load failed" in str(exc):
				return package
	return ""


def probe_hunyuan(paths):
	"""Child process: tries the imports with a fresh interpreter (a retry in the same process keeps what a library decided
	before its dependency was installed) and prints the missing module."""
	sys.path[:0] = paths
	install_rembg_shim()
	install_unused_stand_ins()
	package = without_system_libraries()
	if package:
		print("[MISSING] " + package, flush=True)
		return
	try:
		import_hunyuan()
	except ImportError as exc:
		print("[MISSING] " + missing_module(exc), flush=True)
		return
	print("[MISSING] ", flush=True)


def child_probe(paths):
	import subprocess
	res = subprocess.run([sys.executable, os.path.abspath(__file__), "--probe-hunyuan", os.pathsep.join(paths)], capture_output=True, text=True)
	found = re.findall(r"^\[MISSING\] ?(\S*)$", res.stdout, re.M)
	if not found:
		raise RuntimeError("No se pudo comprobar el código de Hunyuan3D: " + (res.stderr or res.stdout)[-600:])
	return found[-1]


def hunyuan_pipeline_class():
	"""Hunyuan3DDiTFlowMatchingPipeline from the engine's code (next to this program) or, when the engine was never
	installed, from hy3dgen fetched from GitHub; the Python packages it needs come from PyPI."""
	import importlib.util
	paths = [HERE]
	sys.path.insert(0, HERE)
	if importlib.util.find_spec("hy3dgen") is None:
		folder = writable_folder(HERE)
		if not os.path.isfile(os.path.join(folder, "hy3dgen", "__init__.py")):
			fetch_hy3dgen(folder)
		paths.append(folder)
	paths.insert(0, writable_folder(os.path.join(HERE, "_pydeps")))
	ensure_packages(lambda: child_probe(paths), paths[0])
	sys.path[:0] = [p for p in paths if p not in sys.path]
	install_unused_stand_ins()
	return import_hunyuan()


def load_hunyuan(model, torch, cuda):
	"""Hunyuan3D 2 image-to-shape with the hy3dgen package of the engine's own repository."""
	install_rembg_shim()
	Hunyuan3DDiTFlowMatchingPipeline = hunyuan_pipeline_class()
	source = repo_id(model)
	folders = sorted(n for n in os.listdir(source) if n.startswith("hunyuan3d-dit")) if os.path.isdir(source) else []
	# The plain model first: -fast and -turbo trade quality for fewer steps, they would not compare with other machines.
	subfolder = next((n for n in folders if not re.search(r"(fast|turbo)$", n)), folders[0] if folders else "hunyuan3d-dit-v2-mini")
	with adapted_weight_names(torch):
		pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(source, subfolder=subfolder, use_safetensors=True,
			device="cuda" if cuda else "cpu", dtype=torch.float16 if cuda else torch.float32)

	def make(image):
		mesh = pipe(image=image, num_inference_steps=30, octree_resolution=256, num_chunks=20000,
			generator=torch.manual_seed(12345), output_type="trimesh")[0]
		return "glb", lambda path: mesh.export(path)
	return [(name, image) for name, image in sample_images()], make


def install_mcubes_shim():
	"""TripoSR imports torchmcubes, which has to be compiled; scikit-image's marching cubes does the same job."""
	try:
		import torchmcubes  # noqa: F401
		return
	except ImportError:
		pass
	import torch
	from skimage import measure

	def marching_cubes(volume, threshold):
		verts, faces, _, _ = measure.marching_cubes(volume.detach().float().cpu().numpy(), threshold)
		return torch.from_numpy(verts.copy()).float().to(volume.device), torch.from_numpy(faces.astype("int64")).to(volume.device)
	sys.modules["torchmcubes"] = types.SimpleNamespace(marching_cubes=marching_cubes)


def install_rembg_shim():
	"""TripoSR's tsr.utils imports rembg (and its onnxruntime) only to cut out the background of a photo. The sample
	images already have a transparent background and this runner never calls it: without rembg a stand-in that refuses
	to be used is enough."""
	try:
		import rembg  # noqa: F401
		return
	# rembg installed without an onnxruntime backend does not raise ImportError: it calls sys.exit() on import; and its
	# pymatting dependency fails when numba cannot write its cache. The benchmark never uses it: any failure gets the stand-in.
	except (Exception, SystemExit):
		sys.modules.pop("rembg", None)

	def unavailable(*_args, **_kwargs):
		raise RuntimeError("rembg is not installed: the benchmark images must already have a transparent background")
	sys.modules["rembg"] = types.SimpleNamespace(remove=unavailable, new_session=unavailable)


def download_small(url, attempts=4):
	"""A small file from the internet; a dropped connection is retried a few times before giving up."""
	import urllib.request
	for attempt in range(1, attempts + 1):
		try:
			with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as resp:
				return resp.read(1024 * 1024)
		except OSError:
			if attempt == attempts:
				raise
			time.sleep(2 * attempt)


def triposr_config(folder, weights):
	"""Name of TripoSR's config next to the weights. The catalog downloads it as config.yaml with the model; a model
	downloaded before the catalog listed it has none, so it is fetched from Hugging Face once and kept with a name of its
	own (<weights>.config.yaml), which no other model's config.yaml can overwrite."""
	if os.path.isfile(os.path.join(folder, "config.yaml")):
		return folder, "config.yaml"
	name = weights + ".config.yaml"
	if os.path.isfile(os.path.join(folder, name)):
		return folder, name
	import tempfile
	import urllib.request
	print("[INFO] Descargando la configuración de TripoSR de Hugging Face", flush=True)
	data = download_small(TRIPOSR_CONFIG_URL)
	try:
		with open(os.path.join(folder, name), "wb") as handle:
			handle.write(data)
		return folder, name
	except OSError:
		# Read-only models folder: a temporary folder with the config and a link to the weights.
		temp = tempfile.mkdtemp(prefix="triposr_")
		with open(os.path.join(temp, name), "wb") as handle:
			handle.write(data)
		os.symlink(os.path.join(folder, weights), os.path.join(temp, weights))
		return temp, name


# transformers 5 renamed the layers of its ViT / DINO image encoders; TripoSR's weights were saved with the 4.x names.
VIT_KEY_RENAMES = [
	(re.compile(r"\.encoder\.layer\.(\d+)\."), r".layers.\1."),
	(re.compile(r"\.attention\.attention\.query\."), ".attention.q_proj."),
	(re.compile(r"\.attention\.attention\.key\."), ".attention.k_proj."),
	(re.compile(r"\.attention\.attention\.value\."), ".attention.v_proj."),
	(re.compile(r"\.attention\.output\.dense\."), ".attention.o_proj."),
	(re.compile(r"\.intermediate\.dense\."), ".mlp.fc1."),
	(re.compile(r"\.output\.dense\."), ".mlp.fc2."),
	# DINOv2 with SwiGLU (Hunyuan3D): weights_out became down_proj; weights_in is split in adapt_state_dict.
	(re.compile(r"\.mlp\.weights_out\."), ".mlp.down_proj."),
]


def renamed_key(key, expected):
	"""key under the names the model knows, or key itself. Dinov2 kept encoder.layer.N where ViT moved to layers.N:
	the renames are also tried without that first one."""
	for rules in (VIT_KEY_RENAMES, VIT_KEY_RENAMES[1:]):
		new = key
		for pattern, replacement in rules:
			new = pattern.sub(replacement, new)
		if new in expected:
			return new
	return key


def adapt_state_dict(state, expected):
	"""Weights saved by an older transformers loaded into a newer one (or the other way): a key is renamed only when the
	model does not know it and knows its renamed form; everything else stays as it is."""
	out = {}
	for key, value in state.items():
		if key in expected:
			out[key] = value
			continue
		# transformers 4's SwiGLU weights_in holds gate and up stacked (chunk(2) in its forward); 5 has two layers.
		if ".mlp.weights_in." in key:
			gate = renamed_key(key.replace(".mlp.weights_in.", ".mlp.gate_proj."), expected)
			up = renamed_key(key.replace(".mlp.weights_in.", ".mlp.up_proj."), expected)
			if gate in expected and up in expected:
				out[gate], out[up] = value.chunk(2, dim=0)
				continue
		out[renamed_key(key, expected)] = value
	return out


@contextlib.contextmanager
def adapted_weight_names(torch):
	"""Every load_state_dict inside adapts the keys to the installed transformers (hy3dgen loads its parts itself)."""
	original = torch.nn.Module.load_state_dict

	def load_state_dict(self, state_dict, *args, **kwargs):
		return original(self, adapt_state_dict(state_dict, set(self.state_dict())), *args, **kwargs)
	torch.nn.Module.load_state_dict = load_state_dict
	try:
		yield
	finally:
		torch.nn.Module.load_state_dict = original


def load_tsr(TSR, torch, folder, config, weights):
	"""TSR.from_pretrained, with the weights adapted to the installed transformers before loading them."""
	from omegaconf import OmegaConf
	cfg = OmegaConf.load(os.path.join(folder, config))
	OmegaConf.resolve(cfg)
	model = TSR(cfg)
	state = torch.load(os.path.join(folder, weights), map_location="cpu")
	model.load_state_dict(adapt_state_dict(state, set(model.state_dict())))
	return model


def load_triposr(model, torch, cuda):
	"""TripoSR image-to-3D with the tsr package of the engine's own repository; the weights file and its config.yaml
	(downloaded next to it by the catalog's "extra") are read from disk."""
	sys.path.insert(0, HERE)
	install_mcubes_shim()
	install_rembg_shim()
	import numpy
	from PIL import Image
	from tsr.system import TSR
	from tsr.utils import resize_foreground
	folder, weights = (model, "model.ckpt") if os.path.isdir(model) else (os.path.dirname(os.path.abspath(model)), os.path.basename(model))
	device = "cuda" if cuda else "cpu"
	folder, config = triposr_config(folder, weights)
	tsr = load_tsr(TSR, torch, folder, config, weights)
	tsr.renderer.set_chunk_size(8192)
	tsr.to(device)

	def prepare(image):
		# As TripoSR's own run.py: object scaled to 85 % of the frame on a grey background.
		image = resize_foreground(image, 0.85)
		data = numpy.asarray(image).astype("float32") / 255.0
		data = data[:, :, :3] * data[:, :, 3:4] + (1 - data[:, :, 3:4]) * 0.5
		return Image.fromarray((data * 255.0).astype("uint8"))

	def make(image):
		with torch.no_grad():
			codes = tsr([prepare(image)], device=device)
			try:
				mesh = tsr.extract_mesh(codes, True, resolution=256)[0]
			except TypeError:
				mesh = tsr.extract_mesh(codes, resolution=256)[0]
		return "glb", lambda path: mesh.export(path)
	return [(name, image) for name, image in sample_images()], make


LOADERS = {"shap-e": load_shap_e, "hunyuan3d": load_hunyuan, "triposr": load_triposr}


def main():
	if sys.argv[1:2] == ["--probe-hunyuan"]:
		return probe_hunyuan(sys.argv[2].split(os.pathsep))
	parser = argparse.ArgumentParser()
	parser.add_argument("-m", "--model", required=True)
	parser.add_argument("--benchmark", default="gen3d")
	parser.add_argument("--task", default="")
	args = parser.parse_args()
	family = family_of(args.model)
	import torch
	cuda = torch.cuda.is_available()
	inputs, make = LOADERS[family](args.model, torch, cuda)
	from_image = family != "shap-e"
	print(f"[START] 3D {family} desde {'imagen' if from_image else 'texto'}, {'GPU' if cuda else 'CPU'}", flush=True)
	# [ITEM] .. [ITEM_DONE] bound one generation: the Sandbox gives each its own time limit, and loading the model does not count.
	if cuda:
		# Warm-up: the first object also compiles kernels and allocates memory.
		print("[ITEM]", flush=True)
		make(inputs[0][1])
		torch.cuda.synchronize()
		torch.cuda.reset_peak_memory_stats()
		print("[ITEM_DONE]", flush=True)
	made, spent = 0, 0.0
	kept = []
	# Prompts/pictures chosen in HackLM: one object for each of them, and all of them are kept.
	wanted = len(inputs) if chosen_items() else 0
	keep_limit = max(KEEP, wanted)
	while made < max(MAX_OBJECTS, wanted) and (made == 0 or made < wanted or (cuda and spent < MIN_SECONDS)):
		label, source = inputs[made % len(inputs)]
		print("[ITEM]", flush=True)
		start = time.perf_counter()
		ext, write = make(source)
		if cuda:
			torch.cuda.synchronize()
		spent += time.perf_counter() - start
		print("[ITEM_DONE]", flush=True)
		made += 1
		if len(kept) < keep_limit:
			kept.append((label, ext, write))
		print(f"[OBJECT] {made}: {label} {spent:.1f}s", flush=True)
	# Saved after measuring: writing the files is not part of the generation time.
	sources = dict(inputs)
	for index, (label, ext, write) in enumerate(kept, 1):
		caption = ("Generado desde la imagen " if from_image else "Generado desde el prompt: ") + label
		keep_output(OUTPUT_DIR, f"objeto_{index}.{ext}", "model3d", caption, write)
	# What they were made from (files named entrada_*: HackLM shows them as the run's input, not as generated).
	labels = list(dict.fromkeys(label for label, _ext, _write in kept))
	for number, label in enumerate(labels, 1):
		if from_image:
			keep_output(OUTPUT_DIR, "entrada_" + os.path.basename(label), "image", "Imagen de entrada", sources[label].save)
		else:
			keep_output(OUTPUT_DIR, "entrada_prompt.txt" if len(labels) == 1 else f"entrada_prompt_{number}.txt", "text", "Datos de entrada", lambda path, text=label: open(path, "w", encoding="utf-8").write("Prompt: " + text + "\n"))
	metrics = {"rate": round(made / spent * 60.0, 3), "seconds_per_object": round(spent / made, 2), "objects": made,
		"from_image": 1 if from_image else 0}
	if cuda:
		metrics["memory_gb"] = round(torch.cuda.max_memory_allocated() / (1024 ** 3), 2)
	print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)


if __name__ == "__main__":
	try:
		main()
	except Exception as exc:
		import traceback
		traceback.print_exc()
		print(f"ERROR: {exc}", file=sys.stderr, flush=True)
		sys.exit(1)
