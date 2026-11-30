# OpenCode V2 Trajectory Guard on Regolo

Drop-in OpenCode V2 server plugin implementing a three-tier coding loop on Regolo's European API:

1. **Operator (`deepseek-v4.1-flash` or `qwen3.8-27b`)**: handles routine file reads, edits, and test runs.
2. **Decision gate (`clef-flash` on `/v1/systemone`)**: checks trajectory alignment every 2 tool calls (or immediately after a post-edit failure) in ~420 ms with zero output tokens.
3. **Orchestrator (`glm5.2` or `deepseek-v4.1-flash`)**: called out-of-band only when Clef-Flash flags drift, looping, or scope creep, injecting 3 to 5 steering bullets without bloating persisted chat history.

Full benchmark write-up and statistical analysis: https://regolo.ai/opencode-orchestrator-decision-operator-loop-regolo/

## Quick start

1. Copy `opencode.jsonc` and `.opencode/plugins/trajectory-guard/index.js` into your project root.
2. Export your Regolo API key (get a 30-day free trial at https://regolo.ai/pricing/):
   ```bash
   export REGOLO_API_KEY="sk-..."
   ```
3. Run OpenCode normally (`opencode` or `opencode run ...`).

## Optional environment variables

| Variable | Default | Description |
|---|---|---|
| `TRAJECTORY_DECISION_MODEL` | `clef-flash` | System-One decision model slug |
| `TRAJECTORY_ORCHESTRATOR_MODEL` | `deepseek-v4.1-flash` | Orchestrator model (`glm5.2` or `deepseek-v4.1-flash`) |
| `TRAJECTORY_THRESHOLD` | `0.65` | Minimum `needs_orchestrator` probability to escalate |
| `TRAJECTORY_CHECK_EVERY` | `2` | Tool calls between routine Clef-Flash checks |
| `TRAJECTORY_MAX_INTERVENTIONS` | `3` | Maximum orchestrator calls per session |
| `TRAJECTORY_AGENT` | *(empty = all)* | Optional OpenCode agent ID (e.g. `guarded`) to scope the plugin |
| `TRAJECTORY_GUARD_LOG` | *(empty = off)* | Optional path to write JSONL decision, latency, and token telemetry |

## Reproduce the benchmark statistics

`benchmarks/` contains all 90 isolated OpenCode v2.4.1 runs on 30 Aider Polyglot tasks (10 Python, 10 JavaScript, 10 Rust, `seed=20261128`, November 2026):

```bash
python3 benchmarks/analyze_stats.py
```

Summary (3-Tier Loop vs standalone GLM-5.2 on `N = 30`):
- **Pass rate:** `30/30 (100%)` vs `22/30 (73.3%)` (`+26.7 pt`, McNemar exact `p = 0.0078`)
- **PAYG cost per solved task:** `$0.092` vs `$0.547` (`-83.2%`, Wilcoxon `p = 2e-6`)
- **Weighted Core pool tokens:** `17.45M` vs `25.67M` (`-32.0%`, Wilcoxon `p = 0.00051`)
- **Median duration:** `26.1 s` vs `180.0 s` (`6.9x` faster; `+0.7 s` vs standalone DeepSeek with `27/30` silent passes)
