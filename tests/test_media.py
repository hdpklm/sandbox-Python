"""python -m unittest discover -s tests   (from the repository folder; needs numpy and Pillow, better with imageio-ffmpeg and pypdfium2)"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
if "shared" not in sys.modules:
	# Both projects import this folder as a package named after the place where it is mounted.
	spec = importlib.util.spec_from_file_location("shared", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
	sys.modules["shared"] = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(sys.modules["shared"])

import samples
from shared import names
from shared.media import docs, kinds, previews, ranges


class MediaTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.temp = tempfile.TemporaryDirectory()
		cls.folder = Path(cls.temp.name)
		cls.cache = cls.folder / "thumbs"
		cls.names = samples.make_all(cls.folder, previews.ffmpeg_program())

	@classmethod
	def tearDownClass(cls):
		cls.temp.cleanup()

	def info(self, name):
		return previews.info(self.folder / name, self.cache)

	def test_every_picture_is_light(self):
		wanted = ["foto.png", "retrato.jpg", "anim.gif", "toro.stl", "cubo.obj", "informe.pdf"] + (["clip.mp4"] if previews.ffmpeg_program() else [])
		for name in wanted:
			with self.subTest(name):
				made = previews.thumbnail(self.folder / name, self.cache)
				self.assertIsNotNone(made)
				self.assertLess(made.stat().st_size, 40 * 1024)
				self.assertEqual(self.info(name).get("thumb"), 1)
				self.assertTrue(self.info(name).get("blur"))
		for name in ("notas.md", "voz.wav", "dibujo.svg", "carta.docx"):
			self.assertIsNone(previews.thumbnail(self.folder / name, self.cache))

	def test_screen_size_is_lighter_than_the_original(self):
		view = previews.view(self.folder / "foto.png", self.cache)
		self.assertLess(view.stat().st_size, (self.folder / "foto.png").stat().st_size / 4)
		self.assertIsNone(previews.view(self.folder / "retrato.jpg", self.cache))
		self.assertIsNone(previews.view(self.folder / "anim.gif", self.cache))

	def test_facts(self):
		self.assertEqual((self.info("foto.png")["w"], self.info("foto.png")["h"]), (2400, 1500))
		self.assertEqual(self.info("anim.gif")["frames"], 6)
		self.assertEqual(self.info("informe.pdf")["pages"], 3)
		voice = self.info("voz.wav")
		self.assertEqual((voice["dur"], len(voice["peaks"])), (7.0, 96))
		self.assertIn("z", voice["peaks"])
		if previews.ffmpeg_program():
			clip = self.info("clip.mp4")
			self.assertEqual((clip["w"], clip["h"], round(clip["dur"])), (1280, 720, 6))

	def test_pdf_pages(self):
		self.assertIsNotNone(previews.page(self.folder / "informe.pdf", self.cache, 3))
		self.assertIsNone(previews.page(self.folder / "informe.pdf", self.cache, 4))
		self.assertIsNone(previews.page(self.folder / "foto.png", self.cache, 1))

	def test_documents_as_data(self):
		kind_of = {name: docs.content(self.folder / name) for name in ("informe.pdf", "ventas.csv", "libro.xlsx", "carta.docx", "charla.pptx", "notas.md")}
		self.assertEqual([d["type"] for d in kind_of.values()], ["pages", "table", "table", "blocks", "slides", "text"])
		self.assertEqual(kind_of["ventas.csv"]["sheets"][0]["rows"][1], ["Mes 1", "7", "13.5"])
		# The empty column between A and C is kept.
		self.assertEqual(kind_of["libro.xlsx"]["sheets"][0]["rows"], [["Nombre", "", "Valor"], ["Ana", "", "42"]])
		self.assertEqual(kind_of["carta.docx"]["blocks"][0]["x"], "Carta de prueba")
		self.assertEqual([s[0] for s in kind_of["charla.pptx"]["slides"]], ["Diapositiva 1", "Diapositiva 2", "Diapositiva 10"])
		json.dumps(kind_of)

	def test_damaged_files_never_fail(self):
		for name in ("roto.png", "roto.pdf", "roto.stl", "roto.glb", "roto.wav", "roto.mp4", "roto.xlsx", "roto.docx", "roto.pptx", "roto.csv"):
			with self.subTest(name):
				path = self.folder / name
				path.write_bytes(b"\x00\xffno es nada")
				self.assertIsInstance(previews.info(path, self.cache), dict)
				self.assertIsInstance(docs.content(path), dict)
				previews.forget(path, self.cache)
				path.unlink()

	def test_a_changed_file_gets_new_previews(self):
		path = self.folder / "cambia.png"
		samples.picture(100, 50).save(path)
		self.assertEqual(self.info("cambia.png")["w"], 100)
		samples.picture(300, 50).save(path)
		import os
		later = path.stat().st_mtime + 5
		os.utime(path, (later, later))
		self.assertEqual(self.info("cambia.png")["w"], 300)
		previews.forget(path, self.cache)
		self.assertFalse([p for p in self.cache.iterdir() if p.name.startswith("cambia.png")])
		path.unlink()

	def test_variants(self):
		ask = lambda name, **query: previews.variant(self.folder / name, self.cache, query)
		self.assertIsNone(ask("foto.png"))
		self.assertEqual(ask("foto.png", thumb="1")[2], "image/webp")
		self.assertEqual(ask("foto.png", info="1")[0], "json")
		self.assertIsNone(ask("foto.png", page="../../x"))

	def test_ranges(self):
		self.assertEqual(ranges.parse_range("bytes=0-", 10), (0, 9))
		self.assertEqual(ranges.parse_range("bytes=2-4", 10), (2, 4))
		self.assertEqual(ranges.parse_range("bytes=-3", 10), (7, 9))
		self.assertIs(ranges.parse_range("bytes=10-", 10), False)
		self.assertIsNone(ranges.parse_range("bytes=1-2,4-5", 10))
		self.assertIsNone(ranges.parse_range(None, 10))

	def test_names(self):
		self.assertEqual(names.name_key("[shared] Llama3:latest"), "llama3")
		self.assertEqual(names.canonical_model("x:latest"), "x")
		catalog = json.loads((ROOT / "data" / "catalog.json").read_text(encoding="utf-8"))
		self.assertTrue(names.flatten_models(catalog["models_catalog"]))
		self.assertEqual(kinds.mime_of("a.html"), "text/html; charset=utf-8")


if __name__ == "__main__":
	unittest.main()
