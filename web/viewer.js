/* Dependency-free RNA backbone viewer.
   Draws one trace per structure (C3' atom per residue, falling back to C4', P, C1'),
   with depth shading. Used to overlay a prediction on the solved reference. */
(function () {
  "use strict";

  const ATOM_ORDER = ["C3'", "C4'", "P", "C1'"];

  function parseTrace(pdbText) {
    const residues = new Map();
    for (const line of String(pdbText || "").split(/\r?\n/)) {
      const record = line.slice(0, 6).trim();
      if (record === "ENDMDL") break;
      if (record !== "ATOM" && record !== "HETATM") continue;
      const atom = line.slice(12, 16).trim().replace("*", "'");
      if (!ATOM_ORDER.includes(atom)) continue;
      const key = line.slice(21, 22) + "|" + line.slice(22, 27);
      const x = parseFloat(line.slice(30, 38)), y = parseFloat(line.slice(38, 46)), z = parseFloat(line.slice(46, 54));
      if (!Number.isFinite(x + y + z)) continue;
      const entry = residues.get(key) || {};
      if (!(atom in entry)) entry[atom] = [x, y, z];
      residues.set(key, entry);
    }
    const points = [];
    for (const entry of residues.values()) {
      const atom = ATOM_ORDER.find((name) => entry[name]);
      if (atom) points.push(entry[atom]);
    }
    return points;
  }

  function cssVar(name, fallback) {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  }

  class StructureViewer {
    constructor(container) {
      this.container = container;
      this.canvas = document.createElement("canvas");
      this.canvas.setAttribute("role", "img");
      this.canvas.setAttribute("aria-label", "3D backbone of the predicted structure overlaid on the solved reference. Drag to rotate.");
      container.appendChild(this.canvas);
      this.ctx = this.canvas.getContext("2d");
      this.traces = [];
      this.rx = -0.5; this.ry = 0.6; this.zoom = 1;
      this.spin = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      this._bind();
      this._observer = new ResizeObserver(() => this.draw());
      this._observer.observe(container);
    }

    set(traces) {
      // traces: [{points, color, width, alpha}]
      this.traces = traces.filter((trace) => trace.points && trace.points.length > 1);
      const all = this.traces.flatMap((trace) => trace.points);
      if (!all.length) { this.draw(); return; }
      const n = all.length;
      this.center = [0, 1, 2].map((i) => all.reduce((sum, p) => sum + p[i], 0) / n);
      this.span = Math.max(...all.map((p) => Math.hypot(p[0] - this.center[0], p[1] - this.center[1], p[2] - this.center[2])), 1);
      this.draw();
      this._loop();
    }

    _bind() {
      let dragging = false, px = 0, py = 0;
      const el = this.container;
      el.addEventListener("pointerdown", (event) => {
        dragging = true; px = event.clientX; py = event.clientY; this.spin = false;
        el.setPointerCapture(event.pointerId);
      });
      el.addEventListener("pointermove", (event) => {
        if (!dragging) return;
        this.ry += (event.clientX - px) * 0.01; this.rx += (event.clientY - py) * 0.01;
        px = event.clientX; py = event.clientY; this.draw();
      });
      el.addEventListener("pointerup", () => { dragging = false; });
      el.addEventListener("wheel", (event) => {
        event.preventDefault();
        this.zoom = Math.min(4, Math.max(0.4, this.zoom * (event.deltaY > 0 ? 0.92 : 1.08)));
        this.draw();
      }, { passive: false });
      el.addEventListener("dblclick", () => { this.rx = -0.5; this.ry = 0.6; this.zoom = 1; this.draw(); });
    }

    _loop() {
      if (this._raf) return;
      const step = () => {
        this._raf = null;
        if (!this.spin || !this.container.isConnected) return;
        this.ry += 0.004; this.draw();
        this._raf = requestAnimationFrame(step);
      };
      this._raf = requestAnimationFrame(step);
    }

    _project(p, w, h, scale) {
      const [cx, cy, cz] = this.center;
      const x = p[0] - cx, y = p[1] - cy, z = p[2] - cz;
      const cosY = Math.cos(this.ry), sinY = Math.sin(this.ry), cosX = Math.cos(this.rx), sinX = Math.sin(this.rx);
      const x1 = x * cosY + z * sinY, z1 = -x * sinY + z * cosY;
      const y1 = y * cosX - z1 * sinX, z2 = y * sinX + z1 * cosX;
      return { x: w / 2 + x1 * scale, y: h / 2 - y1 * scale, z: z2 };
    }

    draw() {
      const ratio = window.devicePixelRatio || 1;
      const w = this.container.clientWidth, h = this.container.clientHeight;
      if (!w || !h) return;
      if (this.canvas.width !== Math.round(w * ratio)) { this.canvas.width = Math.round(w * ratio); this.canvas.height = Math.round(h * ratio); }
      const ctx = this.ctx;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, w, h);
      if (!this.traces.length) return;
      const scale = (Math.min(w, h) * 0.42 / this.span) * this.zoom;
      const segments = [];
      for (const trace of this.traces) {
        const projected = trace.points.map((p) => this._project(p, w, h, scale));
        for (let i = 0; i < projected.length - 1; i++) {
          const a = projected[i], b = projected[i + 1];
          // skip chain breaks (> 9 Å between consecutive residues)
          const gap = Math.hypot(...[0, 1, 2].map((k) => trace.points[i][k] - trace.points[i + 1][k]));
          if (gap > 9) continue;
          segments.push({ a, b, z: (a.z + b.z) / 2, trace });
        }
      }
      segments.sort((s, t) => s.z - t.z);
      ctx.lineCap = "round";
      for (const seg of segments) {
        const depth = Math.max(0, Math.min(1, (seg.z / this.span + 1) / 2));
        ctx.globalAlpha = (seg.trace.alpha || 1) * (0.35 + 0.65 * depth);
        ctx.strokeStyle = seg.trace.color;
        ctx.lineWidth = (seg.trace.width || 3) * (0.7 + 0.6 * depth);
        ctx.beginPath(); ctx.moveTo(seg.a.x, seg.a.y); ctx.lineTo(seg.b.x, seg.b.y); ctx.stroke();
      }
      ctx.globalAlpha = 1;
    }

    destroy() { this.spin = false; this._observer.disconnect(); }
  }

  window.RNAViewer = { StructureViewer, parseTrace, cssVar };
})();
