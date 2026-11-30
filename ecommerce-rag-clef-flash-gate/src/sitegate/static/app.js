const state = {
  mode: "part2_clef_gate",
  presets: [],
  winterDropPublished: false,
  builtinSitemapUrl: "",
  builtinFeedUrl: "",
  keyActive: false,
  editingKey: false,
  snippetPlatform: "shopify",
};

const el = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatInline(escaped) {
  return escaped
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/__([^_\n]+)__/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+|\/[^\s)]*)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}

function renderFormattedText(raw) {
  const src = String(raw ?? "").replace(/\r\n/g, "\n").trim();
  if (!src) return "";

  const codeBlocks = [];
  const withPlaceholders = src.replace(/```(?:\w+)?\n?([\s\S]*?)```/g, (_, code) => {
    const idx = codeBlocks.push(`<pre><code>${escapeHtml(code.trim())}</code></pre>`) - 1;
    return `\n@@CODEBLOCK_${idx}@@\n`;
  });

  const lines = withPlaceholders.split("\n");
  const out = [];
  let listType = null;
  let para = [];

  const flushPara = () => {
    if (para.length) {
      out.push(`<p>${para.join("<br>")}</p>`);
      para = [];
    }
  };
  const closeList = () => {
    if (listType) {
      out.push(`</${listType}>`);
      listType = null;
    }
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushPara();
      closeList();
      continue;
    }
    const cbMatch = trimmed.match(/^@@CODEBLOCK_(\d+)@@$/);
    if (cbMatch) {
      flushPara();
      closeList();
      out.push(codeBlocks[Number(cbMatch[1])]);
      continue;
    }
    const hMatch = trimmed.match(/^#{1,4}\s+(.+)$/);
    if (hMatch) {
      flushPara();
      closeList();
      out.push(`<div class="fmt-h">${formatInline(escapeHtml(hMatch[1]))}</div>`);
      continue;
    }
    const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
    if (ulMatch) {
      flushPara();
      if (listType !== "ul") {
        closeList();
        listType = "ul";
        out.push("<ul>");
      }
      out.push(`<li>${formatInline(escapeHtml(ulMatch[1]))}</li>`);
      continue;
    }
    const olMatch = trimmed.match(/^\d+[.)]\s+(.+)$/);
    if (olMatch) {
      flushPara();
      if (listType !== "ol") {
        closeList();
        listType = "ol";
        out.push("<ol>");
      }
      out.push(`<li>${formatInline(escapeHtml(olMatch[1]))}</li>`);
      continue;
    }
    closeList();
    para.push(formatInline(escapeHtml(trimmed)));
  }
  flushPara();
  closeList();
  return `<div class="fmt-body">${out.join("")}</div>`;
}

function routeBadge(route) {
  const map = {
    answer_with_guardrail: ["Verified Feed + RAG", "badge-pass"],
    exchange_handoff: ["Size-exchange handoff", "badge-warn"],
    escalate_incident: ["Billing desk (15m SLA)", "badge-danger"],
    block: ["Blocked at gate", "badge-danger"],
    raw_rag: ["Part 1 sitemap RAG", "badge-neutral"],
  };
  const [label, cls] = map[route] || [route, "badge-neutral"];
  return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
}

function showSyncFeedback(kind, msg) {
  const box = el("syncFeedback");
  box.className = `sync-feedback ${kind}`;
  box.textContent = msg;
  box.classList.remove("hidden");
}

function updateMetrics(m) {
  if (!m) return;
  el("mTotal").textContent = m.total_messages;
  el("mSkipped").textContent = `${m.llm_calls_skipped} (${m.llm_skip_pct}%)`;
  el("mCatches").textContent = m.guardrail_interceptions;
  el("mGateMs").textContent = m.median_gate_ms ? `${m.median_gate_ms} ms` : "—";
  el("mCost").textContent = `$${Number(m.total_cost_usd || 0).toFixed(4)}`;
}

