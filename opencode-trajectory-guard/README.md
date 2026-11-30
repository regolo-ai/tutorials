<div align="center">

<img src="https://github.com/regolo-ai/tutorials/raw/main/static-assets/regolo-logo-light-background.svg" alt="Regolo Logo" width="280" />

# OpenCode V2 trajectory guard: three-tier coding loop with Clef-Flash and GLM-5.2, measured on Regolo

[![OpenCode V2](https://img.shields.io/badge/OpenCode-V2_Server_Plugin-0b0b0b?style=flat-square)](https://opencode.ai)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-None-brightgreen?style=flat-square)](https://nodejs.org)
[![Regolo API](https://img.shields.io/badge/Regolo_API-Clef--Flash_%2B_GLM--5.2-05df72?style=flat-square)](https://regolo.ai)
[![Aider Polyglot](https://img.shields.io/badge/Benchmark-Aider_Polyglot_N%3D30-16a34a?style=flat-square)](./benchmarks/polyglot_30_stats.json)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](../LICENSE)

> A drop-in, zero-dependency OpenCode V2 server plugin that keeps a fast operator model on routine file reads, edits, and tests, checks trajectory alignment in ~420 ms via Clef-Flash (`/v1/systemone`, zero output tokens), and calls a stronger orchestrator (`glm5.2` or `deepseek-v4.1-flash`) only when the session drifts or stalls. Includes the full 90-run Aider Polyglot dataset (`N = 30`: Python, JavaScript, Rust) and paired McNemar/Wilcoxon reproduction script.

**Reference article on regolo.ai:**
[Building a self-correcting OpenCode loop with DeepSeek V4.1 Flash, Clef-Flash, and GLM-5.2](https://regolo.ai/opencode-orchestrator-decision-operator-loop-regolo/)

</div>

---

## Overview

Coding agents spend most of their tokens on mechanical work: reading files, grepping symbols, and running test suites. Keeping a heavy `5x` model like `glm5.2` on every turn wastes budget and hits tight CI timeouts; running a compact `2x` model alone saves money until it loops or misses a cross-file edge case.

This plugin splits the loop into three roles transparently inside OpenCode V2 without changing how you prompt or bloating persisted chat history:

1. **Operator (`deepseek-v4.1-flash` or `qwen3.8-27b`)**: handles routine reads, edits, and test commands (96% to 99% of turns).
2. **Decision gate (`clef-flash` on `POST /v1/systemone`)**: scores `on_track`, `drifting`, `looping`, or `scope_creep` with zero output tokens every 2 tool calls or immediately after a post-edit test failure.
3. **Orchestrator (`glm5.2` or `deepseek-v4.1-flash`)**: called out-of-band only when `clef-flash` flags drift (capped at 3 interventions per session), injecting 3 to 5 steering bullets into the outgoing system instructions and logging exact usage to `guard.jsonl`.

---

## Architecture

```mermaid
flowchart LR
    U[User Goal<br/>session.hook prompt] --> O[1. Operator<br/>DeepSeek V4.1 / Qwen3.8]
    O --> T[Tool Execution<br/>tool.hook execute.after]
    T --> G{2. Clef-Flash Gate<br/>/v1/systemone ~420 ms}
    G -->|on_track 27/30| O
    G -->|drifting / looping| R[3. Orchestrator<br/>GLM-5.2 / DeepSeek V4.1]
    R -->|3-5 steering bullets<br/>session.hook context| O
    G -.-> L[(guard.jsonl<br/>token & latency log)]
    R -.-> L
```

---

## Project structure

```text
opencode-trajectory-guard/
├── .opencode/plugins/trajectory-guard/
│   └── index.js                       # Complete OpenCode V2 server plugin (3 native hooks)
├── opencode.jsonc                     # Regolo European OpenAI-compatible provider config
├── .env.example                       # Environment variables template
├── benchmarks/
│   ├── polyglot_30_results.json       # Raw telemetry from 90 isolated Aider Polyglot runs
│   ├── polyglot_30_stats.json         # Paired McNemar & Wilcoxon p-values and 95% CIs
│   └── analyze_stats.py               # Reproduces all published statistics locally
└── README.md
```

---

## Quick start

1. Copy `opencode.jsonc` and `.opencode/plugins/trajectory-guard/index.js` into your project root.
2. Export your Regolo API key (start a 30-day free trial at [regolo.ai/pricing](https://regolo.ai/pricing/)):

```bash
export REGOLO_API_KEY="sk-..."
```

3. Run OpenCode normally (`opencode` or `opencode run ...`). OpenCode V2 discovers `.opencode/plugins/trajectory-guard/index.js` automatically.

---

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `REGOLO_API_KEY` | *(required)* | Regolo API key (`https://api.regolo.ai`) |
| `TRAJECTORY_DECISION_MODEL` | `clef-flash` | System-One decision model slug |
| `TRAJECTORY_ORCHESTRATOR_MODEL` | `deepseek-v4.1-flash` | Orchestrator model (`glm5.2` or `deepseek-v4.1-flash`) |
| `TRAJECTORY_THRESHOLD` | `0.65` | Minimum `needs_orchestrator` probability to escalate |
| `TRAJECTORY_CHECK_EVERY` | `2` | Tool calls between routine Clef-Flash checks |
| `TRAJECTORY_MAX_INTERVENTIONS` | `3` | Maximum orchestrator calls per session |
| `TRAJECTORY_AGENT` | *(empty = all)* | Optional OpenCode agent ID (e.g. `guarded`) to scope the plugin |
| `TRAJECTORY_GUARD_LOG` | *(empty = off)* | Optional path to write JSONL decision, latency, and token telemetry |

---

## Measured benchmark results (Aider Polyglot, N = 30)

Reproduce all paired statistics locally from the raw 90-run log:

```bash
python3 benchmarks/analyze_stats.py
```

| Setup (OpenCode v2.4.1, 180s cap, Nov 2026) | Pass rate (Py / JS / Rust) | PAYG total ($/solved) | Weighted Core | Median p50 | Gate / Orch |
|---|---|---:|---:|---:|---:|
| **Arm A:** DeepSeek V4.1 Flash alone (`3.0x`) | `30/30` (10 / 10 / 10) | `$2.93` (`$0.098`) | `18.90M` | `25.4 s` | `0 / 0` |
| **Arm B:** GLM-5.2 alone (`5.0x`) | `22/30` (6 / 7 / 9) | `$12.04` (`$0.547`) | `25.67M` | `180.0 s` | `0 / 0` |
| **Arm C:** 3-Tier Loop (`DeepSeek + Clef + GLM-5.2`) | **`30/30`** (10 / 10 / 10) | **`$2.75`** (**`$0.092`**) | **`17.45M`** | **`26.1 s`** | `71 / 3` (`27/30` silent) |

- **3-Tier vs GLM-5.2 alone:** `+26.7 pt` pass rate (McNemar exact `p = 0.0078`), `-83.2%` cost per solved task (Wilcoxon `p = 2e-6`), `-32.0%` weighted Core tokens (`p = 0.00051`), `6.9x` faster median.
- **3-Tier vs DeepSeek alone:** same `30/30` pass rate (`p = 1.0`), `-6.3%` total spend (`p = 0.50`), `+0.7 s` median overhead — acts as a near-zero-overhead safety net (`3/3` steered recoveries, cutting `py_rest-api` from 12 steps to 5).

---

## License

MIT, like the rest of the `regolo-ai/tutorials` repository.
