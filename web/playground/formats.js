// What the playground reads and writes: Markdown (drawn without HTML, so nothing a model writes can run), ZIP, Word, WAV and pictures.
const PlaygroundFormats = {
	download(name, data, type) {
		const url = URL.createObjectURL(data instanceof Blob ? data : new Blob([data], { type: type || "text/plain;charset=utf-8" }));
		const link = Playground.el("a", { href: url, download: name });
		document.body.append(link);
		link.click();
		link.remove();
		setTimeout(() => URL.revokeObjectURL(url), 60000);
	},

	// ---- Markdown

	// [{t: h1-h6|p|li|oli|quote|code|table|hr, x, rows, info, open}]; `open` is a code block still being written.
	blocks(text) {
		const out = [];
		const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
		const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
		let paragraph = [];
		const flush = () => { if (paragraph.length) out.push({ t: "p", x: paragraph.join("\n") }); paragraph = []; };
		for (let i = 0; i < lines.length; i++) {
			const line = lines[i];
			const fence = line.match(/^\s*(`{3,}|~{3,})\s*(.*)$/);
			if (fence) {
				flush();
				const body = [];
				let closed = false;
				for (i++; i < lines.length; i++) {
					const end = lines[i].trim();
					if (end.startsWith(fence[1]) && !end.replace(new RegExp("^" + fence[1][0] + "+"), "")) { closed = true; break; }
					body.push(lines[i]);
				}
				out.push({ t: "code", x: body.join("\n"), info: fence[2].trim(), open: !closed });
				continue;
			}
			const heading = line.match(/^(#{1,6})\s+(.*)$/);
			const item = line.match(/^\s*(?:([-*+])|(\d+)[.)])\s+(.*)$/);
			if (!line.trim()) flush();
			else if (heading) { flush(); out.push({ t: "h" + heading[1].length, x: heading[2] }); }
			else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); out.push({ t: "hr" }); }
			else if (item) { flush(); out.push({ t: item[1] ? "li" : "oli", x: item[3], n: item[2] ? Number(item[2]) : 0 }); }
			else if (/^\s*>/.test(line)) { flush(); out.push({ t: "quote", x: line.replace(/^\s*>\s?/, "") }); }
			else if (line.includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] || "") && lines[i + 1].includes("-")) {
				flush();
				const rows = [cells(line)];
				for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) rows.push(cells(lines[i]));
				i--;
				out.push({ t: "table", rows });
			} else paragraph.push(line);
		}
		flush();
		return out;
	},

	// [{x, bold, italic, code, href}] of a line.
	inline(text) {
		const out = [];
		const rx = /`([^`]+)`|\*\*([^*]+)\*\*|\*([^*\s](?:[^*]*[^*\s])?)\*|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g;
		let at = 0;
		for (let m = rx.exec(text); m; m = rx.exec(text)) {
			if (m.index > at) out.push({ x: text.slice(at, m.index) });
			out.push(m[1] != null ? { x: m[1], code: true } : m[2] != null ? { x: m[2], bold: true } : m[3] != null ? { x: m[3], italic: true } : { x: m[4], href: m[5] });
			at = m.index + m[0].length;
		}
		if (at < text.length) out.push({ x: text.slice(at) });
		return out;
	},

	spans(text) {
		return PlaygroundFormats.inline(text).map((s) => s.href ? Playground.el("a", { href: s.href, target: "_blank", rel: "noopener noreferrer" }, s.x)
			: s.code ? Playground.el("code", {}, s.x) : s.bold ? Playground.el("strong", {}, s.x) : s.italic ? Playground.el("em", {}, s.x) : s.x);
	},

	// tools: a copy button on each code block (the exported HTML has none).
	draw(text, tools) {
		const root = Playground.raw("div", { class: "pl-md" });
		let list = null;
		PlaygroundFormats.blocks(text).forEach((b) => {
			if (b.t === "li" || b.t === "oli") {
				const tag = b.t === "li" ? "UL" : "OL";
				if (!list || list.tagName !== tag) {
					list = Playground.el(tag.toLowerCase(), b.n > 1 ? { start: b.n } : {});
					root.append(list);
				}
				list.append(Playground.el("li", {}, PlaygroundFormats.spans(b.x)));
				return;
			}
			list = null;
			if (b.t === "hr") root.append(Playground.el("hr"));
			else if (b.t === "code") {
				const pre = Playground.el("pre", {}, Playground.el("code", {}, b.x));
				root.append(tools ? Playground.el("div", { class: "pl-code" }, Playground.el("div", { class: "pl-row" }, Playground.el("span", { class: "pl-muted pl-grow" }, b.info), Playground.copyButton(b.x)), pre) : pre);
			} else if (b.t === "table") {
				const row = (cells, tag) => Playground.el("tr", {}, cells.map((c) => Playground.el(tag, {}, PlaygroundFormats.spans(c))));
				root.append(Playground.el("div", { class: "pl-scroll" }, Playground.el("table", {}, Playground.el("thead", {}, row(b.rows[0], "th")), Playground.el("tbody", {}, b.rows.slice(1).map((r) => row(r, "td"))))));
			} else root.append(Playground.el(b.t === "quote" ? "blockquote" : b.t, {}, b.x.split("\n").map((line, i) => [i ? Playground.el("br") : null, PlaygroundFormats.spans(line)])));
		});
		return root;
	},

	escape(text) {
		return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
	},

	html(title, text) {
		return '<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>' + PlaygroundFormats.escape(title) + "</title><style>body{font:16px/1.6 system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#1a1a1a}"
			+ "table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:6px 10px;text-align:left}pre{background:#f4f4f4;padding:12px;white-space:pre-wrap}blockquote{border-left:3px solid #bbb;margin:0;padding-left:14px;color:#555}</style></head><body>"
			+ PlaygroundFormats.draw(text).innerHTML + "</body></html>";
	},

	csv(text) {
		const table = PlaygroundFormats.blocks(text).find((b) => b.t === "table");
		// The mark makes Excel read the accents.
		return table ? "\ufeff" + table.rows.map((row) => row.map((c) => /[",\n;]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c).join(",")).join("\r\n") + "\r\n" : "";
	},

	// ---- ZIP (stored) and Word

	crc(bytes) {
		if (!PlaygroundFormats.table) PlaygroundFormats.table = Uint32Array.from({ length: 256 }, (_, n) => {
			for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
			return n;
		});
		let crc = 0xffffffff;
		for (const b of bytes) crc = PlaygroundFormats.table[(crc ^ b) & 255] ^ (crc >>> 8);
		return (crc ^ 0xffffffff) >>> 0;
	},

	// files: [{name, data: text or bytes}]
	zip(files, type) {
		const encoder = new TextEncoder();
		const parts = [], central = [];
		let offset = 0;
		const header = (size, values) => {
			const view = new DataView(new ArrayBuffer(size));
			values.forEach(([at, bytes, value]) => bytes === 4 ? view.setUint32(at, value, true) : view.setUint16(at, value, true));
			return new Uint8Array(view.buffer);
		};
		files.forEach((file) => {
			const name = encoder.encode(file.name);
			const data = typeof file.data === "string" ? encoder.encode(file.data) : file.data;
			const crc = PlaygroundFormats.crc(data);
			// 0x0800: the name is UTF-8; 0x5a21: 1 January 2025, a fixed valid date.
			parts.push(header(30, [[0, 4, 0x04034b50], [4, 2, 20], [6, 2, 0x0800], [12, 2, 0x5a21], [14, 4, crc], [18, 4, data.length], [22, 4, data.length], [26, 2, name.length]]), name, data);
			central.push(header(46, [[0, 4, 0x02014b50], [4, 2, 20], [6, 2, 20], [8, 2, 0x0800], [14, 2, 0x5a21], [16, 4, crc], [20, 4, data.length], [24, 4, data.length], [28, 2, name.length], [42, 4, offset]]), name);
			offset += 30 + name.length + data.length;
		});
		const size = central.reduce((sum, part) => sum + part.length, 0);
		return new Blob([...parts, ...central, header(22, [[0, 4, 0x06054b50], [8, 2, files.length], [10, 2, files.length], [12, 4, size], [16, 4, offset]])], { type: type || "application/zip" });
	},

	docx(text) {
		const esc = (value) => PlaygroundFormats.escape(String(value).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, ""));
		const run = (s) => "<w:r><w:rPr>" + (s.code ? '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>' : "") + (s.bold ? "<w:b/>" : "") + (s.italic ? "<w:i/>" : "") + "</w:rPr>"
			+ s.x.split("\n").map((line, i) => (i ? "<w:br/>" : "") + '<w:t xml:space="preserve">' + esc(line) + "</w:t>").join("") + "</w:r>";
		const p = (style, runs) => "<w:p>" + (style ? '<w:pPr><w:pStyle w:val="' + style + '"/></w:pPr>' : "") + runs.map(run).join("") + "</w:p>";
		const border = ["top", "left", "bottom", "right", "insideH", "insideV"].map((side) => "<w:" + side + ' w:val="single" w:sz="4" w:color="999999"/>').join("");
		const body = PlaygroundFormats.blocks(text).map((b) => {
			if (b.t === "table") {
				const columns = Math.max(...b.rows.map((r) => r.length));
				return "<w:tbl><w:tblPr><w:tblW w:w=\"0\" w:type=\"auto\"/><w:tblBorders>" + border + "</w:tblBorders></w:tblPr><w:tblGrid>" + "<w:gridCol/>".repeat(columns) + "</w:tblGrid>" + b.rows.map((row, i) =>
					"<w:tr>" + Array.from({ length: columns }, (_, c) => "<w:tc>" + p("", PlaygroundFormats.inline(row[c] || "").map((s) => i ? s : { ...s, bold: true })) + "</w:tc>").join("") + "</w:tr>").join("") + "</w:tbl><w:p/>";
			}
			if (b.t === "code") return p("Code", [{ x: b.x, code: true }]);
			if (b.t === "hr") return "<w:p/>";
			if (b.t === "li" || b.t === "oli") return p("ListParagraph", [{ x: b.t === "li" ? "•  " : (b.n || 1) + ".  " }, ...PlaygroundFormats.inline(b.x)]);
			const level = b.t[0] === "h" ? Math.min(Number(b.t[1]), 3) : 0;
			return p(level ? "Heading" + level : b.t === "quote" ? "Quote" : "", PlaygroundFormats.inline(b.x));
		}).join("");
		const word = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"';
		const style = (id, name, ppr, rpr) => '<w:style w:type="paragraph" w:styleId="' + id + '"><w:name w:val="' + name + '"/><w:pPr>' + ppr + "</w:pPr><w:rPr>" + rpr + "</w:rPr></w:style>";
		const xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
		const types = "application/vnd.openxmlformats-officedocument.wordprocessingml.";
		const relation = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/";
		return PlaygroundFormats.zip([
			{ name: "[Content_Types].xml", data: xml + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="' + types + 'document.main+xml"/><Override PartName="/word/styles.xml" ContentType="' + types + 'styles+xml"/></Types>' },
			{ name: "_rels/.rels", data: xml + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="' + relation + 'officeDocument" Target="word/document.xml"/></Relationships>' },
			{ name: "word/_rels/document.xml.rels", data: xml + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="' + relation + 'styles" Target="styles.xml"/></Relationships>' },
			{ name: "word/styles.xml", data: xml + "<w:styles " + word + ">" + [1, 2, 3].map((n) => style("Heading" + n, "heading " + n, '<w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="' + (n - 1) + '"/>', '<w:b/><w:sz w:val="' + (40 - n * 6) + '"/>')).join("")
				+ style("ListParagraph", "List Paragraph", '<w:ind w:left="500" w:hanging="260"/>', "") + style("Quote", "Quote", '<w:ind w:left="500"/>', '<w:i/>') + style("Code", "Code", '<w:shd w:val="clear" w:fill="F2F2F2"/>', '<w:sz w:val="19"/>') + "</w:styles>" },
			{ name: "word/document.xml", data: xml + "<w:document " + word + "><w:body>" + body + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1300" w:bottom="1300" w:left="1300"/></w:sectPr></w:body></w:document>' }
		], types + "document");
	},

	// ---- Pictures and sound

	async picture(file, side) {
		const url = URL.createObjectURL(file);
		try {
			const image = new Image();
			image.src = url;
			await image.decode().catch(() => { throw new Error("No se pudo leer la imagen."); });
			const scale = Math.min(1, side / Math.max(image.naturalWidth, image.naturalHeight));
			const canvas = Playground.el("canvas");
			canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
			canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
			canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
			return canvas;
		} finally {
			URL.revokeObjectURL(url);
		}
	},

	// The picture an image model starts from: PNG when it may be transparent.
	async inputPicture(file) {
		const png = /png|webp/.test(file.type);
		const canvas = await PlaygroundFormats.picture(file, 1536);
		const blob = await new Promise((resolve) => canvas.toBlob(resolve, png ? "image/png" : "image/jpeg", 0.92));
		return { blob, extension: png ? "png" : "jpg" };
	},

	// Any sound the browser can play, as the 16 kHz mono WAV the transcription models read.
	async wav(file) {
		const context = new (window.AudioContext || window.webkitAudioContext)();
		let sound = null;
		try {
			sound = await context.decodeAudioData(await file.arrayBuffer());
		} catch (e) {
			throw new Error("El navegador no puede leer ese audio.");
		} finally {
			context.close();
		}
		const rate = 16000;
		const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(sound.duration * rate)), rate);
		const source = offline.createBufferSource();
		source.buffer = sound;
		source.connect(offline.destination);
		source.start();
		const samples = (await offline.startRendering()).getChannelData(0);
		const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
		const text = (at, value) => Array.from(value).forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
		text(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVEfmt ");
		view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true);
		view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, "data"); view.setUint32(40, samples.length * 2, true);
		samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 32767, true));
		return new Blob([view.buffer], { type: "audio/wav" });
	}
};
