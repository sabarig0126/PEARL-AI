(() => {
  "use strict";
  const host = document.getElementById("sharedMessages");
  const payload = document.getElementById("sharedConversationData");
  if (!host || !payload) return;
  let messages = [];
  try { messages = JSON.parse(payload.textContent || "[]"); } catch (error) { console.error("Shared conversation data is invalid", error); }

  function inline(parent, value) {
    const text = String(value || "");
    const pattern = /(\*\*[^*]+\*\*|__[^_]+__|~~[^~]+~~|`[^`]+`|\*[^*\n]+\*)/g;
    let cursor = 0, match;
    while ((match = pattern.exec(text))) {
      parent.append(document.createTextNode(text.slice(cursor, match.index)));
      const token = match[0]; let el;
      if (token.startsWith("**") || token.startsWith("__")) el = document.createElement("strong");
      else if (token.startsWith("~~")) el = document.createElement("del");
      else if (token.startsWith("`")) el = document.createElement("code");
      else el = document.createElement("em");
      el.textContent = token.slice(token.startsWith("**") || token.startsWith("__") || token.startsWith("~~") ? 2 : 1, token.startsWith("**") || token.startsWith("__") || token.startsWith("~~") ? -2 : -1);
      parent.append(el); cursor = pattern.lastIndex;
    }
    parent.append(document.createTextNode(text.slice(cursor)));
  }
  function markdown(target, source) {
    const lines = String(source || "").replace(/\r\n?/g, "\n").split("\n");
    let i = 0, para = [], list = null, listKind = null;
    const flushP = () => { if (!para.length) return; const p = document.createElement("p"); inline(p, para.join("\n")); target.append(p); para = []; };
    const flushL = () => { if (list) target.append(list); list = null; listKind = null; };
    const cells = row => row.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map(x => x.replace(/\\\|/g, "|").trim());
    const tableAt = n => n + 1 < lines.length && lines[n].includes("|") && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[n + 1]);
    while (i < lines.length) {
      const raw = lines[i], t = raw.trim();
      if (/^```|^~~~/.test(t)) {
        flushP(); flushL(); const fence = t.slice(0, 3), lang = t.slice(3).trim(), code = []; i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence)) code.push(lines[i++]); if (i < lines.length) i++;
        const wrap = document.createElement("div"); wrap.className = "code-block";
        const head = document.createElement("div"); head.className = "code-header";
        const label = document.createElement("span"); label.textContent = lang || "Code";
        const copy = document.createElement("button"); copy.type = "button"; copy.className = "copy-code-button"; copy.textContent = "Copy";
        const pre = document.createElement("pre"), c = document.createElement("code"); c.textContent = code.join("\n"); if (lang) c.className = "language-" + lang.replace(/[^a-z0-9_-]/gi, ""); pre.append(c);
        copy.addEventListener("click", async () => { try { await navigator.clipboard.writeText(c.textContent); copy.textContent = "Copied"; } catch { copy.textContent = "Copy unavailable"; } });
        head.append(label, copy); wrap.append(head, pre); target.append(wrap); continue;
      }
      if (!t) { flushP(); flushL(); i++; continue; }
      if (tableAt(i)) {
        flushP(); flushL(); const heads = cells(lines[i]); i += 2; const table = document.createElement("table"); table.className = "markdown-table";
        const thead = document.createElement("thead"), hr = document.createElement("tr"); heads.forEach(v => { const th = document.createElement("th"); inline(th, v); hr.append(th); }); thead.append(hr); table.append(thead);
        const body = document.createElement("tbody"); while (i < lines.length && lines[i].includes("|") && lines[i].trim()) { const tr = document.createElement("tr"); cells(lines[i++]).forEach(v => { const td = document.createElement("td"); inline(td, v); tr.append(td); }); body.append(tr); } table.append(body); target.append(table); continue;
      }
      const heading = t.match(/^(#{1,6})\s+(.+)$/), quote = t.match(/^>\s?(.*)$/), ul = t.match(/^[-*+]\s+(.+)$/), ol = t.match(/^\d+[.)]\s+(.+)$/);
      if (heading) { flushP(); flushL(); const h = document.createElement("h" + Math.min(4, heading[1].length + 1)); inline(h, heading[2]); target.append(h); i++; continue; }
      if (/^(---+|\*\*\*|___)$/.test(t)) { flushP(); flushL(); target.append(document.createElement("hr")); i++; continue; }
      if (quote) { flushP(); flushL(); const b = document.createElement("blockquote"); inline(b, quote[1]); target.append(b); i++; continue; }
      if (ul || ol) { flushP(); const kind = ul ? "ul" : "ol"; if (!list || listKind !== kind) { flushL(); list = document.createElement(kind); listKind = kind; } const li = document.createElement("li"); inline(li, (ul || ol)[1]); list.append(li); i++; continue; }
      flushL(); para.push(t); i++;
    }
    flushP(); flushL();
  }
  function addImage(grid, src, alt) {
    if (typeof src !== "string" || !src.trim()) return;
    const img = document.createElement("img"); img.src = src; img.alt = alt || "Conversation image"; img.loading = "lazy"; img.addEventListener("click", () => openImage(src, img.alt)); grid.append(img);
  }
  function openImage(src, alt) { const lightbox = document.getElementById("imageLightbox"); const img = lightbox.querySelector("img"); img.src = src; img.alt = alt; lightbox.classList.add("open"); }
  const lightbox = document.getElementById("imageLightbox"); lightbox.addEventListener("click", () => { lightbox.classList.remove("open"); lightbox.querySelector("img").src = ""; });
  document.addEventListener("keydown", e => { if (e.key === "Escape") lightbox.classList.remove("open"); });

  messages.forEach(item => {
    const role = item.role === "user" ? "user" : "assistant";
    const row = document.createElement("article"); row.className = `message shared-message ${role}-message`;
    const bubble = document.createElement("div"); bubble.className = `message-bubble ${role}-bubble`;
    const content = document.createElement("div"); content.className = "message-content";
    if (item.text) { const answer = document.createElement("div"); answer.className = "answer-box"; markdown(answer, item.text); content.append(answer); }
    const images = Array.isArray(item.images) ? item.images : [];
    if (images.length) { const grid = document.createElement("div"); grid.className = "uploaded-image-grid"; images.forEach(src => addImage(grid, src, role === "user" ? "Image uploaded by user" : "Image in assistant response")); content.append(grid); }
    if (item.generatedImage) { const image = document.createElement("img"); image.className = "generated-image"; image.alt = "Image generated by Pearl AI"; image.loading = "lazy"; image.src = item.generatedImage; image.addEventListener("click", () => openImage(image.src, image.alt)); content.append(image); }
    if (item.pdf?.filename) { const note = document.createElement("p"); note.className = "attachment-note"; note.textContent = `PDF attachment: ${item.pdf.filename}`; content.append(note); }
    if (item.imageSource) { const attribution = document.createElement("div"); attribution.className = "provider-attribution"; attribution.textContent = `Source: ${item.imageSource}`; content.append(attribution); }
    else if (item.provider) { const attribution = document.createElement("div"); attribution.className = "provider-attribution"; attribution.textContent = `Created by Pearl with ${String(item.provider).replace(/_/g, " ")}`; content.append(attribution); }
    bubble.append(content);
    if (role === "assistant" && item.text) {
      const actions = document.createElement("div");
      actions.className = "response-actions";
      const listen = document.createElement("button");
      listen.type = "button";
      listen.className = "response-action response-action-speak";
      listen.textContent = "🔊";
      listen.title = "Listen to response";
      listen.setAttribute("aria-label", "Listen to response");
      listen.addEventListener("click", () => {
        if (!("speechSynthesis" in window)) { alert("Text-to-speech is not supported in this browser."); return; }
        if (window.speechSynthesis.speaking) {
          window.speechSynthesis.cancel();
          listen.textContent = "🔊";
          listen.title = "Listen to response";
          return;
        }
        const clean = String(item.text).replace(/```[\s\S]*?```/g, " Code block omitted. ")
          .replace(/[#>*_`~|]/g, " ").replace(/\s+/g, " ").trim();
        if (!clean) return;
        document.querySelectorAll(".response-action-speak").forEach(button => { button.textContent = "🔊"; button.title = "Listen to response"; });
        const utterance = new SpeechSynthesisUtterance(clean);
        utterance.lang = document.documentElement.lang || "en-IN";
        utterance.onend = () => { listen.textContent = "🔊"; listen.title = "Listen to response"; };
        utterance.onerror = () => { listen.textContent = "🔊"; listen.title = "Listen to response"; };
        listen.textContent = "⏹";
        listen.title = "Stop speaking";
        window.speechSynthesis.speak(utterance);
      });
      actions.append(listen);
      bubble.append(actions);
    }
    row.append(bubble); host.append(row);
  });
  host.scrollTop = 0;
})();
