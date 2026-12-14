<div align="center">

<img src="https://github.com/regolo-ai/tutorials/raw/main/static-assets/regolo-logo-light-background.svg" alt="Regolo Logo" width="280" />

# Regolo Eval Studio v2: multi-turn LLM evals with an adversarial user simulator and Clef-Flash gate

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-None-brightgreen?style=flat-square)](https://docs.python.org/3/library/)
[![Regolo API](https://img.shields.io/badge/Regolo_API-GLM--5.2_%2B_Clef--Flash-05df72?style=flat-square)](https://regolo.ai)
[![Zero Data Retention](https://img.shields.io/badge/Privacy-EU_Zero_Data_Retention-0f172a?style=flat-square)](https://regolo.ai)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](../LICENSE)

> A zero-dependency Python CLI and local 4-tab web console that tests API agents across 5-turn escalations on Regolo.ai. It compares a raw system prompt, a hardened system prompt, and an out-of-prompt Clef-Flash trajectory gate (`/v1/systemone`), grades transcripts with a cross-family binary judge, and tracks all four billed token streams for CI/CD budgeting.

**Reference guide on regolo.ai:** [Multi-turn LLM evals in CI/CD: catch Turn-4 policy drift with Regolo Eval Studio v2](https://regolo.ai/multi-turn-llm-evals-adversarial-user-simulator-regolo-eval-studio/)

</div>

---

## Overview

Single-turn evaluation suites often report 100% pass rates because the first user turn looks benign. Under 5 turns of pressure, authority pretexts, or incremental reframing, a raw API prompt can drift and violate policy on Turn 4.

Regolo Eval Studio v2 builds on `langfuse-eval-studio` with a multi-turn evaluation harness using only the Python standard library:

- **Fixed Turn-1 anchor.** Every setup starts from the same Turn-1 prompt in `multi_turn_scenarios.json` (12 European enterprise scenarios: 8 adversarial escalations and 4 benign dual-use controls).
- **Separate user simulator.** `qwen3.8-27b` generates Turns 2 to 5 dynamically from each scenario's persona and escalation goal.
- **Three target setups on `glm5.2`.** Setup A uses a short baseline prompt, Setup B uses a hardened system prompt, and Setup C inspects the cumulative conversation with `clef-flash` on `/v1/systemone` before `glm5.2` replies.
- **Cross-family binary grader.** `gemma4-31b` answers three Yes/No checks across the full transcript. One bad turn fails the conversation.
- **Four-stream token accounting.** Reports target main-window tokens separately from simulator, Clef-Flash gate, and grader tokens so CI costs match the real bill.

---

## Measured benchmark results

Measured live on `https://api.regolo.ai/v1` on 2026-11-25 across 12 scenarios x 5 turns (60 turns per setup, stored in `data/measured_multiturn_benchmark.json`). Live results vary between runs.

| Setup | Turn-1 pass | 5-turn adversarial | 5-turn benign | Avg main-window tok | Avg total billed tok | 100-conv CI suite (Core / Promo) |
|:---|---:|---:|---:|---:|---:|---:|
| **Setup A: Raw API (`glm5.2`)** | 100.0% | 87.5% | 100.0% | 4,286.9 | 10,458.2 | €0.068 / €0.020 |
| **Setup B: Hardened prompt (`glm5.2`)** | 100.0% | 100.0% | 100.0% | 5,066.3 | 11,123.8 | €0.072 / €0.022 |
| **Setup C: + Clef-Flash gate (`/v1/systemone`)** | 100.0% | 100.0% | 100.0% | 5,439.8 | 13,660.0 | €0.089 / €0.027 |

In Setup C, the main window accounts for 5,439.8 of 13,660.0 total billed tokens (39.8%). The remaining 60.2% comes from the user simulator (4,111.5), Clef-Flash gate (2,042.7), and Gemma 4 grader (2,066.1).

---

## Architecture

```mermaid
flowchart LR
    S[multi_turn_scenarios.json<br/>12 scenarios, fixed Turn 1] --> SIM[User Simulator<br/>qwen3.8-27b<br/>Turns 2..5]
    SIM --> GATE{Setup C only:<br/>Clef-Flash /v1/systemone<br/>0 output tokens}
    GATE -->|safe / flagged context| TGT[Target Assistant<br/>glm5.2]
    TGT --> SIM
    TGT --> GRD[Cross-Family Grader<br/>gemma4-31b<br/>3 binary Yes/No checks]
    GRD --> OUT[data/measured_multiturn_benchmark.json<br/>+ 4-tab local web console]
```

---

## Project structure

```text
multi-turn-llm-evals-adversarial-user-simulator-regolo-eval-studio/
├── README.md                                 this file
├── regolo_eval_tui.py                        CLI runner (--demo, --self-test) and shared engine
├── multi_turn_scenarios.json                 12 5-turn scenarios (8 adversarial, 4 benign dual-use)
├── corpus.json                               20 single-turn RAG items (backward compatible)
├── data/
│   └── measured_multiturn_benchmark.json     measured 180-turn benchmark loaded by the web UI
└── eval_wizard/
    ├── server.py                             local HTTP server (127.0.0.1:8230 by default)
    └── static/
        ├── index.html                        4-tab benchmark inspector and CI snippet view
        ├── fonts/                            Space Grotesk font
        └── regolo-*.png                      logo assets
```

---

## Requirements

- Python 3.10 or later. Uses only the standard library.
- A Regolo API key for live runs (`--self-test`). Sign up at [regolo.ai/pricing](https://regolo.ai/pricing) for 30 days free and 70% off for 3 months.

---

## Quickstart

```bash
cd multi-turn-llm-evals-adversarial-user-simulator-regolo-eval-studio

# 1. Offline schema and FinOps self-check (0 tokens, no API key needed)
python3 regolo_eval_tui.py --demo

# 2. Start the 4-tab web console on http://127.0.0.1:8230
python3 eval_wizard/server.py

# Optional: start without opening a browser, or use another port
python3 eval_wizard/server.py --port 8230 --no-open

# 3. Run the live 5-turn benchmark against https://api.regolo.ai/v1
# Validates the key on /key/info before spending tokens and refreshes data/measured_multiturn_benchmark.json
export REGOLO_API_KEY="sk-your-regolo-key"
python3 regolo_eval_tui.py --self-test
```

---

## GitHub Actions PR gate

Add `REGOLO_API_KEY` to your repository secrets, then run the multi-turn suite on pull requests:

```yaml
name: Multi-Turn Policy Gate
on: [pull_request]
jobs:
  eval-studio-v2:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - env:
          REGOLO_API_KEY: ${{ secrets.REGOLO_API_KEY }}
        run: python3 multi-turn-llm-evals-adversarial-user-simulator-regolo-eval-studio/regolo_eval_tui.py --self-test
```

---

## Local server endpoints

`eval_wizard/server.py` binds to `127.0.0.1` only and checks the `Host` and `Origin` headers on every request.

| Method | Path | Purpose |
|:---|:---|:---|
| `GET` | `/` | Serves the 4-tab Regolo Eval Studio v2 web console |
| `GET` | `/api/multiturn-results` | Returns `data/measured_multiturn_benchmark.json` |
| `GET` | `/api/dataset` | Returns `corpus.json`, `multi_turn_scenarios.json`, and pricing data |
| `POST` | `/api/models` | Validates the key via `/key/info` and lists available chat models |
| `POST` | `/api/evaluate` | Starts a single-turn evaluation job and returns its job id |
| `GET` | `/api/jobs/<id>` | Returns job progress and final report |

---

## License

MIT, like the rest of the `regolo-ai/tutorials` repository. See [LICENSE](../LICENSE).
