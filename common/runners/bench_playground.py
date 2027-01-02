# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""One generation for the playground. Usage: bench_playground.py -m <model> --benchmark <group>

It measures nothing: it makes what the user asked for once, with the loaders of the group's own program (bench_<group>.py,
next to this file). The request is a JSON file named by PLAYGROUND_ITEM: {kind, prompt, input, size, seconds, lang, seed, steps}.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.environ.get("BENCH_OUTPUT_DIR", "")
# How far a pixel may be from the border's colour (0-255) to count as background, and how even that border must be.
BACKGROUND_DISTANCE = 30
BACKGROUND_EVEN = 14
PICTURE_NAME = "imagen"


def group_program(group):
	path = os.path.join(HERE, f"bench_{group}.py")
	spec = importlib.util.spec_from_file_location(f"bench_{group}", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class Live:
	"""How it goes, in the file the Sandbox reads each second (PLAYGROUND_LIVE): what is printed only leaves the Box at the end."""

	def __init__(self, path):
		now = time.time()
		self.path, self.state, self.written = path, {"phase": "load", "began": now, "since": now}, 0

	def phase(self, name):
		now, before = time.time(), self.state
		kept = {k: before[k] for k in ("began", "made_since", "first_end") if k in before}
		self.state = {**kept, "phase": name, "since": now, **({"made_since": now} if name == "make" else {})}
		self._write(True)

	def bar(self, done, total, unit="step"):
		if not total or self.state["phase"] != "make":
			return
		now, state = time.time(), self.state
		if done < state.get("done", 0) or total != state.get("total"):
			state.pop("done", None)
		if "done" not in state:
			state["bar_since"] = now
		if done != state.get("done"):
			state.update(done=done, total=total, unit=unit, at=now)
		if done >= total:
			state.setdefault("first_end", now)
		self._write(done >= total)

	def _write(self, now):
		if not self.path or (not now and time.time() - self.written < 0.3):
			return
		for _try in range(10 if now else 1):
			try:
				with open(self.path + ".tmp", "w", encoding="utf-8") as f:
					json.dump(self.state, f)
				os.replace(self.path + ".tmp", self.path)
				self.written = time.time()
				return
			except OSError:
				# The Sandbox is reading it: a change of phase insists, a step leaves it for the next one.
				time.sleep(0.02 if now else 0)


LIVE = Live(os.environ.get("PLAYGROUND_LIVE", ""))


def watch_bars():
	"""Every progress bar of the libraries (all are tqdm's) tells Live instead of drawing itself."""
	try:
		from tqdm import std
	except ImportError:
		return

	def display(bar, msg=None, pos=None):
		if msg is None:
			LIVE.bar(bar.n, bar.total)
		return True
	std.tqdm.display = display
	try:
		from diffusers import DiffusionPipeline
	except Exception:
		return
	# The programs of the groups switch the bars off, so they do not spend time while measuring.
	DiffusionPipeline.set_progress_bar_config = lambda self, **config: None


class Watched:
	"""subprocess for the programs of the groups: the same run(), following what the program prints. found(line) -> (done, total) or None."""

	def __init__(self, found, unit, more=()):
		self.found, self.unit, self.more = found, unit, list(more)

	def __getattr__(self, name):
		return getattr(subprocess, name)

	def run(self, args, cwd=None, **_options):
		process = subprocess.Popen([*args, *self.more], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT if self.unit == "step" else subprocess.PIPE)
		errors = []

		def follow(pipe, kept):
			line = b""
			while True:
				piece = pipe.read1(4096)
				if not piece:
					break
				kept.append(piece)
				*lines, line = re.split(rb"[\r\n]", line + piece)
				for text in lines:
					told = self.found(text.decode("utf-8", "replace"))
					if told:
						LIVE.bar(*told, self.unit)
		out = []
		other = threading.Thread(target=follow, args=(process.stderr, errors), daemon=True) if process.stderr else None
		if other:
			other.start()
		follow(process.stdout, out)
		code = process.wait()
		if other:
			other.join(10)
		return subprocess.CompletedProcess(args, code, *(b"".join(x).decode("utf-8", "replace") for x in (out, errors)))


class Timer:
	"""[ITEM] .. [ITEM_DONE] bound the generation: the Sandbox limits its time, and loading the model does not count."""

	def __enter__(self):
		print("[ITEM]", flush=True)
		LIVE.phase("make")
		self.start = time.perf_counter()
		return self

	def __exit__(self, *_error):
		self.seconds = time.perf_counter() - self.start
		print("[ITEM_DONE]", flush=True)
		LIVE.phase("save")


def picture(path, mode):
	from PIL import Image, ImageOps
	return ImageOps.exif_transpose(Image.open(path)).convert(mode)


def without_background(image):
	"""The 3D models want the object alone: a plain background (all the border of one colour) becomes transparent."""
	import numpy
	data = numpy.asarray(image).copy()
	if (data[:, :, 3] < 250).any():
		return image
	border = numpy.concatenate([data[0], data[-1], data[:, 0], data[:, -1]])[:, :3].astype("int32")
	colour = numpy.median(border, axis=0)
	if numpy.abs(border - colour).mean() > BACKGROUND_EVEN:
		print("[WARN] El fondo de la imagen no es liso: el objeto puede salir con parte del fondo.", flush=True)
		return image
	distance = numpy.abs(data[:, :, :3].astype("int32") - colour).max(axis=2)
	if not (distance > BACKGROUND_DISTANCE).any():
		return image
	data[:, :, 3] = numpy.where(distance > BACKGROUND_DISTANCE, 255, 0)
	from PIL import Image
	return Image.fromarray(data)


def make_image(program, model, item):
	size = item.get("size") or "512x512"
	if hasattr(program, "find_program"):
		return make_image_sd_cpp(program, model, item, size)
	import torch
	from diffusers import AutoPipelineForText2Image
	cuda = torch.cuda.is_available()
	source = program.repo_id(model)
	dtype = torch.float16 if cuda else torch.float32
	try:
		pipe = AutoPipelineForText2Image.from_pretrained(source, torch_dtype=dtype, variant="fp16")
	except Exception:
		pipe = AutoPipelineForText2Image.from_pretrained(source, torch_dtype=dtype)
	split = program.place_on_gpu(pipe, torch) if cuda else False
	pipe.set_progress_bar_config(disable=True)
	width, height = program.size_of(size)
	turbo = "turbo" in model.lower() or "lightning" in model.lower()
	options = {"num_inference_steps": item.get("steps") or (2 if turbo else 25), "guidance_scale": 0.0 if turbo else 7.5, "width": width, "height": height}
	made = []

	def run():
		made[:] = pipe(item["prompt"], generator=torch.manual_seed(item["seed"]), **options).images
	with Timer() as timer:
		if cuda:
			program.warm_up(run, pipe, torch, split)
		else:
			run()
	program.keep_output(OUTPUT_DIR, f"{PICTURE_NAME}.png", "image", item["prompt"][:200], made[0].save)
	return timer.seconds


def make_image_sd_cpp(program, model, item, size):
	exe = program.find_program()
	if not exe:
		raise RuntimeError("No se encuentra sd-cli en la carpeta del motor: reinstala sd.cpp desde el Sandbox.")
	options = program.settings(model, size)
	if item.get("steps"):
		options["steps"] = item["steps"]
	program.PROMPT = item["prompt"]
	build = program.command

	def with_seed(*args):
		command = build(*args)
		command[command.index("--seed") + 1] = str(item["seed"])
		return command
	program.command = with_seed

	def step(line):
		# "|=====>    | 3/20 - 1.20s/it": it draws the same bar while it reads the model, with another total.
		found = re.search(r"\|\s*(\d+)/(\d+)\s+-\s", line)
		return (int(found.group(1)), int(found.group(2))) if found and int(found.group(2)) == options["steps"] else None
	program.subprocess = Watched(step, "step")
	work = tempfile.mkdtemp(prefix="sdcpp_")
	try:
		LIVE.phase("make")
		seconds = program.generate(exe, model, options, 1, work, os.environ.get("BENCH_DEVICE", ""))
		LIVE.phase("save")
		made = program.images_in(work)
		if not made:
			raise RuntimeError("sd-cli no dejó ninguna imagen.")
		program.keep_output(OUTPUT_DIR, PICTURE_NAME + os.path.splitext(made[0])[1], "image", item["prompt"][:200], lambda path: shutil.copyfile(made[0], path))
		return seconds
	finally:
		shutil.rmtree(work, ignore_errors=True)


SMALL_CARD = 12 * 1024 ** 3


def make_video(program, model, item):
	family = program.family_of(model)
	width, height, frames = program.plan(family, f"{item.get('seconds') or 2} s · {item.get('size') or ''}")
	if family.get("image"):
		if not item.get("input"):
			raise RuntimeError("Este modelo anima una imagen: adjunta una.")
		source = {"image": picture(item["input"], "RGB").resize((width, height))}
	else:
		source = {"prompt": item["prompt"]}
	import torch
	cuda = torch.cuda.is_available()
	pipe, split = program.load(program.repo_id(model), family, torch, cuda)
	if cuda and not split and torch.cuda.get_device_properties(0).total_memory < SMALL_CARD:
		# Windows lends the card memory of the computer instead of failing, and a clip takes 9 minutes instead of 90 seconds.
		pipe.to("cpu")
		torch.cuda.empty_cache()
		pipe.enable_model_cpu_offload()
		pipe.enable_vae_slicing()
		split = True
	options = {"width": width, "height": height, "num_frames": frames, "num_inference_steps": item.get("steps") or program.DEFAULT_STEPS, "output_type": "np"}
	if family.get("image"):
		options["decode_chunk_size"] = 4
	made = []

	def run():
		made[:] = [pipe(**source, generator=torch.manual_seed(item["seed"]), **options).frames[0]]
	with Timer() as timer:
		if cuda:
			program.warm_up(run, pipe, torch, split)
		else:
			run()
	program.keep_video(OUTPUT_DIR, made[0], family["fps"], (item.get("prompt") or "Imagen animada")[:200], name="video")
	return timer.seconds


def make_mesh(program, model, item):
	family = program.family_of(model)
	if family == "shap-e":
		if not item.get("prompt"):
			raise RuntimeError("Este modelo parte de un texto: describe el objeto.")
		os.environ["BENCH_PROMPTS"] = json.dumps([{"prompt": item["prompt"]}])
	else:
		if not item.get("input"):
			raise RuntimeError("Este modelo parte de una imagen: adjunta una con el objeto solo.")
		image = without_background(picture(item["input"], "RGBA"))
		program.sample_images = lambda: [("imagen", image)]
	import torch
	inputs, make = program.LOADERS[family](model, torch, torch.cuda.is_available())
	with Timer() as timer:
		extension, write = make(inputs[0][1])
	program.keep_output(OUTPUT_DIR, f"objeto.{extension}", "model3d", (item.get("prompt") or "Desde la imagen")[:200], write)
	return timer.seconds


def make_speech(program, model, item):
	lang = item.get("lang") or "es"
	if os.path.isfile(model + ".json"):
		synth = program.load_piper(model)
	elif "kokoro" in os.path.basename(model).lower():
		synth = program.load_kokoro(model, "es" if lang.startswith("es") else "en")
	else:
		raise RuntimeError(f"No sé sintetizar voz con «{os.path.basename(model)}»: se esperaba una voz Piper o Kokoro.")
	with Timer() as timer:
		seconds, write = synth(item["prompt"])
	if not seconds:
		raise RuntimeError("El motor no generó audio.")
	program.keep_output(OUTPUT_DIR, "voz.wav", "audio", item["prompt"][:200], write)
	return timer.seconds


def tell_heard():
	"""faster-whisper gives the phrases as it hears them: each one says up to which second it got."""
	from faster_whisper import WhisperModel
	plain = WhisperModel.transcribe

	def transcribe(self, *args, **options):
		phrases, info = plain(self, *args, **options)

		def told():
			for phrase in phrases:
				LIVE.bar(min(phrase.end, info.duration), info.duration, "second")
				yield phrase
		return told(), info
	WhisperModel.transcribe = transcribe


def make_transcription(program, model, item):
	if not item.get("input"):
		raise RuntimeError("Adjunta o graba el audio que quieres transcribir.")
	lang = item.get("lang") or ""
	if os.path.basename(model).lower().startswith("ggml-"):
		def heard(line):
			found = re.search(r"progress\s*=\s*(\d+)%", line)
			return (int(found.group(1)), 100) if found else None
		program.subprocess = Watched(heard, "second", ["-pp"])
		transcribe = program.whisper_cpp(model, lang or "auto")
	else:
		tell_heard()
		# The loader tries the GPU with a recording: the short sample, so the user's own is transcribed only once.
		sample = os.path.join(HERE, "samples", "en.wav")
		transcribe = program.faster_whisper(model, lang or None, sample if os.path.isfile(sample) else item["input"])
	with Timer() as timer:
		text = str(transcribe(item["input"])).strip()

	def write(path):
		with open(path, "w", encoding="utf-8") as f:
			f.write(text + "\n")
	program.keep_output(OUTPUT_DIR, "transcripcion.txt", "text", "Transcripción", write)
	return timer.seconds


MAKERS = {"imgspeed": make_image, "vidspeed": make_video, "gen3d": make_mesh, "tts": make_speech, "stt": make_transcription}


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("-m", "--model", required=True)
	parser.add_argument("--benchmark", required=True, choices=sorted(MAKERS))
	parser.add_argument("--task", default="")
	args = parser.parse_args()
	with open(os.environ["PLAYGROUND_ITEM"], encoding="utf-8") as f:
		item = json.load(f)
	item["seed"] = int(item.get("seed") or 0)
	LIVE.phase("load")
	watch_bars()
	seconds = MAKERS[args.benchmark](group_program(args.benchmark), args.model, item)
	if not os.path.isfile(os.path.join(OUTPUT_DIR, "outputs.json")):
		raise RuntimeError("Se generó, pero no se pudo guardar el resultado.")
	print("[METRICS_OUTPUT] " + json.dumps({"rate": round(60.0 / max(seconds, 0.001), 3), "seconds": round(seconds, 2)}), flush=True)


if __name__ == "__main__":
	try:
		main()
	except Exception as exc:
		import traceback
		traceback.print_exc()
		print(f"ERROR: {exc}", file=sys.stderr, flush=True)
		sys.exit(1)
