/* Live agent graph: five nodes, edges between them, and a "packet" that travels
   from sender to recipient each time one agent hands a message to another. */
(function () {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const R = 19;
  const LAYOUT = {
    coordinator: { x: 180, y: 56, label: "above" },
    literature: { x: 62, y: 134 },
    features: { x: 298, y: 134 },
    experiment: { x: 112, y: 214 },
    evaluation: { x: 248, y: 214 },
  };
  const LABELS = {
    coordinator: "Coordinator", literature: "Literature", features: "Features",
    experiment: "Experiment", evaluation: "Evaluation",
  };
  const GLYPHS = {
    coordinator: "M12 9.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5M12 4.5v5M5.6 16.5l4.3-2.4M18.4 16.5l-4.3-2.4",
    literature: "M5 6h4.5a2.5 2.5 0 0 1 2.5 2.5V19a2 2 0 0 0-2-2H5zM19 6h-4.5A2.5 2.5 0 0 0 12 8.5V19a2 2 0 0 1 2-2h5z",
    features: "M10.5 5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11M14.6 14.6L19 19",
    experiment: "M9.5 4.5h5M10.5 4.5v5L6.2 17.8A1.5 1.5 0 0 0 7.5 20h9a1.5 1.5 0 0 0 1.3-2.2L13.5 9.5v-5M8 15.5h8",
    evaluation: "M12 4.5a7.5 7.5 0 1 0 0 15a7.5 7.5 0 1 0 0-15M8.8 12.2l2.2 2.2l4.3-4.6",
  };
  const BASE_EDGES = [
    ["coordinator", "literature"], ["coordinator", "features"],
    ["literature", "experiment"], ["features", "experiment"], ["features", "evaluation"],
    ["experiment", "evaluation"], ["evaluation", "coordinator"],
  ];

  function el(name, attrs, parent) {
    const node = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
    if (parent) parent.appendChild(node);
    return node;
  }

  function pairKey(a, b) { return [a, b].sort().join("~"); }

  class AgentGraph {
    constructor(svg) {
      this.svg = svg;
      this.reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      svg.setAttribute("viewBox", "0 0 360 268");
      this.edgeLayer = el("g", {}, svg);
      this.packetLayer = el("g", {}, svg);
      this.nodeLayer = el("g", {}, svg);
      this.edges = new Map();
      this.nodes = {};
      for (const [a, b] of BASE_EDGES) this._edge(a, b);
      for (const [agent, pos] of Object.entries(LAYOUT)) this._node(agent, pos);
    }

    _edge(a, b) {
      const key = pairKey(a, b);
      if (this.edges.has(key)) return this.edges.get(key);
      const [p, q] = key.split("~").map((name) => LAYOUT[name]);
      const dx = q.x - p.x, dy = q.y - p.y, len = Math.hypot(dx, dy);
      const ux = dx / len, uy = dy / len;
      const start = { x: p.x + ux * (R + 4), y: p.y + uy * (R + 4) };
      const end = { x: q.x - ux * (R + 4), y: q.y - uy * (R + 4) };
      const bend = 14;
      const control = { x: (start.x + end.x) / 2 - uy * bend, y: (start.y + end.y) / 2 + ux * bend };
      const path = el("path", {
        class: "edge",
        d: `M${start.x.toFixed(1)} ${start.y.toFixed(1)} Q${control.x.toFixed(1)} ${control.y.toFixed(1)} ${end.x.toFixed(1)} ${end.y.toFixed(1)}`,
      }, this.edgeLayer);
      const edge = { path, from: key.split("~")[0] };
      this.edges.set(key, edge);
      return edge;
    }

    _node(agent, pos) {
      const g = el("g", { class: "node idle", style: `--c: var(--c-${agent})` }, this.nodeLayer);
      el("circle", { class: "halo", cx: pos.x, cy: pos.y, r: R }, g);
      el("circle", { class: "node-ring", cx: pos.x, cy: pos.y, r: R }, g);
      el("path", { class: "glyph", d: GLYPHS[agent], transform: `translate(${pos.x - 12} ${pos.y - 12})` }, g);
      const above = pos.label === "above";
      const label = el("text", {
        class: "node-label", x: pos.x, y: above ? pos.y - R - 20 : pos.y + R + 15,
      }, g);
      label.textContent = LABELS[agent];
      const note = el("text", {
        class: "node-note", x: pos.x, y: above ? pos.y - R - 7 : pos.y + R + 28,
      }, g);
      const title = el("title", {}, g);
      title.textContent = LABELS[agent];
      this.nodes[agent] = { g, note, title };
    }

    reset() {
      for (const agent of Object.keys(this.nodes)) this.setState(agent, "idle", "");
      for (const edge of this.edges.values()) { edge.path.classList.remove("hot"); edge.path.style.stroke = ""; }
      this.packetLayer.replaceChildren();
    }

    setState(agent, state, note) {
      const node = this.nodes[agent];
      if (!node) return;
      node.g.setAttribute("class", `node ${state}`);
      const text = (note || "").length > 30 ? note.slice(0, 29) + "…" : (note || "");
      node.note.textContent = text;
      node.title.textContent = `${LABELS[agent]}: ${state}${note ? " · " + note : ""}`;
    }

    packet(from, to, kind, duration) {
      if (!LAYOUT[from] || !LAYOUT[to] || from === to) return Promise.resolve();
      const edge = this._edge(from, to);
      const forward = edge.from === from;
      const color = kind === "feedback" ? "var(--warn)" : `var(--c-${from})`;
      edge.path.classList.add("hot");
      edge.path.style.stroke = color;
      const done = () => {
        edge.path.classList.remove("hot");
        edge.path.style.stroke = "";
      };
      if (this.reduced || !duration) {
        return new Promise((resolve) => setTimeout(() => { done(); resolve(); }, this.reduced ? 250 : 0));
      }
      const total = edge.path.getTotalLength();
      const dot = el("circle", { class: "packet", r: kind === "feedback" ? 6 : 5, fill: color }, this.packetLayer);
      return new Promise((resolve) => {
        const started = performance.now();
        const frame = (now) => {
          const t = Math.min(1, (now - started) / duration);
          const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
          const point = edge.path.getPointAtLength(total * (forward ? eased : 1 - eased));
          dot.setAttribute("cx", point.x);
          dot.setAttribute("cy", point.y);
          if (t < 1) requestAnimationFrame(frame);
          else { dot.remove(); done(); resolve(); }
        };
        requestAnimationFrame(frame);
      });
    }
  }

  window.AgentGraph = AgentGraph;
  window.AGENT_LABELS = LABELS;
})();
