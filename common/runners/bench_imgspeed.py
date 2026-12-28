# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""Image generation speed benchmark with diffusers. Usage: bench_imgspeed.py -m <model repo> --benchmark imgspeed [--task 512x512]

Prints `[METRICS_OUTPUT] {"rate": <images per minute>, "memory_gb": <peak GPU memory>, ...}`.
"""
import argparse
import json
import os
import re
import sys
import time

PROMPT = "a photo of an astronaut riding a horse on mars, highly detailed"
MIN_SECONDS = 20.0
MAX_IMAGES = 12
OUTPUT_DIR = os.environ.get("BENCH_OUTPUT_DIR", "")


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


def size_of(task):
	found = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", task or "")
	return (int(found.group(1)), int(found.group(2))) if found else (512, 512)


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


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("-m", "--model", required=True)
	parser.add_argument("--benchmark", default="imgspeed")
	parser.add_argument("--task", default="")
	args = parser.parse_args()
	import torch
	from diffusers import AutoPipelineForText2Image
	cuda = torch.cuda.is_available()
	source = repo_id(args.model)
	dtype = torch.float16 if cuda else torch.float32
	# Only the fp16 weights are downloaded when a model has them (hf_download_files); torch_dtype converts them on the CPU.
	try:
		pipe = AutoPipelineForText2Image.from_pretrained(source, torch_dtype=dtype, variant="fp16")
	except Exception:
		pipe = AutoPipelineForText2Image.from_pretrained(source, torch_dtype=dtype)
	split = place_on_gpu(pipe, torch) if cuda else False
	if not cuda:
		pipe = pipe.to("cpu")
	pipe.set_progress_bar_config(disable=True)
	width, height = size_of(args.task)
	turbo = "turbo" in source.lower() or "lightning" in source.lower()
	options = {"num_inference_steps": 1 if turbo else 20, "guidance_scale": 0.0 if turbo else 7.5, "width": width, "height": height}
	# The prompts chosen in HackLM, in turn: each one makes at least one image.
	prompts = [item["prompt"] for item in chosen_items() if item.get("prompt")] or [PROMPT]
	# [ITEM] .. [ITEM_DONE] bound one generation: the Sandbox gives each its own time limit, and loading the model does not count.
	print("[ITEM]", flush=True)
	if cuda:
		split = warm_up(lambda: pipe(prompts[0], **options), pipe, torch, split)
		torch.cuda.reset_peak_memory_stats()
	else:
		pipe(prompts[0], **options)
	print("[ITEM_DONE]", flush=True)
	images = 0
	spent = 0.0
	while images < len(prompts) or (images < MAX_IMAGES and (spent < MIN_SECONDS or images < 2)):
		prompt = prompts[images % len(prompts)]
		print("[ITEM]", flush=True)
		start = time.perf_counter()
		out = pipe(prompt, **options)
		if cuda:
			torch.cuda.synchronize()
		spent += time.perf_counter() - start
		print("[ITEM_DONE]", flush=True)
		images += 1
		if images <= max(len(prompts), 2):
			keep_output(OUTPUT_DIR, f"imagen_{images:02d}.png", "image", "Generada desde el prompt: " + prompt, out.images[0].save)
		if not cuda and images >= max(2, len(prompts)):
			break
	# What it was made from (files named entrada_*: HackLM shows them as the run's input, not as generated).
	listed = "\n".join(f"Prompt {n}: {text}" for n, text in enumerate(prompts, 1))
	keep_output(OUTPUT_DIR, "entrada_prompt.txt", "text", "Datos de entrada", text_writer(
		f"{listed}\nPasos: {options['num_inference_steps']}\nGuía: {options['guidance_scale']}\nTamaño: {width}x{height}\n"))
	metrics = {"rate": round(images / spent * 60.0, 2), "images": images, "seconds_per_image": round(spent / images, 2), "steps": options["num_inference_steps"]}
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
