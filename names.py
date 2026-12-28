"""Rules both projects must apply the same way to compare engine and model names and to read the catalog."""
import re


def name_key(name) -> str:
	"""Comparable form of an engine or model name."""
	text = str(name or "").strip().lower()
	if text.startswith("[shared] "):
		text = text[len("[shared] "):]
	for suffix in (":latest", ".gguf"):
		if text.endswith(suffix):
			text = text[:-len(suffix)]
	return re.sub(r"[^a-z0-9]", "", text)


def canonical_model(model: str) -> str:
	"""Ollama's default tag is left out: «X» (what the machine lists) and «X:latest» (what a client asks for) are the same model."""
	model = model.strip()
	return model[:-len(":latest")] if model.endswith(":latest") else model


def flatten_models(models) -> dict:
	"""The catalog file groups downloads as model -> quantization -> name; everything else works with one entry per name.
	Entries that are not well formed are skipped: a Sandbox may read an older or damaged copy."""
	out = {}
	for model, group in (models or {}).items():
		if not isinstance(group, dict) or not isinstance(group.get("quantizations"), dict):
			continue
		for quant, downloads in group["quantizations"].items():
			if not isinstance(downloads, dict):
				continue
			for key, entry in downloads.items():
				if isinstance(entry, dict):
					out[key] = {**entry, "category": group.get("category") or "", "bench_model": model, "bench_quant": "" if quant == "default" else quant}
	return out
