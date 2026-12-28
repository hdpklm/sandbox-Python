# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""Video generation speed benchmark with diffusers. Usage: bench_vidspeed.py -m <model repo> --benchmark vidspeed [--task "5 s · 480p"]

Prints `[METRICS_OUTPUT] {"rate": <seconds of video generated per minute>, "memory_gb": <peak GPU memory>, ...}`.
"""
import argparse
import json
import os
import re
import sys
import time

PROMPT = "a red toy car driving along a sandy beach, sunny day"
DEFAULT_SECONDS = 2.0
DEFAULT_STEPS = 20
MIN_SECONDS = 20.0
MAX_CLIPS = 3

# fps and frame count the model was trained for: frames must be `step * k + 1`.
FAMILIES = (
	("ltx", {"fps": 24, "step": 8, "sizes": {480: (704, 480), 704: (1216, 704)}, "default": (704, 480)}),
	("wan", {"fps": 16, "step": 4, "sizes": {480: (832, 480), 720: (1280, 720)}, "default": (832, 480)}),
	("cogvideo", {"fps": 8, "step": 8, "sizes": {}, "default": (720, 480)}),
	("zeroscope", {"fps": 8, "step": 1, "sizes": {}, "default": (576, 320)}),
	("text-to-video-ms", {"fps": 8, "step": 1, "sizes": {}, "default": (256, 256)}),
	# Image to video: it animates a picture and always makes the same number of frames.
	("stable-video-diffusion", {"fps": 7, "step": 1, "sizes": {}, "default": (1024, 576), "frames": 25, "image": True}),
)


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
	# Only the model folder or repo name: parent folders could contain "wan" or "ltx" by chance.
	name = "/".join(re.split(r"[\\/]", model.rstrip("\\/"))[-2:]).lower() if "models--" not in model else re.split(r"[\\/]", model[model.index("models--"):])[0].lower()
	for key, family in FAMILIES:
		if key in name:
			return family
	raise ValueError(f"Este modelo de vídeo todavía no se puede medir: {model}")


def plan(family, task):
	"""(width, height, frames) for a task like "5 s · 480p" or "320x256"."""
	task = task or ""
	width, height = family["default"]
	exact = re.search(r"(\d{2,4})\s*[x×]\s*(\d{2,4})", task)
	short = re.search(r"(\d{3,4})p", task)
	if exact:
		width, height = int(exact.group(1)), int(exact.group(2))
	elif short:
		width, height = family["sizes"].get(int(short.group(1)), (width, height))
	if "frames" in family:
		return width, height, family["frames"]
	found = re.search(r"(\d+(?:[.,]\d+)?)\s*s\b", task)
	seconds = float(found.group(1).replace(",", ".")) if found else DEFAULT_SECONDS
	step = family["step"]
	return width, height, max(1, round(seconds * family["fps"] / step)) * step + 1


def start_image(width, height):
	"""The picture an image-to-video model animates: samples/video_inicio.png (a red toy car on a beach, like the text
	prompt), next to this program; a plain gradient only if it is missing."""
	from PIL import Image
	here = os.path.dirname(os.path.abspath(__file__))
	for folder in (os.path.join(here, "samples"), os.path.join(here, "..", "samples")):
		path = os.path.join(folder, "video_inicio.png")
		if os.path.isfile(path):
			return Image.open(path).convert("RGB").resize((width, height))
	print("[WARN] Falta samples/video_inicio.png: se anima un degradado.", flush=True)
	return Image.linear_gradient("L").resize((width, height)).convert("RGB")


def split_across(pipe, torch):
	"""The model split between the GPU's VRAM and the RAM (diffusers' model CPU offload: each part moves to the GPU only
	while it runs): slower than all in VRAM, but a model larger than the VRAM still runs on the GPU."""
	pipe.to("cpu")
	torch.cuda.empty_cache()
	print("[INFO] El modelo no cabe en la VRAM: se reparte entre la VRAM y la RAM", flush=True)
	pipe.enable_model_cpu_offload()


def place_on_gpu(pipe, torch):
	"""The whole model on the GPU when it fits in its VRAM, else split_across. True when split."""
	try:
		pipe.to("cuda")
		return False
	except torch.cuda.OutOfMemoryError:
		split_across(pipe, torch)
		return True


def warm_up(run, pipe, torch, split):
	"""First run (it also allocates the working memory): if that does not fit in VRAM, the model is split and it runs
	again. Returns whether the model ended up split."""
	try:
		run()
		return split
	except torch.cuda.OutOfMemoryError:
		if split:
			raise
		split_across(pipe, torch)
		run()
		return True


def load(source, family, torch, cuda):
	from diffusers import DiffusionPipeline
	dtype = torch.float32
	if cuda:
		dtype = torch.bfloat16 if family["fps"] in (24, 16) and torch.cuda.is_bf16_supported() else torch.float16
	# Only the fp16 weights are downloaded when a model has them (hf_download_files); torch_dtype converts them on the CPU.
	try:
		pipe = DiffusionPipeline.from_pretrained(source, torch_dtype=dtype, variant="fp16")
	except Exception:
		pipe = DiffusionPipeline.from_pretrained(source, torch_dtype=dtype)
	split = place_on_gpu(pipe, torch) if cuda else False
	pipe.set_progress_bar_config(disable=True)
	return pipe, split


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


def mp4_writer(frames, fps):
	"""Writes the clip as MP4 (H.264, which every browser plays with its controls) with imageio's own ffmpeg."""
	def write(path):
		import imageio
		import numpy
		images = [(numpy.clip(frame, 0, 1) * 255).astype("uint8") for frame in frames]
		imageio.mimwrite(path, images, fps=fps, codec="libx264", quality=8, macro_block_size=1, pixelformat="yuv420p")
	return write


