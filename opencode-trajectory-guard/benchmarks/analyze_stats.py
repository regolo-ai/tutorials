#!/usr/bin/env python3
"""Reproduce paired McNemar and Wilcoxon statistics from benchmarks/polyglot_30_results.json."""

from __future__ import annotations

import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS_PATH = HERE / "polyglot_30_results.json"


def mcnemar_exact(a: list[bool], b: list[bool]) -> dict:
    n = len(a)
    n10 = sum(1 for x, y in zip(a, b) if x and not y)
    n01 = sum(1 for x, y in zip(a, b) if not x and y)
    m = n10 + n01
    pval = 1.0 if m == 0 else min(1.0, 2.0 * sum(math.comb(m, i) for i in range(0, min(n10, n01) + 1)) / (2 ** m))
    return {"diff_pct_pts": round((n10 - n01) / n * 100, 2), "n10": n10, "n01": n01, "mcnemar_exact_p": round(pval, 6)}


def wilcoxon_paired(xs: list[float], ys: list[float]) -> dict:
    diffs = [x - y for x, y in zip(xs, ys)]
    nz = [d for d in diffs if d != 0]
    m = len(nz)
    if m == 0:
        p_val = 1.0
    else:
        ranked = sorted((abs(d), 1 if d > 0 else -1) for d in nz)
        ranks, i = [], 0
        while i < m:
            j = i
            while j + 1 < m and ranked[j + 1][0] == ranked[i][0]:
                j += 1
            avg = (i + 1 + j + 1) / 2.0
            ranks.extend((avg, ranked[k][1]) for k in range(i, j + 1))
            i = j + 1
        w = min(sum(r for r, s in ranks if s > 0), sum(r for r, s in ranks if s < 0))
        mu = m * (m + 1) / 4.0
        sigma = math.sqrt(m * (m + 1) * (2 * m + 1) / 24.0)
        z = (abs(w - mu) - 0.5) / sigma if sigma > 0 else 0.0
        p_val = math.erfc(max(0.0, z) / math.sqrt(2.0))
    pct = ((sum(xs) - sum(ys)) / sum(ys) * 100.0) if sum(ys) else 0.0
    return {"pct_change_total": round(pct, 2), "wilcoxon_p": round(p_val, 6)}


def main() -> None:
    rows = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    by_arm = defaultdict(dict)
    for r in rows:
        by_arm[r["arm"]][r["task_id"]] = r
    arms = ["A_deepseek_only", "B_glm52_only", "C_3tier_ds_glm"]
    tasks = sorted(set(by_arm[arms[0]]) & set(by_arm[arms[1]]) & set(by_arm[arms[2]]))

    print(f"Aider Polyglot paired statistics (N={len(tasks)} tasks, {len(rows)} runs):")
    for arm in arms:
        rs = [by_arm[arm][t] for t in tasks]
        solved = sum(1 for r in rs if r["full_pass"])
        usd = sum(r["cost_usd_payg"] for r in rs)
        w = sum(r["weighted_pool_tokens"] for r in rs)
        p50 = statistics.median(r["wall_s"] for r in rs)
        print(f"  {arm:18s} | pass={solved}/{len(rs)} | ${usd:.2f} (${usd/solved:.4f}/solved) | w={w:,d} | p50={p50:.1f}s")

    for label, a1, a2 in [("3tier_vs_glm52", "C_3tier_ds_glm", "B_glm52_only"), ("3tier_vs_deepseek", "C_3tier_ds_glm", "A_deepseek_only")]:
        r1 = [by_arm[a1][t] for t in tasks]
        r2 = [by_arm[a2][t] for t in tasks]
        mc = mcnemar_exact([r["full_pass"] for r in r1], [r["full_pass"] for r in r2])
        wc = wilcoxon_paired([r["cost_usd_payg"] for r in r1], [r["cost_usd_payg"] for r in r2])
        ww = wilcoxon_paired([r["weighted_pool_tokens"] for r in r1], [r["weighted_pool_tokens"] for r in r2])
        print(f"  {label:18s} | pass={mc['diff_pct_pts']:+.1f}pt (p={mc['mcnemar_exact_p']}) | USD={wc['pct_change_total']:+.1f}% (p={wc['wilcoxon_p']}) | Core={ww['pct_change_total']:+.1f}% (p={ww['wilcoxon_p']})")


if __name__ == "__main__":
    main()
