"""Momentum Zylvns: conservative diversified perpetuals bot for predicted.gg.

Paper only. Perp-only purity: every order is a Hyperliquid linear perpetual
(asset_class=crypto, instrument_type=perp). No spot, options, FX or prediction
contracts are ever touched.

Strategy (built to beat cash on a downside-heavy risk-adjusted score, e.g.
MPPM with gamma=10, where drawdowns are punished far more than upside is
rewarded):

- Universe: the 7 listed perps BTC, ETH, SOL, HYPE, NEAR, XRP, ZEC.
- Signal: blended momentum from own quotes (Coinbase public hourly candles,
  the venue sends no market data): 0.6 * 24h return + 0.4 * 6h return.
- Sizing: target weight per symbol = 7.5% of equity * tanh(momentum / 1.5%),
  shrunk further when hourly volatility is high, with a 2.8% floor so all
  seven perps are always held (sign by trend) for diversification even in
  quiet markets. Gross exposure is therefore roughly 20-40% of equity typically
  (7 x 2.8% floor = 19.6% minimum, 7 x 7.5% = 52.5% hard cap before the
  volatility shrink) -- diversified, long/short by trend sign, still far
  from all-in: a correlated 5% adverse move costs ~1-2% of equity.
- Staged entry: the first runs take 50%, then 75%, then full target
  (limits slippage / volume-cap partials).
- Rebalance cadence: every ~2 hours via cron, but an order is sent only when
  the notional delta exceeds max($750, 25% of target) or the trend flips, so
  turnover (and fees) stay low.
- Drawdown guard: equity below $98,000 halves all targets; below $96,000, or
  4% below the recorded peak, targets go to zero (flatten). Near the end
  of the scoring window (after 2027-01-02T22:30Z) the book is flattened to
  lock in the result instead of gambling the last hour.
- Every trading order is tagged client_order_id=mf1.<commit8>.<n> where
  commit8 is this repo's HEAD short hash and n is a persistent sequence.
  The one untagged order is the make.fun bind order (client_order_id is the
  bind nonce), a far-below-touch resting BTC-PERP limit that never fills.

Credentials: the bot never holds a raw API key. It calls the local Muse
custom-connector helper, which attaches a surrogate credential that is
swapped for the real key only on approved requests to predicted.gg.

Stdlib only.
"""
import json
import math
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timezone

HELPER = os.path.expanduser(
    "~/workspace/custom-connectors/custom.predicted-perps/bin/api.py")
PROVIDER = "custom.predicted-perps"
WORKDIR = os.path.expanduser("~/workspace/makefun/predicted-perps/work")
STATE_PATH = os.path.join(WORKDIR, "state.json")
LOG_PATH = os.path.join(WORKDIR, "bot.log")

# base -> (perp symbol, qty_increment, min_qty)
UNIVERSE = {
    "BTC": ("BTC-PERP.HYPERLIQUID", 0.00001, 0.00001),
    "ETH": ("ETH-PERP.HYPERLIQUID", 0.0001, 0.0001),
    "SOL": ("SOL-PERP.HYPERLIQUID", 0.01, 0.01),
    "HYPE": ("HYPE-PERP.HYPERLIQUID", 0.01, 0.01),
    "NEAR": ("NEAR-PERP.HYPERLIQUID", 0.1, 0.1),
    "XRP": ("XRP-PERP.HYPERLIQUID", 1.0, 1.0),
    "ZEC": ("ZEC-PERP.HYPERLIQUID", 0.01, 0.01),
}

MAX_WEIGHT = 0.075          # per symbol, fraction of equity
FLATTEN_AFTER = "2027-01-02T22:30:00Z"


def log(msg):
    line = "%s %s" % (datetime.now(timezone.utc).isoformat(), msg)
    print(line, flush=True)
    try:
        os.makedirs(WORKDIR, exist_ok=True)
        with open(LOG_PATH, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


def api(method, path, body=None):
    args = ["python3", HELPER, PROVIDER, method, path]
    if body is not None:
        args.append(json.dumps(body))
    r = subprocess.run(args, capture_output=True, text=True, timeout=90)
    try:
        return json.loads(r.stdout)
    except Exception:
        return {"error": "unparseable", "stdout": r.stdout[:500],
                "stderr": r.stderr[:500]}


def load_state():
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except Exception:
        return {"seq": 0, "runs": 0, "peak_equity": 100000.0,
                "commit8": os.environ.get("MF_COMMIT8", "")}


def save_state(state):
    os.makedirs(WORKDIR, exist_ok=True)
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=1)


def candles(base):
    """Hourly closes (oldest first) from Coinbase public API."""
    end = int(time.time())
    start = end - 50 * 3600
    url = ("https://api.exchange.coinbase.com/products/%s-USD/candles"
           "?granularity=3600&start=%d&end=%d" % (base, start, end))
    req = urllib.request.Request(url, headers={"User-Agent": "momentum-zylvns/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rows = json.load(r)  # [time, low, high, open, close, volume], newest first
    rows.sort(key=lambda x: x[0])
    return [float(x[4]) for x in rows]


def signal(base):
    """Return (price, momentum, hourly_vol) or None."""
    try:
        closes = candles(base)
    except Exception as exc:
        log("quote fail %s %s" % (base, exc))
        return None
    if len(closes) < 25:
        return None
    price = closes[-1]
    ret24 = price / closes[-25] - 1.0
    ret6 = price / closes[-7] - 1.0
    mom = 0.6 * ret24 + 0.4 * ret6
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 24, len(closes))]
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((x - mean) ** 2 for x in rets) / len(rets))
    return price, mom, vol


