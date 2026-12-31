"""Text and tables of documents (Word, Excel, PowerPoint, CSV, code), as plain data the web draws itself.

A document is never sent as HTML, so nothing written inside it can run on the page. Only the standard library is used."""
import csv
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .kinds import extension_of

MAX_TEXT_BYTES = 200 * 1024
MAX_MEMBER_BYTES = 30 * 1024 * 1024
MAX_ROWS, MAX_COLUMNS, MAX_SHEETS, MAX_BLOCKS = 500, 50, 10, 3000
MAX_CELL = 500
SNIPPET_LINES, SNIPPET_CHARS = 12, 600
MAX_PLAIN_CHARS = 200_000


def _tag(node) -> str:
	return node.tag.rsplit("}", 1)[-1]


def _xml(archive: zipfile.ZipFile, name: str):
	"""A part of an Office file. Refuses the ones that unpack to something huge or declare entities."""
	if archive.getinfo(name).file_size > MAX_MEMBER_BYTES:
		raise ValueError("documento demasiado grande")
	data = archive.read(name)
	if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
		raise ValueError("documento no válido")
	return ElementTree.fromstring(data)


def _text(node) -> str:
	out = []
	for item in node.iter():
		tag = _tag(item)
		if tag == "t":
			out.append(item.text or "")
		elif tag == "tab":
			out.append("\t")
		elif tag in ("br", "cr"):
			out.append("\n")
	return "".join(out)


def read_text(path: Path, limit: int = MAX_TEXT_BYTES) -> dict:
	with open(path, "rb") as f:
		data = f.read(limit + 1)
	return {"type": "text", "format": extension_of(path.name), "text": data[:limit].decode("utf-8", "replace"), "truncated": len(data) > limit}


def _sheet(name: str, rows: list, total: int) -> dict:
	return {"name": name, "rows": [[str(cell)[:MAX_CELL] for cell in row[:MAX_COLUMNS]] for row in rows], "total": total}


def read_csv(path: Path) -> dict:
	with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
		sample = f.read(8192)
		f.seek(0)
		try:
			dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
		except csv.Error:
			dialect = csv.excel
		rows, total = [], 0
		for row in csv.reader(f, dialect):
			if not any(cell.strip() for cell in row):
				continue
			total += 1
			if len(rows) <= MAX_ROWS:
				rows.append(row)
	return {"type": "table", "sheets": [_sheet("", rows, total)]}


def _column(reference: str) -> int:
	number = 0
	for letter in re.match(r"[A-Z]*", reference or "")[0]:
		number = number * 26 + ord(letter) - 64
	return number - 1


