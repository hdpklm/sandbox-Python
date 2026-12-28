"""One small file of every kind the viewer shows, for the tests and to look at them in a browser."""
import io
import math
import struct
import subprocess
import wave
import zipfile
from pathlib import Path

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
REL = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'


def picture(width=2400, height=1500, noise=40):
	import numpy
	from PIL import Image
	y, x = numpy.mgrid[0:height, 0:width]
	pixels = numpy.stack([x * 255 / width, y * 255 / height, 128 + 90 * numpy.sin(x / 90) * numpy.cos(y / 70)], axis=-1)
	pixels += numpy.random.default_rng(1).integers(0, noise, pixels.shape)
	return Image.fromarray(pixels.clip(0, 255).astype("uint8"))


def torus(steps=60, sides=28):
	point = lambda i, j: ((30 + 11 * math.cos(j * math.tau / sides)) * math.cos(i * math.tau / steps),
		(30 + 11 * math.cos(j * math.tau / sides)) * math.sin(i * math.tau / steps), 11 * math.sin(j * math.tau / sides))
	out = []
	for i in range(steps):
		for j in range(sides):
			a, b, c, d = point(i, j), point(i + 1, j), point(i + 1, j + 1), point(i, j + 1)
			out += [(a, b, c), (a, c, d)]
	return out


def zipped(path, files):
	with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
		for name, text in files.items():
			archive.writestr(name, '<?xml version="1.0" encoding="UTF-8"?>' + text)


def make_all(folder, ffmpeg=""):
	"""Writes them and returns their names."""
	folder = Path(folder)
	folder.mkdir(parents=True, exist_ok=True)
	big = picture()
	big.save(folder / "foto.png")
	picture(500, 800, 5).save(folder / "retrato.jpg", quality=80)
	(folder / "dibujo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120"><rect width="200" height="120" fill="#0f766e"/><circle cx="100" cy="60" r="40" fill="#fde68a"/><script>document.title="x"</script></svg>', encoding="utf-8")
	frames = [picture(200, 120, 2 + i * 9).rotate(i * 20) for i in range(6)]
	frames[0].save(folder / "anim.gif", save_all=True, append_images=frames[1:], duration=120, loop=0)
	with wave.open(str(folder / "voz.wav"), "wb") as out:
		out.setparams((1, 2, 16000, 0, "NONE", ""))
		out.writeframes(b"".join(struct.pack("<h", int(24000 * math.sin(i / 9) * abs(math.sin(i / 5200)) * abs(math.sin(i / 900)))) for i in range(16000 * 7)))
	triangles = torus()
	(folder / "toro.stl").write_bytes(b"\0" * 80 + struct.pack("<I", len(triangles)) + b"".join(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0) for a, b, c in triangles))
	(folder / "cubo.obj").write_text("".join(f"v {x} {y} {z}\n" for x in (0, 1) for y in (0, 2) for z in (0, 1)) + "f 1 2 4 3\nf 5 7 8 6\nf 1 5 6 2\nf 3 4 8 7\nf 1 3 7 5\nf 2 6 8 4\n", encoding="utf-8")
	pages = [picture(620, 877, 3 + i).convert("RGB") for i in range(3)]
	pages[0].save(folder / "informe.pdf", save_all=True, append_images=pages[1:])
	(folder / "ventas.csv").write_text("Mes;Unidades;Total\n" + "".join(f"Mes {i};{i * 7};{i * 13.5}\n" for i in range(1, 400)), encoding="utf-8")
	(folder / "notas.md").write_text("# Título\n\nUn párrafo con **negrita** y `código`.\n\n- uno\n- dos\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nprint(1)\n```\n<img src=x onerror=alert(1)>\n", encoding="utf-8")
	(folder / "programa.py").write_text("def suma(a, b):\n\treturn a + b\n", encoding="utf-8")
	zipped(folder / "carta.docx", {"word/document.xml": f'<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Carta de prueba</w:t></w:r></w:p><w:p><w:r><w:t>Primer párrafo del documento.</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Uno</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Dos</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>'})
	zipped(folder / "libro.xlsx", {"xl/workbook.xml": f'<workbook {X}><sheets><sheet name="Datos" sheetId="1" r:id="rId1"/></sheets></workbook>',
		"xl/_rels/workbook.xml.rels": f'<Relationships {REL}><Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>',
		"xl/sharedStrings.xml": f"<sst {X}><si><t>Nombre</t></si><si><t>Valor</t></si></sst>",
		"xl/worksheets/sheet1.xml": f'<worksheet {X}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Ana</t></is></c><c r="C2"><v>42</v></c></row></sheetData></worksheet>'})
	zipped(folder / "charla.pptx", {f"ppt/slides/slide{i}.xml": f"<p:sld {A}><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Diapositiva {i}</a:t></a:r></a:p><a:p><a:r><a:t>Contenido</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>" for i in (1, 2, 10)})
	if ffmpeg:
		subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=24:duration=6", "-f", "lavfi", "-i", "sine=440:duration=6",
			"-c:v", "libx264", "-b:v", "3M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(folder / "clip.mp4")], check=True, timeout=120)
	return sorted(p.name for p in folder.iterdir() if p.is_file())
