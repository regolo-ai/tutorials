#!/usr/bin/env bash
# Check, start, and stop the SiteGate studio + embeddable widget server.
#
#   ./run.sh check      verify prerequisites, Regolo reachability, policy YAML, and offline tests
#   ./run.sh start      run checks, then start on http://127.0.0.1:8088
#   ./run.sh stop       stop the server
#   ./run.sh restart    stop, then start
#   ./run.sh status     show whether the server is running
#
# Options: --skip-tests  --no-open  --port N  --fake (offline mode, zero API calls)

set -euo pipefail
cd "$(dirname "$0")"

PORT=8088
HOST=127.0.0.1
SKIP_TESTS=0
OPEN_BROWSER=1
BACKEND=regolo
PID_FILE=logs/ui.pid
LOG_FILE=logs/ui.log
REGOLO_BASE_URL_DEFAULT=https://api.regolo.ai

CMD="${1:-start}"
shift || true
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-tests) SKIP_TESTS=1 ;;
    --no-open) OPEN_BROWSER=0 ;;
    --port) PORT="$2"; shift ;;
    --fake) BACKEND=fake ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [[ -t 1 ]]; then G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; B=$'\e[1m'; N=$'\e[0m'; else G=; Y=; R=; B=; N=; fi
ok()   { printf '  %s✓%s %s\n' "$G" "$N" "$1"; }
warn() { printf '  %s!%s %s\n' "$Y" "$N" "$1"; }
fail() { printf '  %s✗%s %s\n' "$R" "$N" "$1"; FAILED=1; }
step() { printf '\n%s%s%s\n' "$B" "$1" "$N"; }

env_value() { [[ -f .env ]] && grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/^["'\'']//' -e 's/["'\'']$//' || true; }

running_pid() {
  [[ -f "$PID_FILE" ]] || return 1
  local pid; pid=$(cat "$PID_FILE")
  kill -0 "$pid" 2>/dev/null && echo "$pid" && return 0
  rm -f "$PID_FILE"; return 1
}

check() {
  FAILED=0
  step "Tools"
  if command -v uv >/dev/null; then ok "uv $(uv --version | awk '{print $2}')"; else fail "uv not found"; return 1; fi
  command -v curl >/dev/null && ok "curl" || fail "curl not found"

  step "Configuration"
  if [[ ! -f .env ]]; then
    cp .env.example .env
    chmod 600 .env
    ok ".env created from .env.example"
  else
    ok ".env present"
  fi
  local key; key=$(env_value REGOLO_API_KEY)
  if [[ -z "$key" ]]; then warn "REGOLO_API_KEY not set yet: paste it in the top bar after start"; else ok "REGOLO_API_KEY configured"; fi

  step "Dependencies"
  if uv sync -q 2>logs_sync.tmp; then ok "Python 3.12 environment synced"; else fail "uv sync failed: $(tail -5 logs_sync.tmp)"; fi
  rm -f logs_sync.tmp

  step "Policy YAML"
  local out
  if out=$(uv run -q python -c 'from pathlib import Path; from sitegate.policy import load_policy; p=load_policy(Path("policies/retail-store.yaml")); print(f"{p.policy_id} v{p.version} ({len(p.input_gate.questions)} gate + {len(p.output_guardrail.questions)} guardrail checks)")' 2>&1); then
    ok "$out"
  else
    fail "invalid policy: $out"
  fi

  if [[ "$BACKEND" == regolo ]]; then
    step "Regolo API"
    local base models code
    base=$(env_value REGOLO_BASE_URL); base=${base:-$REGOLO_BASE_URL_DEFAULT}
    if models=$(curl -fsS -m 8 "$base/models" 2>/dev/null); then
      ok "$base reachable"
      grep -q '"clef-flash"' <<<"$models" && ok "clef-flash listed" || fail "clef-flash missing from catalog"
    else
      fail "$base unreachable"
    fi
    if [[ -n "$key" ]]; then
      code=$(printf 'Authorization: Bearer %s\n' "$key" | curl -s -o /dev/null -w '%{http_code}' -m 8 -H @- "$base/key/info" || echo 000)
      [[ "$code" == 200 ]] && ok "REGOLO_API_KEY verified against /key/info" || warn "API key returned HTTP $code: update it in the top bar"
    fi
  fi

  if [[ $SKIP_TESTS == 0 ]]; then
    step "Offline tests"
    if out=$(uv run -q python -m pytest -q 2>&1); then ok "$(tail -1 <<<"$out")"; else fail "pytest failed:"; echo "$out" | tail -15; fi
  fi

  step "Port"
  if pid=$(running_pid); then
    warn "server already running (pid $pid) on port $PORT"
  elif lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    fail "port $PORT is busy: pass --port N"
  else
    ok "port $PORT available"
  fi

  echo
  if [[ $FAILED == 0 ]]; then printf '%sAll checks passed.%s\n' "$G" "$N"; else printf '%sChecks failed.%s\n' "$R" "$N"; return 1; fi
}

start() {
  if pid=$(running_pid); then echo "Already running (pid $pid): http://$HOST:$PORT"; return 0; fi
  check
  mkdir -p logs
  step "Starting SiteGate studio"
  SITEGATE_BACKEND=$BACKEND KNOWLEDGE_BASE_URL="http://$HOST:$PORT/store/sitemap.xml" SHOPPING_FEED_URL="http://$HOST:$PORT/store/google-shopping.xml" nohup uv run -q python -m uvicorn sitegate.app:app --host "$HOST" --port "$PORT" >"$LOG_FILE" 2>&1 &
  echo $! >"$PID_FILE"
  for _ in $(seq 1 40); do
    if curl -fsS -m 1 "http://$HOST:$PORT/api/health" >/dev/null 2>&1; then
      ok "running at http://$HOST:$PORT (pid $(cat "$PID_FILE"), backend $BACKEND)"
      [[ $OPEN_BROWSER == 1 ]] && command -v open >/dev/null && open "http://$HOST:$PORT"
      return 0
    fi
    sleep 0.25
  done
  fail "server failed to start:"; tail -20 "$LOG_FILE"; return 1
}

stop() {
  if pid=$(running_pid); then
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill -TERM "$pid" 2>/dev/null || true
    rm -f "$PID_FILE"
    echo "SiteGate stopped."
  else
    echo "SiteGate is not running."
  fi
}

status() {
  if pid=$(running_pid); then
    echo "Running (pid $pid) at http://$HOST:$PORT"
    curl -fsS -m 2 "http://$HOST:$PORT/api/health" >/dev/null && echo "Health check: ok" || echo "Health check: unreachable"
  else
    echo "Not running."
  fi
}

case "$CMD" in
  check) check ;;
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) status ;;
  *) echo "usage: $0 {check|start|stop|restart|status} [--skip-tests] [--no-open] [--port N] [--fake]" >&2; exit 2 ;;
esac
