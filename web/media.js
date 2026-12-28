// Cards and full-screen viewer of generated files (image, video, audio, 3D, documents, text), the same in HackLM and the Sandbox.
// A card only downloads its small WebP picture (and only when it is about to be seen); the file itself waits for a click.
// An item is {name, url, kind?, size?, caption?, text?, info?}; info are the facts the server already knows (media/previews.py).
const MediaView = {
	KINDS: {
		image: ["png", "jpg", "jpeg", "webp", "gif", "svg"],
		video: ["mp4", "webm", "mov", "mkv", "avi"],
		audio: ["wav", "mp3", "ogg", "flac", "m4a"],
		model3d: ["stl", "obj", "glb"],
		document: ["pdf", "docx", "xlsx", "pptx", "csv"]
	},
	ICONS: { image: "🖼️", video: "🎬", audio: "🎙️", model3d: "🧊", document: "📄", text: "📝" },
	// A 3D model bigger than this (or any, with the browser's data saver) is only downloaded after asking.
	ASK_BYTES: 25 * 1024 * 1024,

	el(tag, attrs, ...children) {
		const node = document.createElement(tag);
		Object.entries(attrs || {}).forEach(([key, value]) => {
			if (value === null || value === undefined || value === false) return;
			if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
			else node.setAttribute(key, value === true ? "" : value);
		});
		node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
		return node;
	},

	extension(name) {
		return /\.[^.]+$/.test(String(name || "")) ? String(name).split(".").pop().toLowerCase() : "";
	},

	kind(o) {
		const extension = MediaView.extension(o.name);
		const own = Object.keys(MediaView.KINDS).find((k) => MediaView.KINDS[k].includes(extension));
		// Some videos are saved as an animated GIF: what the server says they are wins.
		if (extension === "gif" && o.kind === "video") return "video";
		return own || (MediaView.ICONS[o.kind] ? o.kind : "text");
	},

	// Adds a parameter to an address that may already have others.
	url(o, param) {
		return o.url + (o.url.includes("?") ? "&" : "?") + param;
	},

	size(bytes) {
		if (!bytes) return "";
		const units = ["B", "KB", "MB", "GB"];
		const step = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 3);
		return (bytes / 1024 ** step).toFixed(step > 1 ? 1 : 0) + " " + units[step];
	},

	time(seconds) {
		if (!Number.isFinite(seconds) || seconds < 0) return "";
		const total = seconds > 0 && seconds < 1 ? 1 : Math.round(seconds);
		const pad = (n) => String(n).padStart(2, "0");
		const h = Math.floor(total / 3600), m = Math.floor(total / 60) % 60;
		return (h ? h + ":" + pad(m) : m) + ":" + pad(total % 60);
	},

	savesData() {
		return Boolean(navigator.connection && navigator.connection.saveData);
	},

	// Runs once, when the element is about to be seen.
	whenSeen(node, run) {
		if (!("IntersectionObserver" in window)) return run();
		const watcher = new IntersectionObserver((entries) => {
			if (!entries.some((e) => e.isIntersecting)) return;
			watcher.disconnect();
			run();
		}, { rootMargin: "200px" });
		watcher.observe(node);
	},

	json(o, param) {
		return fetch(MediaView.url(o, param), { credentials: "same-origin" }).then((res) => {
			if (!res.ok) throw new Error("HTTP " + res.status);
			return res.json();
		});
	},

	// Starting one audio or video pauses every other one.
	watch() {
		if (MediaView.watching) return;
		MediaView.watching = true;
		document.addEventListener("play", (e) => {
			if (!/^(AUDIO|VIDEO)$/.test(e.target.tagName)) return;
			document.querySelectorAll("audio, video").forEach((m) => { if (m !== e.target && !m.paused) m.pause(); });
		}, true);
	},

	// ---- Cards

	// The preview of an item. group (optional): function that gives the items the viewer's arrows go through.
	card(o, group) {
		MediaView.watch();
		const kind = MediaView.kind(o);
		const open = () => MediaView.open(o, group && group());
		if (kind === "audio") return MediaView.player(o);
		if (kind === "video") return MediaView.videoCard(o);
		if (kind === "image" || kind === "model3d" || MediaView.extension(o.name) === "pdf") return MediaView.pictureCard(o, kind, open);
		return MediaView.textCard(o, open);
	},

	frame(o, kind, attrs, ...children) {
		const info = o.info || {};
		const node = MediaView.el("button", { type: "button", class: "mx-card mx-" + kind, "data-media": kind, ...attrs }, ...children);
		// The box has its final shape and a blurred copy from the start: nothing jumps when the picture arrives.
		if (info.w && info.h) node.style.aspectRatio = Math.min(Math.max(info.w / info.h, 0.6), 2.2);
		if (info.blur) node.style.backgroundImage = "url(data:image/webp;base64," + info.blur + ")";
		return node;
	},

	picture(o, kind) {
		const image = MediaView.el("img", { src: MediaView.extension(o.name) === "svg" ? o.url : MediaView.url(o, "thumb=1"), alt: o.caption || o.name, loading: "lazy", decoding: "async" });
		image.addEventListener("load", () => image.classList.add("ready"), { once: true });
		image.addEventListener("error", () => image.replaceWith(MediaView.missing(o, kind)), { once: true });
		return image;
	},

	// In place of a picture that could not be made, with a button to ask the server for it again. The button goes away with it.
	missing(o, kind) {
		const text = MediaView.el("span", {}, "Sin vista previa");
		const box = MediaView.el("span", { class: "mx-empty" }, MediaView.el("span", { class: "mx-icon", "aria-hidden": "true" }, MediaView.ICONS[kind]), text);
		if (MediaView.extension(o.name) === "svg") return box;
		const retry = (e) => {
			// The card around it opens or plays the file.
			e.preventDefault();
			e.stopPropagation();
			if (button.hidden) return;
			button.hidden = true;
			text.textContent = "Generando vista previa…";
			const image = MediaView.el("img", { alt: o.caption || o.name });
			image.addEventListener("load", () => { image.classList.add("ready"); box.replaceWith(image); }, { once: true });
			image.addEventListener("error", () => { button.hidden = false; text.textContent = "Sin vista previa"; }, { once: true });
			// Another address: the browser may remember the failed one.
			image.src = MediaView.url(o, "thumb=1&retry=" + Date.now());
		};
		// Not a <button>: the card already is one.
		const button = MediaView.el("span", { class: "mx-button mx-retry", role: "button", tabindex: "0", onclick: retry,
			onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") retry(e); } }, "Generar vista previa");
		box.append(button);
		return box;
	},

	badge(text) {
		return text ? MediaView.el("span", { class: "mx-badge", "data-no-i18n": "" }, text) : null;
	},

	pictureCard(o, kind, open) {
		const info = o.info || {};
		const label = kind === "model3d" ? "🧊 3D" : kind === "document" ? "PDF" + (info.pages ? " · " + info.pages : "") : info.frames ? "GIF" : "";
		return MediaView.frame(o, kind, { title: kind === "model3d" ? "Ver el modelo 3D" : "Ver a tamaño completo", onclick: open }, MediaView.picture(o, kind), MediaView.badge(label));
	},

	// Only its poster until it is played; then it plays in the same place.
	videoCard(o) {
		const info = o.info || {};
		const card = MediaView.frame(o, "video", { title: "Reproducir" }, MediaView.picture(o, "video"),
			MediaView.el("span", { class: "mx-play", "aria-hidden": "true" }, "▶"), MediaView.badge(MediaView.time(info.dur)));
		card.addEventListener("click", () => {
			const video = MediaView.video(o);
			video.style.aspectRatio = card.style.aspectRatio;
			card.replaceWith(video);
			video.focus();
		});
		return card;
	},

	video(o) {
		const gif = MediaView.extension(o.name) === "gif";
		const video = MediaView.el("video", { class: "mx-video", src: gif ? MediaView.url(o, "mp4=1") : o.url, poster: MediaView.url(o, "thumb=1"),
			controls: "", autoplay: "", playsinline: "", preload: "auto" });
		video.addEventListener("error", () => {
			// Without ffmpeg on the server a GIF stays a GIF.
			video.replaceWith(gif ? MediaView.el("img", { class: "mx-video", src: o.url, alt: o.name }) : MediaView.el("p", { class: "mx-note" }, "No se pudo reproducir."));
		}, { once: true });
		return video;
	},

	// The waveform is the seek bar. Nothing of the recording is downloaded until play.
	player(o, large) {
		const audio = MediaView.el("audio", { src: o.url, preload: "none" });
		const button = MediaView.el("button", { type: "button", class: "mx-toggle", "aria-label": "Reproducir" }, "▶");
		const clock = MediaView.el("span", { class: "mx-clock", "data-no-i18n": "" });
		const bars = MediaView.el("div", { class: "mx-wave", role: "slider", tabindex: "0", "aria-label": "Posición", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0" });
		const box = MediaView.el("div", { class: "mx-player" + (large ? " large" : ""), "data-media": "audio" }, button, bars, clock, audio);
		let info = o.info || {};
		const total = () => (Number.isFinite(audio.duration) ? audio.duration : info.dur) || 0;
		const paint = () => {
			const part = total() ? audio.currentTime / total() : 0;
			bars.style.setProperty("--mx-done", part * 100 + "%");
			bars.setAttribute("aria-valuenow", String(Math.round(part * 100)));
			clock.textContent = audio.currentTime ? MediaView.time(audio.currentTime) + " / " + MediaView.time(total()) : MediaView.time(total() || NaN);
		};
		const draw = () => { bars.replaceChildren(MediaView.wave(info.peaks, "mx-wave-base"), MediaView.wave(info.peaks, "mx-wave-done")); paint(); };
		const toggle = () => (audio.paused ? audio.play().catch(() => { clock.textContent = "—"; }) : audio.pause());
		const seek = (part) => {
			const go = () => { audio.currentTime = Math.min(Math.max(part, 0), 1) * total(); paint(); };
			if (audio.readyState) return go();
			audio.addEventListener("loadedmetadata", go, { once: true });
			toggle();
		};
		button.addEventListener("click", toggle);
		bars.addEventListener("click", (e) => { const r = bars.getBoundingClientRect(); seek((e.clientX - r.left) / r.width); });
		bars.addEventListener("keydown", (e) => {
			if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
			e.preventDefault();
			e.stopPropagation();
			seek((audio.currentTime + (e.key === "ArrowRight" ? 5 : -5)) / (total() || 1));
		});
		audio.addEventListener("play", () => { button.textContent = "❚❚"; button.setAttribute("aria-label", "Pausa"); });
		audio.addEventListener("pause", () => { button.textContent = "▶"; button.setAttribute("aria-label", "Reproducir"); });
		audio.addEventListener("timeupdate", paint);
		audio.addEventListener("loadedmetadata", paint);
		draw();
		if (!info.peaks) MediaView.whenSeen(box, () => MediaView.json(o, "info=1").then((found) => { info = found; draw(); }).catch(() => {}));
		return box;
	},

	wave(peaks, name) {
		const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
		const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
		const levels = peaks ? Array.from(peaks, (c) => parseInt(c, 36) / 35) : new Array(96).fill(0);
		path.setAttribute("d", levels.map((v, i) => { const h = Math.max(v * 38, 2); return "M" + (i * 3 + 1.5) + " " + (20 - h / 2) + "v" + h; }).join(""));
		svg.setAttribute("viewBox", "0 0 " + levels.length * 3 + " 40");
		svg.setAttribute("preserveAspectRatio", "none");
		svg.setAttribute("class", name);
		svg.append(path);
		return svg;
	},

	// The first lines of a text or cells of a table, as a sheet of paper.
	textCard(o, open) {
		const box = MediaView.el("button", { type: "button", class: "mx-card mx-sheet", "data-media": MediaView.kind(o), title: "Ver el documento", onclick: open });
		const paint = (info) => {
			const text = o.text != null ? o.text : info.snippet;
			const more = info.rows ? info.rows + " filas" : info.slides ? info.slides + " diapositivas" : "";
			box.replaceChildren(
				info.cells ? MediaView.el("table", { "data-no-i18n": "" }, MediaView.el("tbody", {}, info.cells.map((row) => MediaView.el("tr", {}, row.map((cell) => MediaView.el("td", {}, cell))))))
					: text ? MediaView.el("pre", { "data-no-i18n": "" }, String(text).slice(0, 600))
					: MediaView.el("span", { class: "mx-icon", "aria-hidden": "true" }, MediaView.ICONS[MediaView.kind(o)]),
				MediaView.badge(MediaView.extension(o.name).toUpperCase()), more ? MediaView.el("span", { class: "mx-badge left" }, more) : "");
		};
		paint(o.info || {});
		if (!o.info && o.text == null) MediaView.whenSeen(box, () => MediaView.json(o, "info=1").then(paint).catch(() => {}));
		return box;
	},

	// ---- Viewer: one window of fixed size for every kind of file

	open(o, items) {
		const list = items && items.some((i) => i.url === o.url) ? items : [o];
		let at = list.findIndex((i) => i.url === o.url);
		const title = MediaView.el("strong", { class: "mx-title", "data-no-i18n": "" });
		const facts = MediaView.el("span", { class: "mx-facts" });
		const body = MediaView.el("div", { class: "mx-body" });
		const tools = MediaView.el("div", { class: "mx-tools" });
		const save = MediaView.el("a", { class: "mx-button" }, "⬇ Descargar");
		const close = MediaView.el("button", { type: "button", class: "mx-button", "aria-label": "Cerrar", title: "Cerrar", onclick: () => dialog.close() }, "✕");
		const step = (n) => { at = (at + n + list.length) % list.length; show(); };
		const arrow = (n, sign, label) => list.length > 1 && MediaView.el("button", { type: "button", class: "mx-arrow " + (n < 0 ? "prev" : "next"), "aria-label": label, title: label, onclick: () => step(n) }, sign);
		const dialog = MediaView.el("dialog", { class: "mx-viewer", "data-role": "media-viewer" },
			MediaView.el("header", {}, title, facts, tools, save, close), body, arrow(-1, "‹", "Anterior"), arrow(1, "›", "Siguiente"));
		const show = () => {
			const item = list[at], kind = MediaView.kind(item);
			title.textContent = item.name;
			title.title = item.caption || item.name;
			facts.replaceChildren();
			save.href = item.url;
			save.setAttribute("download", item.name);
			tools.replaceChildren();
			body.replaceChildren();
			body.className = "mx-body mx-body-" + kind;
			body.dataset.file = item.url;
			const extra = (text) => { if (list[at] === item && text) facts.append(MediaView.el("span", {}, text)); };
			extra(list.length > 1 ? at + 1 + " / " + list.length : "");
			extra(MediaView.size(item.size || item.size_bytes));
			const draw = { image: MediaView.showImage, video: (i, b) => b.append(MediaView.video(i)), audio: MediaView.showAudio, model3d: MediaView.show3D }[kind] || MediaView.showDocument;
			draw(item, body, tools, extra);
		};
		dialog.addEventListener("keydown", (e) => {
			if (list.length < 2 || /^(INPUT|VIDEO|AUDIO|CANVAS)$/.test(e.target.tagName)) return;
			if (e.key === "ArrowLeft") step(-1);
			if (e.key === "ArrowRight") step(1);
		});
		dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
		dialog.addEventListener("close", () => { body.replaceChildren(); dialog.remove(); });
		document.body.append(dialog);
		dialog.showModal();
		show();
		return dialog;
	},

	// The thumbnail at once, then the screen-size version; the original only if it is asked for.
	showImage(o, body, tools, extra) {
		const info = o.info || {};
		if (info.w) extra(info.w + " × " + info.h);
		const light = /^(svg|gif)$/.test(MediaView.extension(o.name));
		const image = MediaView.el("img", { class: "mx-full", src: light ? o.url : MediaView.url(o, "thumb=1"), alt: o.caption || o.name });
		image.addEventListener("click", () => image.classList.toggle("zoomed"));
		body.append(image);
		if (light) return;
		const load = (address) => {
			const next = new Image();
			next.onload = () => { image.src = next.src; };
			next.src = address;
		};
		load(MediaView.url(o, "view=1"));
		const original = MediaView.el("button", { type: "button", class: "mx-button", onclick: () => { original.remove(); load(o.url); } }, "Ver original");
		if (!o.size && !o.size_bytes || (o.size || o.size_bytes) > 200 * 1024) tools.append(original);
	},

	showAudio(o, body) {
		body.append(MediaView.player(o, true));
		if (o.caption) body.append(MediaView.el("p", { class: "mx-note", "data-no-i18n": "" }, o.caption));
	},

	// Its picture fills the window while the model downloads, with how much is left.
	show3D(o, body, tools, extra) {
		const poster = MediaView.el("img", { class: "mx-full", src: MediaView.url(o, "thumb=1"), alt: o.name, onerror: (e) => e.target.remove() });
		const note = MediaView.el("p", { class: "mx-note mx-over" });
		const stage = MediaView.el("div", { class: "mx-stage" }, poster, note);
		body.append(stage);
		const bytes = o.size || o.size_bytes || 0;
		const start = () => {
			note.textContent = "Cargando modelo 3D…";
			Viewer3D.mount(stage, o.url, o.name, { tools, facts: extra, progress: (part) => { note.style.setProperty("--mx-done", part * 100 + "%"); } })
				.catch((err) => { note.textContent = "No se pudo mostrar el modelo 3D: " + err.message; });
		};
		if (bytes > MediaView.ASK_BYTES || MediaView.savesData()) {
			note.replaceChildren(MediaView.el("button", { type: "button", class: "mx-button", onclick: start }, "Cargar el modelo 3D"), " ", MediaView.el("span", { "data-no-i18n": "" }, MediaView.size(bytes)));
		} else start();
	},

	showDocument(o, body, tools, extra) {
		body.append(MediaView.el("p", { class: "mx-note" }, "Cargando…"));
		MediaView.json(o, "doc=1").then((data) => {
			// Another file may have been opened meanwhile.
			if (!body.isConnected || body.dataset.file !== o.url) return;
			const draw = { pages: MediaView.pages, table: MediaView.tables, blocks: MediaView.blocks, slides: MediaView.slides, text: MediaView.text }[data.type];
			body.replaceChildren(...(draw ? [draw(o, data, tools, extra)] : [MediaView.el("p", { class: "mx-note" }, data.error || "No se pudo leer el documento.")]));
			if (data.truncated) body.append(MediaView.el("p", { class: "mx-note" }, "Solo se muestra el principio: descárgalo para verlo entero."));
		}).catch(() => { if (body.dataset.file === o.url) body.replaceChildren(MediaView.el("p", { class: "mx-note" }, "No se pudo leer el documento.")); });
	},

	// Each page is a picture that is asked for when the reader gets near it.
	pages(o, data, _tools, extra) {
		extra(data.pages + (data.pages === 1 ? " página" : " páginas"));
		return MediaView.el("div", { class: "mx-pages" }, Array.from({ length: data.pages }, (_v, i) =>
			MediaView.el("img", { src: MediaView.url(o, "page=" + (i + 1)), alt: String(i + 1), loading: "lazy", decoding: "async", onload: (e) => e.target.classList.add("ready") })));
	},

	grid(rows) {
		const cells = (row, tag) => row.map((cell) => MediaView.el(tag, {}, cell));
		return MediaView.el("table", { class: "mx-table", "data-no-i18n": "" }, MediaView.el("thead", {}, MediaView.el("tr", {}, cells(rows[0] || [], "th"))),
			MediaView.el("tbody", {}, rows.slice(1).map((row) => MediaView.el("tr", {}, cells(row, "td")))));
	},

	tables(_o, data, tools, extra) {
		const host = MediaView.el("div", { class: "mx-scroll" });
		const search = MediaView.el("input", { type: "search", class: "mx-search", placeholder: "Filtrar filas…", "aria-label": "Filtrar filas…" });
		const filter = () => {
			const wanted = search.value.trim().toLowerCase();
			host.querySelectorAll("tbody tr").forEach((tr) => { tr.hidden = !tr.textContent.toLowerCase().includes(wanted); });
		};
		const show = (sheet) => {
			const hidden = sheet.total - sheet.rows.length;
			host.replaceChildren(MediaView.grid(sheet.rows), hidden > 0 ? MediaView.el("p", { class: "mx-note" }, "Solo se muestra el principio: descárgalo para verlo entero.") : "");
			filter();
		};
		search.addEventListener("input", filter);
		if (data.sheets.length > 1) {
			const choice = MediaView.el("select", { class: "mx-search", "aria-label": "Hoja", onchange: (e) => show(data.sheets[e.target.value]) },
				data.sheets.map((s, i) => MediaView.el("option", { value: i, "data-no-i18n": "" }, s.name || String(i + 1))));
			tools.append(choice);
		}
		tools.append(search);
		if (!data.sheets.length) return MediaView.el("p", { class: "mx-note" }, "El archivo está vacío.");
		extra(data.sheets[0].total + " filas");
		show(data.sheets[0]);
		return host;
	},

	blocks(_o, data) {
		return MediaView.el("article", { class: "mx-paper", "data-no-i18n": "" }, data.blocks.map((b) => (b.t === "table" ? MediaView.grid(b.rows) : MediaView.el(b.t, {}, b.x))));
	},

	slides(_o, data, _tools, extra) {
		extra(data.slides.length + " diapositivas");
		return MediaView.el("div", { class: "mx-slides", "data-no-i18n": "" }, data.slides.map((lines) =>
			MediaView.el("section", {}, lines.map((line, i) => MediaView.el(i ? "p" : "h2", {}, line)))));
	},

	text(o, data, tools) {
		const copy = MediaView.el("button", { type: "button", class: "mx-button" }, "Copiar");
		copy.addEventListener("click", () => navigator.clipboard && navigator.clipboard.writeText(data.text).then(() => { copy.textContent = "Copiado"; }));
		if (navigator.clipboard) tools.append(copy);
		if (data.format === "md" || data.format === "docx") return MediaView.el("article", { class: "mx-paper", "data-no-i18n": "" }, MediaView.markdown(data.text));
		return MediaView.el("pre", { class: "mx-code", "data-no-i18n": "" }, data.text);
	},

	// The Markdown models write (headings, lists, code, tables, bold), built as nodes: nothing in it can run as HTML.
	markdown(source) {
		const out = [];
		const inline = (text) => text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((part) => (
			/^`[^`]+`$/.test(part) ? MediaView.el("code", {}, part.slice(1, -1)) : /^\*\*[^*]+\*\*$/.test(part) ? MediaView.el("strong", {}, part.slice(2, -2)) : part));
		const lines = source.split(/\r?\n/);
		let i = 0;
		while (i < lines.length) {
			const line = lines[i];
			if (/^\s*```/.test(line)) {
				const code = [];
				for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
				out.push(MediaView.el("pre", { class: "mx-code" }, code.join("\n")));
				i++;
				continue;
			}
			if (/^\s*\|.*\|\s*$/.test(line) && /^[\s|:-]+$/.test(lines[i + 1] || "")) {
				const rows = [];
				for (; i < lines.length && /^\s*\|/.test(lines[i]); i++) if (!/^[\s|:-]+$/.test(lines[i])) rows.push(lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
				out.push(MediaView.grid(rows));
				continue;
			}
			const heading = line.match(/^(#{1,6})\s+(.*)$/), listed = line.match(/^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$/);
			if (heading) out.push(MediaView.el("h" + Math.min(heading[1].length, 4), {}, inline(heading[2])));
			else if (listed) out.push(MediaView.el("li", { style: "margin-left:" + (1 + listed[1].length / 2) + "em" }, inline(listed[2])));
			else if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) out.push(MediaView.el("hr", {}));
			else if (line.trim()) out.push(MediaView.el("p", {}, inline(line)));
			i++;
		}
		return out;
	}
};
