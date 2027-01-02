# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""One generation for the playground. Usage: bench_playground.py -m <model> --benchmark <group>

It measures nothing: it makes what the user asked for once, with the loaders of the group's own program (bench_<group>.py,
next to this file). The request is a JSON file named by PLAYGROUND_ITEM: {kind, prompt, input, size, seconds, lang, seed, steps}.
"""
import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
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


class Timer:
	"""[ITEM] .. [ITEM_DONE] bound the generation: the Sandbox limits its time, and loading the model does not count."""

	def __enter__(self):
		print("[ITEM]", flush=True)
		self.start = time.perf_counter()
		return self

	def __exit__(self, *_error):
		self.seconds = time.perf_counter() - self.start
		print("[ITEM_DONE]", flush=True)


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
	work = tempfile.mkdtemp(prefix="sdcpp_")
	try:
		seconds = program.generate(exe, model, options, 1, work, os.environ.get("BENCH_DEVICE", ""))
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


def make_transcription(program, model, item):
	if not item.get("input"):
		raise RuntimeError("Adjunta o graba el audio que quieres transcribir.")
	lang = item.get("lang") or ""
	if os.path.basename(model).lower().startswith("ggml-"):
		transcribe = program.whisper_cpp(model, lang or "auto")
	else:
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
