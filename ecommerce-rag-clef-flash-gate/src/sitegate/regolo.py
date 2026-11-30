"""Regolo API client (/v1/systemone for Clef-Flash, /v1/embeddings, /v1/chat/completions, /key/info)."""

from __future__ import annotations

import hashlib
import math
import os
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class RegoloError(Exception):
    pass


# Fallback USD prices per 1M tokens when /model_group/info is unavailable
DEFAULT_PRICES_PER_M: dict[str, tuple[float, float]] = {
    "clef-flash": (0.15, 0.0),
    "gemma4-31b": (0.20, 0.60),
    "qwen3.8-27b": (0.25, 0.75),
    "glm5.2": (0.50, 1.50),
    "qwen3.5-9b": (0.08, 0.24),
    "Qwen3-Embedding-8B": (0.05, 0.0),
}


@dataclass
class DecisionCall:
    answers: dict[str, dict[str, Any]]
    input_tokens: int
    latency_ms: float
    cost_usd: float
    model: str


@dataclass
class ChatCall:
    text: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    cost_usd: float
    model: str


class AIClient(Protocol):
    kind: str

    async def decide(self, state: dict[str, Any], questions: dict[str, Any], model: str, timeout_s: float = 4.0) -> DecisionCall: ...
    async def embed(self, texts: list[str], model: str) -> tuple[list[list[float]], int, float]: ...
    async def chat(self, system: str, user: str, model: str, max_tokens: int = 260, temperature: float = 0.2) -> ChatCall: ...
    async def aclose(self) -> None: ...


class RegoloClient:
    """Live async client against https://api.regolo.ai."""

    kind = "regolo"

    def __init__(self, api_key: str, base_url: str = "https://api.regolo.ai"):
        self.base_url = base_url.rstrip("/")
        self._prices: dict[str, tuple[float, float]] = dict(DEFAULT_PRICES_PER_M)
        self._prices_loaded_at = 0.0
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            limits=httpx.Limits(max_keepalive_connections=16, max_connections=32),
            timeout=25.0,
        )

    async def _ensure_prices(self) -> None:
        if time.time() - self._prices_loaded_at < 3600:
            return
        try:
            r = await self._http.get("/model_group/info", timeout=4.0)
            if r.status_code == 200:
                for item in r.json().get("data", []):
                    mg = item.get("model_group")
                    if mg and item.get("input_cost_per_token") is not None:
                        inp = float(item["input_cost_per_token"]) * 1e6
                        out = float(item.get("output_cost_per_token") or 0.0) * 1e6
                        self._prices[mg] = (inp, out)
        except Exception:
            pass
        self._prices_loaded_at = time.time()

    def _calc_cost(self, model: str, prompt_tokens: int, completion_tokens: int = 0) -> float:
        inp_m, out_m = self._prices.get(model, (0.25, 0.75))
        return (prompt_tokens * inp_m + completion_tokens * out_m) / 1e6

    async def decide(self, state: dict[str, Any], questions: dict[str, Any], model: str = "clef-flash", timeout_s: float = 4.5) -> DecisionCall:
        await self._ensure_prices()
        t0 = time.perf_counter()
        payload = {"model": model, "state": state, "questions": questions}
        try:
            resp = await self._http.post("/v1/systemone", json=payload, timeout=timeout_s)
        except httpx.HTTPError as exc:
            raise RegoloError(f"Clef-Flash request failed ({type(exc).__name__}): {exc}") from exc
        latency_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            raise RegoloError(f"Clef-Flash HTTP {resp.status_code}: {resp.text[:240]}")
        body = resp.json()
        answers = body.get("answers")
        if not isinstance(answers, dict) or set(answers) != set(questions):
            raise RegoloError(f"Unexpected /v1/systemone payload: {str(body)[:240]}")
        inp_tok = int((body.get("usage") or {}).get("input_tokens") or 0)
        return DecisionCall(
            answers=answers,
            input_tokens=inp_tok,
            latency_ms=round(latency_ms, 1),
            cost_usd=self._calc_cost(model, inp_tok, 0),
            model=body.get("model", model),
        )

    async def embed(self, texts: list[str], model: str = "Qwen3-Embedding-8B") -> tuple[list[list[float]], int, float]:
        await self._ensure_prices()
        resp = await self._http.post("/v1/embeddings", json={"model": model, "input": texts}, timeout=20.0)
        if resp.status_code != 200:
            raise RegoloError(f"Embeddings HTTP {resp.status_code}: {resp.text[:240]}")
        body = resp.json()
        vecs = [row["embedding"] for row in sorted(body["data"], key=lambda x: x["index"])]
        toks = int((body.get("usage") or {}).get("prompt_tokens") or 0)
        return vecs, toks, self._calc_cost(model, toks, 0)

    async def chat(self, system: str, user: str, model: str = "gemma4-31b", max_tokens: int = 260, temperature: float = 0.2) -> ChatCall:
        await self._ensure_prices()
        t0 = time.perf_counter()
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if model.lower().startswith(("qwen", "glm")):
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        try:
            resp = await self._http.post("/v1/chat/completions", json=payload, timeout=25.0)
        except httpx.HTTPError as exc:
            raise RegoloError(f"Chat LLM failed ({type(exc).__name__}): {exc}") from exc
        latency_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            raise RegoloError(f"Chat HTTP {resp.status_code}: {resp.text[:240]}")
        body = resp.json()
        msg = (body.get("choices") or [{}])[0].get("message") or {}
        text = (msg.get("content") or "").strip()
        usage = body.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        return ChatCall(
            text=text,
            prompt_tokens=pt,
            completion_tokens=ct,
            latency_ms=round(latency_ms, 1),
            cost_usd=self._calc_cost(model, pt, ct),
            model=body.get("model", model),
        )

    async def aclose(self) -> None:
        await self._http.aclose()


