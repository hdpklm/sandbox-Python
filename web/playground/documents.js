// Documents: written in Markdown, with preview, an assistant that reads them (and any attachment) and real Word, PDF, HTML and CSV files.
const PlaygroundDocs = {
	SYSTEM: "You help the user write and understand documents. The open document, in Markdown, is given below. When the user asks to write, rewrite, translate, summarise or change the document, answer ONLY with the complete new document in Markdown, without comments and without wrapping it in a code block. "
		+ "When the user asks a question, answer it briefly using the document and the attached files, say when the answer is not in them, and never invent data. Answer in the user's language.",
	CONTEXT_CHARS: 60000,
	pane: null,

	section() {
		const saved = Playground.saved;
		if (!saved.docs.length) saved.docs.push({ id: Playground.id(), name: "Documento", text: "" });
		let doc = saved.docs[0], undo = null, preview = false;

		const area = Playground.el("textarea", { class: "pl-input pl-paper", placeholder: "Escribe aquí en Markdown, importa un documento o pídeselo al asistente.", "aria-label": "Documento" });
		area.addEventListener("input", () => { doc.text = area.value; Playground.save(); });
		const sheet = Playground.el("div", { class: "pl-paper pl-sheet", hidden: true });
		const problem = Playground.el("p", { class: "pl-note bad", role: "alert", hidden: true });
		const fail = (text) => { problem.textContent = text; problem.hidden = !text; };
		const bar = Playground.el("div", { class: "pl-side" });
		const name = Playground.raw("input", { class: "pl-input", "aria-label": "Nombre del documento" });
		name.addEventListener("change", () => { doc.name = name.value.trim() || "Documento"; keep(); });

		const replace = (text) => {
			undo = doc.text;
			doc.text = text;
			keep();
		};
		const undoButton = Playground.button("Deshacer", () => {
			if (undo === null) return;
			[doc.text, undo] = [undo, null];
			keep();
		});
		const viewButton = Playground.button("Vista previa", () => { preview = !preview; keep(); });

		const add = (title, text) => {
			doc = { id: Playground.id(), name: title, text };
			saved.docs.unshift(doc);
			undo = null;
			keep();
		};
		const importDoc = async (files) => {
			fail("");
			for (const file of files) {
				try {
					const found = await Playground.extract(file);
					add(file.name.replace(/\.[^.]+$/, ""), found.text);
					if (found.truncated) fail(file.name + ": es muy largo, solo se importó el principio.");
				} catch (e) {
					fail(file.name + ": " + e.message);
				}
			}
		};

		const print = () => {
			const frame = Playground.el("iframe", { class: "pl-print", srcdoc: PlaygroundFormats.html(doc.name, doc.text), title: doc.name });
			frame.addEventListener("load", () => {
				frame.contentWindow.addEventListener("afterprint", () => frame.remove());
				frame.contentWindow.print();
			});
			document.body.append(frame);
		};
		const exporters = {
			docx: () => PlaygroundFormats.docx(doc.text), md: () => doc.text, html: () => PlaygroundFormats.html(doc.name, doc.text), csv: () => PlaygroundFormats.csv(doc.text)
		};
		const exportAs = (type) => {
			fail("");
			if (type === "pdf") return print();
			const data = exporters[type]();
			if (!data) return fail(type === "csv" ? "El documento no tiene ninguna tabla." : "El documento está vacío.");
			PlaygroundFormats.download((doc.name.replace(/[^\p{L}\p{N}._\- ]/gu, "_") || "documento") + "." + type, data);
		};
		const exporter = Playground.select([["", "Exportar…"], ["docx", "Word (.docx)"], ["pdf", "PDF (imprimir)"], ["html", "HTML"], ["md", "Markdown"], ["csv", "Tabla en CSV (Excel)"]], "", (type) => {
			exporter.value = "";
			if (type) exportAs(type);
		}, { "aria-label": "Exportar" });

		const keep = () => {
			Playground.save();
			name.value = doc.name;
			if (area.value !== doc.text) area.value = doc.text;
			area.hidden = preview;
			sheet.hidden = !preview;
			if (preview) sheet.replaceChildren(PlaygroundFormats.draw(doc.text));
			viewButton.textContent = preview ? "Editar" : "Vista previa";
			undoButton.hidden = undo === null;
			bar.replaceChildren(Playground.el("div", { class: "pl-row" }, Playground.select(saved.docs.map((d) => [d.id, d.name]), doc.id, (id) => { doc = saved.docs.find((d) => d.id === id); undo = null; keep(); }, { "data-no-i18n": "", "aria-label": "Documento" }), name), Playground.el("div", { class: "pl-row" },
				Playground.button("Nuevo", () => add("Documento " + (saved.docs.length + 1), "")), Playground.button("Importar", () => Playground.filePicker(PlaygroundChat.TEXT_FILES, true, importDoc)), viewButton, exporter, undoButton,
				saved.docs.length > 1 ? Playground.deleteButton(() => { saved.docs = saved.docs.filter((d) => d !== doc); doc = saved.docs[0]; undo = null; keep(); }) : null));
		};

		// A model may still wrap the whole document in one block.
		const clean = (text) => {
			const blocks = PlaygroundFormats.blocks(text);
			return blocks.length === 1 && blocks[0].t === "code" ? blocks[0].x : text.trim();
		};
		const chat = PlaygroundChat.create({
			section: "documentos", system: PlaygroundDocs.SYSTEM, placeholder: "Pide un documento, un cambio o pregunta por los adjuntos…", empty: "Adjunta PDF, Word, Excel, PowerPoint o CSV y pregunta, o pide que escriba el documento.",
			context: () => "OPEN DOCUMENT (" + doc.name + ")\n" + (doc.text.length > PlaygroundDocs.CONTEXT_CHARS ? doc.text.slice(0, PlaygroundDocs.CONTEXT_CHARS) + "\n[… truncated]" : doc.text || "(empty)"),
			actions: (text) => [Playground.button("Usar como documento", () => replace(clean(text)), { class: "pl-btn primary" }), Playground.button("Añadir", () => replace((doc.text ? doc.text.replace(/\s*$/, "") + "\n\n" : "") + clean(text) + "\n"), { title: "Al final del documento" })]
		});
		const node = Playground.el("div", { class: "pl-docs" }, Playground.el("div", { class: "pl-main", ondragover: (e) => e.preventDefault(), ondrop: (e) => { if (e.dataTransfer.files.length) { e.preventDefault(); importDoc(Array.from(e.dataTransfer.files)); } } }, bar, problem, area, sheet), chat.node);
		keep();
		PlaygroundDocs.pane = { add };
		return { node, refresh: chat.refresh };
	},

	// Opens a text from another section (a transcription) as a new document.
	add(title, text) {
		Playground.show("documentos");
		PlaygroundDocs.pane.add(title, text);
	}
};
