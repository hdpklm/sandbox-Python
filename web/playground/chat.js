// A conversation with a text model: history, attachments, stop, repeat and edit. The text section is one; code and documents carry their own.
const PlaygroundChat = {
	IMAGE_SIDE: 1024,
	MAX_BYTES: 1300000,
	TEXT_FILES: "text/*,.md,.csv,.json,.xml,.yaml,.yml,.py,.js,.ts,.html,.css,.rs,.c,.cpp,.h,.java,.go,.sh,.sql,.pdf,.docx,.xlsx,.pptx",

	section() {
		return PlaygroundChat.create({ section: "texto", placeholder: "Escribe tu mensaje…", empty: "Elige un modelo y escribe. Puedes adjuntar documentos e imágenes." });
	},

	// options: section, placeholder, empty, system (its fixed instructions), context() (what goes along with each request, never stored),
	// actions(text) (buttons under each answer).
	create(options) {
		const saved = Playground.saved.chats;
		const list = () => saved[options.section] || (saved[options.section] = []);
		let current = list()[0] || null;
		let running = null;
		let attached = [];
		const fresh = () => ({ id: Playground.id(), title: "", system: "", temperature: "", maxTokens: "", messages: [] });
		const chat = () => current || (current = fresh());
		const keep = () => {
			if (!current.messages.length) return;
			saved[options.section] = [current, ...list().filter((c) => c.id !== current.id)];
			Playground.save();
		};

		const picker = Playground.modelPicker("text", null, "text-" + options.section);
		const log = Playground.el("div", { class: "pl-log", "aria-live": "polite" });
		const input = Playground.el("textarea", { class: "pl-input pl-prompt", rows: "3", placeholder: options.placeholder });
		const chips = Playground.el("div", { class: "pl-chips" });
		const send = Playground.button("Enviar", () => (running ? running.abort() : ask(input.value)), { class: "pl-btn primary" });
		const history = Playground.el("div", { class: "pl-list" });
		const problem = Playground.el("p", { class: "pl-note bad", role: "alert", hidden: true });
		const fail = (text) => { problem.textContent = text; problem.hidden = !text; };

		const setting = (key, attrs) => {
			const node = Playground.el(key === "system" ? "textarea" : "input", { class: "pl-input", ...attrs });
			node.addEventListener("input", () => { chat()[key] = node.value; keep(); });
			return node;
		};
		const settings = { system: setting("system", { rows: "3", placeholder: "Cómo debe comportarse el modelo" }), temperature: setting("temperature", { type: "number", min: "0", max: "2", step: "0.1", placeholder: "la del modelo" }),
			maxTokens: setting("maxTokens", { type: "number", min: "1", max: "131072", placeholder: "sin límite" }) };

		const drawChips = () => chips.replaceChildren(...attached.map((file) => Playground.raw("span", { class: "pl-chip" }, (file.image ? "🖼️ " : "📄 ") + file.name + (file.truncated ? " ✂" : ""),
			Playground.el("button", { type: "button", "aria-label": "Quitar", onclick: () => { attached = attached.filter((f) => f !== file); drawChips(); } }, "×"))));

		const attach = async (files) => {
			fail("");
			for (const file of files) {
				try {
					if (file.type.startsWith("image/")) {
						const canvas = await PlaygroundFormats.picture(file, PlaygroundChat.IMAGE_SIDE);
						attached.push({ name: file.name, image: canvas.toDataURL("image/jpeg", 0.85) });
					} else {
						const found = await Playground.extract(file);
						attached.push({ name: file.name, text: found.text, truncated: found.truncated });
					}
				} catch (e) {
					fail(file.name + ": " + e.message);
				}
				drawChips();
			}
		};

		const contentOf = (m) => {
			const text = m.content + (m.files || []).map((f) => "\n\n--- Archivo: " + f.name + " ---\n" + f.text).join("");
			return m.images && m.images.length ? [{ type: "text", text }, ...m.images.map((url) => ({ type: "image_url", image_url: { url } }))] : text;
		};

		const request = () => {
			const c = chat();
			const system = [options.system, c.system, options.context && options.context()].filter(Boolean).join("\n\n");
			const body = { model: picker.value(), messages: [...(system ? [{ role: "system", content: system }] : []), ...c.messages.filter((m) => !m.failed && (m.content || m.role === "user")).map((m) => ({ role: m.role, content: contentOf(m) }))] };
			if (c.temperature !== "") body.temperature = Number(c.temperature);
			if (Number(c.maxTokens) > 0) body.max_tokens = Number(c.maxTokens);
			return body;
		};

		const bubble = (m, index) => {
			const last = index === chat().messages.length - 1;
			const tools = [];
			if (m.role === "user" && !running) tools.push(Playground.button("Editar", () => {
				input.value = m.content;
				attached = [...(m.files || []), ...(m.images || []).map((image, i) => ({ name: "imagen " + (i + 1), image }))];
				chat().messages.splice(index);
				keep();
				draw();
				input.focus();
			}));
			if (m.role === "assistant" && !(running && last)) {
				if (m.content) tools.push(Playground.copyButton(m.content));
				if (last) tools.push(Playground.button("Repetir", () => { chat().messages.pop(); answer(); }));
				if (m.content && options.actions) tools.push(...options.actions(m.content));
			}
			const facts = m.stats ? [m.stats.model, m.stats.tokens ? m.stats.tokens + " tokens" : "", m.stats.speed ? m.stats.speed + " tok/s" : ""].filter(Boolean).join(" · ") : "";
			return Playground.el("div", { class: "pl-msg " + m.role },
				m.thinking ? Playground.el("details", { class: "pl-think", open: Boolean(running && last && !m.content) }, Playground.el("summary", {}, "Razonamiento"), Playground.raw("div", { class: "pl-pre" }, m.thinking)) : null,
				m.role === "assistant" ? PlaygroundFormats.draw(m.content, true) : Playground.raw("div", { class: "pl-pre" }, m.content),
				(m.images || []).map((url) => Playground.el("img", { src: url, alt: "", class: "pl-thumb" })),
				!m.images && m.hadImages ? Playground.el("span", { class: "pl-muted" }, "Las imágenes de este mensaje no se guardaron.") : null,
				(m.files || []).map((f) => Playground.raw("span", { class: "pl-chip" }, "📄 " + f.name)),
				running && last && !m.content && !m.thinking ? Playground.el("span", { class: "pl-muted" }, "Pensando… (la primera vez carga el modelo)") : null,
				m.error ? Playground.el("p", { class: "pl-note bad" }, m.error) : null,
				facts ? Playground.raw("span", { class: "pl-muted" }, facts) : null,
				tools.length ? Playground.el("div", { class: "pl-row" }, tools) : null);
		};

		const stick = (change) => {
			const near = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
			change();
			if (near) log.scrollTop = log.scrollHeight;
		};

		const drawHistory = () => {
			history.replaceChildren(...list().map((c) => Playground.el("div", { class: "pl-item" + (current && c.id === current.id ? " active" : "") },
				Playground.raw("button", { type: "button", onclick: () => { if (running) return; current = c; draw(); } }, c.title || "Chat"),
				Playground.deleteButton(() => {
					if (running && current.id === c.id) return;
					saved[options.section] = list().filter((x) => x.id !== c.id);
					if (current && current.id === c.id) current = null;
					Playground.save();
					draw();
				}))));
		};

		const draw = () => {
			const c = chat();
			Object.entries(settings).forEach(([key, node]) => { if (node !== document.activeElement) node.value = c[key]; });
			log.replaceChildren(...(c.messages.length ? c.messages.map(bubble) : [Playground.el("p", { class: "pl-muted pl-empty" }, options.empty)]));
			log.scrollTop = log.scrollHeight;
			send.textContent = running ? "Parar" : "Enviar";
			drawHistory();
			drawChips();
		};

		const answer = async () => {
			const c = chat();
			const model = picker.value();
			fail("");
			if (!model) return fail(Playground.problem || "Elige un modelo.");
			const body = request();
			if (Playground.config.machines && JSON.stringify(body).length > PlaygroundChat.MAX_BYTES) return fail("La conversación con sus adjuntos es demasiado grande: quita alguno o empieza un chat nuevo.");
			const m = { role: "assistant", content: "" };
			c.messages.push(m);
			running = new AbortController();
			draw();
			const started = performance.now();
			let first = 0, painting = 0;
			const paint = () => {
				painting = 0;
				if (current === c && log.lastChild) stick(() => log.lastChild.replaceWith(bubble(m, c.messages.length - 1)));
			};
			try {
				const usage = await Playground.chat(body, (text, thinking) => {
					first = first || performance.now();
					m.content += text;
					if (thinking) m.thinking = (m.thinking || "") + thinking;
					if (!painting) painting = setTimeout(paint, 80);
				}, running.signal);
				const tokens = usage.completion_tokens || 0;
				const seconds = (performance.now() - (first || started)) / 1000;
				m.stats = { model, tokens, speed: tokens > 1 && seconds > 0.05 ? (tokens / seconds).toFixed(1) : "" };
				if (usage.finish === "length") m.error = "El modelo llegó a su límite de tokens: la respuesta está incompleta.";
			} catch (e) {
				m.error = e.name === "AbortError" ? "Parado." : e.message;
				m.failed = !m.content;
			}
			clearTimeout(painting);
			running = null;
			keep();
			draw();
		};

		const ask = (text) => {
			if (running || (!text.trim() && !attached.length)) return;
			if (!picker.value()) return fail(Playground.problem || "Elige un modelo.");
			const c = chat();
			const images = attached.filter((f) => f.image).map((f) => f.image);
			const files = attached.filter((f) => !f.image);
			c.messages.push({ role: "user", content: text.trim(), ...(images.length ? { images } : {}), ...(files.length ? { files } : {}) });
			c.title = c.title || (text.trim() || (files[0] || {}).name || "Imagen").slice(0, 60);
			input.value = "";
			attached = [];
			keep();
			answer();
		};

		input.addEventListener("keydown", (e) => {
			if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!running) ask(input.value); }
		});
		input.addEventListener("paste", (e) => {
			const files = Array.from(e.clipboardData.files);
			if (files.length) { e.preventDefault(); attach(files); }
		});

		const node = Playground.el("div", { class: "pl-chat", ondragover: (e) => e.preventDefault(), ondrop: (e) => { e.preventDefault(); attach(Array.from(e.dataTransfer.files)); } },
			Playground.el("div", { class: "pl-row" }, picker.node, Playground.button("Nuevo chat", () => { if (running) return; current = fresh(); draw(); input.focus(); })),
			Playground.el("details", { class: "pl-details" }, Playground.el("summary", {}, "Chats guardados"), history),
			Playground.el("details", { class: "pl-details" }, Playground.el("summary", {}, "Ajustes del modelo"), Playground.field("Instrucciones", settings.system),
				Playground.el("div", { class: "pl-row" }, Playground.field("Temperatura", settings.temperature), Playground.field("Máximo de tokens", settings.maxTokens))),
			log, problem, chips, input,
			Playground.el("div", { class: "pl-row" }, Playground.button("Adjuntar", () => Playground.filePicker("image/*," + PlaygroundChat.TEXT_FILES, true, attach), { title: "Documentos e imágenes" }), Playground.el("span", { class: "pl-grow" }), send));
		draw();
		return {
			node,
			ask,
			compose(text) { input.value = text; input.focus(); },
			refresh: () => picker.refresh()
		};
	}
};
