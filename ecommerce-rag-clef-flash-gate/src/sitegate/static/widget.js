(function () {
  const scriptEl = document.currentScript;
  const apiBase = ((scriptEl && scriptEl.getAttribute("data-api")) || window.location.origin).replace(/\/+$/, "");
  const attrTitle = scriptEl && scriptEl.getAttribute("data-title");
  const attrAccent = scriptEl && scriptEl.getAttribute("data-accent");
  const attrPos = scriptEl && scriptEl.getAttribute("data-position");
  const autoOpen = scriptEl && scriptEl.getAttribute("data-open") === "true";

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function inlineFmt(s) {
    return s
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_\n]+)__/g, "<strong>$1</strong>")
      .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+|\/[^\s)]*)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }

  function renderRich(raw) {
    const lines = String(raw ?? "").replace(/\r\n/g, "\n").trim().split("\n");
    const out = [];
    let list = null;
    let para = [];
    const flush = () => { if (para.length) { out.push(`<p>${para.join("<br>")}</p>`); para = []; } };
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    for (const ln of lines) {
      const t = ln.trim();
      if (!t) { flush(); close(); continue; }
      const hm = t.match(/^#{1,4}\s+(.+)$/);
      if (hm) { flush(); close(); out.push(`<h4>${inlineFmt(esc(hm[1]))}</h4>`); continue; }
      const um = t.match(/^[-*•]\s+(.+)$/);
      if (um) { flush(); if (list !== "ul") { close(); list = "ul"; out.push("<ul>"); } out.push(`<li>${inlineFmt(esc(um[1]))}</li>`); continue; }
      const om = t.match(/^\d+[.)]\s+(.+)$/);
      if (om) { flush(); if (list !== "ol") { close(); list = "ol"; out.push("<ol>"); } out.push(`<li>${inlineFmt(esc(om[1]))}</li>`); continue; }
      close();
      para.push(inlineFmt(esc(t)));
    }
    flush(); close();
    return out.join("");
  }

  const root = document.createElement("div");
  root.id = "sitegate-widget-host";
  const shadow = root.attachShadow({ mode: "open" });
  document.body.appendChild(root);

  shadow.innerHTML = `
    <style>
      :host {
        all: initial;
        --sg-accent: ${esc(attrAccent || "#05df72")};
        font-family: "Space Grotesk", system-ui, -apple-system, sans-serif;
      }
      .fab {
        position: fixed; bottom: 22px; right: 22px; z-index: 99999;
        background: var(--sg-accent); color: #052e16; border: none; border-radius: 999px;
        padding: 12px 18px; font-weight: 700; font-size: 14px; cursor: pointer;
        box-shadow: 0 8px 24px rgba(0,0,0,0.25);
      }
      .fab.pos-left { right: auto; left: 22px; }
      .panel {
        position: fixed; right: 22px; bottom: 76px; width: 410px; max-width: calc(100vw - 32px);
        height: 560px; max-height: calc(100vh - 104px); background: #fff; border: 1px solid #d7e0dc;
        border-radius: 12px; box-shadow: 0 18px 44px rgba(15,23,42,0.25); display: none;
        flex-direction: column; overflow: hidden; z-index: 99999; color: #0f172a;
      }
      .panel.pos-left { right: auto; left: 22px; }
      .panel.open { display: flex; }
      .head { background: #064e3b; color: #fff; padding: 12px 14px; display: flex; justify-content: space-between; align-items: center; }
      .head strong { font-size: 14.5px; }
      .head small { display: block; font-size: 11.5px; color: #a7f3d0; }
      .close { background: none; border: none; color: #fff; font-size: 19px; cursor: pointer; }
      .msgs { flex: 1; padding: 14px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; font-size: 14px; line-height: 1.5; }
      .b { padding: 10px 13px; border-radius: 9px; max-width: 90%; }
      .u { align-self: flex-end; background: #0f172a; color: #fff; white-space: pre-wrap; }
      .a { align-self: flex-start; background: #eef2f0; color: #0f172a; border: 1px solid #d7e0dc; }
      .a p { margin: 0 0 7px; } .a p:last-child { margin-bottom: 0; }
      .a h4 { margin: 6px 0 4px; font-size: 14px; }
      .a ul, .a ol { margin: 5px 0 7px; padding-left: 18px; }
      .a li { margin-bottom: 3px; }
      .a code { background: rgba(15,23,42,0.08); padding: 1px 4px; border-radius: 4px; font-size: 0.9em; }
      .card { margin-top: 4px; padding: 9px 11px; border-radius: 8px; font-size: 12px; max-width: 90%; }
      .card-ex { background: #ecfdf5; border: 1px solid #6ee7b7; color: #064e3b; }
      .card-inc { background: #fff1f2; border: 1px solid #fda4af; color: #881337; }
      .ex-form { display: flex; gap: 6px; margin-top: 6px; }
      .ex-form input { flex: 1; padding: 5px 8px; border: 1px solid #6ee7b7; border-radius: 5px; font-size: 12px; }
      .ex-form button { background: #0f172a; color: #fff; border: none; border-radius: 5px; padding: 5px 10px; font-size: 12px; font-weight: 600; cursor: pointer; }
      .tag { font-size: 11px; color: #047857; margin-top: 1px; }
      form.composer { display: flex; flex-direction: column; gap: 8px; padding: 11px; border-top: 1px solid #d7e0dc; background: #f8fafc; }
      textarea {
        width: 100%; box-sizing: border-box; min-height: 76px; resize: vertical;
        padding: 9px 11px; border: 2px solid #cbd5e1; border-radius: 8px;
        font-family: inherit; font-size: 14px; line-height: 1.45; outline: none; background: #fff;
      }
      textarea:focus { border-color: #047857; box-shadow: 0 0 0 3px rgba(5,223,114,0.22); }
      .foot { display: flex; justify-content: space-between; align-items: center; font-size: 11.5px; color: #64748b; }
      button.send { background: #047857; color: #fff; border: none; border-radius: 7px; padding: 8px 16px; font-weight: 600; font-size: 13.5px; cursor: pointer; }
    </style>
    <button class="fab" id="sg-fab" type="button">Chat · <span id="sg-fab-title">${esc(attrTitle || "Alpine Assistant")}</span></button>
    <div class="panel" id="sg-panel">
      <div class="head">
        <div><strong id="sg-head-title">${esc(attrTitle || "Alpine Assistant")}</strong><small>GMC Feed + Sitemap RAG + Clef-Flash</small></div>
        <button class="close" type="button" aria-label="Close">×</button>
      </div>
      <div class="msgs" id="sg-msgs">
        <div class="b a" id="sg-greet"><p>Hi! Ask about live sizes in stock, waterproof specs, EU shipping, or final-sale size exchanges.</p></div>
      </div>
      <form class="composer" id="sg-form">
        <textarea id="sg-input" rows="2" placeholder="Ask about sizes, prices, or returns…" required></textarea>
        <div class="foot"><span>Enter to send</span><button class="send" id="sg-send" type="submit">Send</button></div>
      </form>
    </div>
  `;

  const host = shadow.host;
  const fab = shadow.getElementById("sg-fab");
  const panel = shadow.getElementById("sg-panel");
  const msgs = shadow.getElementById("sg-msgs");
  const form = shadow.getElementById("sg-form");
  const input = shadow.getElementById("sg-input");

  function applyConfig(cfg) {
    const title = attrTitle || cfg.bot_title || "Alpine Assistant";
    const accent = attrAccent || cfg.accent_color || "#05df72";
    const pos = attrPos || cfg.position || "right";
    shadow.getElementById("sg-fab-title").textContent = title;
    shadow.getElementById("sg-head-title").textContent = title;
    if (cfg.greeting) {
      shadow.getElementById("sg-greet").innerHTML = renderRich(cfg.greeting);
    }
    host.style.setProperty("--sg-accent", accent);
    fab.classList.toggle("pos-left", pos === "left");
    panel.classList.toggle("pos-left", pos === "left");
  }

  fetch(`${apiBase}/api/widget-config`)
    .then((r) => (r.ok ? r.json() : null))
    .then((cfg) => { if (cfg) applyConfig(cfg); })
    .catch(() => {});

  if (autoOpen) panel.classList.add("open");
  fab.addEventListener("click", () => panel.classList.toggle("open"));
  shadow.querySelector(".close").addEventListener("click", () => panel.classList.remove("open"));

  // Allow host page helper buttons (e.g. /embed-demo quick prompt buttons) to send a prompt into the widget
  window.SiteGateWidget = {
    open: () => panel.classList.add("open"),
    ask: (question) => {
      panel.classList.add("open");
      input.value = question;
      form.requestSubmit();
    },
  };

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      form.requestSubmit();
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    const sendBtn = shadow.getElementById("sg-send");
    sendBtn.disabled = true;

    const u = document.createElement("div");
    u.className = "b u";
    u.textContent = text;
    msgs.appendChild(u);
    msgs.scrollTop = msgs.scrollHeight;

    try {
      const r = await fetch(`${apiBase}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, mode: "part2_clef_gate" }),
      });
      const data = await r.json();
      const a = document.createElement("div");
      a.className = "b a";
      a.innerHTML = renderRich(data.reply || data.detail || "Error");
      msgs.appendChild(a);

      const card = data.action_card;
      if (card && card.type === "exchange") {
        const cEl = document.createElement("div");
        cEl.className = "card card-ex";
        cEl.innerHTML = `<strong>${esc(card.title)}</strong> · <code>${esc(card.sku)}</code>
          <div>${esc(card.subtitle)}</div>
          <form class="ex-form">
            <input type="email" placeholder="Order email for EUR 12 label…" required>
            <button type="submit">Reserve L</button>
          </form>`;
        cEl.querySelector("form").addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const email = cEl.querySelector("input").value;
          await fetch(`${apiBase}/api/exchanges`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, notes: text }),
          });
          cEl.innerHTML = `<strong>Exchange label sent to ${esc(email)}</strong>`;
        });
        msgs.appendChild(cEl);
      } else if (card && card.type === "incident") {
        const cEl = document.createElement("div");
        cEl.className = "card card-inc";
        cEl.innerHTML = `<strong>${esc(card.title)} · ${esc(card.ticket_ref)}</strong>
          <div>SLA: ${esc(card.sla)} · <code>${esc(card.contact)}</code></div>`;
        msgs.appendChild(cEl);
      }

      if (data.trace && data.trace.route) {
        const t = document.createElement("div");
        t.className = "tag";
        t.textContent = `Clef-Flash: ${data.trace.route} (${data.trace.totals?.latency_ms || 0} ms)`;
        msgs.appendChild(t);
      }
      msgs.scrollTop = msgs.scrollHeight;
    } finally {
      sendBtn.disabled = false;
    }
  });
})();
