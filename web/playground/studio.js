// Image, video, 3D and audio: one request, one generation on the machine, and the list of what came out. The files stay on the machine
// for a week; the browser only remembers which ones they are.
const PlaygroundStudio = {
	KINDS: { imagen: ["image"], video: ["video"], "3d": ["mesh"], audio: ["tts", "stt"] },
	LABELS: { image: "Imagen", video: "Vídeo", mesh: "3D", tts: "Texto a voz", stt: "Transcribir" },
	SIZES: { image: ["512x512", "768x512", "512x768", "768x768", "1024x1024", "1344x768", "768x1344"], video: ["", "480x320", "704x480", "832x480", "1280x720"] },
	LANGS: [["es", "Español"], ["en", "Inglés"], ["fr", "Francés"], ["pt", "Portugués"], ["de", "Alemán"], ["it", "Italiano"]],
	MAX_KEPT: 60,
	POLL_MS: 2000,

	section(section) {
		const kinds = PlaygroundStudio.KINDS[section];
		const forms = kinds.map((kind) => PlaygroundStudio.form(section, kind, () => results.draw()));
		const results = PlaygroundStudio.results(section, forms);
		let current = 0;
		const tabs = kinds.length > 1 ? Playground.el("div", { class: "pl-row pl-tabs" }, kinds.map((kind, i) => Playground.el("button", { type: "button", class: "pl-tab", onclick: () => pick(i) }, PlaygroundStudio.LABELS[kind]))) : null;
		const pick = (i) => {
			current = i;
			if (tabs) Array.from(tabs.children).forEach((b, n) => b.classList.toggle("active", n === current));
			forms.forEach((form, n) => { form.node.hidden = n !== current; });
		};
		const node = Playground.el("div", { class: "pl-studio" }, Playground.el("div", { class: "pl-side" }, tabs, forms.map((f) => f.node)), results.node);
		pick(0);
		return { node, forms, refresh() { forms.forEach((f) => f.refresh()); results.draw(); results.follow(); } };
	},

	form(section, kind, onstart) {
		let source = null, preview = "", sending = false;
		const input = Playground.el("textarea", { class: "pl-input pl-prompt", rows: "4", placeholder: { image: "Describe la imagen (muchos modelos entienden mejor el inglés)", video: "Describe la escena y el movimiento", mesh: "Describe el objeto", tts: "Texto que se leerá en voz alta" }[kind] || "" });
		const problem = Playground.el("p", { class: "pl-note bad", role: "alert", hidden: true });
		const fail = (text) => { problem.textContent = text; problem.hidden = !text; };
		const size = PlaygroundStudio.SIZES[kind] ? Playground.select(PlaygroundStudio.SIZES[kind].map((s) => [s, s || "el del modelo"]), PlaygroundStudio.SIZES[kind][0]) : null;
		const number = (attrs) => Playground.el("input", { type: "number", class: "pl-input", ...attrs });
		const seconds = kind === "video" ? number({ min: "1", max: "10", value: "2" }) : null;
		const steps = kind === "image" || kind === "video" ? number({ min: "1", max: "100", placeholder: "automático" }) : null;
		const seed = kind === "image" || kind === "video" ? number({ min: "0", max: "2147483647", placeholder: "al azar" }) : null;
		const lang = kind === "tts" ? Playground.select(PlaygroundStudio.LANGS.slice(0, 2), "es") : kind === "stt" ? Playground.select([["", "Detectar"], ...PlaygroundStudio.LANGS], "") : null;
		const picker = Playground.modelPicker(kind, () => refresh());
		const shown = Playground.el("div", { class: "pl-source" });
		const go = Playground.button(kind === "stt" ? "Transcribir" : "Generar", () => start(), { class: "pl-btn primary" });
		const needs = () => (picker.value() || {}).input || (kind === "stt" ? "audio" : "texto");

		const setSource = async (file) => {
			fail("");
			try {
				source = kind === "stt" ? { blob: await PlaygroundFormats.wav(file), extension: "wav" } : await PlaygroundFormats.inputPicture(file);
			} catch (e) {
				source = null;
				fail(e.message);
			}
			if (preview) URL.revokeObjectURL(preview);
			preview = source ? URL.createObjectURL(source.blob) : "";
			refresh();
		};
		const recorder = kind === "stt" ? PlaygroundStudio.recorder(setSource, fail) : null;
		const choose = Playground.button(kind === "stt" ? "Elegir audio" : "Elegir imagen", () => Playground.filePicker(kind === "stt" ? "audio/*,video/*" : "image/*", false, (files) => files[0] && setSource(files[0])));
		const sourceBox = Playground.el("div", { class: "pl-field", ondragover: (e) => e.preventDefault(), ondrop: (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) setSource(e.dataTransfer.files[0]); } },
			Playground.el("div", { class: "pl-row" }, choose, recorder), shown);
		const promptBox = Playground.field(kind === "tts" ? "Texto" : "Descripción", input);

		const refresh = () => {
			picker.refresh();
			const from = needs();
			sourceBox.hidden = from === "texto";
			promptBox.hidden = from !== "texto";
			shown.replaceChildren(...(preview ? [kind === "stt" ? Playground.el("audio", { src: preview, controls: true }) : Playground.el("img", { src: preview, alt: "", class: "pl-thumb" })] : [Playground.el("span", { class: "pl-muted" }, kind === "stt" ? "Elige un audio, arrástralo aquí o grábalo." : "Este modelo parte de una imagen con el objeto o la escena.")]));
			go.disabled = sending || !picker.value() || PlaygroundStudio.busy();
			go.textContent = sending ? "Enviando…" : kind === "stt" ? "Transcribir" : "Generar";
		};

		const start = async () => {
			const choice = picker.value();
			fail("");
			if (!choice) return;
			if (needs() !== "texto" && !source) return fail(kind === "stt" ? "Elige o graba un audio." : "Elige una imagen.");
			if (needs() === "texto" && !input.value.trim()) return fail("Escribe qué quieres generar.");
			sending = true;
			refresh();
			const machine = Playground.saved.machine;
			try {
				const body = { kind, model: choice.model, prompt: needs() === "texto" ? input.value.trim() : "", size: size ? size.value : "", lang: lang ? lang.value : "" };
				if (seconds && seconds.value) body.seconds = Number(seconds.value);
				if (steps && steps.value) body.steps = Number(steps.value);
				if (seed && seed.value) body.seed = Number(seed.value);
				if (needs() !== "texto") body.input = await Playground.upload(source.blob, source.extension);
				const made = await Playground.post("run", body);
				const list = Playground.saved.made[section] || (Playground.saved.made[section] = []);
				list.unshift({ job: made.job_id, machine, kind, label: choice.label, body: { ...body, input: "", seed: made.seed }, at: Date.now(), status: "running" });
				list.length = Math.min(list.length, PlaygroundStudio.MAX_KEPT);
				Playground.save();
			} catch (e) {
				fail(e.message);
			}
			sending = false;
			refresh();
			onstart();
			Playground.panes[section].refresh();
		};

		const node = Playground.el("div", { class: "pl-form" }, picker.node, promptBox, sourceBox,
			Playground.el("div", { class: "pl-grid" }, size ? Playground.field("Tamaño", size) : null, seconds ? Playground.field("Segundos", seconds) : null, steps ? Playground.field("Pasos", steps) : null, seed ? Playground.field("Semilla", seed) : null, lang ? Playground.field("Idioma", lang) : null),
			problem, Playground.el("div", { class: "pl-row" }, go));
		return {
			node, kind, refresh, setSource, startsFrom: needs, picker,
			reuse(item) {
				input.value = item.body.prompt || "";
				if (size) size.value = item.body.size;
				if (seconds) seconds.value = item.body.seconds || "";
				if (steps) steps.value = item.body.steps || "";
				if (seed) seed.value = item.body.seed != null ? item.body.seed : "";
				if (lang) lang.value = item.body.lang;
				Playground.saved.models[kind] = item.body.model;
				Playground.save();
				refresh();
			}
		};
	},

	// The machine makes one thing at a time.
	busy() {
		return Object.values(Playground.saved.made).flat().some((item) => item.status === "running" && item.machine === Playground.saved.machine);
	},

	recorder(done, fail) {
		if (!navigator.mediaDevices || !window.MediaRecorder) return Playground.el("span", { class: "pl-muted" }, "Para grabar abre esta página en el propio equipo o por HTTPS.");
		let active = null;
		const node = Playground.button("Grabar", async () => {
			if (active) return active.stop();
			let stream = null;
			try {
				stream = await navigator.mediaDevices.getUserMedia({ audio: true });
			} catch (e) {
				return fail("El navegador no dio permiso para usar el micrófono.");
			}
			const parts = [];
			active = new MediaRecorder(stream);
			active.ondataavailable = (e) => parts.push(e.data);
			active.onstop = () => {
				stream.getTracks().forEach((t) => t.stop());
				const type = active.mimeType;
				active = null;
				node.textContent = "Grabar";
				done(new File(parts, "grabacion", { type }));
			};
			active.start();
			node.textContent = "Terminar";
		});
		return node;
	},

	results(section, forms) {
		const node = Playground.el("div", { class: "pl-results" });
		const cards = new Map();
		let timer = 0;
		const list = () => Playground.saved.made[section] || [];
		const media = (item, file) => ({ name: file.name, kind: file.kind, size: file.size, caption: file.caption, url: Playground.url("file", { id: item.job, name: file.name }, item.machine) });
		const forget = (item) => {
			Playground.saved.made[section] = list().filter((x) => x !== item);
			Playground.save();
			draw();
		};

		// The picture just made, as the start of a video or a 3D object.
		const sendTo = async (item, file, target) => {
			try {
				const res = await fetch(media(item, file).url, { credentials: "same-origin" });
				if (!res.ok) throw new Error("La imagen ya no está en la máquina.");
				const blob = await res.blob();
				Playground.show(target);
				const form = Playground.panes[target].forms[0];
				const fromImage = form.picker.options().find((o) => o.input === "imagen");
				if (fromImage && form.startsFrom() !== "imagen") Playground.saved.models[form.kind] = fromImage.model;
				form.setSource(new File([blob], file.name, { type: blob.type }));
			} catch (e) {
				Playground.warn(e.message);
			}
		};

		const transcript = (item, file) => {
			const box = Playground.raw("div", { class: "pl-pre" }, "…");
			fetch(media(item, file).url, { credentials: "same-origin" }).then((res) => (res.ok ? res.text() : Promise.reject(new Error("El texto ya no está en la máquina.")))).then((text) => { box.textContent = text.trim(); }).catch((e) => { box.textContent = e.message; });
			return [box, Playground.el("div", { class: "pl-row" }, Playground.copyButton(() => box.textContent), Playground.button("Pasar a Documentos", () => PlaygroundDocs.add("Transcripción", box.textContent)))];
		};

		const card = (item) => {
			const facts = [item.label, item.body.size, item.body.seconds ? item.body.seconds + " s" : "", item.body.seed != null && item.kind !== "stt" && item.kind !== "tts" ? "semilla " + item.body.seed : "", item.seconds ? "hecho en " + Math.round(item.seconds) + " s" : ""].filter(Boolean).join(" · ");
			const files = item.files || [];
			return Playground.el("article", { class: "pl-card" },
				item.status === "running" ? Playground.el("div", { class: "pl-working" }, Playground.el("span", { class: "pl-spin" }), Playground.raw("span", {}, (item.text || "Preparando") + (item.elapsed ? " · " + Math.round(item.elapsed) + " s" : "")),
					Playground.button("Cancelar", () => Playground.request(Playground.url("cancel", { id: item.job }, item.machine), { method: "POST" }).then(poll, (e) => Playground.warn(e.message)))) : null,
				item.status === "failed" ? Playground.raw("p", { class: "pl-note bad" }, item.error || "No se pudo generar.") : null,
				item.status === "cancelled" ? Playground.el("p", { class: "pl-muted" }, "Cancelado.") : null,
				files.map((file) => file.kind === "text" ? transcript(item, file) : MediaView.card(media(item, file), () => list().flatMap((x) => (x.files || []).filter((f) => f.kind !== "text").map((f) => media(x, f))))),
				item.body.prompt ? Playground.raw("p", { class: "pl-caption" }, item.body.prompt) : null,
				Playground.raw("span", { class: "pl-muted" }, facts),
				item.status === "running" ? null : Playground.el("div", { class: "pl-row" },
					files.filter((f) => f.kind !== "text").map((file) => Playground.el("a", { class: "pl-btn", href: media(item, file).url, download: file.name }, "Descargar")),
					Playground.button("Reutilizar", () => forms.find((f) => f.kind === item.kind).reuse(item), { title: "Vuelve a poner esta petición en el formulario" }),
					item.kind === "image" && files.length ? [Playground.button("Animar", () => sendTo(item, files[0], "video")), Playground.button("Pasar a 3D", () => sendTo(item, files[0], "3d"))] : null,
					Playground.deleteButton(() => forget(item))));
		};

		// Only the cards that changed are drawn again: a video being watched keeps playing.
		const draw = () => {
			const found = list();
			const nodes = found.map((item) => {
				const stamp = JSON.stringify([item.status, item.text, item.elapsed, item.error, item.files]);
				const old = cards.get(item.job);
				if (old && old.stamp === stamp) return old.node;
				const made = { stamp, node: card(item) };
				cards.set(item.job, made);
				return made.node;
			});
			const kept = new Set(found.map((item) => item.job));
			cards.forEach((_, job) => { if (!kept.has(job)) cards.delete(job); });
			const wanted = nodes.length ? nodes : [Playground.el("p", { class: "pl-muted pl-empty" }, "Lo que generes aparecerá aquí. Los archivos se guardan una semana en la máquina: descarga lo que quieras conservar.")];
			Array.from(node.children).forEach((n) => { if (!wanted.includes(n)) n.remove(); });
			wanted.forEach((n, i) => { if (node.children[i] !== n) node.insertBefore(n, node.children[i] || null); });
		};

		const poll = async () => {
			clearTimeout(timer);
			timer = 0;
			let ended = false;
			for (const item of list().filter((x) => x.status === "running")) {
				try {
					const found = await Playground.request(Playground.url("job", { id: item.job }, item.machine));
					Object.assign(item, { status: found.status, text: found.text, elapsed: found.elapsed, error: found.error, files: found.files, seconds: found.seconds, misses: 0 });
				} catch (e) {
					item.misses = (item.misses || 0) + 1;
					item.text = "Sin respuesta de la máquina, reintentando";
					// About half a minute without news: the machine was switched off or no longer has the job.
					if (item.misses > 15) Object.assign(item, { status: "failed", error: e.message });
				}
				ended = ended || item.status !== "running";
			}
			Playground.save();
			draw();
			if (ended) forms.forEach((f) => f.refresh());
			follow();
		};
		const follow = () => { if (!timer && list().some((x) => x.status === "running")) timer = setTimeout(poll, PlaygroundStudio.POLL_MS); };
		return { node, draw, follow };
	}
};