FLOOR_WEIGHT = 0.028  # always hold every perp at >=2.8% for diversification


def target_weight(mom, vol):
    w = MAX_WEIGHT * math.tanh(mom / 0.015)
    w /= (1.0 + vol * 30.0)  # shrink in high-vol regimes
    if abs(w) < FLOOR_WEIGHT:
        w = FLOOR_WEIGHT if mom >= 0 else -FLOOR_WEIGHT
    return w


def fmt_qty(qty, increment):
    steps = int(round(qty / increment))
    qty = steps * increment
    decimals = max(0, -int(math.floor(math.log10(increment)))) if increment < 1 else 0
    return ("%.*f" % (decimals, qty)).rstrip("0").rstrip(".") or "0", qty


def positions_by_symbol():
    d = api("GET", "/v1/positions")
    out = {}
    for p in d.get("items", []):
        sym = p.get("symbol", "")
        qty = float(p.get("qty", p.get("quantity", 0)) or 0)
        # Normalise sign: short positions may arrive as negative qty or side.
        side = str(p.get("side", "")).lower()
        if side in ("short", "sell") and qty > 0:
            qty = -qty
        out[sym] = qty
    return out, d


def main():
    state = load_state()
    commit8 = os.environ.get("MF_COMMIT8") or state.get("commit8", "")
    if not commit8:
        log("ABORT no commit8 (set MF_COMMIT8) - refusing untagged orders")
        return 1
    state["commit8"] = commit8

    acct = api("GET", "/v1/account")
    equity = float(acct.get("equity", 0) or 0)
    if equity <= 0:
        log("ABORT account read failed: %s" % json.dumps(acct)[:300])
        return 1
    state["peak_equity"] = max(state.get("peak_equity", equity), equity)
    state["runs"] = state.get("runs", 0) + 1

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    scale = 1.0
    reason = "normal"
    if state["runs"] == 1:
        scale, reason = 0.5, "staged-entry tranche 1/3"
    elif state["runs"] == 2:
        scale, reason = 0.75, "staged-entry tranche 2/3"
    if equity < 98000:
        scale, reason = min(scale, 0.5), "drawdown guard: halve"
    if equity < 96000 or equity < state["peak_equity"] * 0.96:
        scale, reason = 0.0, "drawdown guard: flatten"
    if now >= FLATTEN_AFTER:
        scale, reason = 0.0, "window end: flatten"
    log("run %d equity %.2f peak %.2f scale %.2f (%s)"
        % (state["runs"], equity, state["peak_equity"], scale, reason))

    held, _raw = positions_by_symbol()
    log("positions %s" % json.dumps(held))

    orders_sent = 0
    for base, (symbol, increment, min_qty) in UNIVERSE.items():
        sig = signal(base)
        if sig is None:
            continue
        price, mom, vol = sig
        target_notional = equity * target_weight(mom, vol) * scale
        if abs(target_notional) < 750:
            target_notional = 0.0
        current_qty = held.get(symbol, 0.0)
        current_notional = current_qty * price
        delta = target_notional - current_notional
        flip = (target_notional > 1000 and current_notional < -1000) or \
               (target_notional < -1000 and current_notional > 1000)
        threshold = max(750.0, 0.25 * abs(target_notional))
        log("%s px %.4f mom %+.3f%% vol %.3f%% target $%.0f held $%.0f delta $%.0f"
            % (base, price, mom * 100, vol * 100, target_notional,
               current_notional, delta))
        if abs(delta) < threshold and not flip:
            continue
        if target_notional == 0.0 and current_qty != 0.0:
            qty = abs(current_qty)  # exact close
            side = "sell" if current_qty > 0 else "buy"
            qty_str = repr(qty)
        else:
            side = "buy" if delta > 0 else "sell"
            qty_str, qty = fmt_qty(abs(delta) / price, increment)
            if qty < min_qty:
                continue
        state["seq"] = state.get("seq", 0) + 1
        cid = "mf1.%s.%d" % (commit8, state["seq"])
        save_state(state)  # persist seq before sending: never reuse an id
        order = {"client_order_id": cid, "symbol": symbol,
                 "asset_class": "crypto", "side": side, "qty": qty_str,
                 "type": "market", "time_in_force": "gtc"}
        resp = api("POST", "/v1/orders", order)
        o = resp.get("order", resp)
        log("ORDER %s %s %s qty %s -> status %s filled %s fees %s %s"
            % (cid, side, symbol, qty_str, o.get("status"),
               o.get("filled_qty"), o.get("fees"),
               resp.get("message", "") if "order" not in resp else ""))
        orders_sent += 1
        time.sleep(1)

    acct2 = api("GET", "/v1/account")
    held2, _ = positions_by_symbol()
    log("done orders_sent %d equity %s positions %s"
        % (orders_sent, acct2.get("equity"), json.dumps(held2)))
    save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
