// The playground of HackLM and the Sandbox: one section per kind of work, on the models of a machine. Needs media.js.
// Playground.mount(host, {store, base(machine), extract, machines?, machinesPage?, section?, onSection?}); the addresses are the same in both
// webs: options, chat, run, upload, job, cancel and file under base(machine).
const Playground = {
	SECTIONS: [["texto", "Texto", "💬"], ["codigo", "Código", "💻"], ["documentos", "Documentos", "📄"], ["imagen", "Imagen", "🖼️"], ["video", "Vídeo", "🎬"], ["3d", "3D", "🧊"], ["audio", "Audio", "🎙️"]],
	UPLOAD_BYTES: 1000000,
	config: null,
	saved: null,
	machines: null,
	options: null,
	problem: "",
	section: "texto",
	panes: {},

	el(tag, attrs, ...children) {
		return MediaView.el(tag, attrs, ...children);
	},

	// Text written by the user or a model: never translated.
	raw(tag, attrs, ...children) {
		return MediaView.el(tag, { "data-no-i18n": "", ...attrs }, ...children);
	},

	button(label, onclick, attrs) {
		return MediaView.el("button", { type: "button", class: "pl-btn", onclick, ...attrs }, label);
	},

	field(label, input) {
		return MediaView.el("label", { class: "pl-field" }, MediaView.el("span", {}, label), input);
	},

	// options: [[value, label]]
	select(options, value, onchange, attrs) {
		const node = MediaView.el("select", { class: "pl-input", ...attrs }, options.map(([id, label]) => MediaView.el("option", { value: id }, label)));
		node.value = options.some(([id]) => String(id) === String(value)) ? value : (options[0] || [""])[0];
		if (onchange) node.addEventListener("change", () => onchange(node.value));
		return node;
	},

	id() {
		return Array.from(crypto.getRandomValues(new Uint8Array(12)), (n) => n.toString(16).padStart(2, "0")).join("");
	},

	// The first click arms the button, the second one does it: no dialog for a small deletion.
	deleteButton(run, label = "🗑", title = "Borrar") {
		const node = Playground.button(label, (e) => {
			e.stopPropagation();
			if (node.dataset.armed) return run();
			node.dataset.armed = "1";
			node.textContent = "¿Borrar?";
			setTimeout(() => { delete node.dataset.armed; node.textContent = label; }, 3000);
		}, { class: "pl-btn danger", title });
		return node;
	},

	copyButton(text) {
		const node = Playground.button("Copiar", () => {
			const done = () => { node.textContent = "Copiado"; setTimeout(() => { node.textContent = "Copiar"; }, 1500); };
			const value = typeof text === "function" ? text() : text;
			if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(value).then(done);
			// The Sandbox opened from another computer of the network has no clipboard API.
			const area = Playground.el("textarea", { style: "position:fixed;opacity:0" });
			area.value = value;
			document.body.append(area);
			area.select();
			document.execCommand("copy");
			area.remove();
			done();
		});
		return node;
	},

	filePicker(accept, multiple, onfiles) {
		const input = Playground.el("input", { type: "file", accept: accept || null, multiple });
		input.addEventListener("change", () => onfiles(Array.from(input.files)));
		input.click();
	},

	// ---- What the browser remembers: machine, models, chats, projects, documents and generations

	storeKey() {
		return "playground-" + (Playground.config.store || "local");
	},

	load() {
		let data = null;
		try {
			data = JSON.parse(localStorage.getItem(Playground.storeKey()));
		} catch (e) {
			data = null;
		}
		Playground.saved = { machine: "", models: {}, chats: {}, projects: [], docs: [], made: {}, ...(data || {}) };
	},

	save() {
		clearTimeout(Playground.saving);
		Playground.saving = setTimeout(Playground.write, 300);
	},

	write() {
		clearTimeout(Playground.saving);
		// The attached pictures are only kept while the page is open: they would fill the browser's storage.
		const text = (dropped) => JSON.stringify({ ...Playground.saved, chats: Object.fromEntries(Object.entries(Playground.saved.chats).map(([section, chats]) =>
			[section, chats.slice(0, Math.max(1, 40 - dropped)).map((c) => ({ ...c, messages: c.messages.map(({ images, ...m }) => ({ ...m, hadImages: Boolean(images && images.length) || m.hadImages })) }))])) });
		for (let dropped = 0; dropped < 40; dropped += 10) {
			try {
				localStorage.setItem(Playground.storeKey(), text(dropped));
				Playground.warn("");
				return;
			} catch (e) {
				// Full: the oldest chats are left out.
			}
		}
		Playground.warn("El navegador no tiene espacio para guardar más: descarga lo importante y borra chats o proyectos.");
	},

	warn(text) {
		if (!Playground.warning) return;
		Playground.warning.textContent = text;
		Playground.warning.hidden = !text;
	},

	// ---- Requests

	url(name, query, machine = Playground.saved.machine) {
		const params = new URLSearchParams(query || {}).toString();
		return Playground.config.base(machine) + "/" + name + (params ? "?" + params : "");
	},

	errorOf(data, status) {
		const error = data && data.error;
		return (error && (error.message || (typeof error === "string" && error))) || "Error " + status;
	},

	async request(url, options) {
		let res = null;
		try {
			res = await fetch(url, { credentials: "same-origin", ...(options || {}) });
		} catch (e) {
			if (e.name === "AbortError") throw e;
			throw new Error("No hay conexión con el servidor.");
		}
		const data = await res.json().catch(() => null);
		if (!res.ok || !data || data.ok === false) throw new Error(Playground.errorOf(data, res.status));
		return data;
	},

	post(name, body, query) {
		return Playground.request(Playground.url(name, query), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
	},

	// A picture or recording in pieces: the machine's channel takes about 1 MB at a time. Returns the name `run` expects.
	async upload(blob, extension) {
		const id = Playground.id();
		let input = "";
		for (let part = 0; part === 0 || part * Playground.UPLOAD_BYTES < blob.size; part++) {
			const piece = blob.slice(part * Playground.UPLOAD_BYTES, (part + 1) * Playground.UPLOAD_BYTES);
			const data = await Playground.request(Playground.url("upload", { id, part, name: "x." + extension }), { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: piece });
			input = data.input;
		}
		return input;
	},

	extract(file) {
		return Playground.request(Playground.config.extract + "?" + new URLSearchParams({ name: file.name }), { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
	},

	// Streams a chat: onDelta(text, thinking) for each piece. Resolves with the engine's usage ({} when it gives none).
	async chat(body, onDelta, signal) {
		const res = await fetch(Playground.url("chat"), { method: "POST", credentials: "same-origin", signal, headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ ...body, stream: true, stream_options: { include_usage: true } }) });
		if (!res.ok) throw new Error(Playground.errorOf(await res.json().catch(() => null), res.status));
		const reader = res.body.getReader();
		const decoder = new TextDecoder();
		let pending = "", usage = {}, ended = false;
		const line = (text) => {
			if (!text.startsWith("data:")) return;
			const payload = text.slice(5).trim();
			if (payload === "[DONE]") { ended = true; return; }
			let event = null;
			try {
				event = JSON.parse(payload);
			} catch (e) {
				return;
			}
			if (event.error) throw new Error(Playground.errorOf(event, res.status));
			if (event.usage) usage = event.usage;
			const choice = (event.choices || [])[0];
			if (!choice) return;
			if (choice.finish_reason) { ended = true; usage = { ...usage, finish: choice.finish_reason }; }
			const delta = choice.delta || {};
			const thinking = delta.reasoning_content || delta.reasoning || "";
			if (delta.content || thinking) onDelta(delta.content || "", thinking);
		};
		while (true) {
			const { done, value } = await reader.read();
			pending += done ? decoder.decode() : decoder.decode(value, { stream: true });
			const lines = pending.split("\n");
			pending = done ? "" : lines.pop();
			lines.forEach((text) => line(text.trim()));
			if (done) break;
		}
		if (!ended) throw new Error("La respuesta se cortó antes de terminar.");
		return usage;
	},

	// ---- Page

	mount(host, config) {
		Playground.config = config;
		Playground.load();
		const wanted = Playground.SECTIONS.some(([id]) => id === config.section) ? config.section : Playground.SECTIONS[0][0];
		Playground.tabs = Playground.el("div", { class: "pl-row pl-tabs", role: "tablist" }, Playground.SECTIONS.map(([id, label, icon]) =>
			Playground.el("button", { type: "button", class: "pl-tab", role: "tab", "data-section": id, onclick: () => Playground.show(id) }, icon + " ", label)));
		Playground.bar = Playground.el("div", { class: "pl-row pl-bar" });
		Playground.note = Playground.el("p", { class: "pl-note", role: "status" });
		Playground.warning = Playground.el("p", { class: "pl-note bad", role: "alert", hidden: true });
		Playground.body = Playground.el("div", { class: "pl-body" });
		host.classList.add("pl");
		host.append(Playground.tabs, Playground.bar, Playground.note, Playground.warning, Playground.body);
		window.addEventListener("pagehide", Playground.write);
		Playground.show(wanted, true);
		Playground.loadMachines();
	},

	show(id, first) {
		Playground.section = id;
		Playground.tabs.querySelectorAll("[data-section]").forEach((b) => {
			b.classList.toggle("active", b.dataset.section === id);
			b.setAttribute("aria-selected", String(b.dataset.section === id));
		});
		if (!Playground.panes[id]) {
			const create = { texto: PlaygroundChat.section, codigo: PlaygroundCode.section, documentos: PlaygroundDocs.section }[id] || (() => PlaygroundStudio.section(id));
			Playground.panes[id] = create();
			Playground.body.append(Playground.panes[id].node);
		}
		Object.entries(Playground.panes).forEach(([key, pane]) => { pane.node.hidden = key !== id; });
		Playground.panes[id].refresh();
		if (!first && Playground.config.onSection) Playground.config.onSection(id);
	},

	refresh() {
		Object.values(Playground.panes).forEach((pane) => pane.refresh());
		Playground.drawBar();
	},

	async loadMachines() {
		if (Playground.config.machines) {
			try {
				Playground.machines = (await Playground.request(Playground.config.machines)).machines;
			} catch (e) {
				Playground.problem = e.message;
				return Playground.refresh();
			}
			const usable = Playground.machines.filter((m) => m.online);
			if (!usable.some((m) => m.id === Playground.saved.machine)) Playground.saved.machine = usable.length ? usable[0].id : "";
			if (!usable.length) {
				Playground.options = null;
				Playground.problem = Playground.machines.length ? "Ninguna de tus máquinas está conectada: enciende una con el Sandbox abierto." : "Aún no tienes máquinas: vincula una con el Sandbox instalado.";
				return Playground.refresh();
			}
		}
		return Playground.loadOptions();
	},

	async loadOptions() {
		const machine = Playground.saved.machine;
		Playground.options = null;
		Playground.problem = "Cargando los modelos de la máquina…";
		Playground.refresh();
		try {
			const found = await Playground.request(Playground.url("options"));
			if (machine !== Playground.saved.machine) return;
			Playground.options = found;
			Playground.problem = found.blocked || found.notice || "";
		} catch (e) {
			if (machine !== Playground.saved.machine) return;
			Playground.problem = e.message;
		}
		Playground.refresh();
	},

	drawBar() {
		const own = Playground.config.machines;
		const list = (Playground.machines || []).map((m) => [m.id, m.name + (m.online ? "" : " (apagada)")]);
		Playground.bar.replaceChildren(...[
			own && list.length ? Playground.field("Máquina", Playground.select(list, Playground.saved.machine, (value) => {
				Playground.saved.machine = Number(value);
				Playground.save();
				Playground.loadOptions();
			}, { "data-no-i18n": "" })) : null,
			Playground.button("Actualizar", Playground.loadMachines, { title: "Vuelve a leer las máquinas y sus modelos" }),
			own && Playground.config.machinesPage ? Playground.el("a", { class: "pl-btn", href: Playground.config.machinesPage }, "Mis equipos") : null
		].filter(Boolean));
		Playground.note.textContent = Playground.problem;
		Playground.note.hidden = !Playground.problem;
	},

	// The picker of a kind ("text", "image", ...) for a section; it remembers the last choice of each one.
	modelPicker(kind, onchange, slot = kind) {
		const node = Playground.el("div", { class: "pl-model" });
		const key = (o) => typeof o === "string" ? o : o.model;
		const picker = {
			node,
			options: () => Playground.options ? (kind === "text" ? Playground.options.text : Playground.options.kinds[kind]) || [] : [],
			value: () => picker.options().find((o) => key(o) === Playground.saved.models[slot]) || picker.options()[0] || null,
			refresh() {
				const found = picker.options();
				const chosen = picker.value();
				node.replaceChildren(found.length ? Playground.field("Modelo", Playground.select(found.map((o) => [key(o), typeof o === "string" ? o : o.label + " · " + o.engine]), chosen && key(chosen), (value) => {
					Playground.saved.models[slot] = value;
					Playground.save();
					if (onchange) onchange();
				}, { "data-no-i18n": "" })) : Playground.el("span", { class: "pl-muted" }, Playground.options ? "Esta máquina no tiene ningún modelo instalado para esto." : "Sin modelos todavía."));
			}
		};
		return picker;
	}
};
