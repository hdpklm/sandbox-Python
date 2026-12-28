"""What each file extension is: its kind for the web, its media type and how it can be served."""

EXTENSIONS = {
	"image": {"png", "jpg", "jpeg", "webp", "gif", "svg"},
	"audio": {"wav", "mp3", "ogg", "flac", "m4a"},
	"video": {"mp4", "webm", "mov", "mkv", "avi"},
	"model3d": {"stl", "obj", "glb"},
	"document": {"pdf", "docx", "xlsx", "pptx", "csv"},
	"text": {"txt", "md", "json", "tex", "py", "sql", "js", "ts", "html", "css", "rs", "cpp", "c", "h", "java", "go", "sh", "bat", "yaml", "yml", "xml", "scad"},
}
KIND_OF = {ext: kind for kind, extensions in EXTENSIONS.items() for ext in extensions}
MIME = {
	"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif", "svg": "image/svg+xml",
	"wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg", "flac": "audio/flac", "m4a": "audio/mp4",
	"mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime", "mkv": "video/x-matroska", "avi": "video/x-msvideo",
	"stl": "model/stl", "obj": "model/obj", "glb": "model/gltf-binary", "gltf": "model/gltf+json",
	"pdf": "application/pdf", "csv": "text/csv; charset=utf-8", "json": "application/json",
	"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
	"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
	"pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
	"md": "text/markdown; charset=utf-8", "html": "text/html; charset=utf-8", "py": "text/x-python; charset=utf-8",
}
# A generated page or drawing may hold scripts: it runs, if at all, in an origin of its own, without the web's session.
SAFE_POLICY = "default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; sandbox"


def extension_of(name) -> str:
	text = str(name or "")
	return text.rsplit(".", 1)[-1].lower() if "." in text else ""


def kind_of(name) -> str:
	return KIND_OF.get(extension_of(name), "")


def mime_of(name) -> str:
	extension = extension_of(name)
	return MIME.get(extension) or ("text/plain; charset=utf-8" if KIND_OF.get(extension) == "text" else "application/octet-stream")
