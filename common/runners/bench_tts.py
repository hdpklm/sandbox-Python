# sandbox-bundled-runner: copied into the engine folder when the engine has no program of its own; replaced on update.
"""Text to speech benchmark. Usage: bench_tts.py -m <model file> --benchmark tts [--task <language>]

The text is in the voice's own language (a Piper voice says it in its .onnx.json); --task only chooses it for voices
that speak several (Kokoro), or forces it.

Voices are recognised by their files: Piper (`<voice>.onnx` + `<voice>.onnx.json`) and Kokoro (`kokoro*.onnx` + `voices*.bin`).
Prints `[METRICS_OUTPUT] {"rate": <seconds of audio per second of synthesis>, ...}`.
"""
import argparse
import glob
import json
import os
import sys
import time

SENTENCES = {
	"es": [
		"El rápido zorro marrón salta sobre el perro perezoso mientras amanece en la ciudad.",
		"Esta es una prueba de síntesis de voz para medir cuántas veces más rápido que el tiempo real se genera el audio.",
		"Mañana por la mañana revisaremos los resultados del experimento con todo el equipo.",
	],
	"en": [
		"The quick brown fox jumps over the lazy dog while the sun rises over the city.",
		"This is a speech synthesis test to measure how many times faster than real time the audio is generated.",
		"Tomorrow morning we will review the results of the experiment with the whole team.",
	],
}
MIN_SECONDS = 8.0
MAX_ROUNDS = 12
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


def wav_writer(pcm16, rate):
	"""Writes 16-bit mono PCM to a WAV file."""
	def write(path):
		import wave
		with wave.open(path, "wb") as handle:
			handle.setnchannels(1)
			handle.setsampwidth(2)
			handle.setframerate(rate)
			handle.writeframes(pcm16)
	return write


def language(task):
	text = (task or "").lower()
	return "es" if any(x in text for x in ("span", "espa", "es_", "es-", "castell")) or text in ("es", "es es") else "en"


def piper_language(model):
	"""Language a Piper voice speaks: language.code or espeak.voice of its .onnx.json, else its file name (es_ES-davefx-medium)."""
	code = ""
	try:
		with open(model + ".json", encoding="utf-8") as f:
			config = json.load(f)
		code = (config.get("language") or {}).get("code") or (config.get("espeak") or {}).get("voice") or ""
	except (OSError, ValueError, AttributeError):
		code = ""
	code = code or os.path.basename(model).split("-")[0]
	return code.replace("-", "_").split("_")[0].lower()


def peak_memory_gb():
	try:
		import psutil
		return round(psutil.Process().memory_info().rss / (1024 ** 3), 2)
	except Exception:
		return None


def load_piper(model):
	try:
		from piper_tts import PiperVoice
	except ImportError:
		from piper import PiperVoice
	voice = PiperVoice.load(model)

	def synth(text):
		"""(seconds of audio, writer of that audio as WAV)."""
		seconds = 0.0
		chunks, rate = [], 22050
		for chunk in voice.synthesize(text):
			seconds += len(chunk.audio_int16_bytes) / 2 / chunk.sample_rate
			chunks.append(chunk.audio_int16_bytes)
			rate = chunk.sample_rate
		return seconds, wav_writer(b"".join(chunks), rate)
	return synth


def load_kokoro(model, lang):
	from kokoro_onnx import Kokoro
	folder = os.path.dirname(os.path.abspath(model))
	voices = sorted(glob.glob(os.path.join(folder, "voices*.bin")) + glob.glob(os.path.join(folder, "voices*.npz")))
	if not voices:
		raise RuntimeError("Falta el fichero de voces de Kokoro (voices-v1.0.bin) junto al modelo.")
	engine = Kokoro(model, voices[0])
	voice, code = ("ef_dora", "es") if lang == "es" else ("af_heart", "en-us")

	def synth(text):
		"""(seconds of audio, writer of that audio as WAV)."""
		import numpy
		samples, rate = engine.create(text, voice=voice, speed=1.0, lang=code)
		return len(samples) / rate, lambda path: wav_writer((numpy.clip(samples, -1, 1) * 32767).astype("<i2").tobytes(), rate)(path)
	return synth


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
	parser.add_argument("--benchmark", default="tts")
	parser.add_argument("--task", default="")
	args = parser.parse_args()
	model = args.model
	lang = language(args.task)
	name = os.path.basename(model).lower()
	if os.path.isfile(model + ".json"):
		# A Spanish voice reading English text measures nothing useful: the voice decides unless the job names a language.
		lang = lang if args.task else piper_language(model)
		synth = load_piper(model)
	elif "kokoro" in name:
		synth = load_kokoro(model, lang)
	else:
		raise RuntimeError(f"No sé sintetizar voz con «{os.path.basename(model)}»: se esperaba una voz Piper (.onnx + .onnx.json) o Kokoro.")
	if lang not in SENTENCES:
		print(f"[WARN] No hay texto en «{lang}»: se usa inglés.", flush=True)
	# The texts chosen in HackLM in the voice's language (another language would measure nothing useful), else the usual ones.
	sentences = [item["prompt"] for item in chosen_items() if item.get("prompt") and item.get("lang", lang) == lang] or SENTENCES.get(lang) or SENTENCES["en"]
	print(f"[INFO] Idioma del texto: {lang if lang in SENTENCES else 'en'}", flush=True)
	# [ITEM] .. [ITEM_DONE] bound one generation: the Sandbox gives each its own time limit, and loading the model does not count.
	print("[ITEM]", flush=True)
	synth(sentences[0])
	print("[ITEM_DONE]", flush=True)
	audio = spent = 0.0
	rounds = 0
	while rounds < MAX_ROUNDS and (spent < MIN_SECONDS or rounds < 2):
		for index, text in enumerate(sentences):
			print("[ITEM]", flush=True)
			start = time.perf_counter()
			produced, write = synth(text)
			spent += time.perf_counter() - start
			print("[ITEM_DONE]", flush=True)
			audio += produced
			if rounds == 0:
				keep_output(OUTPUT_DIR, f"voz_{index + 1}.wav", "audio", text, write)
		rounds += 1
	if audio <= 0 or spent <= 0:
		raise RuntimeError("El motor no generó audio.")
	metrics = {"rate": round(audio / spent, 2), "audio_seconds": round(audio, 1), "synth_seconds": round(spent, 2)}
	memory = peak_memory_gb()
	if memory:
		metrics["memory_gb"] = memory
	print("[METRICS_OUTPUT] " + json.dumps(metrics), flush=True)


if __name__ == "__main__":
	try:
		main()
	except Exception as exc:
		import traceback
		traceback.print_exc()
		print(f"ERROR: {exc}", file=sys.stderr, flush=True)
		sys.exit(1)