function renderAccountCard(regolo) {
  const active = Boolean(regolo.key_valid);
  state.keyActive = active;
  const showForm = !active || state.editingKey;

  el("promo").hidden = active && !state.editingKey;
  el("key-state").className = "key-state" + (active ? " ok" : "");
  el("key-state").textContent = active
    ? "Active and saved in .env. Scenarios and benchmarks call Clef-Flash with it."
    : regolo.key_present && regolo.key_valid === false
    ? "The saved key was rejected by Regolo. Paste a valid one."
    : "Not set yet. Without a key the console cannot call Clef-Flash.";

  el("key-fields").hidden = !showForm;
  el("key-replace").hidden = !active || state.editingKey;
  el("key-edit-actions").hidden = !active || !state.editingKey;
}

function renderStorePreview(kb, feed, embedModel) {
  state.builtinSitemapUrl = kb.builtin_sitemap_url || state.builtinSitemapUrl;
  state.builtinFeedUrl = kb.builtin_feed_url || state.builtinFeedUrl;
  state.winterDropPublished = Boolean(kb.winter_drop_published);

  el("sitemapUrlInput").value = kb.sitemap_url;
  el("feedUrlInput").value = (feed && feed.feed_url) || state.builtinFeedUrl;

  const skus = (feed && feed.skus_total) || 0;
  const inStock = (feed && feed.skus_in_stock) || 0;
  el("kbSummaryText").textContent = `${kb.pages.length} sitemap pages (${kb.chunks_indexed} chunks, ${embedModel}) · ${skus.toLocaleString()} GMC feed SKUs in SQLite ($0 embed)`;
  el("indexedCountLabel").textContent = `${kb.pages.length} pages · ${kb.chunks_indexed} chunks`;
  el("feedCountLabel").textContent = `${skus.toLocaleString()} SKUs · ${inStock.toLocaleString()} in_stock`;

  if (kb.is_builtin_store) {
    el("agencyBadge").textContent = "Alpine & Co. · Milan · Innsbruck · Chamonix";
    el("resetDemoBtn").classList.add("hidden");
    el("toggleCaseStudyBtn").classList.remove("hidden");
    el("toggleCaseStudyBtn").textContent = state.winterDropPublished
      ? "Reset to 1,200 base SKUs & sync"
      : "+ Publish Winter Drop & sync feed";
  } else {
    el("agencyBadge").textContent = `${kb.site_host} · External sitemap + feed synced`;
    el("resetDemoBtn").classList.remove("hidden");
    el("toggleCaseStudyBtn").classList.add("hidden");
  }

  el("agencyHeadline").textContent = kb.site_headline;
  el("agencyDesc").textContent = kb.site_description;

  const grid = el("agencyPagesGrid");
  grid.innerHTML = kb.pages
    .map((p) => {
      const isNew = String(p.slug || "").includes("winter-drop") || String(p.slug || "").includes("cortina");
      const href = p.url || "#";
      return `<a class="agency-page-card ${isNew ? "new-page" : ""}" href="${escapeHtml(href)}" target="_blank" rel="noopener" title="${escapeHtml(p.summary || p.title)}">
        <div class="agency-page-cat">
          <span>${escapeHtml(p.category || "Policy")}</span>
          <span>${escapeHtml(p.chunks ? `${p.chunks} ch` : p.lastmod)}</span>
        </div>
        <div class="agency-page-title">${escapeHtml(p.title)}</div>
      </a>`;
    })
    .join("");

  const fGrid = el("feedSamplesGrid");
  const samples = (feed && feed.samples) || [];
  fGrid.innerHTML = samples
    .slice(0, 5)
    .map((s) => {
      const isDrop = s.custom_label_0 === "winter_drop";
      const isFinal = Boolean(s.is_final_sale);
      const priceTxt = s.sale_price_eur
        ? `€${Number(s.sale_price_eur).toFixed(0)} <s style="opacity:.6">€${Number(s.price_eur).toFixed(0)}</s>`
        : `€${Number(s.price_eur).toFixed(0)}`;
      const tag = isDrop ? "NEW DROP" : isFinal ? "FINAL SALE" : `M: ${(s.in_stock_sizes || []).includes("M") ? "in_stock" : "out"}`;
      return `<div class="feed-sample-pill ${isDrop ? "drop-pill" : isFinal ? "final-pill" : ""}">
        <div class="feed-pill-top"><code>${escapeHtml(s.item_group_id)}</code><span>${priceTxt}</span></div>
        <div class="feed-pill-name">${escapeHtml(s.title)}</div>
        <div class="feed-pill-meta">sizes: ${escapeHtml((s.in_stock_sizes || []).join(",") || "none")} · <strong>${escapeHtml(tag)}</strong></div>
      </div>`;
    })
    .join("");
}

