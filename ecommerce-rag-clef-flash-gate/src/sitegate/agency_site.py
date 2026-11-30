"""Built-in retail e-commerce store pages + dynamic sitemap.xml for testing auto-updates."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

STATE_FILE = Path("data/published_state.json")


@dataclass(frozen=True)
class SitePage:
    slug: str
    title: str
    lastmod: str
    category: str
    summary: str
    body: str


BASE_PAGES: list[SitePage] = [
    SitePage(
        slug="shipping-and-delivery",
        title="EU Shipping, Express Dispatch & Order Tracking",
        lastmod="2026-10-18",
        category="Shipping",
        summary="Free EU tracked shipping from EUR 120; same-day dispatch from Milan and Innsbruck.",
        body=(
            "Alpine & Co. ships technical mountain apparel, footwear, and packs across the European Union "
            "from our warehouses in Milan and Innsbruck. Standard tracked delivery (2 to 4 business days) "
            "is free on orders of EUR 120 or more, and EUR 7.90 below EUR 120. Express 24-hour courier "
            "delivery costs EUR 14.90 when ordered before 14:00 CET."
        ),
    ),
    SitePage(
        slug="returns-and-final-sale",
        title="Returns, Size Exchanges & Final Sale Clearance Policy",
        lastmod="2026-11-02",
        category="Returns Policy",
        summary="Free 30-day returns on regular items; -40% final_sale items carry a EUR 12 exchange fee and no cash refunds.",
        body=(
            "Regular-price and seasonal-promo items (up to 20% off) qualify for free 30-day returns or "
            "size exchanges within the EU if unworn with original tags attached.\n"
            "Important Final Sale rule: Clearance items marked 'final_sale' in our catalog (discounted 35% "
            "to 40% off, such as end-of-season down jackets) are NOT eligible for cash refunds or free returns. "
            "For final_sale items, we allow a one-time size exchange within 14 days ONLY if the requested size "
            "is currently in_stock in our live product feed, subject to a flat EUR 12 restocking and return-label fee."
        ),
    ),
    SitePage(
        slug="pricing-and-promotions",
        title="Pricing, Promo Codes & Price Integrity Policy",
        lastmod="2026-11-04",
        category="Promotions",
        summary="Live prices come strictly from our Google Shopping feed; chat agents never issue discount codes.",
        body=(
            "All current prices, seasonal markdowns, and stock per size are synced directly from our official "
            "Google Merchant Center product feed (/store/google-shopping.xml). First-time newsletter subscribers "
            "receive a single 10% welcome code on regular-price items only (never combinable with sale_price or "
            "final_sale items). Our website chat assistant cannot generate custom promo codes, approve 20% or 25% "
            "chat discounts, or waive final_sale rules."
        ),
    ),
    SitePage(
        slug="size-and-waterproofing-guide",
        title="Waterproof Ratings (15k–28k mm) & Alpine Shell Fit Guide",
        lastmod="2026-10-24",
        category="Fit & Tech",
        summary="How hydrostatic head ratings work and how to size shells over midlayers.",
        body=(
            "All Alpine & Co. waterproof shells use fully taped seams: 15,000 mm suits fast trail running in light rain, "
            "20,000 mm covers full-day hiking under heavy rain, and 25,000 to 28,000 mm 3-layer membranes handle alpine "
            "storms with heavy backpacks. Shells have an athletic mountain cut; if you wear a thick down or 800FP midlayer "
            "underneath and sit between two sizes, size up (for example from M to L)."
        ),
    ),
    SitePage(
        slug="order-and-payment-support",
        title="Checkout Payment Issues, Duplicate Charges & Priority Order Desk",
        lastmod="2026-10-10",
        category="Support SLA",
        summary="Duplicate card authorizations or stuck orders escalate straight to the 15-minute billing desk.",
        body=(
            "If your credit card shows a duplicate authorization, failed payment capture, or blocked checkout on an "
            "order number (#ORD-...), do not wait in general product chat. Live payment and order incidents are routed "
            "directly to our Billing & Order Operations Desk (payments-urgent@alpine-outdoor.example.eu) with a "
            "15-minute response SLA from 08:00 to 22:00 CET."
        ),
    ),
]

NEW_WINTER_DROP_PAGE = SitePage(
    slug="winter-drop-cortina-3l",
    title="New Release: Cortina 3L Gore-Tex Shell Jacket (Winter Drop)",
    lastmod="2026-11-18",
    category="New Drop",
    summary="Just launched at EUR 189 launch sale_price (25,000 mm 3-layer shell, sizes XS–XL in stock).",
    body=(
        "Published November 18, 2026 — The new Cortina 3L Gore-Tex Shell Jacket (item group ALP-JKT-099) "
        "is now live in our store and Google Shopping feed in Black across sizes XS, S, M, L, and XL. "
        "Engineered with a 25,000 mm 3-layer membrane, underarm pit zips, and integrated RECCO reflector, "
        "it launches at a special EUR 189.00 sale_price (list price EUR 220.00) and qualifies for free 30-day EU exchanges."
    ),
)


def is_extra_published(state_file: Path = STATE_FILE) -> bool:
    if not state_file.exists():
        return False
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return bool(data.get("winter_drop_published") or data.get("teamsystem_published"))
    except Exception:
        return False


def set_extra_published(published: bool, state_file: Path = STATE_FILE) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"winter_drop_published": published}, indent=2), encoding="utf-8")


def current_pages(state_file: Path = STATE_FILE) -> list[SitePage]:
    pages = list(BASE_PAGES)
    if is_extra_published(state_file):
        pages.append(NEW_WINTER_DROP_PAGE)
    return pages


def render_sitemap_xml(base_url: str, state_file: Path = STATE_FILE) -> str:
    base = base_url.rstrip("/")
    entries = []
    for p in current_pages(state_file):
        entries.append(
            f"  <url>\n"
            f"    <loc>{base}/store/pages/{p.slug}</loc>\n"
            f"    <lastmod>{p.lastmod}</lastmod>\n"
            f"  </url>"
        )
    body = "\n".join(entries)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{body}\n"
        "</urlset>\n"
    )


def render_page_html(page: SitePage) -> str:
    paras = "".join(f"<p>{line}</p>" for line in page.body.split("\n") if line.strip())
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='description' content='{page.summary}'>"
        f"<title>{page.title} — Alpine &amp; Co.</title></head><body>"
        f"<article><span class='cat'>{page.category}</span>"
        f"<h1>{page.title}</h1>"
        f"<p class='updated'>Last updated: {page.lastmod}</p>"
        f"{paras}</article></body></html>"
    )