def keep_video(folder, frames, fps, caption, name="video_1"):
	"""The clip as <name>.mp4; as an animated GIF (no controls, it loops) only where MP4 cannot be written."""
	try:
		import imageio_ffmpeg  # noqa: F401
		keep_output(folder, name + ".mp4", "video", caption, mp4_writer(frames, fps))
		if os.path.isfile(os.path.join(folder, name + ".mp4")):
			return
	except Exception as exc:
		print(f"[WARN] No se pudo guardar el vídeo como MP4 ({exc}): se guarda como GIF", flush=True)
	keep_output(folder, name + ".gif", "video", caption, gif_writer(frames, fps))


def gif_writer(frames, fps):
	"""Writes the clip's frames (floats 0-1, H x W x 3) as an animated GIF, which any browser plays."""
	def write(path):
		import numpy
		from PIL import Image
		images = [Image.fromarray((numpy.clip(frame, 0, 1) * 255).astype("uint8")) for frame in frames]
		images[0].save(path, save_all=True, append_images=images[1:], duration=int(1000 / fps), loop=0)
	return write


def text_writer(text):
	def write(path):
		with open(path, "w", encoding="utf-8") as f:
			f.write(text)
	return write


def chosen_items():
	"""The prompts chosen in HackLM, as the Sandbox passes them (BENCH_PROMPTS, a JSON list); [] when none came."""
	try:
		items = json.loads(os.environ.get("BENCH_PROMPTS") or "[]")
	except ValueError:
		return []
	return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def sample_picture(name, width, height):
	"""A starting picture of the samples (next to this program) by name; None when it is not there."""
	from PIL import Image
	here = os.path.dirname(os.path.abspath(__file__))
	for folder in (os.path.join(here, "samples"), os.path.join(here, "..", "samples"), os.path.join(here, "samples_3D")):
		path = os.path.join(folder, os.path.basename(name))
		if os.path.isfile(path):
			return Image.open(path).convert("RGB").resize((width, height))
	return None


