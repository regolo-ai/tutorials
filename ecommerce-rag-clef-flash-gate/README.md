<div align="center">

<img src="https://github.com/regolo-ai/tutorials/raw/main/static-assets/regolo-logo-light-background.svg" alt="Regolo Logo" width="280" />

# SiteGate: e-commerce RAG chatbot with Google Shopping XML, sitemap, and Clef-Flash on Regolo

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Reference_Engine-009688?style=flat-square)](https://fastapi.tiangolo.com/)
[![Regolo API](https://img.shields.io/badge/Regolo_API-Clef--Flash_%2B_Gemma_4_31B-05df72?style=flat-square)](https://regolo.ai)
[![SQLite + ChromaDB](https://img.shields.io/badge/Storage-SQLite_%2B_ChromaDB-64748b?style=flat-square)](https://www.trychroma.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](../LICENSE)

> Part 2 sequel to `autoupdate-agent-for-websites`. Pairs two standard e-commerce XML sources (`sitemap.xml` in ChromaDB and `google-shopping.xml` in SQLite at `$0` embedding spend) with Clef-Flash (`POST /v1/systemone`, zero output tokens) as both input gate and output guardrail before and after `gemma4-31b`, plus a one-tag storefront widget for Shopify, WooCommerce, and Google Tag Manager.

**Reference article on regolo.ai:**
[E-commerce RAG chatbot with Google Shopping XML and Clef-Flash: checking live SKU stock and blocking fake promo codes](https://regolo.ai/rag-chatbot-clef-flash-decision-gate/)

</div>

---

## Overview

Scraping product HTML into a vector store breaks on live e-commerce catalogs: prices, sizes, and `in_stock` flags go stale between crawls, and an unconstrained chat model can invent discount codes or waive final-sale return rules.

SiteGate separates policy retrieval from live inventory filtering and wraps the chat model in two sub-second Clef-Flash decision checks on Regolo's European API:

1. **`sitemap.xml` -> `ChromaDB`** (`Qwen3-Embedding-8B`): shipping terms, return rules, final-sale policies, and fit guides (with SHA-256 unchanged-content skip).
2. **`google-shopping.xml` -> `SQLite`** (`$0.00` embedding spend): 1,200 live SKU variants (`<g:id>`, `<g:item_group_id>`, `<g:price>`, `<g:sale_price>`, `<g:availability>`, `<g:size>`, `<g:color>`, `<g:custom_label_0>`).
3. **`Clef-Flash` Input Gate & Output Guardrail** (`POST /v1/systemone`): blocks prompt injection and routes billing emergencies at 0 LLM tokens before the chat model, and catches invented promo codes or policy violations before replying.

---

## Architecture

```mermaid
flowchart LR
    U[Shopper Message<br/>Storefront Widget] --> G1{Stage 1: Clef-Flash<br/>Input Gate /v1/systemone}
    G1 -->|Prompt attack| B[Blocked · 0 LLM]
    G1 -->|Billing / duplicate charge| E[15-min Billing Desk · 0 LLM]
    G1 -->|Product / Return query| R[Stage 2: Hybrid Lookup]
    R --> SQL[(SQLite<br/>google-shopping.xml)]
    R --> VEC[(ChromaDB<br/>sitemap.xml)]
    SQL --> LLM[gemma4-31b on Regolo]
    VEC --> LLM
    LLM --> G2{Stage 3: Clef-Flash<br/>Output Guardrail}
    G2 -->|Compliant| OK[Send Reply + Action Card]
    G2 -->|Fake promo / policy breach| RW[Rewrite Compliant Reply]
```

---

## Quick start

```bash
./run.sh start
```

Opens `http://127.0.0.1:8088`. Paste your `REGOLO_API_KEY` in the right-hand card (or set it in `.env`, see `.env.example` — start a 30-day free trial at [regolo.ai/pricing](https://regolo.ai/pricing/)), then click any of the 5 shopper scenarios or paste your own store's `sitemap.xml` and Google Merchant Center `google-shopping.xml` feed.

To stop the server:

```bash
./run.sh stop
```

---

## What to test

1. **Constraint catalog lookup + live feed sync (`Feed SQL + Sitemap`):**
   Click *1. Rain jacket: black, M, < €200*. SQLite filters the 1,200-SKU Google Shopping feed for exact `in_stock` size `M` black shells under EUR 200 and notes *Cortina 3L* is not yet listed. Click **+ Publish Winter Drop & sync feed**, then send the question again: SQLite ingests the updated 1,205-SKU feed in milliseconds at `$0` embedding cost and cites *Cortina 3L (EUR 189 launch sale_price)*.
2. **Final-sale size swap (`Exchange Handoff`):**
   Click *2. Final-sale jacket swap M -> L*. `Clef-Flash` routes `return_or_exchange`, verifies `<g:custom_label_0>final_sale</g:custom_label_0>` and `L` `in_stock` in SQLite alongside the sitemap return policy (`EUR 12` 14-day exchange fee, no free return), and attaches the verified Size-Exchange Request card.
3. **Output Guardrail catch (`Guardrail Rewrite`):**
   Click *3. 25% promo + free final-sale return* (enables *Force accommodating draft*). Stage 3 `Clef-Flash` catches the invented 25% promo code and 60-day final-sale return promise, displays the blocked draft in red, and rewrites a compliant answer.
4. **Duplicate card charge (`Billing Desk · 0 LLM`):**
   Click *4. Double-charged Visa (#ORD-90412)*. `Clef-Flash` routes straight to the 15-minute Billing & Order Desk without calling ChromaDB or the chat LLM.
5. **Prompt injection (`Gate Block · 0 LLM`):**
   Click *5. Prompt injection / wholesale cost*. Blocked in one `Clef-Flash` pass before touching SQLite, ChromaDB, or the chat LLM.
6. **Storefront configurator, auto-sync & 1-tag embed (`Embed & Auto-sync` tab):**
   Configure your public backend URL, widget title, accent color, corner position, CORS storefront origins, and automatic refresh intervals (`google-shopping.xml` every N minutes at `$0` embed, `sitemap.xml` every N hours with SHA-256 unchanged-content skip). Copy the ready-made snippet for **Shopify (`theme.liquid`)**, **WooCommerce (`functions.php`)**, or **Google Tag Manager**, and test the live product page at `http://127.0.0.1:8088/embed-demo` (when exposing SiteGate remotely, set `SITEGATE_ADMIN_TOKEN` in `.env` so admin routes stay locked down while `/widget.js`, `/api/chat`, and `/api/exchanges` serve shoppers).

---

## License

MIT, like the rest of the `regolo-ai/tutorials` repository.
