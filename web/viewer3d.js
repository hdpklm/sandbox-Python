// 3D model viewer for what a model generated (STL, OBJ, GLB), used by media.js.
// three.js is only downloaded the first time a model is opened, so pages that never show one do not pay for it.
const Viewer3D = {
	THREE_URL: "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js",
	GLTF_URL: "https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/loaders/GLTFLoader.js",
	loading: null,

	script(url) {
		return new Promise((resolve, reject) => {
			const tag = document.createElement("script");
			tag.src = url;
			tag.onload = resolve;
			tag.onerror = () => reject(new Error("No se pudo cargar " + url));
			document.head.append(tag);
		});
	},

	load() {
		if (!Viewer3D.loading) {
			Viewer3D.loading = (window.THREE ? Promise.resolve() : Viewer3D.script(Viewer3D.THREE_URL))
				.then(() => (window.THREE.GLTFLoader ? null : Viewer3D.script(Viewer3D.GLTF_URL)))
				.catch((err) => { Viewer3D.loading = null; throw err; });
		}
		return Viewer3D.loading;
	},

	format(name) {
		return String(name || "").split(".").pop().toLowerCase();
	},

	// Downloads the model and draws it in stage. options: {tools: where its buttons go, facts(text), progress(0-1)}.
	mount(stage, url, name, options) {
		const extra = options || {};
		return Promise.all([Viewer3D.load(), Viewer3D.download(url, extra.progress)])
			.then(([, data]) => Viewer3D.objectOf(name, Viewer3D.format(name) === "obj" ? new TextDecoder().decode(data) : data))
			.then((object) => {
				if (stage.isConnected) Viewer3D.render(stage, object, extra);
			});
	},

	async download(url, progress) {
		const res = await fetch(url, { credentials: "same-origin" });
		if (!res.ok) throw new Error("HTTP " + res.status);
		const total = Number(res.headers.get("Content-Length")) || 0;
		if (!progress || !total || !res.body) return res.arrayBuffer();
		const reader = res.body.getReader();
		const parts = [];
		let done = 0;
		for (;;) {
			const chunk = await reader.read();
			if (chunk.done) break;
			parts.push(chunk.value);
			done += chunk.value.length;
			progress(Math.min(done / total, 1));
		}
		return new Blob(parts).arrayBuffer();
	},

	// A THREE.Object3D for the file: a mesh for STL/OBJ, the scene of a GLB.
	objectOf(name, data) {
		const THREE = window.THREE;
		const fmt = Viewer3D.format(name);
		if (fmt === "glb") {
			return new Promise((resolve, reject) => new THREE.GLTFLoader().parse(data, "", (gltf) => resolve(gltf.scene), reject));
		}
		const geometry = fmt === "stl" ? Viewer3D.parseSTL(data) : Viewer3D.parseOBJ(data);
		if (!geometry.attributes.position || geometry.attributes.position.count === 0) throw new Error("el archivo no tiene geometría");
		geometry.computeVertexNormals();
		const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.35, metalness: 0.45, side: THREE.DoubleSide }));
		// The CAD formats have z up, as in their preview picture (mesh_preview.py).
		mesh.rotation.x = -Math.PI / 2;
		return mesh;
	},

	render(stage, object, extra) {
		const THREE = window.THREE;
		const width = stage.clientWidth || 800;
		const height = stage.clientHeight || 480;
		const scene = new THREE.Scene();
		scene.background = new THREE.Color(0x0b1120);
		const camera = new THREE.PerspectiveCamera(45, width / height, 0.01, 10000);
		const renderer = new THREE.WebGLRenderer({ antialias: true });
		renderer.setSize(width, height);
		renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
		stage.replaceChildren(renderer.domElement);
		scene.add(new THREE.AmbientLight(0xffffff, 0.5), new THREE.HemisphereLight(0xffffff, 0x1e293b, 0.65));
		const key = new THREE.DirectionalLight(0x38bdf8, 0.85);
		key.position.set(50, 80, 50);
		const fill = new THREE.DirectionalLight(0xffffff, 0.4);
		fill.position.set(-50, -30, -50);
		scene.add(key, fill);

		// Centred and scaled to a fixed size, so every model fills the view the same way.
		const box = new THREE.Box3().setFromObject(object);
		const size = box.getSize(new THREE.Vector3());
		const scale = 20 / Math.max(size.x, size.y, size.z, 1e-6);
		object.position.sub(box.getCenter(new THREE.Vector3()));
		const pivot = new THREE.Group();
		pivot.add(object);
		pivot.scale.setScalar(scale);
		scene.add(pivot);
		const grid = new THREE.GridHelper(40, 20, 0x0ea5e9, 0x334155);
		grid.position.y = -size.y * scale / 2 - 0.5;
		scene.add(grid);
		const home = new THREE.Vector3(26, 20, 32);
		camera.position.copy(home);
		camera.lookAt(0, 0, 0);

		let triangles = 0;
		object.traverse((o) => {
			if (o.isMesh && o.geometry && o.geometry.attributes.position) {
				triangles += o.geometry.index ? o.geometry.index.count / 3 : o.geometry.attributes.position.count / 3;
			}
		});
		if (extra.facts) extra.facts("Triángulos: " + Math.round(triangles).toLocaleString() + " · arrastra para girar, rueda para acercar");

		let drag = null;
		let spin = true;
		const canvas = renderer.domElement;
		canvas.addEventListener("pointerdown", (e) => { spin = false; drag = { x: e.clientX, y: e.clientY }; canvas.setPointerCapture(e.pointerId); });
		canvas.addEventListener("pointerup", () => { drag = null; });
		canvas.addEventListener("pointermove", (e) => {
			if (!drag) return;
			pivot.rotation.y += (e.clientX - drag.x) * 0.01;
			pivot.rotation.x += (e.clientY - drag.y) * 0.01;
			drag = { x: e.clientX, y: e.clientY };
		});
		canvas.addEventListener("wheel", (e) => {
			e.preventDefault();
			camera.position.multiplyScalar(e.deltaY > 0 ? 1.1 : 0.9);
		}, { passive: false });
		const button = (label, onclick) => {
			const node = document.createElement("button");
			node.type = "button";
			node.className = "mx-button";
			node.textContent = label;
			node.addEventListener("click", onclick);
			return node;
		};
		if (extra.tools) extra.tools.append(
			button("Malla", () => object.traverse((o) => { if (o.isMesh) o.material.wireframe = !o.material.wireframe; })),
			button("Girar", () => { spin = !spin; }),
			button("Centrar", () => { pivot.rotation.set(0, 0, 0); camera.position.copy(home); }));
		new ResizeObserver(() => {
			if (!stage.clientWidth || !stage.clientHeight) return;
			camera.aspect = stage.clientWidth / stage.clientHeight;
			camera.updateProjectionMatrix();
			renderer.setSize(stage.clientWidth, stage.clientHeight, false);
		}).observe(stage);

		const frame = () => {
			// The window was closed: free the GPU context instead of drawing into nothing.
			if (!stage.isConnected) {
				object.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
				renderer.dispose();
				renderer.forceContextLoss();
				return;
			}
			if (spin) pivot.rotation.y += 0.008;
			camera.lookAt(0, 0, 0);
			renderer.render(scene, camera);
			requestAnimationFrame(frame);
		};
		frame();
	},

	positions(coords) {
		const geometry = new window.THREE.BufferGeometry();
		geometry.setAttribute("position", new window.THREE.BufferAttribute(coords instanceof Float32Array ? coords : new Float32Array(coords), 3));
		return geometry;
	},

	parseSTL(data) {
		const bytes = new Uint8Array(data);
		const head = new TextDecoder("latin1").decode(bytes.subarray(0, 80));
		if (head.toLowerCase().includes("solid") && !head.includes("\0")) {
			const text = new TextDecoder().decode(bytes);
			if (text.includes("facet normal")) return Viewer3D.parseAsciiSTL(text);
		}
		const view = new DataView(data);
		const faces = Math.min(view.getUint32(80, true), Math.floor((data.byteLength - 84) / 50));
		const out = new Float32Array(faces * 9);
		let k = 0;
		for (let i = 0; i < faces; i++) {
			let offset = 84 + i * 50 + 12;
			for (let v = 0; v < 9; v++, offset += 4) out[k++] = view.getFloat32(offset, true);
		}
		return Viewer3D.positions(out);
	},

	parseAsciiSTL(text) {
		const coords = [];
		text.split(/\r?\n/).forEach((line) => {
			const at = line.indexOf("vertex");
			if (at === -1) return;
			const [x, y, z] = line.slice(at + 6).trim().split(/\s+/).map(Number);
			if ([x, y, z].every(Number.isFinite)) coords.push(x, y, z);
		});
		return Viewer3D.positions(coords.slice(0, coords.length - coords.length % 9));
	},

	parseOBJ(text) {
		const vertices = [];
		const coords = [];
		text.split("\n").forEach((raw) => {
			const line = raw.trim();
			if (line.startsWith("v ")) vertices.push(line.split(/\s+/).slice(1, 4).map(Number));
			else if (line.startsWith("f ")) {
				const face = line.split(/\s+/).slice(1).map((p) => {
					const i = parseInt(p.split("/")[0], 10);
					return i < 0 ? vertices.length + i : i - 1;
				});
				for (let i = 1; i < face.length - 1; i++) {
					const a = vertices[face[0]], b = vertices[face[i]], c = vertices[face[i + 1]];
					if (a && b && c) coords.push(...a, ...b, ...c);
				}
			}
		});
		return Viewer3D.positions(coords);
	}
};