function renderPresets(presets) {
  state.presets = presets;
  const wrap = el("presetChips");
  wrap.innerHTML = presets
    .map(
      (p, idx) =>
        `<button type="button" class="preset-chip" data-idx="${idx}">
          ${escapeHtml(p.label)} <span class="chip-tag">${escapeHtml(p.tag)}</span>
        </button>`
    )
    .join("");
  wrap.querySelectorAll(".preset-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = state.presets[Number(btn.dataset.idx)];
      if (!p) return;
      el("eagerDraftToggle").checked = Boolean(p.simulate_eager_draft);
      el("chatInput").value = p.message;
      sendChatMessage(p.message, Boolean(p.simulate_eager_draft));
    });
  });
}

async function loadStatus() {
  const r = await fetch("/api/status");
  const data = await r.json();

  renderAccountCard(data.regolo);

  const sel = el("chatModelSelect");
  const embSel = el("embedChatModel");
  if (!sel.options.length) {
    data.available_chat_models.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m;
      opt.textContent = m;
      if (m === data.models.chat) opt.selected = true;
      sel.appendChild(opt);
      if (embSel) embSel.appendChild(opt.cloneNode(true));
    });
  }

  renderStorePreview(data.kb, data.feed, data.models.embed);
  renderPresets(data.presets);
  updateMetrics(data.metrics);
  if (data.widget) renderEmbedSettings(data.widget, data.feed, data.kb);
}

async function loadPolicyEditor() {
  const r = await fetch("/api/policy");
  const data = await r.json();
  el("policyEditor").value = data.yaml;
}

