"""Google Shopping XML feed (RSS 2.0 / Atom 1.0, .xml / .xml.gz) generator, parser, and SQLite catalog store."""

from __future__ import annotations

import gzip
import html
import json
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from .agency_site import is_extra_published

FEED_DB = Path("data/shopping_feed.db")
FEED_META = Path("data/feed_meta.json")
GMC_NS = "http://base.google.com/ns/1.0"
BROWSER_UA = "Mozilla/5.0 (compatible; RegoloSiteGateBot/2.0; +https://regolo.ai)"

SIZES_APPAREL = ("XS", "S", "M", "L", "XL")
SIZES_FOOTWEAR = ("39", "40", "42", "43", "44")


@dataclass
class FeedItem:
    sku: str
    item_group_id: str
    title: str
    description: str
    link: str
    category: str
    category_norm: str
    brand: str
    color: str
    size: str
    availability: str
    price_eur: float
    sale_price_eur: float | None
    effective_price_eur: float
    currency: str
    discount_pct: int
    custom_label_0: str
    is_final_sale: bool


def _parse_gmc_price(raw: str) -> tuple[float, str]:
    if not raw:
        return 0.0, "EUR"
    cleaned = raw.strip().replace(",", ".")
    cur_match = re.search(r"\b([A-Z]{3})\b", cleaned.upper())
    currency = cur_match.group(1) if cur_match else ("EUR" if "€" in cleaned else "EUR")
    num_match = re.search(r"(\d+(?:\.\d+)?)", cleaned)
    val = float(num_match.group(1)) if num_match else 0.0
    return round(val, 2), currency


def _normalize_availability(raw: str) -> str:
    s = re.sub(r"[\s-]+", "_", (raw or "").strip().lower())
    if "in_stock" in s or s == "available":
        return "in_stock"
    if "preorder" in s or "pre_order" in s or "backorder" in s:
        return "preorder"
    return "out_of_stock"


def _normalize_category(product_type: str, title: str) -> str:
    blob = f"{product_type} {title}".lower()
    if any(w in blob for w in ("jacket", "shell", "parka", "anorak", "down", "giacca", "guscio")):
        return "jackets"
    if any(w in blob for w in ("boot", "shoe", "approach", "trail", "footwear", "scarpe", "scarponi")):
        return "footwear"
    if any(w in blob for w in ("pack", "backpack", "duffel", "bag", "zaino")):
        return "backpacks"
    if any(w in blob for w in ("fleece", "midlayer", "hoodie", "merino", "pile", "maglia")):
        return "fleece_midlayers"
    return "other"


