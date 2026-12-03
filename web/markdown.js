/* Small, safe Markdown renderer for agent answers.
   Escapes all HTML first, then supports headings, lists, bold/italic, code,
   fenced code blocks, links (http/https only) and paragraphs. */
(function () {
  "use strict";

  function escapeHtml(text) {
    return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function inline(text) {
    const codes = [];
    let out = text.replace(/`([^`]+)`/g, (_, code) => {
      codes.push(code);
      return `\u0000${codes.length - 1}\u0000`;
    });
    out = out
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_]+)__/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>")
      .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>');
    return out.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[Number(i)]}</code>`);
  }

  function render(source) {
    const lines = escapeHtml(String(source || "")).replace(/\r\n/g, "\n").split("\n");
    const html = [];
    let paragraph = [];
    let list = null;
    let fence = null;

    const flushParagraph = () => {
      if (paragraph.length) html.push(`<p>${inline(paragraph.join(" "))}</p>`);
      paragraph = [];
    };
    const flushList = () => {
      if (list) html.push(`<${list.type}>${list.items.map((item) => `<li>${inline(item)}</li>`).join("")}</${list.type}>`);
      list = null;
    };

    for (const raw of lines) {
      const line = raw.replace(/\s+$/, "");
      if (fence !== null) {
        if (/^```/.test(line)) { html.push(`<pre><code>${fence.join("\n")}</code></pre>`); fence = null; }
        else fence.push(raw);
        continue;
      }
      if (/^```/.test(line)) { flushParagraph(); flushList(); fence = []; continue; }
      if (!line.trim()) { flushParagraph(); flushList(); continue; }
      const heading = line.match(/^(#{1,6})\s+(.*)$/);
      if (heading) {
        flushParagraph(); flushList();
        const level = heading[1].length <= 2 ? 3 : 4;
        html.push(`<h${level}>${inline(heading[2])}</h${level}>`);
        continue;
      }
      const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
      const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (bullet || numbered) {
        flushParagraph();
        const type = bullet ? "ul" : "ol";
        if (!list || list.type !== type) { flushList(); list = { type, items: [] }; }
        list.items.push((bullet || numbered)[1]);
        continue;
      }
      if (list && /^\s{2,}\S/.test(raw)) { list.items[list.items.length - 1] += " " + line.trim(); continue; }
      flushList();
      // A bold-only line acts like a small heading.
      const boldHeading = line.match(/^\*\*([^*]+)\*\*:?$/);
      if (boldHeading) { flushParagraph(); html.push(`<h4>${inline(boldHeading[1])}</h4>`); continue; }
      paragraph.push(line.trim());
    }
    if (fence !== null) html.push(`<pre><code>${fence.join("\n")}</code></pre>`);
    flushParagraph();
    flushList();
    return html.join("");
  }

  window.Markdown = { render, escapeHtml };
})();
