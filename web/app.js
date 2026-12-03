/* RNA-Agent web app: chat, live agent activity, results. No framework. */
(function () {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const esc = window.Markdown.escapeHtml;
  const AGENT_ORDER = ["coordinator", "literature", "features", "experiment", "evaluation"];
  const LABELS = window.AGENT_LABELS;
  const CONDITION = { baseline: "Sequence only", msa: "With MSA" };
  const wide = () => window.matchMedia("(min-width: 1181px)").matches;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  const clientId = (() => {
    let id = localStorage.getItem("rna-agent-client");
    if (!id) {
      id = (crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join(""));
      localStorage.setItem("rna-agent-client", id);
    }
    return id;
  })();

  const STARTERS = [
    { text: "Run the agents on 9CFN, a 59-nt RNA with no known template", hint: "Full pipeline" },
    { text: "Benchmark 8HZL and verify every reported score", hint: "Evaluation pushes back" },
    { text: "Is this sequence template-sparse? GGGAAACUCCCAGGAUUCGAUCCUGGGAGUUUCCC", hint: "Your own sequence" },
    { text: "What does the literature say about NuFold and RhoFold+?", hint: "Papers" },
    { text: "9CFN pe agents chalao aur result Roman Urdu mein samjhao", hint: "Roman Urdu" },
  ];

  const state = {
    conversationId: null,
    running: false,
    status: null,
    shownEvents: [],
    player: null,
  };

  const dom = {
    thread: $("#thread"), empty: $("#empty"), starters: $("#starters"),
    input: $("#composer-input"), send: $("#send"), composer: $("#composer"),
    title: $("#chat-title"), history: $("#history"),
    activity: $("#activity"), toggle: $("#toggle-activity"), liveDot: $("#live-dot"),
    sub: $("#activity-sub"), log: $("#log"), showSteps: $("#show-steps"),
    replay: $("#replay"), skip: $("#skip"),
    sidebar: $("#sidebar"), scrim: $("#scrim"),
  };
  const graph = new window.AgentGraph($("#graph"));

  // ------------------------------------------------------------------ api
  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: { "X-Client-Id": clientId, "Content-Type": "application/json", ...(options.headers || {}) },
    });
    if (!response.ok) {
      let detail = response.statusText;
      try { detail = (await response.json()).detail || detail; } catch (_) { /* ignore */ }
      throw new Error(detail);
    }
    return response.status === 204 ? null : response.json();
  }

  // --------------------------------------------------------------- panel
  const panel = {
    open(force) {
      const show = force === undefined ? dom.activity.hidden : force;
      dom.activity.hidden = !show;
      dom.toggle.setAttribute("aria-expanded", String(show));
    },
    reset() {
      graph.reset();
      dom.log.replaceChildren();
      dom.sub.textContent = "Agents are idle";
    },
    empty(text) {
      const li = document.createElement("li");
      li.className = "log-empty";
      li.textContent = text;
      dom.log.appendChild(li);
    },
    async apply(event, animate) {
      if (event.type === "agent") {
        graph.setState(event.agent, event.state, event.note);
        if (event.state === "working" || event.state === "waiting") {
          dom.sub.textContent = `${LABELS[event.agent]}: ${event.note || event.state}`;
        }
        if (animate) await sleep(70);
      } else if (event.type === "tool") {
        const li = document.createElement("li");
        li.className = "step" + (event.ok === false ? " fail" : "");
        li.style.setProperty("--c", `var(--c-${event.agent})`);
        li.innerHTML = `<b>${esc(LABELS[event.agent] || event.agent)}</b> · ${esc(event.tool)} — ${esc(event.detail || "")}`;
        dom.log.appendChild(li);
        if (animate && dom.showSteps.checked) li.scrollIntoView({ block: "nearest" });
        if (animate) await sleep(dom.showSteps.checked ? 150 : 40);
      } else if (event.type === "message") {
        const li = document.createElement("li");
        li.style.setProperty("--c", `var(--c-${event.sender})`);
        li.style.setProperty("--c-from", `var(--c-${event.sender})`);
        li.style.setProperty("--c-to", `var(--c-${event.recipient})`);
        const data = event.data && Object.keys(event.data).length
          ? `<details><summary>What was passed</summary><pre>${esc(JSON.stringify(event.data, null, 2))}</pre></details>` : "";
        li.innerHTML = `
          <div class="log-route"><b>${esc(LABELS[event.sender] || event.sender)}</b>
            <svg viewBox="0 0 24 24" aria-label="to"><path d="M5 12h14M13 6l6 6-6 6"/></svg>
            <b>${esc(LABELS[event.recipient] || event.recipient)}</b>
            <span class="kind ${esc(event.kind)}">${esc(event.kind)}</span>
            <span class="log-time">${(event.t / 1000).toFixed(1)} s</span></div>
          <div class="log-title">${esc(event.title)}</div>
          ${event.body ? `<div class="log-body">${esc(event.body)}</div>` : ""}
          ${data}`;
        dom.log.appendChild(li);
        if (animate) li.scrollIntoView({ block: "nearest", behavior: "smooth" });
        dom.sub.textContent = `${LABELS[event.sender]} → ${LABELS[event.recipient]}: ${event.title}`;
        await graph.packet(event.sender, event.recipient, event.kind, animate ? 640 : 0);
      }
    },
    async show(events, animate) {
      state.shownEvents = events || [];
      panel.reset();
      dom.replay.hidden = true;
      if (!state.shownEvents.length) { panel.empty("No agent activity recorded for this answer."); return; }
      for (const event of state.shownEvents) await panel.apply(event, animate);
      const messages = state.shownEvents.filter((e) => e.type === "message").length;
      const last = state.shownEvents[state.shownEvents.length - 1];
      dom.sub.textContent = `${messages} messages in ${(last.t / 1000).toFixed(1)} s`;
      dom.replay.hidden = false;
    },
  };

  dom.toggle.addEventListener("click", () => panel.open());
  $("#close-activity").addEventListener("click", () => panel.open(false));
  dom.showSteps.addEventListener("change", () => dom.log.classList.toggle("show-steps", dom.showSteps.checked));
  dom.replay.addEventListener("click", async () => {
    if (state.running) return;
    dom.replay.hidden = true;
    await panel.show(state.shownEvents, true);
  });
  dom.skip.addEventListener("click", () => { if (state.player) state.player.animate = false; });

  // ------------------------------------------------------------- thread
  function hideEmpty() { dom.empty.hidden = true; }

  function formatUserText(text) {
    return esc(text).replace(/[ACGU]{20,}/g, (seq) =>
      `<span class="seq seq-chip" title="${seq.length} nt">${seq.length > 64 ? seq.slice(0, 60) + "…" : seq}</span>`);
  }

  function addUser(text) {
    const article = document.createElement("article");
    article.className = "msg user";
    article.innerHTML = `<div class="bubble">${formatUserText(text)}</div>`;
    dom.thread.appendChild(article);
    article.scrollIntoView({ block: "end" });
  }

  function addAssistant() {
    const node = $("#tpl-assistant").content.firstElementChild.cloneNode(true);
    dom.thread.appendChild(node);
    const view = {
      root: node, run: $(".run", node), dots: $(".run-dots", node), runText: $(".run-text", node),
      answer: $(".answer", node), extras: $(".extras", node), events: [],
    };
    view.dots.innerHTML = AGENT_ORDER.map((agent) =>
      `<span class="run-dot" data-agent="${agent}" style="--c: var(--c-${agent})" title="${LABELS[agent]}"></span>`).join("");
    view.runText.addEventListener("click", () => {
      panel.open(true);
      if (!state.running || state.player?.view !== view) panel.show(view.events, false);
    });
    return view;
  }

  function setDot(view, agent, value) {
    const dot = view.dots.querySelector(`[data-agent="${agent}"]`);
    if (dot) dot.className = `run-dot ${value}`;
  }

  function runSummary(view, events) {
    const messages = events.filter((e) => e.type === "message").length;
    const agents = new Set(events.filter((e) => e.type === "agent").map((e) => e.agent));
    const last = events[events.length - 1];
    const seconds = last ? (last.t / 1000).toFixed(1) : "0";
    view.runText.innerHTML = `<b>${agents.size} agent${agents.size === 1 ? "" : "s"}</b> · ${messages} message${messages === 1 ? "" : "s"} · ${seconds} s — view activity`;
  }

  function renderStaticRun(view, events) {
    view.events = events || [];
    if (!view.events.length) return;
    view.run.hidden = false;
    const final = {};
    for (const event of view.events) if (event.type === "agent") final[event.agent] = event.state;
    for (const [agent, value] of Object.entries(final)) setDot(view, agent, value === "error" ? "error" : "done");
    runSummary(view, view.events);
  }

  // Sequential event player: paces the stream so each handoff is visible.
  class Player {
    constructor(view, animate) {
      this.view = view; this.animate = animate; this.queue = []; this.busy = false; this.waiters = [];
    }
    push(event) { this.queue.push(event); if (!this.busy) this._run(); }
    async _run() {
      this.busy = true;
      while (this.queue.length) {
        const event = this.queue.shift();
        try { await this.handle(event); } catch (error) { console.error(error); }
      }
      this.busy = false;
      this.waiters.splice(0).forEach((resolve) => resolve());
    }
    drain() { return this.busy || this.queue.length ? new Promise((r) => this.waiters.push(r)) : Promise.resolve(); }
    async handle(event) {
      const view = this.view;
      switch (event.type) {
        case "conversation":
          state.conversationId = event.id;
          setTitle(event.title);
          history.replaceState(null, "", `#/c/${event.id}`);
          break;
        case "route":
          view.run.hidden = false;
          view.runText.textContent = event.route === "pipeline" ? "Coordinator is planning the run…" : "Coordinator is reading the question…";
          if (event.route === "pipeline" && wide()) panel.open(true);
          break;
        case "agent":
          view.events.push(event);
          setDot(view, event.agent, event.state);
          if (event.state === "working") view.runText.innerHTML = `<b>${esc(LABELS[event.agent])}</b> · ${esc(event.note || "working")}`;
          await panel.apply(event, this.animate);
          break;
        case "tool":
          view.events.push(event);
          await panel.apply(event, this.animate);
          break;
        case "message":
          view.events.push(event);
          view.runText.innerHTML = `<b>${esc(LABELS[event.sender])} → ${esc(LABELS[event.recipient])}</b> · ${esc(event.title)}`;
          await panel.apply(event, this.animate);
          break;
        case "final":
          state.shownEvents = view.events;
          for (const agent of AGENT_ORDER) {
            const dot = view.dots.querySelector(`[data-agent="${agent}"]`);
            if (dot && dot.className !== "run-dot") setDot(view, agent, "done");
          }
          runSummary(view, view.events);
          renderAnswer(view, event.answer, event);
          dom.sub.textContent = `Finished · ${view.events.filter((e) => e.type === "message").length} messages`;
          dom.replay.hidden = false;
          break;
        case "error":
          view.answer.className = "answer error";
          view.answer.textContent = event.message;
          break;
        default:
          break;
      }
    }
  }

  // ------------------------------------------------------------ results
  function renderAnswer(view, answer, payload) {
    view.answer.className = "answer";
    view.answer.innerHTML = window.Markdown.render(answer || "");
    view.extras.replaceChildren();
    const warnings = (payload.warnings || []).filter(Boolean);
    if (warnings.length) {
      const ul = document.createElement("ul");
      ul.className = "notes";
      ul.innerHTML = warnings.map((w) => `<li>${esc(w)}</li>`).join("");
      view.answer.appendChild(ul);
    }
    const result = payload.result;
    if (result && result.mode === "benchmark") renderBenchmark(view.extras, result);
    else if (result && result.mode === "explore") renderExplore(view.extras, result);
    renderSources(view.extras, payload.sources || []);
  }

  function templateText(template) {
    if (!template) return ["Not assessed", ""];
    const usable = template.usable !== undefined ? `${template.usable} of ${template.hits} PDB hits usable` : (template.detail || template.source || "");
    const map = { "no template": "None usable", "template-sparse": "Sparse", "template available": "Close template exists" };
    return [map[template.class] || template.class || "Unknown", template.best_pdb ? `best: ${template.best_pdb} at ${Math.round(template.best_identity * 100)}%` : usable];
  }

  function fact(label, value, small) {
    return `<div class="fact"><dt>${esc(label)}</dt><dd>${esc(value)}${small ? `<small>${esc(small)}</small>` : ""}</dd></div>`;
  }

  function block(title, note) {
    const section = document.createElement("section");
    section.className = "block";
    section.innerHTML = `<header class="block-head"><h3>${esc(title)}</h3>${note ? `<span>${esc(note)}</span>` : ""}</header>`;
    return section;
  }

  function tmCell(cell, threshold) {
    if (!cell) return `<td class="muted">—</td>`;
    if (cell.status !== "verified") {
      return `<td><span class="tag bad" title="${esc(cell.reason || "Failed verification")}">Rejected</span></td>`;
    }
    const value = cell.tm_score || 0;
    return `<td><div class="tm"><span>${value.toFixed(3)}</span><span class="tm-bar" aria-hidden="true"><i style="width:${Math.min(100, value * 100)}%"></i><b style="left:${threshold * 100}%"></b></span></div></td>`;
  }

  function renderBenchmark(root, result) {
    const target = result.target;
    const [templateValue, templateSmall] = templateText(result.template);
    const facts = block("What the agents established");
    const best = result.best;
    facts.insertAdjacentHTML("beforeend", `<dl class="facts">
      ${fact("Target", `${target.pdb_id} chain ${target.chain}`, `${target.sequence ? target.sequence.length : target.length} nt · released ${target.release_date}`)}
      ${fact("Templates before release", templateValue, templateSmall)}
      ${fact("Alignment (MSA)", result.msa ? `${result.msa.supplied_rows} sequences` : "None", result.msa ? `Neff80 ${result.msa.neff80}` : "")}
      ${fact("Best verified model", best ? best.model : "None", best ? `TM ${best.tm_score.toFixed(3)} · ${CONDITION[best.condition].toLowerCase()}` : "")}
    </dl>`);
    root.appendChild(facts);

    const threshold = result.threshold || 0.45;
    const table = block("Model comparison", "scored live by the Evaluation agent");
    const rows = (result.comparison || []).map((row) => {
      const base = row.baseline, msa = row.msa;
      const bothOk = base && msa && base.status === "verified" && msa.status === "verified";
      const delta = bothOk ? msa.tm_score - base.tm_score : null;
      const bestCell = best && best.model === row.model ? (best.condition === "msa" ? msa : base) : [base, msa].filter((c) => c && c.status === "verified").sort((a, b) => b.tm_score - a.tm_score)[0];
      const rmsd = bestCell ? `${bestCell.rmsd.toFixed(2)} Å` : "—";
      const gpu = base && base.runtime_seconds ? `${Math.round(base.runtime_seconds)} s` : "—";
      const vram = base && base.peak_vram_mib ? `${(base.peak_vram_mib / 1024).toFixed(1)} GB` : "—";
      return `<tr class="${best && best.model === row.model ? "best" : ""}">
        <td>${esc(row.model)}</td>${tmCell(base, threshold)}${tmCell(msa, threshold)}
        <td>${delta === null ? '<span class="muted">—</span>' : `<span class="delta ${delta >= 0 ? "up" : "down"}">${delta >= 0 ? "+" : ""}${delta.toFixed(3)}</span>`}</td>
        <td>${rmsd}</td><td>${gpu}</td><td>${vram}</td></tr>`;
    }).join("");
    table.insertAdjacentHTML("beforeend", `<div class="table-wrap"><table class="cmp">
      <thead><tr><th>Model</th><th>TM-score · seq only</th><th>TM-score · with MSA</th><th>Δ TM</th><th>Best RMSD</th><th>GPU time</th><th>VRAM</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
      <p class="cmp-foot">TM-score runs from 0 to 1; above ${threshold} (the tick) the predicted fold matches the solved one. RMSD is in ångströms, lower is better. ${result.rejected && result.rejected.length ? `${result.rejected.length} result(s) failed verification and are excluded. Hover “Rejected” for the reason.` : "Every reported score was verified."}</p>`);
    root.appendChild(table);

    renderViewer(root, result);
  }

  function renderViewer(root, result) {
    const section = block("Prediction vs. solved structure", "drag to rotate, scroll to zoom");
    section.insertAdjacentHTML("beforeend", `<div class="viewer"><div class="viewer-canvas">
        <div class="viewer-legend"><span><i style="background:var(--muted)"></i>Solved (${esc(result.target.pdb_id)})</span><span class="pred-label"><i style="background:var(--accent)"></i>Prediction</span></div>
        <div class="viewer-hint">double-click to reset</div></div><div class="chips" role="group" aria-label="Choose prediction"></div></div>`);
    root.appendChild(section);
    const canvasHost = $(".viewer-canvas", section);
    const chips = $(".chips", section);
    const viewer = new window.RNAViewer.StructureViewer(canvasHost);
    const options = [];
    for (const row of result.comparison || []) {
      for (const condition of ["baseline", "msa"]) {
        const cell = row[condition];
        if (cell) options.push({ model: row.model, condition, cell });
      }
    }
    let native = null;
    const cache = new Map();
    const fetchText = (url) => fetch(url).then((r) => { if (!r.ok) throw new Error(r.statusText); return r.text(); });
    async function choose(option, button) {
      chips.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", "false"));
      button.setAttribute("aria-pressed", "true");
      $(".pred-label", section).lastChild.textContent = `${option.model}, ${CONDITION[option.condition].toLowerCase()}`;
      try {
        native = native || window.RNAViewer.parseTrace(await fetchText(result.native_url));
        if (!cache.has(option.cell.structure_url)) cache.set(option.cell.structure_url, window.RNAViewer.parseTrace(await fetchText(option.cell.structure_url)));
        const muted = window.RNAViewer.cssVar("--muted", "#888");
        const accent = window.RNAViewer.cssVar("--accent", "#1f5c4a");
        viewer.set([
          { points: native, color: muted, width: 3.2, alpha: 0.9 },
          { points: cache.get(option.cell.structure_url), color: accent, width: 3.2 },
        ]);
      } catch (error) {
        canvasHost.insertAdjacentHTML("beforeend", `<p class="muted" style="padding:40px 14px">Structure files could not be loaded.</p>`);
      }
    }
    const bestKey = result.best ? `${result.best.model}|${result.best.condition}` : null;
    let first = null;
    for (const option of options) {
      const button = document.createElement("button");
      button.type = "button"; button.className = "chip";
      button.textContent = `${option.model} · ${option.condition === "msa" ? "MSA" : "seq"}`;
      button.setAttribute("aria-pressed", "false");
      if (option.cell.status !== "verified") { button.disabled = true; button.title = option.cell.reason || "Rejected"; }
      button.addEventListener("click", () => choose(option, button));
      chips.appendChild(button);
      if (!first && `${option.model}|${option.condition}` === bestKey) first = [option, button];
    }
    if (!first && options.length) first = [options[0], chips.firstElementChild];
    if (first) choose(...first);
  }

  function renderExplore(root, result) {
    const [templateValue, templateSmall] = templateText(result.template);
    const facts = block("What the agents established");
    facts.insertAdjacentHTML("beforeend", `<dl class="facts">
      ${fact("Sequence", `${result.sequence_length} nt`, result.gc != null ? `GC ${Math.round(result.gc * 100)}%` : "")}
      ${fact("Templates in PDB", templateValue, templateSmall)}
      ${fact("Alignment (MSA)", "None on file", "sequence-only run")}
      ${fact("Reference structure", "None", "accuracy can't be measured")}
    </dl>`);
    root.appendChild(facts);
    const priors = result.priors || [];
    const plan = Object.fromEntries((result.plan || []).map((p) => [p.model, p]));
    if (priors.length) {
      const table = block("Suggested run plan", "from earlier GPU runs on template-sparse RNA");
      table.insertAdjacentHTML("beforeend", `<div class="table-wrap"><table class="cmp">
        <thead><tr><th>Model</th><th>Mean TM-score on benchmark</th><th>Est. GPU time</th><th>Peak VRAM seen</th></tr></thead>
        <tbody>${priors.map((p, i) => `<tr class="${i === 0 ? "best" : ""}"><td>${esc(p.model)}</td><td>${p.mean_tm.toFixed(3)}</td>
          <td>${plan[p.model] ? `~${plan[p.model].est_runtime_seconds} s` : "—"}</td>
          <td>${plan[p.model] ? `${(plan[p.model].peak_vram_mib_seen / 1024).toFixed(1)} GB` : "—"}</td></tr>`).join("")}</tbody></table></div>
        <p class="cmp-foot">No GPU is attached to this server, so new structures are not generated here. The ranking is an expectation, not a measurement.</p>`);
      root.appendChild(table);
    }
  }

  function renderSources(root, sources) {
    if (!sources.length) return;
    const details = document.createElement("details");
    details.className = "block sources";
    details.innerHTML = `<summary>Sources · ${sources.length}</summary><ol>${sources.map((s) => {
      const label = esc(s.title) + (s.year ? ` (${s.year})` : "");
      const href = s.url && /^https?:\/\//.test(s.url) ? s.url : null;
      return `<li>${href ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${label}</a>` : label} <span>· ${esc(s.provider || "")}</span></li>`;
    }).join("")}</ol>`;
    root.appendChild(details);
  }

  // ------------------------------------------------------------- send
  async function send(text) {
    const message = text.trim();
    if (!message || state.running) return;
    state.running = true;
    hideEmpty();
    addUser(message);
    const view = addAssistant();
    view.answer.innerHTML = `<span class="typing" aria-label="Working"><i></i><i></i><i></i></span>`;
    view.root.scrollIntoView({ block: "end" });
    dom.input.value = ""; autosize(); updateSend();
    dom.liveDot.classList.add("on");
    dom.skip.hidden = false; dom.replay.hidden = true;
    panel.reset();
    const player = new Player(view, true);
    state.player = player;
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "X-Client-Id": clientId, "Content-Type": "application/json" },
        body: JSON.stringify({ message, conversation_id: state.conversationId }),
      });
      if (!response.ok || !response.body) throw new Error(`Request failed (${response.status})`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let index;
        while ((index = buffer.indexOf("\n\n")) >= 0) {
          const chunk = buffer.slice(0, index);
          buffer = buffer.slice(index + 2);
          const line = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (line) player.push(JSON.parse(line.slice(6)));
        }
      }
      await player.drain();
    } catch (error) {
      view.answer.className = "answer error";
      view.answer.textContent = "The agents could not be reached. Check your connection and try again.";
      console.error(error);
    } finally {
      state.running = false;
      state.player = null;
      dom.liveDot.classList.remove("on");
      dom.skip.hidden = true;
      updateSend();
      loadHistory();
    }
  }

  // ------------------------------------------------------- conversations
  function setTitle(title) {
    dom.title.textContent = title || "New chat";
    document.title = title ? `${title} · RNA-Agent` : "RNA-Agent";
  }

  function clearThread() {
    dom.thread.querySelectorAll(".msg").forEach((node) => node.remove());
  }

  function newChat() {
    if (state.running) return;
    state.conversationId = null;
    clearThread();
    dom.empty.hidden = false;
    setTitle("");
    panel.reset();
    dom.replay.hidden = true;
    history.replaceState(null, "", location.pathname);
    markActive();
    closeSidebar();
    dom.input.focus();
  }

  async function openConversation(id) {
    if (state.running) return;
    try {
      const data = await api(`/api/conversations/${encodeURIComponent(id)}`);
      state.conversationId = data.id;
      setTitle(data.title);
      clearThread();
      hideEmpty();
      let lastEvents = null;
      for (const message of data.messages) {
        if (message.role === "user") { addUser(message.content); continue; }
        const view = addAssistant();
        renderStaticRun(view, message.payload.events);
        if (message.payload.error) { view.answer.className = "answer error"; view.answer.textContent = message.content; }
        else renderAnswer(view, message.content, message.payload);
        if (view.events.length) lastEvents = view.events;
      }
      history.replaceState(null, "", `#/c/${data.id}`);
      if (lastEvents) await panel.show(lastEvents, false); else panel.reset();
      markActive();
      closeSidebar();
      dom.thread.scrollTop = dom.thread.scrollHeight;
    } catch (error) {
      newChat();
    }
  }

  async function loadHistory() {
    let items = [];
    try { items = await api("/api/conversations"); } catch (_) { /* offline */ }
    dom.history.replaceChildren();
    if (!items.length) {
      dom.history.innerHTML = `<p class="history-empty">Your chats will appear here.</p>`;
      return;
    }
    const heading = document.createElement("h3");
    heading.textContent = "Recent";
    dom.history.appendChild(heading);
    for (const item of items) {
      const row = document.createElement("div");
      row.className = "history-item";
      row.dataset.id = item.id;
      row.innerHTML = `<a href="#/c/${esc(item.id)}">${esc(item.title)}</a>
        <button class="del" aria-label="Delete chat: ${esc(item.title)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12"/></svg></button>`;
      row.querySelector("a").addEventListener("click", (event) => { event.preventDefault(); openConversation(item.id); });
      row.querySelector(".del").addEventListener("click", async () => {
        if (!confirm("Delete this chat? This can't be undone.")) return;
        try { await api(`/api/conversations/${encodeURIComponent(item.id)}`, { method: "DELETE" }); } catch (_) { /* ignore */ }
        if (state.conversationId === item.id) newChat();
        loadHistory();
      });
      dom.history.appendChild(row);
    }
    markActive();
  }

  function markActive() {
    dom.history.querySelectorAll(".history-item").forEach((row) =>
      row.classList.toggle("active", row.dataset.id === state.conversationId));
  }

  // --------------------------------------------------------------- chrome
  function autosize() {
    dom.input.style.height = "auto";
    dom.input.style.height = Math.min(dom.input.scrollHeight, 220) + "px";
  }
  function updateSend() { dom.send.disabled = state.running || !dom.input.value.trim(); }

  dom.input.addEventListener("input", () => { autosize(); updateSend(); });
  dom.input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send(dom.input.value);
    }
  });
  dom.composer.addEventListener("submit", (event) => { event.preventDefault(); send(dom.input.value); });
  $("#new-chat").addEventListener("click", newChat);

  function openSidebar() { dom.sidebar.classList.add("open"); dom.scrim.hidden = false; }
  function closeSidebar() { dom.sidebar.classList.remove("open"); dom.scrim.hidden = true; }
  $("#open-sidebar").addEventListener("click", openSidebar);
  $("#close-sidebar").addEventListener("click", closeSidebar);
  dom.scrim.addEventListener("click", closeSidebar);
  $("#open-about").addEventListener("click", () => $("#about").showModal());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !dom.activity.hidden && !wide()) panel.open(false);
  });

  for (const starter of STARTERS) {
    const li = document.createElement("li");
    li.innerHTML = `<button type="button"><span class="s-text">${formatUserText(starter.text)}</span><span class="s-hint">${esc(starter.hint)}</span></button>`;
    li.querySelector("button").addEventListener("click", () => send(starter.text));
    dom.starters.appendChild(li);
  }

  async function loadStatus() {
    try {
      const status = await api("/api/status");
      state.status = status;
      const llm = $("#sys-llm");
      llm.textContent = status.llm_ready ? status.llm : "Offline summaries";
      llm.title = status.llm;
      llm.className = status.llm_ready ? "ok" : "off";
      $("#sys-db").textContent = status.database;
      $("#sys-db").className = "ok";
    } catch (_) {
      $("#sys-llm").textContent = "Server unreachable";
      $("#sys-llm").className = "off";
    }
  }

  panel.empty("Start a chat to see the agents work. Every message they pass to each other appears here.");
  loadStatus();
  loadHistory().then(() => {
    const match = location.hash.match(/^#\/c\/([\w-]+)/);
    if (match) openConversation(match[1]);
  });
  if (wide()) panel.open(true);
  dom.input.focus();
})();