def read_xlsx(path: Path) -> dict:
	with zipfile.ZipFile(path) as archive:
		names = set(archive.namelist())
		shared = [_text(item) for item in _xml(archive, "xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in names else []
		titles = [s.get("name") or "" for s in _xml(archive, "xl/workbook.xml").iter() if _tag(s) == "sheet"]
		files = sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
		sheets = []
		for index, name in enumerate(files[:MAX_SHEETS]):
			rows, total = [], 0
			for row in (r for r in _xml(archive, name).iter() if _tag(r) == "row"):
				total += 1
				if len(rows) > MAX_ROWS:
					continue
				cells: list[str] = []
				for cell in row:
					at = _column(cell.get("r") or "")
					at = at if at >= 0 else len(cells)
					if at >= MAX_COLUMNS:
						continue
					value = next((child.text or "" for child in cell if _tag(child) == "v"), "")
					if cell.get("t") == "s":
						value = shared[int(value)] if value.isdigit() and int(value) < len(shared) else ""
					elif cell.get("t") == "inlineStr":
						value = _text(cell)
					cells.extend([""] * (at + 1 - len(cells)))
					cells[at] = value
				rows.append(cells)
			sheets.append(_sheet(titles[index] if index < len(titles) else "", rows, total))
	return {"type": "table", "sheets": sheets}


def read_docx(path: Path) -> dict:
	"""Paragraphs as blocks: h1-h3, li, p and table."""
	with zipfile.ZipFile(path) as archive:
		root = _xml(archive, "word/document.xml")
	body = next((n for n in root if _tag(n) == "body"), root)
	blocks = []
	for node in body:
		if len(blocks) >= MAX_BLOCKS:
			return {"type": "blocks", "blocks": blocks, "truncated": True}
		if _tag(node) == "tbl":
			rows = [[_text(cell)[:MAX_CELL] for cell in row if _tag(cell) == "tc"][:MAX_COLUMNS] for row in node if _tag(row) == "tr"]
			blocks.append({"t": "table", "rows": rows[:MAX_ROWS]})
		elif _tag(node) == "p":
			text = _text(node)
			if not text.strip():
				continue
			style = next((v for n in node.iter() if _tag(n) == "pStyle" for k, v in n.attrib.items() if k.endswith("val")), "")
			level = re.search(r"(?:heading|ttulo|titulo|título)\s*(\d)", style, re.I)
			listed = any(_tag(n) == "numPr" for n in node.iter()) or style.lower().startswith("list")
			kind = "h1" if style.lower() == "title" else f"h{min(int(level[1]), 3) or 1}" if level else "li" if listed else "p"
			blocks.append({"t": kind, "x": text})
	return {"type": "blocks", "blocks": blocks, "truncated": False}


def read_pptx(path: Path) -> dict:
	with zipfile.ZipFile(path) as archive:
		files = sorted((n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
		slides = []
		for name in files[:200]:
			lines = [_text(p) for p in _xml(archive, name).iter() if _tag(p) == "p"]
			slides.append([line for line in lines if line.strip()])
	return {"type": "slides", "slides": slides}


OFFICE = {"docx": read_docx, "xlsx": read_xlsx, "pptx": read_pptx}


def content(path: Path) -> dict:
	"""What the viewer draws. {"type": "none", "error"} for a file that cannot be read."""
	path = Path(path)
	extension = extension_of(path.name)
	try:
		if extension == "pdf":
			from . import previews
			pages = previews.pdf_pages(path)
			return {"type": "pages", "pages": pages} if pages else {"type": "none", "error": "No se pudo leer el PDF."}
		if extension == "csv":
			return read_csv(path)
		if extension in OFFICE:
			# Some models write plain text under an Office extension: it is shown as the text it is.
			if not zipfile.is_zipfile(path):
				return read_csv(path) if extension == "xlsx" else read_text(path)
			return OFFICE[extension](path)
		return read_text(path)
	except Exception as exc:
		return {"type": "none", "error": str(exc)[:200] or "No se pudo leer el documento."}


def _table_lines(rows: list) -> list[str]:
	return ["| " + " | ".join(cell.replace("\n", " ").replace("|", "/") for cell in row) + " |" for row in rows]


def _pdf_text(path: Path) -> str:
	import pypdfium2
	from . import previews
	parts, size = [], 0
	with previews._pdf_lock:
		document = pypdfium2.PdfDocument(str(path))
		try:
			for number in range(len(document)):
				page = document[number]
				parts.append(f"[Página {number + 1}]\n" + page.get_textpage().get_text_range())
				page.close()
				size += len(parts[-1])
				if size > MAX_PLAIN_CHARS:
					break
		finally:
			document.close()
	return "\n\n".join(parts).replace("\r\n", "\n")


def plain_text(path: Path) -> dict:
	"""What a language model reads of a document: {"ok", "text", "truncated"} (Markdown-like), or {"ok": False, "error"}."""
	path = Path(path)
	try:
		if extension_of(path.name) == "pdf":
			text = _pdf_text(path)
			if not re.sub(r"\[Página \d+\]", "", text).strip():
				return {"ok": False, "error": "El PDF no tiene texto: son imágenes escaneadas."}
		else:
			data = content(path)
			if data["type"] == "none":
				return {"ok": False, "error": data["error"]}
			if data["type"] == "table":
				text = "\n\n".join("\n".join(([f"## {s['name']}"] if s["name"] else []) + _table_lines(s["rows"])) for s in data["sheets"])
			elif data["type"] == "slides":
				text = "\n\n".join(f"## Diapositiva {n}\n" + "\n".join(lines) for n, lines in enumerate(data["slides"], 1))
			elif data["type"] == "blocks":
				marks = {"h1": "# ", "h2": "## ", "h3": "### ", "li": "- "}
				text = "\n".join("\n".join(_table_lines(b["rows"])) if b["t"] == "table" else marks.get(b["t"], "") + b["x"] for b in data["blocks"])
			else:
				text = data["text"]
				if "\x00" in text:
					return {"ok": False, "error": "Ese archivo no es un documento de texto."}
		return {"ok": True, "text": text[:MAX_PLAIN_CHARS], "truncated": len(text) > MAX_PLAIN_CHARS}
	except Exception as exc:
		return {"ok": False, "error": str(exc)[:200] or "No se pudo leer el documento."}


def summary(path: Path) -> dict:
	"""The first lines ("snippet") or first cells ("cells") of a document, and how long it is, for its card."""
	path = Path(path)
	if extension_of(path.name) == "pdf":
		return {}
	data = content(path)
	if data["type"] == "table" and data["sheets"]:
		sheet = data["sheets"][0]
		return {"cells": [[cell[:40] for cell in row[:5]] for row in sheet["rows"][:6]], "rows": sheet["total"]}
	if data["type"] == "blocks":
		lines = [b["x"] if "x" in b else " | ".join(b["rows"][0]) if b["rows"] else "" for b in data["blocks"][:SNIPPET_LINES]]
	elif data["type"] == "slides":
		return {"snippet": "\n".join(line for slide in data["slides"][:3] for line in slide)[:SNIPPET_CHARS], "slides": len(data["slides"])}
	elif data["type"] == "text":
		lines = data["text"].splitlines()[:SNIPPET_LINES]
	else:
		return {}
	return {"snippet": "\n".join(lines)[:SNIPPET_CHARS]}