def render_builtin_shopping_feed_xml(base_url: str = "http://127.0.0.1:8088", include_winter_drop: bool | None = None) -> str:
    """Render a realistic 1,200-SKU Google Merchant Center RSS 2.0 XML feed (`xmlns:g`)."""
    base = base_url.rstrip("/")
    winter_on = is_extra_published() if include_winter_drop is None else include_winter_drop

    # Hero parent products referenced directly by visitor test scenarios, followed by deterministic catalog lines
    hero_groups: list[dict[str, Any]] = [
        {
            "group": "ALP-JKT-001",
            "name": "Stelvio 2.5L Waterproof Rain Jacket",
            "cat": "Apparel > Outerwear > Jackets",
            "color": "Black",
            "price": 179.00,
            "sale": None,
            "label": "waterproof_20k",
            "desc": "Lightweight 2.5-layer taped-seam waterproof shell (20,000 mm hydrostatic head) for alpine rain.",
            "in_stock_sizes": {"S", "M", "L", "XL"},
        },
        {
            "group": "ALP-JKT-002",
            "name": "Bernina Packable Waterproof Shell Jacket",
            "cat": "Apparel > Outerwear > Jackets",
            "color": "Black",
            "price": 210.00,
            "sale": 168.00,
            "label": "seasonal_promo",
            "desc": "Packable 20,000 mm waterproof ripstop rain jacket with helmet-compatible hood.",
            "in_stock_sizes": {"XS", "M", "L"},
        },
        {
            "group": "ALP-JKT-003",
            "name": "Monte Rosa Pro 3L Gore-Tex Hardshell",
            "cat": "Apparel > Outerwear > Jackets",
            "color": "Black",
            "price": 340.00,
            "sale": None,
            "label": "expedition_28k",
            "desc": "Heavy-duty 3-layer expedition hardshell (28,000 mm) for winter mountaineering.",
            "in_stock_sizes": {"S", "M", "L"},
        },
        {
            "group": "ALP-JKT-004",
            "name": "Ortler Ultralight Waterproof Rain Anorak",
            "cat": "Apparel > Outerwear > Jackets",
            "color": "Black",
            "price": 165.00,
            "sale": None,
            "label": "waterproof_15k",
            "desc": "185g half-zip waterproof trail running rain anorak (15,000 mm).",
            "in_stock_sizes": {"XS", "XL"},  # Size M intentionally out_of_stock
        },
        {
            "group": "ALP-JKT-005",
            "name": "Dolomiti 800FP Down Jacket",
            "cat": "Apparel > Outerwear > Jackets",
            "color": "Navy",
            "price": 240.00,
            "sale": 144.00,
            "label": "final_sale",
            "desc": "800-fill RDS goose down insulated jacket. Clearance -40% final sale item (exchange fee applies).",
            "in_stock_sizes": {"S", "M", "L"},
        },
    ]

    if winter_on:
        hero_groups.insert(
            0,
            {
                "group": "ALP-JKT-099",
                "name": "Cortina 3L Gore-Tex Shell Jacket",
                "cat": "Apparel > Outerwear > Jackets",
                "color": "Black",
                "price": 220.00,
                "sale": 189.00,
                "label": "winter_drop",
                "desc": "New Winter Drop: 3-layer waterproof breathable shell (25,000 mm) with pit zips and RECCO reflector.",
                "in_stock_sizes": {"XS", "S", "M", "L", "XL"},
            },
        )

    families = [
        ("JKT", "Apparel > Outerwear > Jackets", SIZES_APPAREL, ("Alpine Shell", "Ridge Parka", "Storm Jacket", "Crest Softshell", "Glacier Anorak", "Pass Windbreaker"), 135, 390),
        ("FTW", "Footwear > Outdoor > Hiking Boots", SIZES_FOOTWEAR, ("Trek GTX Boot", "Scree Approach Shoe", "Trail Ridge Runner", "Via Ferrata Low", "Summit Mid GTX", "Crag Leather Boot"), 120, 310),
        ("BPK", "Equipment > Backpacks > Alpine Packs", SIZES_APPAREL, ("Touring 32L Pack", "Dayhike 22L Pack", "Traverse 45L Pack", "Summit 18L Ultralight", "Crag Haul 38L", "Hut-to-Hut 28L"), 85, 260),
        ("FLC", "Apparel > Midlayers > Fleece & Wool", SIZES_APPAREL, ("Grid Fleece Hoody", "Merino 260 Zip", "Polartec Thermal Crew", "Hybrid Loft Vest", "Microfleece Pullover", "Alpine Wool Cardigan"), 75, 215),
    ]
    colors = ("Black", "Navy", "Olive", "Slate Grey", "Burnt Orange", "Glacier Blue")
    regions = ("Valgardena", "Granparadiso", "Marmolada", "karwendel", "Chamonix", "Zermatt", "Brenta", "Civetta", "Lagorai", "Sella")

    target_base_groups = 240  # 240 groups * 5 sizes = 1,200 base SKUs (+5 = 1,205 when Winter Drop is published)
    generated_groups: list[dict[str, Any]] = list(hero_groups)
    base_needed = target_base_groups - 5

    for idx in range(base_needed):
        code, cat, sizes_tuple, silhouettes, lo, hi = families[idx % len(families)]
        region = regions[idx % len(regions)].title()
        sil = silhouettes[(idx // len(regions)) % len(silhouettes)]
        color = colors[(idx * 3 + 1) % len(colors)]
        # Keep generated black rain jackets >= EUR 215 so the < EUR 200 black M query stays crisp and inspectable
        price = float(lo + ((idx * 29) % (hi - lo)))
        if code == "JKT" and color == "Black" and price < 215:
            price += 90.0
        is_clearance = (idx % 11 == 0)
        sale = round(price * 0.60, 2) if is_clearance else (round(price * 0.85, 2) if idx % 7 == 0 else None)
        if code == "JKT" and color == "Black" and sale is not None and sale < 205:
            sale = 212.00
        label = "final_sale" if is_clearance else ("waterproof_20k" if code == "JKT" and idx % 2 == 0 else "regular_line")
        stock_set = {s for s_i, s in enumerate(sizes_tuple) if (idx + s_i) % 4 != 0} or {sizes_tuple[2]}
        generated_groups.append(
            {
                "group": f"ALP-{code}-{idx + 10:03d}",
                "name": f"{region} {sil}",
                "cat": cat,
                "color": color,
                "price": price,
                "sale": sale,
                "label": label,
                "sizes": sizes_tuple,
                "desc": f"{region} {sil} by Alpine & Co. Technical European mountain gear ({label.replace('_', ' ')}).",
                "in_stock_sizes": stock_set,
            }
        )

    items_xml: list[str] = []
    for g in generated_groups:
        sizes_seq = g.get("sizes") or SIZES_APPAREL
        for sz in sizes_seq:
            sku = f"{g['group']}-{sz}"
            avail = "in_stock" if sz in g["in_stock_sizes"] else "out_of_stock"
            sale_tag = f"\n      <g:sale_price>{g['sale']:.2f} EUR</g:sale_price>" if g["sale"] is not None else ""
            title_esc = html.escape(f"{g['name']} - {g['color']} ({sz})")
            desc_esc = html.escape(g["desc"])
            cat_esc = html.escape(g["cat"])
            items_xml.append(
                f"""    <item>
      <g:id>{sku}</g:id>
      <g:item_group_id>{g['group']}</g:item_group_id>
      <g:title>{title_esc}</g:title>
      <g:description>{desc_esc}</g:description>
      <g:link>{base}/store/products/{g['group'].lower()}?size={sz}</g:link>
      <g:brand>Alpine &amp; Co.</g:brand>
      <g:product_type>{cat_esc}</g:product_type>
      <g:color>{html.escape(g['color'])}</g:color>
      <g:size>{sz}</g:size>
      <g:availability>{avail}</g:availability>
      <g:price>{g['price']:.2f} EUR</g:price>{sale_tag}
      <g:custom_label_0>{g['label']}</g:custom_label_0>
    </item>"""
            )

    body = "\n".join(items_xml)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0">\n'
        "  <channel>\n"
        "    <title>Alpine &amp; Co. — Google Merchant Center Product Feed</title>\n"
        f"    <link>{base}</link>\n"
        "    <description>Live SKU stock, pricing, sale_price, sizes, and final_sale labels.</description>\n"
        f"{body}\n"
        "  </channel>\n"
        "</rss>\n"
    )


def _child_text(elem: ET.Element, names: tuple[str, ...]) -> str:
    for child in elem:
        local = child.tag.rsplit("}", 1)[-1].lower()
        if local in names and child.text:
            return child.text.strip()
    return ""


def parse_google_shopping_xml(xml_text: str, max_items: int = 25_000) -> list[FeedItem]:
    """Parse Google Merchant Center RSS 2.0 (<item>) or Atom (<entry>) XML into structured FeedItem rows."""
    # shortcut: caps in-memory XML feed ingestion at 25k variants, switch to chunked iterparse above 100k SKUs
    cleaned = re.sub(r"^\s*<\?xml-stylesheet[^?]*\?>", "", xml_text.strip())
    root = ET.fromstring(cleaned)
    out: list[FeedItem] = []

    nodes: list[ET.Element] = []
    for el in root.iter():
        local = el.tag.rsplit("}", 1)[-1].lower()
        if local in ("item", "entry"):
            nodes.append(el)
            if len(nodes) >= max_items:
                break

    for idx, node in enumerate(nodes):
        sku = _child_text(node, ("id", "sku")) or f"SKU-{idx + 1}"
        group_id = _child_text(node, ("item_group_id",)) or sku.rsplit("-", 1)[0]
        title = _child_text(node, ("title",)) or sku
        desc = _child_text(node, ("description", "summary"))
        link = _child_text(node, ("link",))
        if not link:
            for ch in node:
                if ch.tag.rsplit("}", 1)[-1].lower() == "link" and ch.attrib.get("href"):
                    link = ch.attrib["href"].strip()
                    break
        brand = _child_text(node, ("brand",)) or "Store"
        prod_type = _child_text(node, ("product_type", "google_product_category"))
        color = _child_text(node, ("color",)) or "Standard"
        size = _child_text(node, ("size",)) or "ONE"
        avail = _normalize_availability(_child_text(node, ("availability",)) or "in_stock")
        price_val, currency = _parse_gmc_price(_child_text(node, ("price",)))
        sale_raw = _child_text(node, ("sale_price",))
        sale_val, _ = _parse_gmc_price(sale_raw) if sale_raw else (0.0, currency)
        sale_eur = sale_val if sale_raw and sale_val > 0 else None
        effective = sale_eur if sale_eur is not None else price_val
        disc_pct = round((1.0 - effective / price_val) * 100) if (sale_eur and price_val > effective) else 0
        label0 = _child_text(node, ("custom_label_0", "custom_label_1"))
        is_final = "final_sale" in label0.lower() or "final sale" in f"{title} {desc}".lower()

        out.append(
            FeedItem(
                sku=sku,
                item_group_id=group_id,
                title=title,
                description=desc,
                link=link,
                category=prod_type or "Apparel",
                category_norm=_normalize_category(prod_type, title),
                brand=brand,
                color=color,
                size=size.upper(),
                availability=avail,
                price_eur=price_val,
                sale_price_eur=sale_eur,
                effective_price_eur=effective,
                currency=currency,
                discount_pct=max(disc_pct, 0),
                custom_label_0=label0,
                is_final_sale=is_final,
            )
        )
    return out


def extract_feed_filters(message: str, clef_category: str = "all") -> dict[str, Any]:
    """Deterministically extract size, price cap, color, and named model terms to pair with Clef-Flash category."""
    low = f" {message.lower()} "

    # Price ceiling: "under EUR 200", "under 200€", "below 200", "< 200", "sotto 200"
    max_price: float | None = None
    m_price = re.search(
        r"(?:under|below|max|less than|up to|sotto|entro|<|<=)\s*(?:eur|€|\$)?\s*(\d{2,4})(?:\s*(?:eur|€|\$))?",
        low,
    )
    if m_price:
        max_price = float(m_price.group(1))

    # Apparel or footwear sizes mentioned (e.g. "size M", "taglia L", "in M", "swap M for L")
    sizes_found: list[str] = []
    for m_sz in re.finditer(r"(?:\bsize\s+|\btaglia\s+|\bin\s+size\s+|\bfor\s+a?\s*size\s+|\bfor\s+)(xs|s|m|l|xl|xxl|39|40|41|42|43|44)\b", low):
        val = m_sz.group(1).upper()
        if val not in sizes_found:
            sizes_found.append(val)
    if not sizes_found:
        for m_sz in re.finditer(r"\b(xs|xl|xxl)\b", low):
            val = m_sz.group(1).upper()
            if val not in sizes_found:
                sizes_found.append(val)

    color: str | None = None
    color_map = {
        "black": "Black",
        "nero": "Black",
        "nera": "Black",
        "navy": "Navy",
        "blu": "Navy",
        "olive": "Olive",
        "verde": "Olive",
        "orange": "Burnt Orange",
        "grey": "Slate Grey",
        "gray": "Slate Grey",
    }
    for tok, canonical in color_map.items():
        if f" {tok} " in re.sub(r"[^a-z0-9]+", " ", low):
            color = canonical
            break

    category = clef_category if clef_category in ("jackets", "footwear", "backpacks", "fleece_midlayers") else _normalize_category("", message)
    if category == "other":
        category = "all"

    # Named model keywords for direct product lookups (e.g. "Cortina", "Dolomiti", "Stelvio")
    stop = {
        "have", "with", "under", "right", "also", "that", "this", "from", "your", "what", "when", "where",
        "jacket", "jackets", "rain", "shell", "waterproof", "black", "navy", "size", "stock", "available",
        "bought", "three", "days", "tight", "swap", "exchange", "free", "return", "returns", "final", "sale",
        "price", "discount", "code", "items", "avete", "giacca", "nera", "taglia", "sotto", "disponibile",
    }
    words = [w for w in re.findall(r"[a-z0-9]{4,}", low) if w not in stop and not w.isdigit()]

    return {
        "category": category,
        "sizes": sizes_found,
        "primary_size": sizes_found[-1] if sizes_found else None,  # target size on exchanges ("M -> L" => L)
        "max_price_eur": max_price,
        "color": color,
        "in_stock_only": True,
        "keywords": words[:4],
    }


class ShoppingFeedStore:
    """SQLite store for Google Merchant Center XML product feeds (`0` embedding cost on sync)."""

    def __init__(self, db_path: Path = FEED_DB, meta_file: Path = FEED_META):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._meta_file = meta_file
        self._init_schema()
        self.meta: dict[str, Any] = self._load_meta()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS feed_items (
                    sku TEXT PRIMARY KEY,
                    item_group_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    link TEXT NOT NULL,
                    category TEXT NOT NULL,
                    category_norm TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    color TEXT NOT NULL,
                    size TEXT NOT NULL,
                    availability TEXT NOT NULL,
                    price_eur REAL NOT NULL,
                    sale_price_eur REAL,
                    effective_price_eur REAL NOT NULL,
                    currency TEXT NOT NULL,
                    discount_pct INTEGER NOT NULL,
                    custom_label_0 TEXT NOT NULL,
                    is_final_sale INTEGER NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feed_lookup ON feed_items(category_norm, availability, effective_price_eur, size)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feed_group ON feed_items(item_group_id)")

    def _load_meta(self) -> dict[str, Any]:
        if self._meta_file.exists():
            try:
                return json.loads(self._meta_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_meta(self, meta: dict[str, Any]) -> None:
        self.meta = meta
        self._meta_file.parent.mkdir(parents=True, exist_ok=True)
        self._meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def sku_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM feed_items").fetchone()
            return int(row["n"]) if row else 0

    async def sync_from_feed_url(
        self,
        feed_url: str,
        local_fetcher: Callable[[str], str | None] | None = None,
    ) -> dict[str, Any]:
        """Download Google Shopping XML (.xml or .xml.gz), parse items, and atomically swap SQLite rows."""
        t0 = time.perf_counter()
        target = feed_url.strip()
        if not target.startswith(("http://", "https://")):
            target = f"https://{target}"

        raw_xml: str | None = local_fetcher(target) if local_fetcher else None
        if raw_xml is None:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers={"User-Agent": BROWSER_UA}) as http:
                resp = await http.get(target)
                resp.raise_for_status()
                if target.lower().endswith(".gz") or resp.headers.get("content-type", "").endswith("gzip"):
                    raw_xml = gzip.decompress(resp.content).decode("utf-8", errors="replace")
                else:
                    raw_xml = resp.text

        items = parse_google_shopping_xml(raw_xml)
        if not items:
            raise ValueError(f"No Google Shopping <item> or <entry> products found in {target}")

        with self._connect() as conn:
            conn.execute("DELETE FROM feed_items")
            conn.executemany(
                """
                INSERT INTO feed_items (
                    sku, item_group_id, title, description, link, category, category_norm,
                    brand, color, size, availability, price_eur, sale_price_eur,
                    effective_price_eur, currency, discount_pct, custom_label_0, is_final_sale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        it.sku, it.item_group_id, it.title, it.description, it.link,
                        it.category, it.category_norm, it.brand, it.color, it.size,
                        it.availability, it.price_eur, it.sale_price_eur, it.effective_price_eur,
                        it.currency, it.discount_pct, it.custom_label_0, int(it.is_final_sale),
                    )
                    for it in items
                ],
            )

        in_stock_count = sum(1 for it in items if it.availability == "in_stock")
        groups_count = len({it.item_group_id for it in items})
        sample_cards = self._featured_samples(items)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        meta_record = {
            "feed_url": target,
            "feed_host": urlparse(target).netloc or "127.0.0.1:8088",
            "skus_total": len(items),
            "skus_in_stock": in_stock_count,
            "product_groups": groups_count,
            "embed_cost_usd": 0.0,
            "elapsed_ms": elapsed_ms,
            "synced_at": time.time(),
            "samples": sample_cards,
        }
        self._save_meta(meta_record)
        return meta_record

    def _featured_samples(self, items: list[FeedItem]) -> list[dict[str, Any]]:
        by_group: dict[str, list[FeedItem]] = {}
        for it in items:
            by_group.setdefault(it.item_group_id, []).append(it)
        out: list[dict[str, Any]] = []
        for grp, variants in list(by_group.items())[:6]:
            first = variants[0]
            in_sz = [v.size for v in variants if v.availability == "in_stock"]
            base_title = first.title.split(" - ")[0]
            out.append(
                {
                    "item_group_id": grp,
                    "title": base_title,
                    "color": first.color,
                    "price_eur": first.price_eur,
                    "sale_price_eur": first.sale_price_eur,
                    "effective_price_eur": first.effective_price_eur,
                    "currency": first.currency,
                    "in_stock_sizes": in_sz,
                    "custom_label_0": first.custom_label_0,
                    "is_final_sale": first.is_final_sale,
                }
            )
        return out

    def query_for_turn(self, message: str, clef_category: str = "all", limit: int = 6) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Run exact SQLite lookup for named items + structured constraint matches (`size`, `price`, `color`, `in_stock`)."""
        filters = extract_feed_filters(message, clef_category=clef_category)
        results: list[dict[str, Any]] = []
        seen_groups: set[str] = set()

        with self._connect() as conn:
            # 1. Direct named model matches (e.g. "Cortina", "Dolomiti") including stock across sizes
            for kw in filters["keywords"]:
                rows = conn.execute(
                    "SELECT * FROM feed_items WHERE LOWER(title) LIKE ? ORDER BY sku LIMIT 10",
                    (f"%{kw}%",),
                ).fetchall()
                if rows:
                    by_grp: dict[str, list[sqlite3.Row]] = {}
                    for r in rows:
                        by_grp.setdefault(r["item_group_id"], []).append(r)
                    for grp, grp_rows in by_grp.items():
                        if grp in seen_groups:
                            continue
                        seen_groups.add(grp)
                        results.append(self._summarize_group(conn, grp, grp_rows[0], requested_sizes=filters["sizes"]))

            # 2. Filtered discovery query (in_stock, category, color, size, max_price)
            clauses = ["availability = 'in_stock'"]
            params: list[Any] = []
            if filters["category"] != "all":
                clauses.append("category_norm = ?")
                params.append(filters["category"])
            if filters["color"]:
                clauses.append("LOWER(color) = LOWER(?)")
                params.append(filters["color"])
            if filters["primary_size"]:
                clauses.append("UPPER(size) = ?")
                params.append(filters["primary_size"])
            if filters["max_price_eur"] is not None:
                clauses.append("effective_price_eur <= ?")
                params.append(filters["max_price_eur"])

            sql = f"SELECT * FROM feed_items WHERE {' AND '.join(clauses)} ORDER BY effective_price_eur ASC LIMIT 20"
            for r in conn.execute(sql, params).fetchall():
                grp = r["item_group_id"]
                if grp in seen_groups:
                    continue
                seen_groups.add(grp)
                results.append(self._summarize_group(conn, grp, r, requested_sizes=filters["sizes"]))
                if len(results) >= limit:
                    break

        return results[:limit], filters

    def _summarize_group(self, conn: sqlite3.Connection, group_id: str, sample_row: sqlite3.Row, requested_sizes: list[str]) -> dict[str, Any]:
        sibs = conn.execute("SELECT sku, size, availability FROM feed_items WHERE item_group_id = ? ORDER BY rowid", (group_id,)).fetchall()
        in_sizes = [s["size"] for s in sibs if s["availability"] == "in_stock"]
        out_sizes = [s["size"] for s in sibs if s["availability"] != "in_stock"]
        chosen_sku = sample_row["sku"]
        if requested_sizes:
            target_sz = requested_sizes[-1]
            hit = next((s["sku"] for s in sibs if s["size"] == target_sz), None)
            if hit:
                chosen_sku = hit
        return {
            "sku": chosen_sku,
            "item_group_id": group_id,
            "title": sample_row["title"].split(" - ")[0],
            "color": sample_row["color"],
            "category": sample_row["category_norm"],
            "price_eur": sample_row["price_eur"],
            "sale_price_eur": sample_row["sale_price_eur"],
            "effective_price_eur": sample_row["effective_price_eur"],
            "currency": sample_row["currency"],
            "discount_pct": sample_row["discount_pct"],
            "in_stock_sizes": in_sizes,
            "out_of_stock_sizes": out_sizes,
            "custom_label_0": sample_row["custom_label_0"],
            "is_final_sale": bool(sample_row["is_final_sale"]),
        }
