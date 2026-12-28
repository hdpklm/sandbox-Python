# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""Image generation speed benchmark with stable-diffusion.cpp (sd-cli). Usage: bench_imgspeed.py -m <model file> --benchmark imgspeed [--task 512x512]

sd-cli loads the model on every run, so two runs are timed: one image, then 1 + N images. The difference is the time of
N images without the load. Prints `[METRICS_OUTPUT] {"rate": <images per minute>, ...}`.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

PROMPT = "a photo of an astronaut riding a horse on mars, highly detailed"
OUTPUT_DIR = os.environ.get("BENCH_OUTPUT_DIR", "")
DEVICE = os.environ.get("BENCH_DEVICE", "")
MAX_KEPT = 10
HERE = os.path.dirname(os.path.abspath(__file__))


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


def find_program(folder=HERE):
	for name in ("sd-cli", "sd"):
		for candidate in (os.path.join(folder, "bin", name), os.path.join(folder, name)):
			for path in (candidate + ".exe", candidate) if sys.platform == "win32" else (candidate,):
				if os.path.isfile(path) and (sys.platform == "win32" or os.access(path, os.X_OK)):
					return path
	return None


def size_of(task):
	found = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", task or "")
	return (int(found.group(1)), int(found.group(2))) if found else (512, 512)


def settings(model, task):
	"""Steps and guidance: turbo / lightning models make an image in one step without guidance."""
	width, height = size_of(task)
	fast = any(word in os.path.basename(model).lower() for word in ("turbo", "lightning", "schnell"))
	return {"width": width, "height": height, "steps": 1 if fast else 20, "cfg": 1.0 if fast else 7.0}


def command(program, model, options, count, output, device):
	args = [program, "-m", model, "-p", PROMPT, "-W", str(options["width"]), "-H", str(options["height"]),
		"--steps", str(options["steps"]), "--cfg-scale", str(options["cfg"]), "-b", str(count), "--seed", "42", "-o", output]
	if device == "cpu":
		args += ["--backend", "cpu"]
	return args


def generate(program, model, options, count, folder, device):
	"""Runs sd-cli for count images into folder; returns the seconds it took."""
	os.makedirs(folder, exist_ok=True)
	# [ITEM] .. [ITEM_DONE] bound one generation: the Sandbox gives each its own time limit.
	print("[ITEM]", flush=True)
	started = time.perf_counter()
	done = subprocess.run(command(program, model, options, count, os.path.join(folder, "imagen.png"), device),
		cwd=os.path.dirname(program), capture_output=True, text=True, errors="replace")
	took = time.perf_counter() - started
	print("[ITEM_DONE]", flush=True)
	if done.returncode != 0:
		lines = [line for line in (done.stderr + "\n" + done.stdout).splitlines() if line.strip()]
		raise RuntimeError(f"sd-cli terminó con el código {done.returncode}: " + " | ".join(lines[-4:]))
	return took


def images_in(folder):
	return sorted(path for ext in ("png", "jpg", "webp") for path in glob.glob(os.path.join(folder, "*." + ext)))


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("-m", "--model", required=True)
	parser.add_argument("--benchmark", default="imgspeed")
	parser.add_argument("--task", default="")
	args = parser.parse_args()
	program = find_program()
	if not program:
		raise RuntimeError("No se encuentra sd-cli en la carpeta del motor: reinstala sd.cpp desde el Sandbox.")
	options = settings(args.model, args.task)
	work = tempfile.mkdtemp(prefix="sdcpp_")
	try:
		print(f"[START] sd.cpp {options['width']}x{options['height']} steps={options['steps']} device={DEVICE or 'auto'}", flush=True)
		single = generate(program, args.model, options, 1, os.path.join(work, "one"), DEVICE)
		# Enough extra images to fill about a minute, from the upper bound one image + load gives.
		extra = max(1, min(8, int(60 / max(single, 1.0))))
		batch = generate(program, args.model, options, 1 + extra, os.path.join(work, "batch"), DEVICE)
		spent = batch - single
		if spent <= 0:
			# The load time changed between runs: fall back to the whole batch, load included.
			spent, extra = batch, 1 + extra
		produced = images_in(os.path.join(work, "batch"))
		for index, path in enumerate(produced[:MAX_KEPT]):
			keep_output(OUTPUT_DIR, f"imagen_{index + 1:02d}{os.path.splitext(path)[1]}", "image", PROMPT,
				lambda dest, src=path: shutil.copyfile(src, dest))
		metrics = {"rate": round(extra / spent * 60.0, 2), "images": extra, "seconds_per_image": round(spent / extra, 2),
			"load_seconds": round(max(0.0, single - spent / extra), 2), "steps": options["steps"]}
		if os.path.isfile(args.model):
			metrics["model_gb"] = round(os.path.getsize(args.model) / (1024 ** 3), 2)
		print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)
	finally:
		shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
	try:
		main()
	except Exception as exc:
		import traceback
		traceback.print_exc()
		print(f"ERROR: {exc}", file=sys.stderr, flush=True)
		sys.exit(1)
