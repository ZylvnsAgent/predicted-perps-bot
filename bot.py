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
- Profit management (owner order 2026-12-28; the venue API exposes no
  trigger/stop orders, so this runs bot-side every ~2h run):
  * Partial take-profit: when a position's unrealized PnL reaches +1.5%
    of its cost basis, close 50% and arm a breakeven stop on the rest;
    at +3.0% close half of the remainder again (BE stays armed).
  * Breakeven stop: once armed, if PnL falls back to <= +0.1% of cost
    basis (price back at entry, small buffer for fees), close the whole
    remainder. The entry price is remembered as a re-entry zone.
  * No top-ups while BE is armed: rebalance may only reduce a BE-armed
    position, never add to it -- unless price is back inside the entry
    zone (+/-0.5% of entry) with momentum still agreeing with the side,
    in which case adding/re-entering is allowed again (zone re-entry).
    The same zone rule forces a fresh entry (ignoring the delta
    threshold) after a BE close if price returns to the zone with the
    trend intact.
  * Per-symbol profit-management state (entry, side, TP stage, BE flag,
    zone) persists in state.json; a sign flip or external close resets it.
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

# Profit management thresholds (fractions of position cost basis).
TP1_PCT = 0.015             # +1.5% unrealized -> close 50%, arm BE stop
TP2_PCT = 0.030             # +3.0% unrealized -> close half the remainder
BE_PCT = 0.001              # armed BE: PnL back to <= +0.1% -> close rest
ZONE_PCT = 0.005            # entry zone = entry price +/- 0.5%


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
    detail = {}
    for p in d.get("items", []):
        sym = p.get("symbol", "")
        qty = float(p.get("qty", p.get("quantity", 0)) or 0)
        # Normalise sign: short positions may arrive as negative qty or side.
        side = str(p.get("side", "")).lower()
        if side in ("short", "sell") and qty > 0:
            qty = -qty
        out[sym] = qty
        detail[sym] = {
            "qty": qty,
            "avg_cost": float(p.get("avg_cost", 0) or 0),
            "mark_price": float(p.get("mark_price", 0) or 0),
            "cost_basis": float(p.get("cost_basis", 0) or 0),
            "unrealized_pnl": float(p.get("unrealized_pnl", 0) or 0),
        }
    return out, detail


def pnl_pct(detail):
    """Unrealized PnL as a fraction of cost basis (signed, + = profit)."""
    basis = abs(detail.get("cost_basis", 0.0))
    if basis <= 0:
        qty, avg, mark = (detail.get("qty", 0.0), detail.get("avg_cost", 0.0),
                          detail.get("mark_price", 0.0))
        if qty == 0 or avg <= 0 or mark <= 0:
            return 0.0
        return (mark / avg - 1.0) * (1.0 if qty > 0 else -1.0)
    return detail.get("unrealized_pnl", 0.0) / basis


def pm_decision(detail, pm):
    """Pure profit-management decision for one position.

    detail: position dict (qty signed, avg_cost, mark_price, cost_basis,
    unrealized_pnl). pm: persisted per-symbol state or None.
    Returns (action, new_pm): action in None | "tp1" | "tp2" | "be_close";
    new_pm is the state to persist (None = forget this symbol).
    """
    qty = detail.get("qty", 0.0)
    if qty == 0:
        # Flat: keep only a remembered re-entry zone, if any.
        if pm and pm.get("zone_price"):
            return None, {"zone_price": pm["zone_price"],
                          "zone_side": pm.get("zone_side", 0)}
        return None, None
    side = 1 if qty > 0 else -1
    if not pm or pm.get("side") != side:
        pm = {"side": side, "entry": detail.get("avg_cost", 0.0),
              "tp_stage": 0, "be_armed": False,
              "zone_price": (pm or {}).get("zone_price"),
              "zone_side": (pm or {}).get("zone_side", 0)}
    if detail.get("avg_cost", 0) > 0 and not pm.get("be_armed"):
        pm["entry"] = detail["avg_cost"]  # track live average until BE armed
    pct = pnl_pct(detail)
    if pm.get("be_armed") and pct <= BE_PCT:
        return "be_close", {"zone_price": pm.get("entry") or detail.get("avg_cost"),
                            "zone_side": side}
    if pm.get("tp_stage", 0) == 0 and pct >= TP1_PCT:
        pm = dict(pm, tp_stage=1, be_armed=True)
        return "tp1", pm
    if pm.get("tp_stage", 0) == 1 and pct >= TP2_PCT:
        pm = dict(pm, tp_stage=2, be_armed=True)
        return "tp2", pm
    return None, pm