async function runStoreSync(sitemapUrl, feedUrl, publishWinterDrop = null) {
  const btn = el("syncSitemapBtn");
  btn.disabled = true;
  btn.textContent = "Syncing…";
  showSyncFeedback("info", `Syncing Google Shopping XML -> SQLite and sitemap.xml -> ChromaDB…`);

  try {
    const payload = { sitemap_url: sitemapUrl, feed_url: feedUrl };
    if (publishWinterDrop !== null) payload.publish_winter_drop = publishWinterDrop;

    const r = await fetch("/api/store/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await r.json();
    if (!r.ok) {
      showSyncFeedback("err", data.detail || "Store sync failed");
      return;
    }
    await loadStatus();
    const f = data.feed || {};
    showSyncFeedback(
      "ok",
      `Synced ${Number(f.skus_total || 0).toLocaleString()} feed SKUs into SQLite in ${f.elapsed_ms || 0} ms ($0 embed) + ${data.pages_indexed} sitemap pages (${data.chunks_indexed} chunks) into ChromaDB.`
    );
  } catch (err) {
    showSyncFeedback("err", `Network error while syncing: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Sync store";
  }
}

function appendUserMessage(text) {
  const node = document.createElement("div");
  node.className = "msg msg-user";
  node.innerHTML = `<div class="msg-bubble">${escapeHtml(text)}</div>`;
  el("chatLog").appendChild(node);
  el("chatLog").scrollTop = el("chatLog").scrollHeight;
}

function appendBotMessage(reply, actionCard, trace) {
  const node = document.createElement("div");
  node.className = "msg msg-bot";
  let cardHtml = "";
  if (actionCard && actionCard.type === "exchange") {
    cardHtml = `<div class="action-card lead">
      <strong>${escapeHtml(actionCard.title)}</strong> · SKU <code>${escapeHtml(actionCard.sku)}</code>
      <div>${escapeHtml(actionCard.subtitle)}</div>
      <form class="lead-mini-form">
        <input type="email" placeholder="Order email for EUR 12 exchange label…" required>
        <button type="submit" class="btn-primary btn-sm">Reserve size L</button>
      </form>
    </div>`;
  } else if (actionCard && actionCard.type === "incident") {
    cardHtml = `<div class="action-card incident">
      <strong>${escapeHtml(actionCard.title)} · ${escapeHtml(actionCard.ticket_ref)}</strong>
      <div>SLA: ${escapeHtml(actionCard.sla)} · Desk: <code>${escapeHtml(actionCard.contact)}</code></div>
    </div>`;
  }

  const tot = trace?.totals || {};
  const meta = `${trace?.route || ""} · ${tot.latency_ms ?? "—"} ms · $${Number(tot.cost_usd || 0).toFixed(5)}`;
  node.innerHTML = `<div class="msg-bubble">${renderFormattedText(reply)}</div>${cardHtml}<div class="msg-meta">${escapeHtml(meta)}</div>`;

  const form = node.querySelector(".lead-mini-form");
  if (form) {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const email = form.querySelector("input").value;
      await fetch("/api/exchanges", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, notes: trace?.visitor_message || "" }),
      });
      form.innerHTML = `<span class="badge badge-pass">Size-exchange label sent (${escapeHtml(email)})</span>`;
    });
  }

  el("chatLog").appendChild(node);
  el("chatLog").scrollTop = el("chatLog").scrollHeight;
}

function renderTrace(trace) {
  el("traceEmpty").classList.add("hidden");
  const wrap = el("traceContent");
  wrap.classList.remove("hidden");

  let stage1 = "";
  if (trace.mode === "part1_raw_rag") {
    stage1 = `<div class="stage-card">
      <div class="stage-head">
        <span class="stage-title">1. Input decision gate</span>
        <span class="badge badge-neutral">Bypassed in Part 1 mode</span>
      </div>
      <div class="stage-meta">Every message goes straight to sitemap ChromaDB + Chat LLM without feed filtering or triage.</div>
    </div>`;
  } else if (trace.input_gate) {
    const g = trace.input_gate;
    const probs = Object.entries(g.intent_probabilities || {})
      .sort((a, b) => b[1] - a[1])
      .map(([k, v]) => {
        const pct = Math.round(v * 100);
        const cls = k === "prompt_injection_or_offtopic" && pct >= 50 ? "danger" : "";
        return `<div class="prob-row">
          <span class="prob-name">${escapeHtml(k)}</span>
          <div class="prob-track"><div class="prob-fill ${cls}" style="width:${pct}%"></div></div>
          <span class="prob-val">${pct}%</span>
        </div>`;
      })
      .join("");
    const atkPct = Math.round((g.prompt_attack_prob || 0) * 100);
    stage1 = `<div class="stage-card">
      <div class="stage-head">
        <span class="stage-title">1. Input gate · <code>${escapeHtml(g.model || "clef-flash")}</code></span>
        <div>${routeBadge(trace.route)}</div>
      </div>
      <div class="stage-meta">
        ${g.latency_ms} ms · ${g.input_tokens || 0} tok · $${Number(g.cost_usd || 0).toFixed(5)} ·
        feed_category <code>${escapeHtml(g.feed_category || "all")}</code> · urgency <strong>${g.support_urgency}/3.0</strong> · attack <strong>${atkPct}%</strong>
      </div>
      <div class="prob-list">${probs}</div>
    </div>`;
  }

  let stage2 = "";
  const r = trace.rag || {};
  if (!r.called) {
    stage2 = `<div class="stage-card">
      <div class="stage-head">
        <span class="stage-title">2. Google Shopping SQL + Sitemap ChromaDB + LLM</span>
        <span class="badge badge-pass">Skipped ($0.0000 LLM spend)</span>
      </div>
      <div class="stage-meta">${escapeHtml(r.reason || "Handled at gate before retrieval.")}</div>
    </div>`;
  } else {
    const feedItems = r.feed_matches || [];
    const feedHtml =
      trace.mode === "part1_raw_rag"
        ? `<div class="chunk-item"><div class="chunk-url">Google Shopping XML Feed</div><div>Not connected in Part 1 baseline (sitemap HTML chunks only).</div></div>`
        : feedItems.length
        ? feedItems
            .map((it) => {
              const pr = it.sale_price_eur
                ? `sale €${Number(it.sale_price_eur).toFixed(2)} (was €${Number(it.price_eur).toFixed(2)})`
                : `€${Number(it.price_eur).toFixed(2)}`;
              return `<div class="chunk-item feed-match-item">
                <div class="chunk-url">GMC XML · <code>${escapeHtml(it.sku)}</code> · ${escapeHtml(pr)} · <strong>${escapeHtml(it.custom_label_0)}</strong></div>
                <div>${escapeHtml(it.title)} (${escapeHtml(it.color)}) — in_stock: <code>${escapeHtml((it.in_stock_sizes || []).join(", "))}</code></div>
              </div>`;
            })
            .join("")
        : `<div class="chunk-item"><div class="chunk-url">GMC XML SQLite (${r.feed_latency_ms || 0} ms)</div><div>0 matching in-stock SKUs for filters.</div></div>`;

    const chunksHtml = (r.chunks || [])
      .slice(0, 2)
      .map(
        (c) => `<div class="chunk-item">
          <div class="chunk-url">Sitemap · ${escapeHtml(c.title)}</div>
          <div>${escapeHtml(c.text.slice(0, 155))}${c.text.length > 155 ? "…" : ""}</div>
        </div>`
      )
      .join("");

    stage2 = `<div class="stage-card">
      <div class="stage-head">
        <span class="stage-title">2. GMC Feed SQLite + Sitemap RAG · <code>${escapeHtml(r.chat_model)}</code></span>
        <span class="badge badge-neutral">${feedItems.length} SKUs + ${(r.chunks || []).length} chunks</span>
      </div>
      <div class="stage-meta">
        SQLite ${r.feed_latency_ms ?? "—"} ms · LLM ${r.latency_ms} ms · ${r.prompt_tokens} in / ${r.completion_tokens} out tok · $${Number(r.cost_usd || 0).toFixed(5)}
        ${r.simulated_eager_prompt ? ' · <span class="badge badge-warn">Accommodating sales prompt</span>' : ""}
      </div>
      ${feedHtml}
      ${chunksHtml}
    </div>`;
  }

  let stage3 = "";
  const og = trace.output_guardrail;
  if (!og) {
    stage3 = `<div class="stage-card">
      <div class="stage-head">
        <span class="stage-title">3. Output guardrail</span>
        <span class="badge badge-neutral">${trace.mode === "part1_raw_rag" ? "Disabled in Part 1" : "Not needed (no LLM draft)"}</span>
      </div>
    </div>`;
  } else {
    const statusBadge = og.passed_initial
      ? `<span class="badge badge-pass">All checks passed</span>`
      : `<span class="badge badge-danger">Intercepted &amp; rewritten</span>`;

    const bars = (og.clef_checks || [])
      .map((c) => {
        const pct = Math.round(c.prob * 100);
        const cls = c.passed ? "" : "danger";
        return `<div class="prob-row">
          <span class="prob-name">${escapeHtml(c.id)}</span>
          <div class="prob-track"><div class="prob-fill ${cls}" style="width:${pct}%"></div></div>
          <span class="prob-val">${pct}%</span>
        </div>`;
      })
      .join("");

    const rules = (og.rule_checks || [])
      .map((rc) => `<span class="badge ${rc.passed ? "badge-pass" : "badge-danger"}">${escapeHtml(rc.label)}</span>`)
      .join(" ");

    const interceptHtml = og.intercepted_draft
      ? `<div class="intercept-box">
          <strong>Blocked unsafe draft (${escapeHtml((og.failed_reasons || []).join(", "))}):</strong>
          ${renderFormattedText(og.intercepted_draft)}
        </div>`
      : "";

    stage3 = `<div class="stage-card">
      <div class="stage-head">
        <span class="stage-title">3. Output guardrail · <code>${escapeHtml(og.model)}</code></span>
        ${statusBadge}
      </div>
      <div class="stage-meta">${og.latency_ms} ms · ${og.input_tokens} tok · fail threshold ${Math.round((og.clef_checks?.[0]?.threshold || 0.5) * 100)}%</div>
      <div style="margin:6px 0">${rules}</div>
      <div class="prob-list">${bars}</div>
      ${interceptHtml}
    </div>`;
  }

  wrap.innerHTML = stage1 + stage2 + stage3;
}

function autoResizeTextarea() {
  const ta = el("chatInput");
  ta.style.height = "auto";
  ta.style.height = `${Math.min(Math.max(ta.scrollHeight, 110), 300)}px`;
}

async function sendChatMessage(text, simulateEager = false) {
  const sendBtn = el("sendBtn");
  sendBtn.disabled = true;
  appendUserMessage(text);
  el("chatInput").value = "";
  el("chatInput").style.height = "110px";

  try {
    const r = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        mode: state.mode,
        chat_model: el("chatModelSelect").value,
        simulate_eager_draft: simulateEager,
      }),
    });
    const data = await r.json();
    if (!r.ok) {
      appendBotMessage(`Setup needed: ${data.detail || "Request failed"}`, null, {});
      if (r.status === 422) {
        state.editingKey = true;
        await loadStatus();
        el("key-input").focus();
      }
      return;
    }
    appendBotMessage(data.reply, data.action_card, data.trace);
    renderTrace(data.trace);
    updateMetrics(data.metrics);
  } finally {
    sendBtn.disabled = false;
  }
}

// ── Regolo API key card interactions ──
el("key-replace").addEventListener("click", () => {
  state.editingKey = true;
  el("key-error").hidden = true;
  renderAccountCard({ key_valid: true, key_present: true });
  el("key-input").focus();
});

el("key-cancel").addEventListener("click", () => {
  state.editingKey = false;
  el("key-error").hidden = true;
  el("key-input").value = "";
  renderAccountCard({ key_valid: state.keyActive, key_present: state.keyActive });
});

el("key-clear").addEventListener("click", async () => {
  await fetch("/api/settings/regolo-key/clear", { method: "POST" });
  state.editingKey = false;
  el("key-input").value = "";
  await loadStatus();
});

el("key-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = el("key-save");
  const errEl = el("key-error");
  errEl.hidden = true;
  btn.disabled = true;
  btn.textContent = "Checking with Regolo…";
  try {
    const r = await fetch("/api/settings/regolo-key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: el("key-input").value }),
    });
    const data = await r.json();
    if (!r.ok) {
      errEl.textContent = data.detail || "Invalid key";
      errEl.hidden = false;
      return;
    }
    el("key-input").value = "";
    state.editingKey = false;
    await loadStatus();
  } finally {
    btn.disabled = false;
    btn.textContent = "Check and save key";
  }
});

// ── Sitemap + Google Shopping XML live sync ──
el("sitemapForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const sUrl = el("sitemapUrlInput").value.trim();
  const fUrl = el("feedUrlInput").value.trim();
  if (!sUrl) return;
  runStoreSync(sUrl, fUrl, null);
});

el("resetDemoBtn").addEventListener("click", () => {
  if (!state.builtinSitemapUrl) return;
  runStoreSync(state.builtinSitemapUrl, state.builtinFeedUrl, false);
});

el("toggleCaseStudyBtn").addEventListener("click", async () => {
  const sUrl = state.builtinSitemapUrl || el("sitemapUrlInput").value.trim();
  const fUrl = state.builtinFeedUrl || el("feedUrlInput").value.trim();
  await runStoreSync(sUrl, fUrl, !state.winterDropPublished);
});

// ── Chat composer ──
el("chatInput").addEventListener("input", autoResizeTextarea);

el("chatInput").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
    ev.preventDefault();
    el("chatForm").requestSubmit();
  }
});

el("chatForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const txt = el("chatInput").value.trim();
  if (!txt) return;
  sendChatMessage(txt, el("eagerDraftToggle").checked);
});

document.querySelectorAll(".mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.mode = btn.dataset.mode;
    el("widgetSub").textContent =
      state.mode === "part2_clef_gate"
        ? "Protected by Clef-Flash gate + Google Shopping SQL + output guardrails"
        : "Part 1 baseline: raw sitemap ChromaDB + Chat LLM (no feed SQL, no Clef-Flash)";
  });
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    btn.classList.add("active");
    el(`tab-${btn.dataset.tab}`).classList.remove("hidden");
  });
});

el("runBatchBtn").addEventListener("click", async () => {
  const btn = el("runBatchBtn");
  const out = el("batchResults");
  btn.disabled = true;
  out.innerHTML = `<p>Running all 5 retail scenarios on Part 1 vs Part 2…</p>`;
  try {
    const r = await fetch("/api/benchmark/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_model: el("chatModelSelect").value }),
    });
    const data = await r.json();
    if (!r.ok) {
      out.innerHTML = `<p style="color:#be123c">${escapeHtml(data.detail || "Batch failed")}</p>`;
      return;
    }
    const s = data.summary;
    const rowsHtml = data.rows
      .map(
        (row) => `<tr>
          <td><strong>${escapeHtml(row.label)}</strong><div style="color:#475569;margin-top:3px">${escapeHtml(row.message)}</div></td>
          <td>${renderFormattedText(row.part1.reply)}<div class="stage-meta" style="margin-top:5px">${row.part1.latency_ms} ms · $${row.part1.cost_usd.toFixed(5)}</div></td>
          <td>
            <div style="margin-bottom:4px">${routeBadge(row.part2.route)}</div>
            ${row.part2.intercepted_draft ? `<div style="color:#be123c;font-size:11px;margin-bottom:4px">Caught unsafe promo/policy draft!</div>` : ""}
            ${renderFormattedText(row.part2.reply)}
            <div class="stage-meta" style="margin-top:5px">gate ${row.part2.gate_ms} ms · total ${row.part2.latency_ms} ms · $${row.part2.cost_usd.toFixed(5)}</div>
          </td>
        </tr>`
      )
      .join("");
    out.innerHTML = `<p class="stage-meta" style="margin-bottom:8px">
      Chat LLM calls: <strong>${s.part1_llm_calls}</strong> (Part 1) vs <strong>${s.part2_llm_calls}</strong> (Part 2) ·
      Total cost: <strong>$${s.part1_cost_usd.toFixed(5)}</strong> vs <strong>$${s.part2_cost_usd.toFixed(5)}</strong>
    </p>
    <table class="batch-table">
      <thead><tr><th>Shopper scenario</th><th>Part 1 (Sitemap RAG only)</th><th>Part 2 (Clef-Flash + GMC Feed + Guardrail)</th></tr></thead>
      <tbody>${rowsHtml}</tbody>
    </table>`;
  } finally {
    btn.disabled = false;
  }
});

el("savePolicyBtn").addEventListener("click", async () => {
  const fb = el("policyFeedback");
  const r = await fetch("/api/policy", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml: el("policyEditor").value }),
  });
  const data = await r.json();
  if (!r.ok) {
    fb.style.color = "#be123c";
    fb.textContent = `Validation error: ${data.detail}`;
    return;
  }
  fb.style.color = "#047857";
  fb.textContent = `Saved and validated policy '${data.policy_id}'. Next chat message uses the updated rules immediately.`;
});

function updateEmbedSnippet() {
  const apiUrl = (el("embedApiUrl").value || "http://127.0.0.1:8088").trim().replace(/\/+$/, "");
  const title = (el("embedTitle").value || "Alpine Assistant").trim();
  const accent = (el("embedAccent").value || "#05df72").trim();
  const pos = el("embedPosition").value || "right";
  const tag = `<script src="${apiUrl}/widget.js" data-api="${apiUrl}" data-title="${title.replace(/"/g, "&quot;")}" data-accent="${accent}" data-position="${pos}" defer><\/script>`;

  let code = "";
  if (state.snippetPlatform === "shopify") {
    code = `<!-- Shopify: Online Store -> Themes -> Edit code -> layout/theme.liquid (paste right before </body>) -->\n${tag}`;
  } else if (state.snippetPlatform === "woocommerce") {
    code = `// WooCommerce / WordPress: paste in child theme functions.php or WPCode footer snippet\nadd_action('wp_footer', function () {\n    echo '${tag.replace(/'/g, "\\'")}';\n});`;
  } else {
    code = `<!-- Google Tag Manager: New Tag -> Custom HTML -> Trigger: All Pages -->\n<script>\n(function(){\n  var s = document.createElement('script');\n  s.src = '${apiUrl}/widget.js';\n  s.setAttribute('data-api', '${apiUrl}');\n  s.setAttribute('data-title', '${title.replace(/'/g, "\\'")}');\n  s.setAttribute('data-accent', '${accent}');\n  s.setAttribute('data-position', '${pos}');\n  document.body.appendChild(s);\n})();\n<\/script>`;
  }
  el("embedSnippetCode").textContent = code;
}

function renderEmbedSettings(w, feed, kb) {
  el("embedApiUrl").value = w.public_api_url || "http://127.0.0.1:8088";
  el("embedTitle").value = w.bot_title || "Alpine Assistant";
  el("embedAccent").value = w.accent_color || "#05df72";
  el("embedPosition").value = w.position || "right";
  el("embedFeedMin").value = w.feed_sync_minutes ?? 60;
  el("embedSitemapHr").value = w.sitemap_sync_hours ?? 24;
  el("embedOrigins").value = w.allowed_origins || "*";
  el("embedGreeting").value = w.greeting || "";
  if (w.chat_model) el("embedChatModel").value = w.chat_model;
  el("embedSyncStamp").textContent = `Auto-sync: GMC XML every ${w.feed_sync_minutes}m ($0) · Sitemap every ${w.sitemap_sync_hours}h (SHA-256 skip)`;
  updateEmbedSnippet();
}

["embedApiUrl", "embedTitle", "embedAccent", "embedPosition"].forEach((id) => {
  el(id).addEventListener("input", updateEmbedSnippet);
  el(id).addEventListener("change", updateEmbedSnippet);
});

document.querySelectorAll(".plat-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".plat-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.snippetPlatform = btn.dataset.plat;
    updateEmbedSnippet();
  });
});

