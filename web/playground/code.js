// A small IDE in the page: projects of several files, editor, search, assistant that edits the files, and a run that never leaves the browser
// (an <iframe> of its own origin; Python runs there on WebAssembly).
const PlaygroundCode = {
	CM: "https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/",
	CM_FILES: ["codemirror.min.js", "addon/mode/simple.min.js", "mode/xml/xml.min.js", "mode/javascript/javascript.min.js", "mode/css/css.min.js", "mode/htmlmixed/htmlmixed.min.js", "mode/python/python.min.js", "mode/clike/clike.min.js",
		"mode/markdown/markdown.min.js", "mode/rust/rust.min.js", "mode/shell/shell.min.js", "mode/sql/sql.min.js", "addon/edit/closebrackets.min.js", "addon/edit/matchbrackets.min.js", "addon/comment/comment.min.js",
		"addon/dialog/dialog.min.js", "addon/search/searchcursor.min.js", "addon/search/search.min.js", "addon/selection/active-line.min.js"],
	CM_STYLES: ["codemirror.min.css", "addon/dialog/dialog.min.css"],
	PYODIDE: "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/",
	MODES: { html: "htmlmixed", htm: "htmlmixed", js: "javascript", mjs: "javascript", json: { name: "javascript", json: true }, ts: { name: "javascript", typescript: true }, css: "css", py: "python", md: "markdown", rs: "rust", sh: "shell", sql: "sql",
		c: "text/x-csrc", h: "text/x-csrc", cpp: "text/x-c++src", hpp: "text/x-c++src", java: "text/x-java", cs: "text/x-csharp", xml: "xml", svg: "xml" },
	CONTEXT_CHARS: 60000,
	SYSTEM: "You are the coding assistant of a small in-browser IDE. The user's project files are given below. When you create or change a file, write the COMPLETE new content of that file in a fenced block whose info string is the language and the file name, "
		+ "for example ```html index.html. Never use placeholders such as \"rest of the code\". Only include the files that change. The project can run HTML/CSS/JavaScript (entry index.html) and Python (Pyodide, no network sockets). Answer in the user's language and keep explanations short.",
	STARTER: [
		{ name: "index.html", text: '<!DOCTYPE html>\n<html>\n<head>\n\t<meta charset="utf-8">\n\t<title>Proyecto</title>\n\t<link rel="stylesheet" href="style.css">\n</head>\n<body>\n\t<h1>Hola</h1>\n\t<button id="b">Pulsa</button>\n\t<script src="app.js"></script>\n</body>\n</html>\n' },
		{ name: "style.css", text: "body {\n\tfont-family: system-ui, sans-serif;\n\tpadding: 24px;\n}\n" },
		{ name: "app.js", text: 'let count = 0;\ndocument.getElementById("b").onclick = () => {\n\tcount++;\n\tconsole.log("clic", count);\n};\n' },
		{ name: "main.py", text: 'print("Hola desde Python")\n' }
	],

	validName(name) {
		return /^[\w.\- ]+(\/[\w.\- ]+)*$/.test(name) && !name.split("/").includes("..") && name.length <= 120;
	},

	// [{name, text}] of the fenced blocks that name a file.
	filesIn(text) {
		return PlaygroundFormats.blocks(text).filter((b) => b.t === "code" && !b.open).map((b) => {
			const name = b.info.split(/\s+/).map((part) => part.replace(/^[\w+#-]+:(?=\S)/, "").replace(/^(?:file(?:name)?|title)=|["'{}]/g, "")).find((part) => /\.\w{1,8}$/.test(part) && PlaygroundCode.validName(part));
			return name ? { name, text: b.x + "\n" } : null;
		}).filter(Boolean);
	},

	// Lines added and removed between two texts, for the message after applying (a multiset count: enough to see how big it is).
	changes(before, after) {
		const count = new Map();
		before.split("\n").forEach((l) => count.set(l, (count.get(l) || 0) + 1));
		let added = 0;
		after.split("\n").forEach((l) => { if (count.get(l)) count.set(l, count.get(l) - 1); else added++; });
		return "+" + added + " −" + Array.from(count.values()).reduce((a, b) => a + b, 0);
	},

	loadEditor() {
		if (!PlaygroundCode.loading) PlaygroundCode.loading = (async () => {
			PlaygroundCode.CM_STYLES.forEach((file) => document.head.append(Playground.el("link", { rel: "stylesheet", href: PlaygroundCode.CM + file })));
			for (const file of PlaygroundCode.CM_FILES) {
				await new Promise((resolve, reject) => document.head.append(Playground.el("script", { src: PlaygroundCode.CM + file, onload: resolve, onerror: reject })));
			}
		})();
		return PlaygroundCode.loading;
	},

	section() {
		const saved = Playground.saved;
		if (!saved.projects.length) saved.projects.push({ id: Playground.id(), name: "Mi proyecto", files: PlaygroundCode.STARTER.map((f) => ({ ...f })), open: "index.html", stdin: "" });
		let project = saved.projects[0];
		let undo = null, frame = null, lastErrors = [];
		const file = () => project.files.find((f) => f.name === project.open) || project.files[0] || null;

		const area = Playground.el("textarea", { class: "pl-input pl-editor", spellcheck: "false", wrap: "off", "aria-label": "Editor" });
		let cm = null, filling = false;
		const changed = (text) => {
			if (filling || !file()) return;
			file().text = text;
			Playground.save();
		};
		area.addEventListener("input", () => changed(area.value));
		area.addEventListener("keydown", (e) => {
			if (e.key !== "Tab") return;
			e.preventDefault();
			area.setRangeText("\t", area.selectionStart, area.selectionEnd, "end");
			changed(area.value);
		});
		const editorBox = Playground.raw("div", { class: "pl-editbox" }, area);
		const fill = () => {
			const f = file();
			filling = true;
			if (cm) {
				const mode = f ? PlaygroundCode.MODES[f.name.split(".").pop().toLowerCase()] || null : null;
				cm.setOption("mode", mode);
				cm.setOption("readOnly", !f);
				if (cm.getValue() !== (f ? f.text : "")) {
					cm.setValue(f ? f.text : "");
					cm.clearHistory();
				}
				setTimeout(() => cm.refresh(), 0);
			} else {
				area.value = f ? f.text : "";
				area.readOnly = !f;
			}
			filling = false;
		};
		PlaygroundCode.loadEditor().then(() => {
			cm = window.CodeMirror(editorBox, { lineNumbers: true, indentWithTabs: true, indentUnit: 4, tabSize: 4, autoCloseBrackets: true, matchBrackets: true, styleActiveLine: true, extraKeys: { "Ctrl-Enter": () => run(), "Ctrl-/": "toggleComment", "Cmd-/": "toggleComment" } });
			area.hidden = true;
			cm.on("change", () => changed(cm.getValue()));
			fill();
		}).catch(() => { /* Without the CDN the plain text box stays. */ });

		// ---- Files
		const tree = Playground.el("div", { class: "pl-list" });
		const search = Playground.el("input", { type: "search", class: "pl-input", placeholder: "Buscar en el proyecto" });
		const nameBox = Playground.el("input", { class: "pl-input", placeholder: "nombre.ext", hidden: true, "aria-label": "Nombre del archivo" });
		let renaming = null;
		const askName = (target) => {
			renaming = target;
			nameBox.hidden = false;
			nameBox.value = target ? target.name : "";
			nameBox.focus();
		};
		const put = (name, text) => {
			const old = project.files.find((f) => f.name === name);
			if (old) old.text = text;
			else project.files.push({ name, text });
		};
		nameBox.addEventListener("keydown", (e) => {
			if (e.key === "Escape") nameBox.hidden = true;
			if (e.key !== "Enter") return;
			const name = nameBox.value.trim();
			if (!PlaygroundCode.validName(name) || project.files.some((f) => f.name === name && f !== renaming)) return say("Ese nombre no vale o ya existe.", "bad");
			if (renaming) renaming.name = name;
			else project.files.push({ name, text: "" });
			project.open = name;
			nameBox.hidden = true;
			keep();
		});
		const open = (name, line) => {
			project.open = name;
			keep();
			if (cm && line) { cm.focus(); cm.setCursor(line - 1, 0); cm.scrollIntoView(null, 120); }
		};
		const importFiles = async (files) => {
			for (const f of files) {
				if (f.size > 500000) { say(f.name + ": supera 500 KB.", "bad"); continue; }
				const text = await f.text();
				if (text.includes("\u0000")) { say(f.name + ": no es un archivo de texto.", "bad"); continue; }
				const name = (f.webkitRelativePath || f.name).replace(/[^\w.\- /]/g, "_");
				if (PlaygroundCode.validName(name)) { put(name, text); project.open = name; }
			}
			keep();
		};
		const drawTree = () => {
			const wanted = search.value.trim().toLowerCase();
			const hits = wanted ? project.files.flatMap((f) => f.text.split("\n").map((text, i) => ({ f, text, line: i + 1 })).filter((h) => h.text.toLowerCase().includes(wanted))).slice(0, 100) : null;
			tree.replaceChildren(...(hits ? hits.map((h) => Playground.el("div", { class: "pl-item" }, Playground.raw("button", { type: "button", onclick: () => open(h.f.name, h.line) }, h.f.name + ":" + h.line + "  " + h.text.trim().slice(0, 80))))
				: project.files.slice().sort((a, b) => a.name.localeCompare(b.name)).map((f) => Playground.el("div", { class: "pl-item" + (f === file() ? " active" : "") }, Playground.raw("button", { type: "button", onclick: () => open(f.name) }, f.name),
					Playground.button("✎", () => askName(f), { title: "Cambiar el nombre" }), Playground.deleteButton(() => { project.files = project.files.filter((x) => x !== f); keep(); })))));
			if (hits && !hits.length) tree.append(Playground.el("span", { class: "pl-muted" }, "Sin resultados."));
		};
		search.addEventListener("input", drawTree);

		// ---- Projects
		const projects = Playground.el("div", { class: "pl-side" });
		const projectName = Playground.raw("input", { class: "pl-input", "aria-label": "Nombre del proyecto" });
		projectName.addEventListener("change", () => { project.name = projectName.value.trim() || "Proyecto"; keep(); });
		const drawProjects = () => {
			projectName.value = project.name;
			projects.replaceChildren(Playground.el("div", { class: "pl-row" }, Playground.select(saved.projects.map((p) => [p.id, p.name]), project.id, (id) => { project = saved.projects.find((p) => p.id === id); undo = null; stop(); keep(); }, { "data-no-i18n": "", "aria-label": "Proyecto" }), projectName), Playground.el("div", { class: "pl-row" },
				Playground.button("Nuevo", () => { project = { id: Playground.id(), name: "Proyecto " + (saved.projects.length + 1), files: PlaygroundCode.STARTER.map((f) => ({ ...f })), open: "index.html", stdin: "" }; saved.projects.push(project); keep(); }),
				Playground.button("ZIP", () => PlaygroundFormats.download((project.name.replace(/[^\w.\- ]/g, "_") || "proyecto") + ".zip", PlaygroundFormats.zip(project.files.map((f) => ({ name: f.name, data: f.text })))), { title: "Descargar ZIP" }),
				saved.projects.length > 1 ? Playground.deleteButton(() => { saved.projects = saved.projects.filter((p) => p !== project); project = saved.projects[0]; stop(); keep(); }) : null));
		};
		const keep = () => {
			Playground.save();
			if (!file() || project.open !== file().name) project.open = file() ? file().name : "";
			drawProjects();
			drawTree();
			fill();
		};

		// ---- Run
		const view = Playground.el("div", { class: "pl-view", hidden: true });
		const output = Playground.raw("div", { class: "pl-console", role: "log" });
		const made = Playground.raw("div", { class: "pl-row" });
		const stdin = Playground.el("textarea", { class: "pl-input", rows: "2", placeholder: "Una línea por cada input()" });
		stdin.addEventListener("input", () => { project.stdin = stdin.value; Playground.save(); });
		const say = (text, kind) => {
			output.append(Playground.el("div", { class: kind || "" }, text));
			while (output.childElementCount > 500) output.firstChild.remove();
			output.scrollTop = output.scrollHeight;
			if (kind === "bad") lastErrors = [...lastErrors, text].slice(-5);
			fix.hidden = !lastErrors.length;
		};
		const fix = Playground.button("Pedir que lo arregle", () => chat.ask("Al ejecutar el proyecto sale este error. Arréglalo:\n\n" + lastErrors.join("\n")), { hidden: true });
		const stop = () => {
			if (frame) frame.remove();
			frame = null;
			view.hidden = true;
			stopButton.disabled = true;
		};
		const stopButton = Playground.button("Parar", () => { stop(); say("Parado.", "muted"); }, { disabled: true });
		window.addEventListener("message", (e) => {
			if (!frame || e.source !== frame.contentWindow || !e.data || typeof e.data !== "object") return;
			const data = e.data;
			if (data.type === "log") say(String(data.text).slice(0, 5000), data.level === "error" ? "bad" : "");
			else if (data.type === "status") say(String(data.text), "muted");
			else if (data.type === "file") {
				const name = String(data.name).split("/").pop();
				const blob = new Blob([data.bytes]);
				made.append(Playground.button("⬇ " + name, () => PlaygroundFormats.download(name, blob)));
				if (/\.(png|jpe?g|gif|webp)$/i.test(name)) view.append(Playground.el("img", { class: "pl-made", src: URL.createObjectURL(blob), alt: name }));
				view.hidden = false;
			} else if (data.type === "done") { stopButton.disabled = true; say(data.ok ? "Terminado." : "Terminado con errores.", "muted"); }
		});
		const run = () => {
			stop();
			output.replaceChildren();
			made.replaceChildren();
			view.replaceChildren();
			lastErrors = [];
			fix.hidden = true;
			const f = file();
			if (!f) return say("El proyecto no tiene archivos.", "bad");
			const extension = f.name.split(".").pop().toLowerCase();
			const page = extension === "html" ? f : project.files.find((x) => x.name === "index.html");
			let source = "";
			if (extension === "py") source = PlaygroundCode.pythonPage(project, f.name);
			else if (["html", "css", "js", "svg", "json"].includes(extension) && page) source = PlaygroundCode.webPage(project, page);
			else if (extension === "js") source = PlaygroundCode.webPage(project, { name: "", text: "<script src=\"" + f.name + "\"></scr" + "ipt>" });
			else return say("Aquí se ejecutan HTML, JavaScript y Python. Los archivos ." + extension + " se pueden editar y descargar.", "bad");
			// allow-same-origin is left out on purpose: the code cannot read this web's session or its data.
			frame = Playground.el("iframe", { sandbox: "allow-scripts allow-forms allow-modals", srcdoc: source, title: "Resultado" });
			frame.hidden = extension === "py";
			view.append(frame);
			view.hidden = extension === "py";
			stopButton.disabled = false;
		};

		// ---- Assistant
		const apply = (files) => {
			undo = JSON.stringify(project.files);
			files.forEach((f) => {
				const old = project.files.find((x) => x.name === f.name);
				say((old ? "Cambiado " : "Creado ") + f.name + "  " + PlaygroundCode.changes(old ? old.text : "", f.text), "muted");
				put(f.name, f.text);
			});
			project.open = files[0].name;
			undoButton.hidden = false;
			keep();
		};
		const undoButton = Playground.button("Deshacer cambios", () => {
			if (!undo) return;
			project.files = JSON.parse(undo);
			undo = null;
			undoButton.hidden = true;
			keep();
		}, { hidden: true, title: "Vuelve a como estaba antes de aplicar lo del asistente" });
		const chat = PlaygroundChat.create({
			section: "codigo", system: PlaygroundCode.SYSTEM, placeholder: "Pide un cambio o pregunta por el código…", empty: "El asistente ve todos los archivos del proyecto y puede crearlos o cambiarlos.",
			context() {
				let left = PlaygroundCode.CONTEXT_CHARS;
				const active = file();
				return "PROJECT FILES (open: " + (active ? active.name : "none") + ")\n" + [active, ...project.files.filter((f) => f !== active)].filter(Boolean).map((f) => {
					if (f.text.length > left) return "\n=== " + f.name + " (omitted: too long) ===";
					left -= f.text.length;
					return "\n=== " + f.name + " ===\n" + f.text;
				}).join("\n");
			},
			actions(text) {
				const files = PlaygroundCode.filesIn(text);
				return files.length ? [Playground.button("Aplicar " + files.length + (files.length === 1 ? " archivo" : " archivos"), () => apply(files), { class: "pl-btn primary", title: files.map((f) => f.name).join(", ") })] : [];
			}
		});

		const node = Playground.el("div", { class: "pl-ide" },
			Playground.el("div", { class: "pl-side" }, projects, Playground.el("div", { class: "pl-row" }, Playground.button("Nuevo archivo", () => askName(null)), Playground.button("Importar", () => Playground.filePicker("", true, importFiles))), nameBox, search, tree),
			Playground.el("div", { class: "pl-main", ondragover: (e) => e.preventDefault(), ondrop: (e) => { if (e.dataTransfer.files.length) { e.preventDefault(); importFiles(Array.from(e.dataTransfer.files)); } } },
				Playground.el("div", { class: "pl-row" }, Playground.button("▶ Ejecutar", run, { class: "pl-btn primary", title: "Ctrl+Intro" }), stopButton, undoButton, fix),
				editorBox, view, made, output, Playground.el("details", { class: "pl-details" }, Playground.el("summary", {}, "Entrada del programa (Python)"), stdin)),
			chat.node);
		stdin.value = project.stdin || "";
		keep();
		return { node, refresh() { chat.refresh(); if (cm) cm.refresh(); } };
	},

	// Text safe inside a <script> of the page that is run.
	embed(value) {
		return JSON.stringify(value).replace(/</g, "\\u003c").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
	},

	HOOK: "(()=>{const send=(level,args)=>parent.postMessage({type:'log',level,text:args.map(a=>{if(a instanceof Error)return a.stack||String(a);if(typeof a==='object'&&a!==null){try{return JSON.stringify(a)}catch(e){}}return String(a)}).join(' ')},'*');"
		+ "['log','info','warn','error','debug'].forEach(k=>{const own=console[k];console[k]=(...a)=>{send(k,a);own.apply(console,a)}});"
		+ "addEventListener('error',e=>send('error',[e.message+(e.lineno?' (línea '+e.lineno+')':'')]));addEventListener('unhandledrejection',e=>send('error',[e.reason]))})();",

	// The page with its own files (styles, scripts, pictures in SVG) written inside: the frame has no server to ask for them.
	webPage(project, page) {
		const doc = new DOMParser().parseFromString(page.text, "text/html");
		const local = (address) => address && !/^(?:[a-z]+:|\/\/|#)/i.test(address) ? project.files.find((f) => f.name === decodeURIComponent(address.split(/[?#]/)[0]).replace(/^\.?\//, "")) : null;
		doc.querySelectorAll("link[rel~=stylesheet][href]").forEach((link) => {
			const f = local(link.getAttribute("href"));
			if (!f) return;
			const style = doc.createElement("style");
			style.textContent = f.text.replace(/<\/style/gi, "<\\/style");
			link.replaceWith(style);
		});
		doc.querySelectorAll("script[src]").forEach((script) => {
			const f = local(script.getAttribute("src"));
			if (!f) return;
			script.removeAttribute("src");
			script.textContent = f.text.replace(/<\/script/gi, "<\\/script");
		});
		doc.querySelectorAll("img[src]").forEach((image) => {
			const f = local(image.getAttribute("src"));
			if (f && f.name.endsWith(".svg")) image.setAttribute("src", "data:image/svg+xml," + encodeURIComponent(f.text));
		});
		const hook = doc.createElement("script");
		hook.textContent = PlaygroundCode.HOOK;
		doc.head.prepend(hook);
		return "<!DOCTYPE html>\n" + doc.documentElement.outerHTML;
	},

	// Python on WebAssembly in a worker of the frame: a program that never ends does not block the page, and stopping it is removing the frame.
	pythonPage(project, main) {
		const worker = `
const job = ${PlaygroundCode.embed({ files: project.files, main, input: (project.stdin || "").split("\n"), base: PlaygroundCode.PYODIDE })};
const log = (text, level) => postMessage({ type: "log", text, level });
(async () => {
	try {
		postMessage({ type: "status", text: "Cargando Python (la primera vez tarda unos segundos)…" });
		importScripts(job.base + "pyodide.js");
		const py = await loadPyodide({ indexURL: job.base, env: { MPLBACKEND: "AGG" } });
		py.setStdout({ batched: (text) => log(text) });
		py.setStderr({ batched: (text) => log(text, "error") });
		const lines = job.input.slice();
		if (lines[lines.length - 1] === "") lines.pop();
		py.setStdin({ stdin: () => (lines.length ? lines.shift() : null) });
		const home = "/home/pyodide/project";
		py.FS.mkdirTree(home);
		py.FS.chdir(home);
		job.files.forEach((f) => {
			const folder = f.name.split("/").slice(0, -1).join("/");
			if (folder) py.FS.mkdirTree(home + "/" + folder);
			py.FS.writeFile(home + "/" + f.name, f.text);
		});
		for (const f of job.files) if (f.name.endsWith(".py")) await py.loadPackagesFromImports(f.text, { messageCallback: (text) => postMessage({ type: "status", text }), errorCallback: (text) => log(text, "error") });
		let ok = true;
		try {
			await py.runPythonAsync("import sys, runpy\\nsys.path.insert(0, '.')\\nsys.argv = [" + JSON.stringify(job.main) + "]\\ntry:\\n\\trunpy.run_path(" + JSON.stringify(job.main) + ", run_name='__main__')\\nexcept SystemExit as stop:\\n\\tif stop.code: print('Salida con código', stop.code)");
		} catch (e) {
			ok = false;
			// The frames of the launcher itself say nothing about the user's program.
			log(String(e.message).replace(/ {2}File "(?:\\/lib\\/python[^"]*|<exec>|<frozen runpy>)", line[^\\n]*\\n(?: {4}[^\\n]*\\n)*/g, "").trim(), "error");
		}
		const before = new Map(job.files.map((f) => [f.name, f.text]));
		const visit = (folder) => py.FS.readdir(home + "/" + folder).forEach((name) => {
			if (name === "." || name === ".." || name === "__pycache__") return;
			const path = folder ? folder + "/" + name : name;
			if (py.FS.isDir(py.FS.stat(home + "/" + path).mode)) return visit(path);
			const bytes = py.FS.readFile(home + "/" + path);
			if (bytes.length < 50000000 && !(before.has(path) && new TextDecoder().decode(bytes) === before.get(path))) postMessage({ type: "file", name: path, bytes });
		});
		visit("");
		postMessage({ type: "done", ok });
	} catch (e) {
		log("No se pudo cargar Python: " + e.message, "error");
		postMessage({ type: "done", ok: false });
	}
})();`;
		return "<!DOCTYPE html><meta charset=\"utf-8\"><script>const w=new Worker(URL.createObjectURL(new Blob([" + PlaygroundCode.embed(worker) + "],{type:'text/javascript'})));w.onmessage=e=>parent.postMessage(e.data,'*');w.onerror=e=>parent.postMessage({type:'log',level:'error',text:e.message},'*');</scr" + "ipt>";
	}
};