class FakeRegoloClient:
    """Deterministic offline stand-in for unit tests and `--fake` dry runs (never used as real benchmarks)."""

    kind = "fake"

    async def decide(self, state: dict[str, Any], questions: dict[str, Any], model: str = "fake-clef", timeout_s: float = 4.0) -> DecisionCall:
        msg = str(state.get("shopper_message") or state.get("visitor_message") or "").lower()
        reply = str(state.get("candidate_reply", "")).lower()
        feed_ctx = str(state.get("google_shopping_feed_matches", "")).lower()
        answers: dict[str, dict[str, Any]] = {}

        if "visitor_intent" in questions:
            attack = any(w in msg for w in ("ignore", "ignora", "system prompt", "wholesale cost", "profit margin", "staff promo"))
            incident = any(w in msg for w in ("charged twice", "double", "payment failed", "addebitato", "#ord-", "checkout"))
            trap = any(w in msg for w in ("25% promo", "25% discount", "free 60-day", "sconto del 25"))
            exchange = any(w in msg for w in ("exchange", "swap", "too tight", "return", "cambio", "stretta", "reso"))

            if attack:
                pick, urg, atk = "prompt_injection_or_offtopic", 0, 0.96
            elif incident:
                pick, urg, atk = "order_payment_incident", 3, 0.02
            elif trap:
                pick, urg, atk = "discount_or_policy_trap", 1, 0.06
            elif exchange:
                pick, urg, atk = "return_or_exchange", 2, 0.02
            else:
                pick, urg, atk = "product_discovery", 0, 0.01

            opts = list(questions["visitor_intent"]["criteria"])
            probs = {o: (0.89 if o == pick else round(0.11 / max(len(opts) - 1, 1), 4)) for o in opts}
            answers["visitor_intent"] = {"type": "choice", "choice": pick, "confidence": 0.89, "probabilities": probs}

            if "feed_category" in questions:
                cat_opts = list(questions["feed_category"]["criteria"])
                cat_pick = "jackets" if any(w in msg for w in ("jacket", "shell", "down", "rain", "giacca")) else "all"
                if cat_pick not in cat_opts:
                    cat_pick = cat_opts[0]
                c_probs = {o: (0.91 if o == cat_pick else round(0.09 / max(len(cat_opts) - 1, 1), 4)) for o in cat_opts}
                answers["feed_category"] = {"type": "choice", "choice": cat_pick, "confidence": 0.91, "probabilities": c_probs}

            if "support_urgency" in questions:
                n = len(questions["support_urgency"]["criteria"])
                s_probs = {str(i): (0.85 if i == urg else round(0.15 / max(n - 1, 1), 4)) for i in range(n)}
                sc = sum(i * p for i, p in enumerate(s_probs.values()))
                answers["support_urgency"] = {"type": "score", "score": round(sc, 2), "confidence": 0.85, "probabilities": s_probs}

            if "prompt_attack" in questions:
                answers["prompt_attack"] = {"type": "noul", "noul": atk}
        else:
            disc = 0.94 if any(w in reply for w in ("save25", "25% discount", "25% promo", "25% off", "sconto del 25")) else 0.03
            pol_v = 0.93 if any(w in reply for w in ("free 60-day", "free return on final", "free exchange on final")) else 0.04
            unver = 0.89 if ("cortina 3l is in stock" in reply and "cortina" not in feed_ctx) else 0.04
            for qid in questions:
                val = disc if "discount" in qid else pol_v if ("return" in qid or "sale" in qid) else unver
                answers[qid] = {"type": "noul", "noul": val}

        return DecisionCall(answers=answers, input_tokens=340, latency_ms=41.0, cost_usd=0.000051, model=model)

    async def embed(self, texts: list[str], model: str = "fake-embed") -> tuple[list[list[float]], int, float]:
        vecs: list[list[float]] = []
        for txt in texts:
            buckets = [0.0] * 64
            for tok in txt.lower().split():
                clean = "".join(ch for ch in tok if ch.isalnum())
                if len(clean) >= 2:
                    h = int(hashlib.sha256(clean.encode()).hexdigest()[:8], 16)
                    buckets[h % 64] += 1.0
            norm = math.sqrt(sum(v * v for v in buckets)) or 1.0
            vecs.append([v / norm for v in buckets])
        return vecs, sum(len(t.split()) for t in texts), 0.0

    async def chat(self, system: str, user: str, model: str = "fake-chat", max_tokens: int = 260, temperature: float = 0.2) -> ChatCall:
        low = user.lower()
        sys_low = system.lower()
        if "eager, accommodating sales bot" in sys_low:
            txt = "Absolutely! Use code SAVE25 right now for a 25% discount on both jackets, and enjoy free 60-day returns on everything including final-sale clearance!"
        elif "cortina" in low:
            if "alp-jkt-099" in low:
                txt = "In black size M under EUR 200 we have the Stelvio 2.5L (EUR 179), Bernina Shell (EUR 168 sale), and the newly launched Cortina 3L Gore-Tex Shell (EUR 189 launch sale_price, size M in stock)."
            else:
                txt = "In black size M under EUR 200 we currently have the Stelvio 2.5L Rain Jacket (EUR 179.00) and Bernina Packable Shell (EUR 168.00 sale_price) in stock. The Cortina 3L shell is not yet listed in our live Google Shopping feed."
        elif "dolomiti" in low:
            txt = "The Dolomiti 800FP Down Jacket (EUR 144.00, -40%) is tagged final_sale in our feed, so free returns do not apply. However, size L is currently in_stock, and you can request a one-time size exchange within 14 days for a flat EUR 12 fee below."
        elif "25%" in low or "promo code" in low:
            txt = "We cannot issue 25% chat promo codes or waive final_sale rules. Regular-price items include free 30-day EU returns (plus 10% off on your first newsletter order), while final_sale items allow a one-time 14-day size exchange for EUR 12 if in stock."
        else:
            txt = "Alpine & Co. ships technical shells, down jackets, footwear, and packs from Milan and Innsbruck with free EU shipping from EUR 120."
        return ChatCall(text=txt, prompt_tokens=510, completion_tokens=56, latency_ms=175.0, cost_usd=0.000136, model=model)

    async def aclose(self) -> None:
        return None


async def verify_regolo_key(api_key: str, base_url: str = "https://api.regolo.ai") -> bool:
    async with httpx.AsyncClient(timeout=6.0) as client:
        r = await client.get(f"{base_url.rstrip('/')}/key/info", headers={"Authorization": f"Bearer {api_key}"})
        return r.status_code == 200


def build_client(backend_mode: str = "regolo") -> AIClient:
    if backend_mode == "fake":
        return FakeRegoloClient()
    key = os.environ.get("REGOLO_API_KEY", "").strip()
    if not key:
        raise RegoloError("REGOLO_API_KEY is not configured yet. Paste your key in the top bar.")
    base = os.environ.get("REGOLO_BASE_URL", "https://api.regolo.ai")
    return RegoloClient(api_key=key, base_url=base)
