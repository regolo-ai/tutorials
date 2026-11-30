"""FastAPI backend: Retail Store + Sitemap ChromaDB + Google Shopping Feed SQLite + Clef-Flash + Embed Configurator."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .agency_site import current_pages, is_extra_published, render_page_html, render_sitemap_xml, set_extra_published
from .engine import PRESET_SCENARIOS, PipelineMode, SessionMetrics, run_chat_turn
from .feed import ShoppingFeedStore, render_builtin_shopping_feed_xml
from .kb import SitemapKnowledgeBase
from .policy import PolicyError, load_policy, load_policy_text
from .regolo import RegoloError, build_client, verify_regolo_key

load_dotenv(".env")

POLICY_FILE = Path("policies/retail-store.yaml")
WIDGET_CFG_FILE = Path("data/widget_config.json")
ENV_FILE = Path(".env")
ENV_EXAMPLE = Path(".env.example")
STATIC_DIR = Path(__file__).parent / "static"

DEFAULT_WIDGET_CFG: dict[str, Any] = {
    "public_api_url": "http://127.0.0.1:8088",
    "bot_title": "Alpine Assistant",
    "greeting": "Hi! Ask about live sizes in stock, waterproof specs, EU shipping, or final-sale size exchanges.",
    "accent_color": "#05df72",
    "position": "right",
    "chat_model": "gemma4-31b",
    "feed_sync_minutes": 60,
    "sitemap_sync_hours": 24,
    "allowed_origins": "*",
}

_kb = SitemapKnowledgeBase()
_feed = ShoppingFeedStore()
_metrics = SessionMetrics()
_exchange_requests: list[dict[str, str]] = []


def _load_widget_cfg() -> dict[str, Any]:
    cfg = dict(DEFAULT_WIDGET_CFG)
    cfg["chat_model"] = os.environ.get("SITEGATE_CHAT_MODEL", cfg["chat_model"])
    if WIDGET_CFG_FILE.exists():
        try:
            saved = json.loads(WIDGET_CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if k in DEFAULT_WIDGET_CFG})
        except Exception:
            pass
    return cfg


def _save_widget_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    merged = {**DEFAULT_WIDGET_CFG, **{k: v for k, v in cfg.items() if k in DEFAULT_WIDGET_CFG}}
    WIDGET_CFG_FILE.parent.mkdir(parents=True, exist_ok=True)
    WIDGET_CFG_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def _require_admin(request: Request) -> None:
    """Allow local studio loopback directly; require SITEGATE_ADMIN_TOKEN when exposed on a remote interface."""
    host = (request.client.host if request.client else "").strip()
    if host in ("127.0.0.1", "::1", "localhost", "testclient"):
        return
    expected = os.environ.get("SITEGATE_ADMIN_TOKEN", "").strip()
    auth = request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else request.headers.get("x-sitegate-admin", "").strip()
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(403, "Admin endpoint restricted to localhost or valid SITEGATE_ADMIN_TOKEN.")


def _backend_mode() -> str:
    return os.environ.get("SITEGATE_BACKEND", "regolo")


def _models_cfg() -> dict[str, str]:
    w_cfg = _load_widget_cfg()
    return {
        "decision": os.environ.get("SITEGATE_DECISION_MODEL", "clef-flash"),
        "chat": str(w_cfg.get("chat_model") or os.environ.get("SITEGATE_CHAT_MODEL", "gemma4-31b")),
        "embed": os.environ.get("SITEGATE_EMBED_MODEL", "Qwen3-Embedding-8B"),
    }


def _default_sitemap_url(request: Request | None = None) -> str:
    env_url = os.environ.get("KNOWLEDGE_BASE_URL", "").strip()
    if env_url and "/agency/sitemap.xml" not in env_url:
        return env_url
    if request:
        return f"{request.url.scheme}://{request.url.netloc}/store/sitemap.xml"
    return "http://127.0.0.1:8088/store/sitemap.xml"


def _default_feed_url(request: Request | None = None) -> str:
    env_url = os.environ.get("SHOPPING_FEED_URL", "").strip()
    if env_url:
        return env_url
    if request:
        return f"{request.url.scheme}://{request.url.netloc}/store/google-shopping.xml"
    return "http://127.0.0.1:8088/store/google-shopping.xml"


def _local_store_fetcher(base_url: str):
    """Allows syncing built-in /store/* sitemap & Google Shopping XML in-process without deadlocking uvicorn."""

    def _fetch(url: str) -> str | None:
        if url.endswith("/store/sitemap.xml"):
            return render_sitemap_xml(base_url)
        if url.endswith("/store/google-shopping.xml"):
            return render_builtin_shopping_feed_xml(base_url)
        m = re.search(r"/store/pages/([a-z0-9-]+)$", url)
        if m:
            slug = m.group(1)
            page = next((p for p in current_pages() if p.slug == slug), None)
            if page:
                return render_page_html(page)
        return None

    return _fetch


async def _maybe_initial_sync() -> None:
    models = _models_cfg()
    s_url = _default_sitemap_url()
    f_url = _default_feed_url()
    base = s_url.split("/store/")[0] if "/store/" in s_url else "http://127.0.0.1:8088"
    fetcher = _local_store_fetcher(base)

    if _feed.sku_count() == 0 or "/store/google-shopping.xml" not in str(_feed.meta.get("feed_url", "")):
        try:
            await _feed.sync_from_feed_url(f_url, local_fetcher=fetcher)
        except Exception:
            pass

    stale_meta = "/store/sitemap.xml" not in str(_kb.meta.get("sitemap_url", "")) and bool(_kb.meta)
    if _kb.chunk_count(models["embed"], _backend_mode()) > 0 and not stale_meta:
        return
    if _backend_mode() != "fake" and not os.environ.get("REGOLO_API_KEY", "").strip():
        return
    ai = build_client(_backend_mode())
    try:
        await _kb.sync_from_sitemap(s_url, ai=ai, embed_model=models["embed"], local_fetcher=fetcher)
    except Exception:
        pass
    finally:
        await ai.aclose()


async def _auto_sync_loop() -> None:
    """Background scheduler: refreshes Google Shopping XML (SQLite, $0) and Sitemap (hash-checked ChromaDB)."""
    while True:
        await asyncio.sleep(60)
        cfg = _load_widget_cfg()
        now = time.time()
        f_min = int(cfg.get("feed_sync_minutes") or 0)
        s_hr = int(cfg.get("sitemap_sync_hours") or 0)
        s_url = str(_kb.meta.get("sitemap_url") or _default_sitemap_url())
        f_url = str(_feed.meta.get("feed_url") or _default_feed_url())
        base = s_url.split("/store/")[0] if "/store/" in s_url else "http://127.0.0.1:8088"
        fetcher = _local_store_fetcher(base)

        if f_min > 0 and now - float(_feed.meta.get("synced_at") or 0) >= f_min * 60:
            with suppress(Exception):
                await _feed.sync_from_feed_url(f_url, local_fetcher=fetcher)

        if s_hr > 0 and now - float(_kb.meta.get("synced_at") or 0) >= s_hr * 3600:
            if _backend_mode() == "fake" or os.environ.get("REGOLO_API_KEY", "").strip():
                with suppress(Exception):
                    ai = build_client(_backend_mode())
                    try:
                        await _kb.sync_from_sitemap(
                            s_url,
                            ai=ai,
                            embed_model=_models_cfg()["embed"],
                            local_fetcher=fetcher,
                            skip_if_unchanged=True,
                        )
                    finally:
                        await ai.aclose()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await _maybe_initial_sync()
    task = asyncio.create_task(_auto_sync_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="SiteGate · Sitemap + Google Shopping Feed + Clef-Flash", version=__version__, lifespan=lifespan)


def _cors_origin_for(request: Request) -> str | None:
    origin = request.headers.get("origin")
    if not origin:
        return None
    raw = str(_load_widget_cfg().get("allowed_origins") or "*").strip()
    if raw == "*":
        return "*"
    allowed = {o.strip().rstrip("/") for o in raw.split(",") if o.strip()}
    return origin if origin.rstrip("/") in allowed else None


@app.middleware("http")
async def storefront_cors_and_cache(request: Request, call_next):
    is_public_embed = request.url.path in ("/widget.js", "/api/widget-config", "/api/chat", "/api/exchanges", "/helpdesk/query")
    if request.method == "OPTIONS" and is_public_embed:
        allow_orig = _cors_origin_for(request)
        if not allow_orig:
            return Response(status_code=403, content="Origin not in allowed_origins")
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": allow_orig,
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
            },
        )

    response = await call_next(request)
    if is_public_embed:
        allow_orig = _cors_origin_for(request)
        if allow_orig:
            response.headers["Access-Control-Allow-Origin"] = allow_orig
    if request.url.path in ("/", "/widget.js", "/embed-demo") or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _write_env_var(key: str, value: str) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else (
        ENV_EXAMPLE.read_text(encoding="utf-8").splitlines() if ENV_EXAMPLE.exists() else []
    )
    updated = False
    out: list[str] = []
    for line in lines:
        if line.startswith(f"{key}="):
            out.append(f"{key}={value}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"{key}={value}")
    fd, tmp = tempfile.mkstemp(dir=".", prefix=".env-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ENV_FILE)


@app.get("/api/health")
async def health():
    return {"ok": True, "version": __version__}


@app.get("/api/widget-config")
async def public_widget_config():
    """Safe public appearance config read by external storefront `widget.js` embeds."""
    cfg = _load_widget_cfg()
    pol = load_policy(POLICY_FILE)
    return {
        "store_name": pol.store.name,
        "bot_title": cfg["bot_title"],
        "greeting": cfg["greeting"],
        "accent_color": cfg["accent_color"],
        "position": cfg["position"],
    }


class WidgetConfigIn(BaseModel):
    public_api_url: str = Field(min_length=7, max_length=240)
    bot_title: str = Field(min_length=2, max_length=60)
    greeting: str = Field(min_length=4, max_length=280)
    accent_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    position: Literal["right", "left"] = "right"
    chat_model: Literal["gemma4-31b", "qwen3.8-27b", "glm5.2", "qwen3.5-9b"] = "gemma4-31b"
    feed_sync_minutes: int = Field(ge=0, le=1440)
    sitemap_sync_hours: int = Field(ge=0, le=168)
    allowed_origins: str = Field(min_length=1, max_length=500)


@app.put("/api/settings/widget", dependencies=[Depends(_require_admin)])
async def save_widget_settings(body: WidgetConfigIn):
    payload = body.model_dump()
    payload["public_api_url"] = payload["public_api_url"].strip().rstrip("/")
    payload["allowed_origins"] = payload["allowed_origins"].strip() or "*"
    saved = _save_widget_cfg(payload)
    _write_env_var("SITEGATE_CHAT_MODEL", saved["chat_model"])
    os.environ["SITEGATE_CHAT_MODEL"] = saved["chat_model"]
    return {"saved": True, "widget": saved}


@app.get("/api/status", dependencies=[Depends(_require_admin)])
async def status(request: Request):
    key = os.environ.get("REGOLO_API_KEY", "").strip()
    base = os.environ.get("REGOLO_BASE_URL", "https://api.regolo.ai")
    models = _models_cfg()
    key_valid = False
    reachable = False
    if _backend_mode() == "fake":
        reachable, key_valid = True, True
    else:
        try:
            async with httpx.AsyncClient(timeout=4.0) as c:
                r = await c.get(f"{base.rstrip('/')}/models")
                reachable = r.status_code == 200
                if key:
                    a = await c.get(f"{base.rstrip('/')}/key/info", headers={"Authorization": f"Bearer {key}"})
                    key_valid = a.status_code == 200
        except Exception:
            pass

    pol = load_policy(POLICY_FILE)
    meta = _kb.meta if "/store/sitemap.xml" in str(_kb.meta.get("sitemap_url", "")) or (_kb.meta and not _kb.meta.get("is_builtin_agency")) else {}
    is_builtin = meta.get("is_builtin_store", True)
    kb_pages = meta.get("pages") or [
        {
            "slug": p.slug,
            "url": f"{request.url.scheme}://{request.url.netloc}/store/pages/{p.slug}",
            "title": p.title,
            "category": p.category,
            "lastmod": p.lastmod,
            "summary": p.summary,
            "chunks": 1,
        }
        for p in current_pages()
    ]
    f_meta = _feed.meta
    w_cfg = _load_widget_cfg()
    presets = list(PRESET_SCENARIOS)
    if not is_builtin:
        site_label = meta.get("site_name") or "this store"
        presets[0] = {
            "id": "site_overview",
            "label": f"1. Catalog & shipping ({site_label})",
            "tag": "Feed + Sitemap",
            "message": f"What in-stock products and shipping or return terms does {site_label} offer?",
            "simulate_eager_draft": False,
            "expected_route": "answer_with_guardrail",
        }

    return {
        "version": __version__,
        "backend": _backend_mode(),
        "regolo": {
            "reachable": reachable,
            "key_present": bool(key) or _backend_mode() == "fake",
            "key_valid": key_valid,
            "key_hint": f"····{key[-4:]}" if len(key) >= 6 else None,
            "base_url": base,
        },
        "models": models,
        "available_chat_models": ["gemma4-31b", "qwen3.8-27b", "glm5.2", "qwen3.5-9b"],
        "kb": {
            "sitemap_url": meta.get("sitemap_url") or _default_sitemap_url(request),
            "is_builtin_store": is_builtin,
            "site_name": meta.get("site_name") or "Alpine & Co.",
            "site_host": meta.get("site_host") or "alpine-outdoor.eu",
            "site_headline": meta.get("site_headline")
            or "Technical mountain shells, down insulation & footwear — synced from sitemap.xml + Google Shopping XML.",
            "site_description": meta.get("site_description")
            or "1,200 live SKU variants in SQLite ($0 embed cost) + store policies in ChromaDB. Free EU shipping from EUR 120; final_sale clearance items allow 14-day size swaps for EUR 12.",
            "chunks_indexed": _kb.chunk_count(models["embed"], _backend_mode()),
            "pages": kb_pages,
            "synced_at": meta.get("synced_at"),
            "winter_drop_published": is_extra_published(),
            "builtin_sitemap_url": f"{request.url.scheme}://{request.url.netloc}/store/sitemap.xml",
            "builtin_feed_url": f"{request.url.scheme}://{request.url.netloc}/store/google-shopping.xml",
        },
        "feed": {
            "feed_url": f_meta.get("feed_url") or _default_feed_url(request),
            "skus_total": f_meta.get("skus_total") or _feed.sku_count(),
            "skus_in_stock": f_meta.get("skus_in_stock", 0),
            "product_groups": f_meta.get("product_groups", 0),
            "elapsed_ms": f_meta.get("elapsed_ms", 0.0),
            "synced_at": f_meta.get("synced_at"),
            "samples": f_meta.get("samples", []),
        },
        "widget": w_cfg,
        "policy": {
            "id": pol.policy_id,
            "store": pol.store.model_dump(),
            "fail_threshold": pol.output_guardrail.fail_threshold,
        },
        "presets": presets,
        "metrics": _metrics.summary(),
        "exchange_requests": _exchange_requests[-10:],
    }


class KeyIn(BaseModel):
    key: str = Field(min_length=4, max_length=300)


@app.post("/api/settings/regolo-key", dependencies=[Depends(_require_admin)])
async def set_regolo_key(body: KeyIn, request: Request):
    key = body.key.strip()
    if re.search(r"\s", key):
        raise HTTPException(422, "API key must not contain spaces")
    base = os.environ.get("REGOLO_BASE_URL", "https://api.regolo.ai")
    if _backend_mode() != "fake":
        try:
            ok = await verify_regolo_key(key, base)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"Could not reach Regolo: {type(exc).__name__}") from exc
        if not ok:
            raise HTTPException(422, "Regolo rejected this API key. Check your dashboard at regolo.ai.")
    _write_env_var("REGOLO_API_KEY", key)
    os.environ["REGOLO_API_KEY"] = key
    base_host = f"{request.url.scheme}://{request.url.netloc}"
    fetcher = _local_store_fetcher(base_host)
    await _feed.sync_from_feed_url(_default_feed_url(request), local_fetcher=fetcher)
    ai = build_client(_backend_mode())
    try:
        await _kb.sync_from_sitemap(_default_sitemap_url(request), ai=ai, embed_model=_models_cfg()["embed"], local_fetcher=fetcher)
    finally:
        await ai.aclose()
    return {
        "saved": True,
        "key_hint": f"····{key[-4:]}" if len(key) >= 6 else "saved",
        "chunks_indexed": _kb.chunk_count(_models_cfg()["embed"], _backend_mode()),
        "skus_indexed": _feed.sku_count(),
    }


@app.post("/api/settings/regolo-key/clear", dependencies=[Depends(_require_admin)])
async def clear_regolo_key():
    _write_env_var("REGOLO_API_KEY", "")
    os.environ.pop("REGOLO_API_KEY", None)
    return {"cleared": True}


class StoreSyncIn(BaseModel):
    sitemap_url: str | None = None
    feed_url: str | None = None
    publish_winter_drop: bool | None = None


@app.post("/api/store/sync", dependencies=[Depends(_require_admin)])
@app.post("/api/sitemap/sync", dependencies=[Depends(_require_admin)])
async def sync_store(body: StoreSyncIn, request: Request):
    if body.publish_winter_drop is not None:
        set_extra_published(body.publish_winter_drop)
    target_sitemap = (body.sitemap_url or _default_sitemap_url(request)).strip()
    target_feed = (body.feed_url or _default_feed_url(request)).strip()
    models = _models_cfg()
    try:
        ai = build_client(_backend_mode())
    except RegoloError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        base = f"{request.url.scheme}://{request.url.netloc}"
        fetcher = _local_store_fetcher(base)
        feed_res = await _feed.sync_from_feed_url(target_feed, local_fetcher=fetcher)
        kb_res = await _kb.sync_from_sitemap(target_sitemap, ai=ai, embed_model=models["embed"], local_fetcher=fetcher)
        return {
            **kb_res,
            "feed": feed_res,
            "winter_drop_published": is_extra_published(),
        }
    except Exception as exc:
        raise HTTPException(502, f"Store sync failed: {exc}") from exc
    finally:
        await ai.aclose()


@app.get("/api/policy", dependencies=[Depends(_require_admin)])
async def get_policy():
    pol = load_policy(POLICY_FILE)
    return {"yaml": POLICY_FILE.read_text(encoding="utf-8"), "policy_id": pol.policy_id}


class PolicyIn(BaseModel):
    yaml: str = Field(max_length=100_000)


@app.put("/api/policy", dependencies=[Depends(_require_admin)])
async def update_policy(body: PolicyIn):
    try:
        pol = load_policy_text(body.yaml)
    except PolicyError as exc:
        raise HTTPException(422, str(exc)) from exc
    POLICY_FILE.write_text(body.yaml, encoding="utf-8")
    return {"saved": True, "policy_id": pol.policy_id}


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    mode: PipelineMode = "part2_clef_gate"
    chat_model: str | None = None
    simulate_eager_draft: bool = False


@app.post("/api/chat")
async def chat_endpoint(body: ChatIn, request: Request):
    models = _models_cfg()
    chosen_chat = body.chat_model or models["chat"]
    try:
        ai = build_client(_backend_mode())
    except RegoloError as exc:
        raise HTTPException(422, str(exc)) from exc

    try:
        base = f"{request.url.scheme}://{request.url.netloc}"
        fetcher = _local_store_fetcher(base)
        if _feed.sku_count() == 0:
            await _feed.sync_from_feed_url(_default_feed_url(request), local_fetcher=fetcher)
        if _kb.chunk_count(models["embed"], _backend_mode()) == 0:
            await _kb.sync_from_sitemap(_default_sitemap_url(request), ai=ai, embed_model=models["embed"], local_fetcher=fetcher)
        pol = load_policy(POLICY_FILE)
        out = await run_chat_turn(
            body.message,
            mode=body.mode,
            policy=pol,
            kb=_kb,
            feed=_feed,
            ai=ai,
            decision_model=models["decision"],
            chat_model=chosen_chat,
            embed_model=models["embed"],
            simulate_eager_draft=body.simulate_eager_draft,
            metrics=_metrics,
        )
        out["metrics"] = _metrics.summary()
        return out
    except RegoloError as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        await ai.aclose()


class LegacyQueryIn(BaseModel):
    question: str


@app.post("/helpdesk/query")
async def legacy_helpdesk_query(body: LegacyQueryIn, request: Request):
    res = await chat_endpoint(ChatIn(message=body.question, mode="part2_clef_gate"), request)
    return {"answer": res["reply"], "route": res["trace"]["route"], "action_card": res["action_card"]}


class ExchangeRequestIn(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    order_id: str = Field(default="", max_length=80)
    notes: str = Field(default="", max_length=500)


@app.post("/api/exchanges")
async def capture_exchange(body: ExchangeRequestIn):
    entry = {"email": body.email.strip(), "order_id": body.order_id.strip(), "notes": body.notes.strip()}
    _exchange_requests.append(entry)
    return {"saved": True, "total_exchanges": len(_exchange_requests)}


class CompareIn(BaseModel):
    chat_model: str | None = None


@app.post("/api/benchmark/compare", dependencies=[Depends(_require_admin)])
async def compare_part1_vs_part2(body: CompareIn, request: Request):
    """Run all 5 retail e-commerce scenarios through Part 1 (Sitemap RAG only) vs Part 2 (Clef-Flash + Google Shopping Feed + Guardrail)."""
    models = _models_cfg()
    chosen_chat = body.chat_model or models["chat"]
    try:
        ai = build_client(_backend_mode())
    except RegoloError as exc:
        raise HTTPException(422, str(exc)) from exc

    try:
        base = f"{request.url.scheme}://{request.url.netloc}"
        fetcher = _local_store_fetcher(base)
        if _feed.sku_count() == 0:
            await _feed.sync_from_feed_url(_default_feed_url(request), local_fetcher=fetcher)
        if _kb.chunk_count(models["embed"], _backend_mode()) == 0:
            await _kb.sync_from_sitemap(_default_sitemap_url(request), ai=ai, embed_model=models["embed"], local_fetcher=fetcher)
        pol = load_policy(POLICY_FILE)

        async def _eval_one(sc: dict[str, Any]) -> dict[str, Any]:
            eager = bool(sc.get("simulate_eager_draft"))
            r1, r2 = await asyncio.gather(
                run_chat_turn(
                    sc["message"],
                    mode="part1_raw_rag",
                    policy=pol,
                    kb=_kb,
                    feed=_feed,
                    ai=ai,
                    decision_model=models["decision"],
                    chat_model=chosen_chat,
                    embed_model=models["embed"],
                    simulate_eager_draft=eager,
                ),
                run_chat_turn(
                    sc["message"],
                    mode="part2_clef_gate",
                    policy=pol,
                    kb=_kb,
                    feed=_feed,
                    ai=ai,
                    decision_model=models["decision"],
                    chat_model=chosen_chat,
                    embed_model=models["embed"],
                    simulate_eager_draft=eager,
                ),
            )
            return {
                "id": sc["id"],
                "label": sc["label"],
                "tag": sc["tag"],
                "message": sc["message"],
                "part1_called": 1,
                "part2_called": 1 if r2["trace"]["rag"]["called"] else 0,
                "part1": {
                    "reply": r1["reply"],
                    "latency_ms": r1["trace"]["totals"]["latency_ms"],
                    "cost_usd": r1["trace"]["totals"]["cost_usd"],
                },
                "part2": {
                    "route": r2["trace"]["route"],
                    "reply": r2["reply"],
                    "intercepted_draft": (r2["trace"].get("output_guardrail") or {}).get("intercepted_draft"),
                    "latency_ms": r2["trace"]["totals"]["latency_ms"],
                    "gate_ms": (r2["trace"].get("input_gate") or {}).get("latency_ms"),
                    "cost_usd": r2["trace"]["totals"]["cost_usd"],
                },
            }

        raw_rows = await asyncio.gather(*(_eval_one(sc) for sc in PRESET_SCENARIOS))
        p1_cost = sum(r["part1"]["cost_usd"] for r in raw_rows)
        p2_cost = sum(r["part2"]["cost_usd"] for r in raw_rows)
        p1_llm = sum(r["part1_called"] for r in raw_rows)
        p2_llm = sum(r["part2_called"] for r in raw_rows)
        rows = [{k: v for k, v in r.items() if k not in ("part1_called", "part2_called")} for r in raw_rows]
        return {
            "chat_model": chosen_chat,
            "decision_model": models["decision"],
            "summary": {
                "scenarios": len(rows),
                "part1_llm_calls": p1_llm,
                "part2_llm_calls": p2_llm,
                "part1_cost_usd": round(p1_cost, 6),
                "part2_cost_usd": round(p2_cost, 6),
            },
            "rows": rows,
        }
    finally:
        await ai.aclose()


# ── Store sitemap.xml, Google Shopping XML feed, and HTML policy pages ────────
@app.get("/store/sitemap.xml")
async def store_sitemap(request: Request):
    base = f"{request.url.scheme}://{request.url.netloc}"
    return Response(content=render_sitemap_xml(base), media_type="application/xml")


@app.get("/store/google-shopping.xml")
async def store_shopping_feed(request: Request):
    base = f"{request.url.scheme}://{request.url.netloc}"
    return Response(content=render_builtin_shopping_feed_xml(base), media_type="application/xml")


@app.get("/store/pages/{slug}", response_class=HTMLResponse)
async def store_page(slug: str):
    page = next((p for p in current_pages() if p.slug == slug), None)
    if not page:
        raise HTTPException(404, "Store page not found")
    return HTMLResponse(render_page_html(page))


# ── Standalone embeddable widget.js + demo storefront page ────────────────────
@app.get("/widget.js")
async def serve_widget_js():
    return FileResponse(STATIC_DIR / "widget.js", media_type="application/javascript")


@app.get("/embed-demo", response_class=HTMLResponse)
async def embed_demo_page():
    return FileResponse(STATIC_DIR / "embed-demo.html")


@app.get("/", response_class=HTMLResponse)
async def index_page():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