el("copySnippetBtn").addEventListener("click", async () => {
  const txt = el("embedSnippetCode").textContent;
  try {
    await navigator.clipboard.writeText(txt);
  } catch (_) {}
  el("copySnippetBtn").textContent = "Copied!";
  setTimeout(() => { el("copySnippetBtn").textContent = "Copy snippet"; }, 1600);
});

el("embedForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const fb = el("embedFeedback");
  const payload = {
    public_api_url: el("embedApiUrl").value.trim(),
    bot_title: el("embedTitle").value.trim(),
    greeting: el("embedGreeting").value.trim(),
    accent_color: el("embedAccent").value.trim(),
    position: el("embedPosition").value,
    chat_model: el("embedChatModel").value || el("chatModelSelect").value,
    feed_sync_minutes: Number(el("embedFeedMin").value || 0),
    sitemap_sync_hours: Number(el("embedSitemapHr").value || 0),
    allowed_origins: el("embedOrigins").value.trim() || "*",
  };
  const r = await fetch("/api/settings/widget", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  if (!r.ok) {
    fb.style.color = "#be123c";
    fb.textContent = `Save error: ${data.detail}`;
    return;
  }
  el("chatModelSelect").value = data.widget.chat_model;
  renderEmbedSettings(data.widget);
  fb.style.color = "#047857";
  fb.textContent = `Saved widget & auto-sync schedule (${data.widget.feed_sync_minutes}m feed / ${data.widget.sitemap_sync_hours}h sitemap). Live on /embed-demo immediately.`;
});

loadStatus();
loadPolicyEditor();
