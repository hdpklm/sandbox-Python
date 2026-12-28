"""HTTP byte ranges and revalidation, for a server that has none of its own (the Sandbox's http.server)."""
import re
from pathlib import Path


def etag_of(path: Path) -> str:
	stat = Path(path).stat()
	return f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'


def parse_range(header, size: int):
	"""(first byte, last byte) of a "bytes=a-b" header; None to send the whole file; False when the range is outside it."""
	found = re.fullmatch(r"bytes=(\d*)-(\d*)", str(header or "").strip())
	if not found or not (found[1] or found[2]):
		return None
	if not found[1]:
		length = int(found[2])
		return (max(size - length, 0), size - 1) if length and size else False
	first = int(found[1])
	last = min(int(found[2]), size - 1) if found[2] else size - 1
	return (first, last) if first <= last else False
