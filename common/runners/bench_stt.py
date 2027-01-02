# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""Speech to text benchmark. Usage: bench_stt.py -m <model> --benchmark stt [--task <language>]

Models: faster-whisper repos (CTranslate2) or whisper.cpp `ggml-*.bin` files (needs whisper-cli in the engine folder).
Prints `[METRICS_OUTPUT] {"rate": <seconds of audio per second of transcription>, "wer": <word error rate %>, ...}`.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = {
	"es": "Hoy es un buen día para probar el reconocimiento de voz. Vamos a leer varias frases con calma para medir cuánto tarda el motor en transcribir el audio. La ciudad despierta lentamente mientras los primeros trenes cruzan el puente sobre el río. Mañana revisaremos los resultados del experimento con todo el equipo de trabajo.",
	"en": "Today is a good day to test speech recognition. We will read several sentences slowly to measure how long the engine takes to transcribe the audio. The city wakes up slowly while the first trains cross the bridge over the river. Tomorrow we will review the results of the experiment with the whole team.",
}
MIN_SECONDS = 8.0
MAX_ROUNDS = 10


def language(task):
	text = (task or "").lower()
	return "es" if any(x in text for x in ("span", "espa", "castell")) or text in ("es", "es es") else "en"


def words(text):
	text = unicodedata.normalize("NFKD", text.lower())
	text = "".join(c for c in text if not unicodedata.combining(c))
	return re.findall(r"[a-z0-9]+", text)


def wer(reference, hypothesis):
	ref, hyp = words(reference), words(hypothesis)
	row = list(range(len(hyp) + 1))
	for i, r in enumerate(ref, 1):
		prev, row[0] = row[0], i
		for j, h in enumerate(hyp, 1):
			prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
	return round(100.0 * row[len(hyp)] / max(1, len(ref)), 1)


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


def cuda_libraries():
	"""PyTorch ships the CUDA runtime DLLs (cublas...) faster-whisper needs; the sandbox has no PATH to find them."""
	try:
		import importlib.util
		spec = importlib.util.find_spec("torch")
		folder = os.path.join(os.path.dirname(spec.origin), "lib") if spec and spec.origin else ""
		if folder and os.path.isdir(folder) and hasattr(os, "add_dll_directory"):
			os.add_dll_directory(folder)
			os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
	except Exception:
		pass


def faster_whisper(model, lang, wav):
	from faster_whisper import WhisperModel
	cuda_libraries()
	try:
		import ctranslate2
		cuda = ctranslate2.get_cuda_device_count() > 0
	except Exception:
		cuda = False
	source = repo_id(model)
	for device, compute in ((("cuda", "float16"),) if cuda else ()) + (("cpu", "int8"),):
		engine = WhisperModel(source, device=device, compute_type=compute)

		def run(path, engine=engine):
			segments, _ = engine.transcribe(path, language=lang, beam_size=1)
			return " ".join(s.text.strip() for s in segments)
		try:
			run(wav)
			return run
		except Exception as exc:
			# The GPU libraries are missing or unusable: measure on the CPU instead of failing.
			print(f"[WARN] {device} no disponible ({exc}); usando CPU", flush=True)
	raise RuntimeError("faster-whisper no pudo transcribir ni en GPU ni en CPU.")


def whisper_cpp(model, lang):
	engine_dir = HERE
	exe = None
	for folder, _, files in os.walk(engine_dir):
		for name in files:
			if name.lower() in ("whisper-cli.exe", "whisper-cli", "main.exe"):
				exe = os.path.join(folder, name)
	if not exe:
		raise RuntimeError("whisper.cpp no tiene whisper-cli en su carpeta: instala la versión compilada del motor.")

	def run(wav):
		out = subprocess.run([exe, "-m", model, "-f", wav, "-l", lang, "-nt", "-np"], capture_output=True, encoding="utf-8", errors="replace", cwd=os.path.dirname(exe))
		if out.returncode != 0:
			raise RuntimeError("whisper-cli falló: " + (out.stderr or out.stdout)[-300:])
		return out.stdout
	return run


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


def audio_seconds(wav):
	with wave.open(wav, "rb") as handle:
		return handle.getnframes() / handle.getframerate()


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
	parser.add_argument("--benchmark", default="stt")
	parser.add_argument("--task", default="")
	args = parser.parse_args()
	lang = language(args.task)
	# The recording chosen in HackLM (its language first), with the text it says as the reference.
	items = [item for item in chosen_items() if item.get("audio") and item.get("prompt")]
	item = next((i for i in items if i.get("lang") == lang), items[0] if items else None)
	if item:
		lang = item.get("lang") or lang
		REFERENCE[lang] = item["prompt"]
	wav = os.path.join(HERE, "samples", os.path.basename(item["audio"]) if item else lang + ".wav")
	if not os.path.isfile(wav):
		raise RuntimeError("Falta el audio de muestra " + wav)
	name = os.path.basename(args.model).lower()
	transcribe = whisper_cpp(args.model, lang) if name.startswith("ggml-") else faster_whisper(args.model, lang, wav)
	# [ITEM] .. [ITEM_DONE] bound one generation: the Sandbox gives each its own time limit, and loading the model does not count.
	print("[ITEM]", flush=True)
	transcribe(wav)
	print("[ITEM_DONE]", flush=True)
	clip = audio_seconds(wav)
	audio = spent = 0.0
	rounds = 0
	text = ""
	while rounds < MAX_ROUNDS and (spent < MIN_SECONDS or rounds < 2):
		print("[ITEM]", flush=True)
		start = time.perf_counter()
		text = transcribe(wav)
		spent += time.perf_counter() - start
		print("[ITEM_DONE]", flush=True)
		audio += clip
		rounds += 1
	error = wer(REFERENCE[lang], text)
	folder = os.environ.get("BENCH_OUTPUT_DIR", "")
	keep_output(folder, "audio_de_entrada.wav", "audio", "Audio que se transcribe", lambda path: shutil.copyfile(wav, path))
	keep_output(folder, "transcripcion.txt", "text", f"Transcripción (WER {error})", lambda path: open(path, "w", encoding="utf-8").write(
		"Referencia:\n" + REFERENCE[lang] + "\n\nTranscripción del modelo:\n" + str(text).strip() + "\n"))
	metrics = {"rate": round(audio / spent, 2), "wer": error, "audio_seconds": round(audio, 1), "transcribe_seconds": round(spent, 2)}
	if args.benchmark == "sttq":
		# Quality of the transcription: share of the reference words recognised.
		metrics["pass"] = round(max(0.0, 100.0 - error), 1)
	print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)


if __name__ == "__main__":
	try:
		main()
	except Exception as exc:
		import traceback
		traceback.print_exc()
		print(f"ERROR: {exc}", file=sys.stderr, flush=True)
		sys.exit(1)
