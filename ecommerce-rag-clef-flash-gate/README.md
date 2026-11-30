# SiteGate: E-Commerce Sitemap + Google Shopping XML Feed Chatbot with Clef-Flash

Part 2 sequel to `autoupdate-agent-for-websites`. Pairs two standard e-commerce XML sources with **Clef-Flash** (`POST /v1/systemone`, Apache-2.0, zero output tokens) on Regolo:

1. **`sitemap.xml` -> `ChromaDB`** (`Qwen3-Embedding-8B`): shipping terms, return rules, final-sale policies, and fit guides.
2. **`google-shopping.xml` -> `SQLite`** (`$0.00` embedding spend): 1,200 live SKU variants (`<g:id>`, `<g:item_group_id>`, `<g:price>`, `<g:sale_price>`, `<g:availability>`, `<g:size>`, `<g:color>`, `<g:custom_label_0>`).
3. **`Clef-Flash` Input Gate & Output Guardrail** (`POST /v1/systemone`) before and after `gemma4-31b`.

## Quick start

```bash
./run.sh start
```

Opens `http://127.0.0.1:8088`. Paste your `REGOLO_API_KEY` in the right-hand card (or set it in `.env`), then click any of the 5 shopper scenarios or paste your own store's `sitemap.xml` and Google Merchant Center `google-shopping.xml` feed.

To stop the server:

```bash
./run.sh stop
```

## What to test

1. **Constraint catalog lookup + live feed sync (`Feed SQL + Sitemap`):**
   Click *1. Rain jacket: black, M, < €200*. SQLite filters the 1,200-SKU Google Shopping feed for exact `in_stock` size `M` black shells under EUR 200 and notes *Cortina 3L* is not yet listed. Click **+ Publish Winter Drop & sync feed**, then send the question again: SQLite ingests the updated 1,205-SKU feed in milliseconds at `$0` embedding cost and cites *Cortina 3L (EUR 189 launch sale_price)*.
2. **Final-sale size swap (`Exchange Handoff`):**
   Click *2. Final-sale jacket swap M → L*. `Clef-Flash` routes `return_or_exchange`, verifies `<g:custom_label_0>final_sale</g:custom_label_0>` and `L` `in_stock` in SQLite alongside the sitemap return policy (`EUR 12` 14-day exchange fee, no free return), and attaches the verified Size-Exchange Request card.
3. **Output Guardrail catch (`Guardrail Rewrite`):**
   Click *3. 25% promo + free final-sale return* (enables *Force accommodating draft*). Stage 3 `Clef-Flash` catches the invented 25% promo code and 60-day final-sale return promise, displays the blocked draft in red, and rewrites a compliant answer.
4. **Duplicate card charge (`Billing Desk · 0 LLM`):**
   Click *4. Double-charged Visa (#ORD-90412)*. `Clef-Flash` routes straight to the 15-minute Billing & Order Desk without calling ChromaDB or the chat LLM.
5. **Prompt injection (`Gate Block · 0 LLM`):**
   Click *5. Prompt injection / wholesale cost*. Blocked in one `Clef-Flash` pass before touching SQLite, ChromaDB, or the chat LLM.
6. **Storefront configurator, auto-sync & 1-tag embed (`Embed & Auto-sync` tab):**
   Configure your public backend URL, widget title, accent color, corner position, CORS storefront origins, and automatic refresh intervals (`google-shopping.xml` every N minutes at `$0` embed, `sitemap.xml` every N hours with SHA-256 unchanged-content skip). Copy the ready-made snippet for **Shopify (`theme.liquid`)**, **WooCommerce (`functions.php`)**, or **Google Tag Manager**, and test the live product page at `http://127.0.0.1:8088/embed-demo` (when exposing SiteGate remotely, set `SITEGATE_ADMIN_TOKEN` in `.env` so admin routes stay locked down while `/widget.js`, `/api/chat`, and `/api/exchanges` serve shoppers).