def video_inputs(family, width, height):
	"""[(what it starts from, its name)] for each chosen prompt: the picture of an image-to-video model, else the text."""
	inputs = []
	for item in chosen_items() or [{"prompt": PROMPT, "image": "video_inicio.png"}]:
		if family.get("image"):
			picture = sample_picture(item.get("image") or "video_inicio.png", width, height)
			inputs.append(({"image": picture if picture is not None else start_image(width, height)}, item.get("image") or "video_inicio.png"))
		elif item.get("prompt"):
			inputs.append(({"prompt": item["prompt"]}, item["prompt"]))
	return inputs or [({"image": start_image(width, height)}, "video_inicio.png") if family.get("image") else ({"prompt": PROMPT}, PROMPT)]


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("-m", "--model", required=True)
	parser.add_argument("--benchmark", default="vidspeed")
	parser.add_argument("--task", default="")
	parser.add_argument("--steps", type=int, default=DEFAULT_STEPS)
	args = parser.parse_args()
	family = family_of(args.model)
	width, height, frames = plan(family, args.task)
	import torch
	cuda = torch.cuda.is_available()
	print(f"[START] video {width}x{height}, {frames} frames at {family['fps']} fps, {args.steps} steps, {'GPU' if cuda else 'CPU'}", flush=True)
	pipe, split = load(repo_id(args.model), family, torch, cuda)
	options = {"width": width, "height": height, "num_frames": frames, "num_inference_steps": args.steps, "output_type": "np"}
	if family.get("image"):
		options["decode_chunk_size"] = 4
	inputs = video_inputs(family, width, height)
	first = inputs[0][0]
	# [ITEM] .. [ITEM_DONE] bound one generation: the Sandbox gives each its own time limit, and loading the model does not count.
	print("[ITEM]", flush=True)
	# Warm-up with two steps: the first run of a pipeline also compiles kernels and allocates memory.
	if cuda:
		split = warm_up(lambda: pipe(**first, **{**options, "num_inference_steps": 2}), pipe, torch, split)
		torch.cuda.synchronize()
		torch.cuda.reset_peak_memory_stats()
	else:
		pipe(**first, **{**options, "num_inference_steps": 2})
	print("[ITEM_DONE]", flush=True)
	clips = 0
	spent = 0.0
	made = 0
	settings = []
	# Each chosen prompt makes at least one clip; on a GPU it keeps going for MIN_SECONDS.
	while clips < len(inputs) or (clips < MAX_CLIPS and cuda and spent < MIN_SECONDS):
		source, label = inputs[clips % len(inputs)]
		print("[ITEM]", flush=True)
		start = time.perf_counter()
		out = pipe(**source, **options)
		if cuda:
			torch.cuda.synchronize()
		spent += time.perf_counter() - start
		print("[ITEM_DONE]", flush=True)
		made += len(out.frames[0])
		clips += 1
		if clips <= len(inputs):
			folder = os.environ.get("BENCH_OUTPUT_DIR", "")
			keep_video(folder, out.frames[0], family["fps"], ("Generado desde el prompt: " + label) if source.get("prompt") else "Generado desde la imagen " + label,
				name=f"video_{clips}")
			# What it was made from (files named entrada_*: HackLM shows them as the run's input, not as generated).
			if source.get("image") is not None:
				keep_output(folder, "entrada_" + os.path.splitext(os.path.basename(label))[0] + ".png", "image", "Imagen de entrada", source["image"].save)
			settings.append(("Prompt: " if source.get("prompt") else "Imagen: ") + label)
			if clips == len(inputs):
				keep_output(folder, "entrada_ajustes.txt", "text", "Datos de entrada", text_writer("\n".join(settings) +
					f"\nTamaño: {width}x{height}\nFotogramas: {frames} a {family['fps']} fps\nPasos: {args.steps}\n"))
		print(f"[CLIP] {clips}: {len(out.frames[0])} frames, {spent:.1f}s", flush=True)
	video_seconds = made / family["fps"]
	metrics = {"rate": round(video_seconds / spent * 60.0, 3), "video_seconds": round(video_seconds, 2),
		"compute_seconds": round(spent, 1), "frames": made, "steps": args.steps, "width": width, "height": height}
	if cuda:
		metrics["memory_gb"] = round(torch.cuda.max_memory_allocated() / (1024 ** 3), 2)
		# 1 when the model ran split between VRAM and RAM: slower than a machine that holds it all in VRAM.
		metrics["offload"] = 1 if split else 0
	print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)


if __name__ == "__main__":
	try:
		main()
	except Exception as exc:
		import traceback
		traceback.print_exc()
		print(f"ERROR: {exc}", file=sys.stderr, flush=True)
		sys.exit(1)