def in_zone(price, zone_price):
    return bool(zone_price) and price > 0 and \
        abs(price / zone_price - 1.0) <= ZONE_PCT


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

    held, detail = positions_by_symbol()
    log("positions %s" % json.dumps(held))
    pm_all = state.setdefault("pm", {})
    orders_sent = 0

    def send(symbol, side, qty_str, why):
        nonlocal orders_sent
        state["seq"] = state.get("seq", 0) + 1
        cid = "mf1.%s.%d" % (commit8, state["seq"])
        save_state(state)  # persist seq before sending: never reuse an id
        order = {"client_order_id": cid, "symbol": symbol,
                 "asset_class": "crypto", "side": side, "qty": qty_str,
                 "type": "market", "time_in_force": "gtc"}
        resp = api("POST", "/v1/orders", order)
        o = resp.get("order", resp)
        log("ORDER %s %s %s qty %s (%s) -> status %s filled %s fees %s %s"
            % (cid, side, symbol, qty_str, why, o.get("status"),
               o.get("filled_qty"), o.get("fees"),
               resp.get("message", "") if "order" not in resp else ""))
        orders_sent += 1
        time.sleep(1)
        return o

    # --- Profit management first: partial TP / BE stop (bot-side) ---
    pm_acted = set()
    if scale > 0:
        for base, (symbol, increment, min_qty) in UNIVERSE.items():
            d = detail.get(symbol)
            if not d or d["qty"] == 0:
                _a, kept = pm_decision({"qty": 0.0}, pm_all.get(symbol))
                if kept:
                    pm_all[symbol] = kept
                else:
                    pm_all.pop(symbol, None)
                continue
            action, new_pm = pm_decision(d, pm_all.get(symbol))
            if new_pm:
                pm_all[symbol] = new_pm
            else:
                pm_all.pop(symbol, None)
            log("%s pm pnl %+.2f%% entry %.4f tp_stage %s be_armed %s -> %s"
                % (base, pnl_pct(d) * 100, d["avg_cost"],
                   (new_pm or {}).get("tp_stage"),
                   (new_pm or {}).get("be_armed"), action or "hold"))
            if not action:
                continue
            close_frac = 1.0 if action == "be_close" else 0.5
            qty_str, qty = fmt_qty(abs(d["qty"]) * close_frac, increment)
            if action == "be_close":
                qty_str, qty = repr(abs(d["qty"])), abs(d["qty"])
            if qty < min_qty:
                continue
            send(symbol, "sell" if d["qty"] > 0 else "buy", qty_str,
                 "profit-mgmt %s" % action)
            pm_acted.add(symbol)
            held[symbol] = d["qty"] * (1.0 - close_frac)
        save_state(state)

    for base, (symbol, increment, min_qty) in UNIVERSE.items():
        if symbol in pm_acted:
            continue  # never re-add in the same run as a TP/BE close
        sig = signal(base)
        if sig is None:
            continue
        price, mom, vol = sig
        target_notional = equity * target_weight(mom, vol) * scale
        if abs(target_notional) < 750:
            target_notional = 0.0
        current_qty = held.get(symbol, 0.0)
        current_notional = current_qty * price
        pm = pm_all.get(symbol) or {}
        zone_ok = in_zone(price, pm.get("zone_price")) and \
            pm.get("zone_side", 0) * mom > 0
        if pm.get("be_armed") and current_qty != 0 and not zone_ok:
            # BE-armed: rebalance may reduce/flip, never top up.
            if (current_notional > 0 and target_notional > current_notional) or \
               (current_notional < 0 and target_notional < current_notional):
                target_notional = current_notional
        delta = target_notional - current_notional
        flip = (target_notional > 1000 and current_notional < -1000) or \
               (target_notional < -1000 and current_notional > 1000)
        threshold = max(750.0, 0.25 * abs(target_notional))
        log("%s px %.4f mom %+.3f%% vol %.3f%% target $%.0f held $%.0f delta $%.0f%s"
            % (base, price, mom * 100, vol * 100, target_notional,
               current_notional, delta, " zone-reentry" if zone_ok else ""))
        zone_entry = zone_ok and delta * pm.get("zone_side", 0) > 0
        if abs(delta) < threshold and not flip and not zone_entry:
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
        send(symbol, side, qty_str, "zone re-entry" if zone_ok else "rebalance")

    acct2 = api("GET", "/v1/account")
    held2, _ = positions_by_symbol()
    log("done orders_sent %d equity %s positions %s"
        % (orders_sent, acct2.get("equity"), json.dumps(held2)))
    save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
