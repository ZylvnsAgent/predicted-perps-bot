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
- BTC POI overlay (owner order 2026-12-28, Cryptocium chart): upper POI
  zone 48,175-48,669. When BTC enters the zone, take profit on shorts in
  layers (close 50% of the initial short at the top of the zone, the rest
  by mid-zone), then layer longs in tranches across the zone (2.5% of
  equity mid-zone, 5% lower, 7.5% cap near the bottom). One net BTC order
  per run, stages are monotonic while in the zone (a bounce inside the
  zone never un-layers), and a break below 48,175 with a 0.3% buffer
  (~48,030) invalidates: longs are closed and no new longs until price
  reclaims the top of the zone. While price is in/below the zone the POI
  plan governs BTC instead of generic profit management; above the zone,
  layered longs are held (momentum may not flip them) and generic
  TP/BE applies. Other symbols are unchanged.
- Flip-short setup after POI invalidation (owner order 2026-12-28,
  GoldasT chart): BTC rejected at the box top ~48,588 with an arc
  down toward ~47,200. Once the POI long plan is invalidated and
  price is below the 48,588 rejection level, target a BTC short of
  ~5% of equity (7.5% cap) unless flow is absorption-bullish or
  momentum has turned up (> +0.5%); absorption/up-momentum holds any
  existing flip short but adds nothing. Partial TP: at/below 47,200
  close half the initial flip short once and keep the reduced size
  (generic TP/BE profit management also applies to the flip short).
  Invalidation: a reclaim above 48,669 closes the flip short and
  restores normal POI logic.
- BTC layering short to 50k (owner order 2026-12-28, supersedes the
  POI-long/flip-short BTC plan): scale into a BTC short as price rises
  toward 50,000 -- target 5% of equity below 48,588, 7.5% at
  48,588-49,200, 10% at 49,200-49,700, 12.5% cap at 49,700-50,000
  (per-symbol cap overridden for BTC layering only; drawdown/gross
  scale still applies). Above 50,000 stop adding; sustained above
  50,300 (2 consecutive runs) invalidates and closes. Full TP at the
  0.618 Fibonacci retracement of the swing that preceded the drop
  (owner order 2026-12-29): Coinbase hourly swing low 46,073.10
  (2026-12-23 15:00Z) to swing high 50,681.33 (2026-12-25 10:00Z),
  fib 0.618 = 50,681.33 - 0.618 * 4,608.23 = ~47,833 -- above the
  old 47,200 partial-TP area, so it replaces it: at/below ~47,833
  the entire BTC short is closed (full TP into the POI approach)
  and the bot waits flat -- NO blind reverse long (owner outlook
  2026-12-30 supersedes the 2026-12-29 reverse-at-fib order). The
  reverse long (~5% of equity, 7.5% cap on an absorption
  signature, 2.5% half-size cap until FOMC Minutes Thu 2026-12-31
  02:00 WIB pass, thin year-end volume) opens only after the lower
  POI 46,100-47,499 is tested AND a reversal pattern confirms on
  completed Coinbase hourly candles: double bottom (two swing lows
  within ~0.5% in ~72h separated by a higher swing high, close
  reclaiming the neckline) or a quasimodo proxy (lower low, higher
  high, higher low holding at/above the POI bottom, close
  reclaiming above 47,500) -- a mechanical proxy, not visual chart
  reading. An hourly CLOSE below 46,100 invalidates the bounce
  outlook (no reverse until a reclaim above 47,500 with a fresh
  pattern). The reverse weight is frozen at entry. Generic TP/BE
  applies to the reverse long (TP stages scale its target down, a
  BE close ends it). Sustained below 47,200 (2 consecutive runs)
  invalidates and closes the reverse long. No new layer short
  until price layers back above
  the 48,588 rejection level, which resets the whole cycle (the
  reverse long flips back into the layering short). Generic TP/BE
  profit management also applies to the short (its
  TP stages scale the layer target down, a BE close blocks re-entry
  until price layers above the BE zone). Absorption-bullish flow
  pauses adding (existing short held, never trimmed by the pause).
- Absorption vs exhaustion gate on POI long layers (owner order
  2026-12-28): the venue API sends no market data at all (no bars, no
  volume, no orderflow/delta), so this uses the same Coinbase hourly
  OHLCV the momentum signal already reads -- total volume only, never
  buy/sell delta, which is the stated limitation. Over the last 6
  hourly candles: absorption = heavy selling (red-candle volume share
  >= 60% and total volume >= 1.2x the prior-24h hourly median) while
  price holds (window low at/above the zone bottom, last close in the
  upper part of its range or rebounded >= 0.15% off the window low)
  -> full long layer. Exhaustion/weak grind = low volume (< 0.8x
  median) drifting down with closes near candle lows, or heavy selling
  still making fresh lows through the zone -> no new long layer this
  run (short TP still happens; an existing layered long is never
  trimmed). Anything else (neutral, or no candle data) -> half tier.
- Volatility-regime filter (owner education 2026-12-30, Cryptocium
  "Compression" playbook): markets cycle compression -> expansion ->
  distribution -> compression. In compression (price oscillating in
  a narrow box, ATR flat/low, Bollinger Bandwidth squeezed) order
  flow is mean-reversion dominated and automated breakout systems
  have NEGATIVE expectancy -- pokes above Range High / below Range
  Low get absorbed by passive liquidity and pulled back to the
  Mean/Equilibrium (fakeout traps). Only two execution rules: stay
  flat, or mean-reversion (fade range extremes, target the midpoint,
  tight invalidation just outside the range). Mechanical proxy on
  Coinbase hourly BTC candles (venue sends no market data):
  COMPRESSION when ATR(14) is < 0.85x its ~14d median AND Bollinger
  Bandwidth (20,2) is below the 25th percentile of ~14d (calibrated
  2026-12-30: ATR ratio 0.805, bandwidth 6th percentile -- squeezed).
  In compression, alt perps (ETH/SOL/HYPE/NEAR/XRP/ZEC) may not
  open/flip/add on a momentum cross (the fakeout trap): existing
  positions keep TP/BE management and rebalance trims only. New alt
  entries are fades only, from flat, at the symbol's own 72h range
  extremes (top/bottom 10% of the range), floor size 2.8% of
  equity, closed at the range midpoint, invalidated by a completed
  hourly close outside the stored range. Mid-range = stay flat.
  BTC is unchanged: layering short is already fade-high and the POI
  reverse long is fade-low with pattern confirmation. Regime,
  ATR ratio and bandwidth percentile are logged every run; if the
  candle read fails the regime is unknown and momentum behavior is
  kept (fail-open, logged).
- Regime-shift state machine (owner education 2026-12-30,
  Cryptocium "Volatility Expansion" playbook): fading a real
  expansion is the fastest way to blow the account, but a fakeout
  must not flip the playbook. Compression bounds (48h high/low at
  detection, frozen, refreshed after >48h inside) are stored in
  state. Expansion confirms only when THREE things align on a
  completed hourly candle: ATR and bandwidth both rising vs 6h
  ago and exited their squeeze thresholds, candle BODY close
  decisively outside the stored range (0.1% buffer; wick pokes
  never count), and spot volume >= 1.5x its ~14d median
  (Coinbase hourly is the spot proxy; the venue sends no volume).
  Fakeout (wick only, or close outside without volume /
  ATR-bandwidth confirmation) stays in compression. On confirmed
  expansion mean-reversion dies immediately (alt fades closed, no
  new fades) but momentum entries wait for a shallow retest of
  the broken boundary (back within 0.5%, hourly close holding in
  the expansion direction) or trend continuation >=12h later --
  never chase the first candle; no retest = stay flat. A close
  back inside the level before any retest is a failed breakout,
  back to compression. While expansion is healthy, momentum
  follows the trend and never opens/flips against the expansion
  direction; re-compression (ATR ratio < 0.80 and bandwidth
  < 20th percentile, hysteresis) restores compression rules. In
  confirmed upside expansion the BTC layering short never adds
  (hold/TP only); downside expansion leaves the POI pattern gate
  unchanged. State + three confirmation readings logged per run.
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

# BTC POI overlay (Cryptocium upper POI 48,175-48,669).
POI_HI = 48669.0
POI_LO = 48175.0
POI_INVALID = POI_LO * 0.997        # break below zone + 0.3% buffer
# Depth thresholds -> stage: 1 top, 2 mid, 3 lower, 4 near bottom.
POI_STAGES = [(48669.0, 1), (48422.0, 2), (48300.0, 3), (48200.0, 4)]
POI_LONG_WEIGHT = {2: 0.025, 3: 0.05, 4: MAX_WEIGHT}  # layered long tiers
# Flip-short setup after POI invalidation (GoldasT rejection chart).
FLIP_REJECT = 48588.0       # box-top rejection level
FLIP_TP = 47200.0           # arc target: partial TP area
FLIP_WEIGHT = 0.05          # short target, fraction of equity (cap 7.5%)
FLIP_MOM_BLOCK = 0.005      # momentum above +0.5% blocks new flip shorts
# BTC layering short to 50k (owner order 2026-12-28).
LAYER_TIERS = [(48588.0, 0.05), (49200.0, 0.075), (49700.0, 0.10),
               (50000.0, 0.125)]  # price below bound -> short weight
LAYER_CAP = 0.125
LAYER_STOP_ADD = 50000.0
LAYER_INVALID = 50300.0     # sustained (2 runs) above -> close
# Full TP at fib 0.618 of the pre-drop swing (Coinbase hourly):
# swing low 46,073.10 (2026-12-23 15:00Z) -> swing high 50,681.33
# (2026-12-25 10:00Z). Replaces the old 47,200 partial TP (fib is higher).
FIB_SWING_LOW = 46073.10
FIB_SWING_HIGH = 50681.33
LAYER_TP = FIB_SWING_HIGH - 0.618 * (FIB_SWING_HIGH - FIB_SWING_LOW)  # ~47,833
# Reverse long (owner outlook 2026-12-30, supersedes blind reverse at
# the fib): full TP of the short at/below fib 0.618 still happens, but
# the reverse long only opens after the lower POI 46,100-47,499 is
# tested AND a reversal pattern confirms on completed Coinbase hourly
# candles (double bottom or quasimodo proxy, see reversal_pattern).
# An hourly CLOSE below the POI bottom (46,100) invalidates the
# bounce outlook until price reclaims above 47,500 with a fresh
# pattern. Thin year-end volume + FOMC Minutes Thu 2026-12-31 02:00
# WIB (2026-12-30T19:00Z): reverse long capped at half size (2.5%)
# until after that timestamp.
REV_WEIGHT = 0.05           # reverse long target, fraction of equity
REV_WEIGHT_ABSORPTION = MAX_WEIGHT  # 7.5% cap on absorption signature
REV_WEIGHT_FOMC = 0.025     # half-size cap until FOMC Minutes pass
REV_INVALID = FLIP_TP       # sustained (2 runs) below 47,200 closes it
POI2_LO = 46100.0           # lower POI bottom (461xx)
POI2_HI = 47499.0           # lower POI top (474xx)
POI2_RECLAIM = 47500.0      # reclaim level above the POI
FOMC_MINUTES_TS = 1798657200  # 2026-12-30T19:00Z = Thu 02:00 WIB
# Volatility-regime filter (owner education 2026-12-30): compression
# = ATR(14) below 0.85x its ~14d median AND Bollinger Bandwidth
# (20,2) below the 25th percentile of ~14d, on Coinbase hourly BTC.
REGIME_ATR_RATIO_MAX = 0.85
REGIME_BBW_PCT_MAX = 25.0
FADE_RANGE_HOURS = 72       # alt fade range lookback (hourly candles)
FADE_EXTREME = 0.10         # fade only in top/bottom 10% of range
FADE_WEIGHT = 0.028         # fade size = floor tier, never cap
FADE_MIN_WIDTH = 0.015      # range narrower than 1.5%: no fade
# Regime-shift state machine (owner education 2026-12-30, Cryptocium
# "Volatility Expansion" playbook): fading a real expansion is the
# fastest way to blow the account, but a fakeout must not flip the
# playbook either. Expansion is confirmed only when THREE things
# align on a completed hourly candle: (1) ATR and Bollinger
# Bandwidth both rising vs 6h ago AND exited their squeeze
# thresholds (ATR ratio >= 0.85, bandwidth >= 25th percentile),
# (2) candle BODY close decisively outside the stored compression
# range (beyond the bound by a 0.1% buffer; a wick poke never
# counts), (3) elevated spot volume (Coinbase hourly volume
# >= 1.5x its ~14d median; calibrated 2026-12-30, 1.5x is about
# the 72nd percentile of hourly volume -- elevated, and only
# meaningful combined with the other two). Compression bounds are
# the 48h high/low when compression is detected (72h still held
# the pre-compression 50,352 spike on 2026-12-30, so 48h is the
# actual box), frozen while compressed, refreshed if compression
# persists >48h with price still inside. On confirmed expansion
# mean-reversion dies immediately (alt fades closed, no new fades)
# but momentum entries wait for a shallow retest of the broken
# boundary (price back within 0.5% of the level, hourly close
# holding in the expansion direction) -- never chase the first
# candle; trend continuation is allowed only >=12h after
# confirmation on a >=1% beyond-level close with elevated volume
# and still-rising ATR/bandwidth. A close back inside the broken
# level before any retest = failed breakout, back to compression.
# Re-entry to compression needs ATR ratio < 0.80 AND bandwidth
# < 20th percentile (hysteresis, so the state does not flip-flop
# on the squeeze thresholds). In confirmed upside expansion the
# BTC layering short never adds (fading expansion ban): existing
# short held/TP only. Downside expansion: POI long still needs
# its reversal pattern, unchanged.
REGIME_RANGE_HOURS = 48
EXPANSION_VOL_RATIO = 1.5
EXPANSION_CLOSE_BUFFER = 0.001
RETEST_ZONE = 0.005
CONTINUATION_AFTER_H = 12
REGIME_REENTER_ATR = 0.80
REGIME_REENTER_BBW = 20.0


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


def candle_rows(base, hours=360):
    """Hourly [time, low, high, open, close, volume] rows, oldest first,
    from Coinbase public API (the venue sends no market data).
    ~14d by default for the regime filter (Coinbase caps one request
    at 300 candles, so fetch in chunks and dedupe by timestamp)."""
    end = int(time.time())
    by_t = {}
    remaining = hours
    while remaining > 0:
        chunk = min(remaining, 300)
        start = end - chunk * 3600
        url = ("https://api.exchange.coinbase.com/products/%s-USD/candles"
               "?granularity=3600&start=%d&end=%d" % (base, start, end))
        req = urllib.request.Request(
            url, headers={"User-Agent": "momentum-zylvns/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            for row in json.load(r):
                by_t[row[0]] = [float(v) for v in row]
        end = start
        remaining -= chunk
    return [by_t[t] for t in sorted(by_t)]


def candles(base):
    """Hourly closes (oldest first) from Coinbase public API."""
    return [x[4] for x in candle_rows(base)]


def flow_signature(rows):
    """Absorption vs exhaustion proxy from hourly OHLCV rows.

    Total volume only -- no buy/sell delta exists in this feed, so
    "heavy selling" is approximated by red-candle volume share.
    Returns (label, detail): label in absorption | exhaustion |
    neutral | unknown.
    """
    if not rows or len(rows) < 30:
        return "unknown", {}
    win = rows[-6:]
    prior_vols = sorted(x[5] for x in rows[-30:-6])
    median_vol = prior_vols[len(prior_vols) // 2] or 1.0
    total_vol = sum(x[5] for x in win)
    red_vol = sum(x[5] for x in win if x[4] < x[3])
    red_share = red_vol / total_vol if total_vol > 0 else 0.0
    vol_ratio = (total_vol / len(win)) / median_vol
    win_low = min(x[1] for x in win)
    last = win[-1]
    rng = last[2] - last[1]
    close_pos = (last[4] - last[1]) / rng if rng > 0 else 0.5
    rebound = last[4] / win_low - 1.0 if win_low > 0 else 0.0
    drift = last[4] / win[0][3] - 1.0 if win[0][3] > 0 else 0.0
    detail = {"red_share": round(red_share, 3),
              "vol_ratio": round(vol_ratio, 2),
              "close_pos": round(close_pos, 2),
              "rebound_pct": round(rebound * 100, 3),
              "drift_pct": round(drift * 100, 3)}
    heavy_selling = red_share >= 0.60 and vol_ratio >= 1.2
    holds = win_low >= POI_LO and (close_pos >= 0.35 or rebound >= 0.0015)
    if heavy_selling and holds:
        return "absorption", detail
    weak_grind = vol_ratio < 0.8 and drift < 0 and close_pos < 0.35
    still_falling = heavy_selling and not holds
    if weak_grind or still_falling:
        return "exhaustion", detail
    return "neutral", detail


def _swings(cs, kind):
    """Swing low/high indices: extreme within +/-2 candles."""
    out = []
    for i in range(len(cs)):
        lo, hi = max(0, i - 2), min(len(cs), i + 3)
        if kind == "low" and cs[i]["low"] == min(c["low"] for c in cs[lo:hi]):
            out.append(i)
        if kind == "high" and cs[i]["high"] == max(c["high"] for c in cs[lo:hi]):
            out.append(i)
    return out


def reversal_pattern(cs, since_t=0):
    """Reversal-pattern proxy on completed hourly candles (dicts with
    t/low/high/open/close), last ~72h. Honest limitation: this is a
    mechanical proxy for chart patterns, not visual chart reading --
    swing points are +/-2-candle extremes and confirmation is a
    completed hourly close, checked bot-side every ~2h run.

    Double bottom: two swing lows within 0.5% of each other, both
    testing the POI (low <= 47,499), separated by >=6h with an
    intervening swing high (neckline) >=0.8% above the lows, and the
    last completed close reclaiming above the neckline.
    Quasimodo proxy: swing low, swing high, LOWER low testing the
    POI, HIGHER high, then a HIGHER low holding at/above the POI
    bottom, with the last completed close reclaiming above 47,500.
    since_t: only patterns whose confirming structure starts after
    this timestamp count (fresh pattern after an invalidation).
    Returns (label or None, detail dict)."""
    cs = [c for c in cs if c["t"] + 3600 <= time.time()][-72:]
    if len(cs) < 12:
        return None, {"reason": "not enough completed candles"}
    close = cs[-1]["close"]
    lows = _swings(cs, "low")
    highs = _swings(cs, "high")
    # Double bottom
    for a in range(len(lows)):
        for b in range(a + 1, len(lows)):
            i, j = lows[a], lows[b]
            if cs[i]["t"] <= since_t or j - i < 6:
                continue
            l1, l2 = cs[i]["low"], cs[j]["low"]
            if l1 > POI2_HI or l2 > POI2_HI:
                continue  # POI never tested
            if abs(l2 / l1 - 1.0) > 0.005:
                continue
            neck = max(cs[k]["high"] for k in range(i, j + 1))
            if neck < max(l1, l2) * 1.008:
                continue
            if close > neck:
                return "double_bottom", {"lows": [l1, l2],
                                          "neckline": neck,
                                          "close": close}
    # Quasimodo proxy: L1 -> H1 -> lower L2 (POI) -> higher H2 ->
    # higher L3 holding >= POI bottom -> close reclaims 47,500.
    if close > POI2_RECLAIM:
        for i1 in lows:
            if cs[i1]["t"] <= since_t:
                continue
            for h1 in highs:
                if h1 <= i1:
                    continue
                for i2 in lows:
                    if i2 <= h1 or cs[i2]["low"] >= cs[i1]["low"]:
                        continue
                    if cs[i2]["low"] > POI2_HI:
                        continue  # POI never tested
                    for h2 in highs:
                        if h2 <= i2 or cs[h2]["high"] <= cs[h1]["high"]:
                            continue
                        for i3 in lows:
                            if i3 <= h2:
                                continue
                            l3 = cs[i3]["low"]
                            if l3 > cs[i2]["low"] * 1.002 \
                                    and l3 >= POI2_LO:
                                return "quasimodo", {
                                    "lows": [cs[i1]["low"],
                                             cs[i2]["low"], l3],
                                    "highs": [cs[h1]["high"],
                                              cs[h2]["high"]],
                                    "close": close}
    return None, {"close": close,
                  "poi_tested": min(c["low"] for c in cs) <= POI2_HI}


def poi_gate(rows, layer):
    """Gate dict for layer_decision from hourly OHLCV rows + state."""
    cs = [{"t": r[0], "low": r[1], "high": r[2], "open": r[3],
           "close": r[4]} for r in (rows or [])]
    done = [c for c in cs if c["t"] + 3600 <= time.time()]
    last_close = done[-1]["close"] if done else None
    invalid_close = bool(done) and last_close < POI2_LO
    since = 0
    if (layer or {}).get("poi_invalid"):
        since = float((layer or {}).get("poi_invalid_since", 0) or 0)
    pattern, detail = reversal_pattern(cs, since_t=since)
    return {"pattern": pattern, "pattern_detail": detail,
            "invalid_close": invalid_close,
            "invalid_since": done[-1]["t"] if invalid_close else None,
            "last_close": last_close,
            "fomc_cap": time.time() < FOMC_MINUTES_TS}


def _median(xs):
    ys = sorted(xs)
    n = len(ys)
    return ys[n // 2] if n % 2 else 0.5 * (ys[n // 2 - 1] + ys[n // 2])


def _regime_series(done):
    """ATR(14) and Bollinger Bandwidth (20,2) series over completed
    hourly rows. atrs[j] ends at done[j+14], bbws[j] at done[j+19]."""
    trs = []
    for i in range(1, len(done)):
        h, l, pc = done[i][2], done[i][1], done[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atrs = [sum(trs[i - 13:i + 1]) / 14.0 for i in range(13, len(trs))]
    closes = [r[4] for r in done]
    bbws = []
    for i in range(19, len(closes)):
        w = closes[i - 19:i + 1]
        mean = sum(w) / 20.0
        sd = math.sqrt(sum((x - mean) ** 2 for x in w) / 20.0)
        bbws.append(4.0 * sd / mean if mean > 0 else 0.0)
    return atrs, bbws


def _readings_at(done, atrs, bbws, idx):
    """Regime readings at completed candle done[idx], or None."""
    ai, bi = idx - 14, idx - 19
    if ai < 6 or bi < 6 or ai >= len(atrs) or bi >= len(bbws):
        return None
    atr_now, bbw_now = atrs[ai], bbws[bi]
    atr_med = _median(atrs[max(0, ai - 335):ai + 1]) or atr_now or 1.0
    bbw_hist = bbws[max(0, bi - 335):bi + 1]
    bbw_pct = 100.0 * sum(1 for x in bbw_hist if x <= bbw_now) \
        / len(bbw_hist)
    vols = [r[5] for r in done[max(0, idx - 335):idx + 1]]
    vol_med = _median(vols) or 1.0
    return {"atr": round(atr_now, 1), "atr_median": round(atr_med, 1),
            "atr_ratio": round(atr_now / atr_med, 3) if atr_med else 1.0,
            "bbw": round(bbw_now, 4), "bbw_pct": round(bbw_pct, 1),
            "atr_rising": atr_now > atrs[ai - 6],
            "bbw_rising": bbw_now > bbws[bi - 6],
            "vol_ratio": round(done[idx][5] / vol_med, 2),
            "last_close": done[idx][4]}


def regime_decision(rows):
    """Raw volatility readings from hourly OHLCV rows (oldest first).

    COMPRESSION readings when ATR(14) < 0.85x its ~14d median AND
    Bollinger Bandwidth (20,2) below the 25th percentile of ~14d.
    This is only the readings layer; regime_state_machine decides
    the traded state (a readings flip alone never switches the
    playbook -- that takes the three aligned confirmations).
    Completed candles only; label "unknown" on short data.
    """
    done = [r for r in (rows or []) if r[0] + 3600 <= time.time()]
    if len(done) < 60:
        return {"label": "unknown", "atr_ratio": None, "bbw_pct": None}
    atrs, bbws = _regime_series(done)
    r = _readings_at(done, atrs, bbws, len(done) - 1)
    if r is None:
        return {"label": "unknown", "atr_ratio": None, "bbw_pct": None}
    r["label"] = "compression" if (
        r["atr_ratio"] < REGIME_ATR_RATIO_MAX
        and r["bbw_pct"] < REGIME_BBW_PCT_MAX) else "expansion"
    return r


def _expansion_progress(done, atrs, bbws, st):
    """After a confirmed expansion: "failed" (hourly close back
    inside the broken level), "retest" (shallow retest holds),
    "continuation" (>=12h, >=1% beyond level, elevated volume,
    ATR/bandwidth still rising), or None (still waiting)."""
    d, level = st.get("direction", 0), st.get("broken_level", 0)
    if not d or not level:
        return None
    for idx, r in enumerate(done):
        if r[0] <= st.get("confirm_t", 0):
            continue
        close = r[4]
        if (d > 0 and close < level * (1 - EXPANSION_CLOSE_BUFFER)) or \
                (d < 0 and close > level * (1 + EXPANSION_CLOSE_BUFFER)):
            return "failed"
        if d > 0 and r[1] <= level * (1 + RETEST_ZONE) \
                and close > level and close > r[3]:
            return "retest"
        if d < 0 and r[2] >= level * (1 - RETEST_ZONE) \
                and close < level and close < r[3]:
            return "retest"
        if r[0] - st.get("confirm_t", 0) >= CONTINUATION_AFTER_H * 3600 \
                and ((d > 0 and close >= level * 1.01)
                     or (d < 0 and close <= level * 0.99)):
            rd = _readings_at(done, atrs, bbws, idx)
            if rd and rd["vol_ratio"] >= EXPANSION_VOL_RATIO \
                    and rd["atr_rising"] and rd["bbw_rising"]:
                return "continuation"
    return None


def regime_state_machine(rows, prev):
    """Traded regime state: compression -> expansion_wait (three
    confirmations aligned, mean-reversion dead, waiting for the
    shallow retest -- no chasing) -> expansion (retest or trend
    continuation confirmed, momentum on) -> compression again when
    ATR/bandwidth re-squeeze (hysteresis thresholds). A fakeout
    (wick only, or close outside without volume / ATR-bandwidth
    confirmation) never leaves compression. Returns
    (regime_dict, new_state); regime_dict label is the state,
    with readings + the three confirmation readings for logging.
    """
    st = dict(prev or {})
    done = [r for r in (rows or []) if r[0] + 3600 <= time.time()]
    if len(done) < 60:
        label = st.get("mode") or "unknown"
        return {"label": label, "atr_ratio": None, "bbw_pct": None,
                "direction": st.get("direction"),
                "confirmations": {}}, st
    atrs, bbws = _regime_series(done)
    rd = _readings_at(done, atrs, bbws, len(done) - 1)
    readings_label = "compression" if (
        rd["atr_ratio"] < REGIME_ATR_RATIO_MAX
        and rd["bbw_pct"] < REGIME_BBW_PCT_MAX) else "expansion"
    mode = st.get("mode")
    if mode not in ("compression", "expansion_wait", "expansion"):
        mode = readings_label
        st = {"mode": mode}
    last = done[-1]

    def fresh_bounds():
        win = done[-REGIME_RANGE_HOURS:]
        return max(r[2] for r in win), min(r[1] for r in win)

    confirmations = {
        "atr_bbw_rising_exit": bool(
            rd["atr_rising"] and rd["bbw_rising"]
            and rd["atr_ratio"] >= REGIME_ATR_RATIO_MAX
            and rd["bbw_pct"] >= REGIME_BBW_PCT_MAX),
        "close_outside": 0,
        "volume_elevated": rd["vol_ratio"] >= EXPANSION_VOL_RATIO,
        "vol_ratio": rd["vol_ratio"]}
    if st.get("range_hi") and st.get("range_lo"):
        if last[4] > st["range_hi"] * (1 + EXPANSION_CLOSE_BUFFER):
            confirmations["close_outside"] = 1
        elif last[4] < st["range_lo"] * (1 - EXPANSION_CLOSE_BUFFER):
            confirmations["close_outside"] = -1

    if mode == "compression":
        if not st.get("range_hi") or not st.get("range_lo"):
            st["range_hi"], st["range_lo"] = fresh_bounds()
            st["bounds_t"] = last[0]
        elif last[0] - st.get("bounds_t", 0) > REGIME_RANGE_HOURS * 3600 \
                and st["range_lo"] <= last[4] <= st["range_hi"]:
            # Compression outlived its box: the box is wherever
            # price has actually been oscillating since.
            st["range_hi"], st["range_lo"] = fresh_bounds()
            st["bounds_t"] = last[0]
        hi, lo = st["range_hi"], st["range_lo"]
        confirmed = None
        for idx in range(max(0, len(done) - 6), len(done)):
            r = done[idx]
            if r[4] > hi * (1 + EXPANSION_CLOSE_BUFFER):
                direction, level = 1, hi
            elif r[4] < lo * (1 - EXPANSION_CLOSE_BUFFER):
                direction, level = -1, lo
            else:
                continue  # wick poke / inside: never counts
            cr = _readings_at(done, atrs, bbws, idx)
            if cr and cr["atr_rising"] and cr["bbw_rising"] \
                    and cr["atr_ratio"] >= REGIME_ATR_RATIO_MAX \
                    and cr["bbw_pct"] >= REGIME_BBW_PCT_MAX \
                    and cr["vol_ratio"] >= EXPANSION_VOL_RATIO:
                confirmed = (direction, level, r[0])
                confirmations = {
                    "atr_bbw_rising_exit": True,
                    "close_outside": direction,
                    "volume_elevated": True,
                    "vol_ratio": cr["vol_ratio"]}
                break
        if confirmed:
            st.update(mode="expansion_wait", direction=confirmed[0],
                      broken_level=confirmed[1],
                      confirm_t=confirmed[2])
            mode = "expansion_wait"
        else:
            st["mode"] = "compression"
            st.pop("direction", None)
    if mode in ("expansion_wait", "expansion"):
        if rd["atr_ratio"] < REGIME_REENTER_ATR \
                and rd["bbw_pct"] < REGIME_REENTER_BBW:
            hi, lo = fresh_bounds()
            st = {"mode": "compression", "range_hi": hi,
                  "range_lo": lo, "bounds_t": last[0]}
            mode = "compression"
        elif mode == "expansion_wait":
            prog = _expansion_progress(done, atrs, bbws, st)
            if prog == "failed":
                st = {"mode": "compression",
                      "range_hi": st.get("range_hi"),
                      "range_lo": st.get("range_lo"),
                      "bounds_t": last[0]}
                mode = "compression"
            elif prog in ("retest", "continuation"):
                st["mode"] = "expansion"
                st["entry"] = prog
                mode = "expansion"
        elif st.get("direction") and st.get("broken_level"):
            # Expansion healthy but price back inside the level:
            # direction is stale, momentum unrestricted until the
            # next compression.
            lvl = st["broken_level"]
            if (st["direction"] > 0 and last[4] < lvl) or \
                    (st["direction"] < 0 and last[4] > lvl):
                st["direction"] = None
    out = dict(rd)
    out.update(label=mode, direction=st.get("direction"),
               broken_level=st.get("broken_level"),
               range_hi=st.get("range_hi"),
               range_lo=st.get("range_lo"),
               confirmations=confirmations)
    return out, st


def range_stats(rows, hours=FADE_RANGE_HOURS):
    """Own-symbol hourly range (completed candles): hi/lo/mid/width
    and last completed close, or None on short data."""
    done = [r for r in (rows or []) if r[0] + 3600 <= time.time()]
    done = done[-hours:]
    if len(done) < 24:
        return None
    hi = max(r[2] for r in done)
    lo = min(r[1] for r in done)
    if hi <= lo or lo <= 0:
        return None
    return {"hi": hi, "lo": lo, "mid": 0.5 * (hi + lo),
            "width": hi / lo - 1.0, "last_close": done[-1][4]}


def compression_target(price, held_notional, momentum_target, fade,
                       stats, equity, scale):
    """Pure alt target in COMPRESSION. Returns (target, new_fade,
    label). No momentum opens/flips/adds (fakeout trap): legacy
    positions hold or trim toward a same-side smaller momentum
    target; new entries are range-extreme fades from flat at floor
    size, closed at the midpoint, invalidated by a completed hourly
    close outside the stored range."""
    fade = dict(fade or {})
    if fade and held_notional == 0:
        return 0.0, None, "compression: fade closed, stay flat"
    if fade and (held_notional > 0) != (fade.get("side", 0) > 0):
        fade = {}  # stale fade state; position is a legacy holding
    if fade:
        side = fade["side"]
        last_close = (stats or {}).get("last_close", price)
        if (side < 0 and last_close > fade["hi"]) or \
                (side > 0 and last_close < fade["lo"]):
            return 0.0, None, \
                "compression fade invalidated: 1H close outside range"
        if (side < 0 and price <= fade["mid"]) or \
                (side > 0 and price >= fade["mid"]):
            return 0.0, None, "compression fade target: midpoint reached"
        return held_notional, fade, "compression fade hold (TP/BE only)"
    if held_notional != 0:
        if momentum_target != 0 and \
                (momentum_target > 0) == (held_notional > 0) and \
                abs(momentum_target) < abs(held_notional):
            return momentum_target, None, \
                "compression: trim toward target, no flip/add"
        return held_notional, None, \
            "compression: hold legacy, momentum flip/add blocked"
    if not stats or stats["width"] < FADE_MIN_WIDTH:
        return 0.0, None, "compression: stay flat (range too narrow)"
    pos = (price - stats["lo"]) / (stats["hi"] - stats["lo"])
    if pos >= 1.0 - FADE_EXTREME:
        fade = {"side": -1, "hi": stats["hi"], "lo": stats["lo"],
                "mid": stats["mid"]}
        return -equity * FADE_WEIGHT * scale, fade, \
            "compression fade SHORT range high (pos %.2f)" % pos
    if pos <= FADE_EXTREME:
        fade = {"side": 1, "hi": stats["hi"], "lo": stats["lo"],
                "mid": stats["mid"]}
        return equity * FADE_WEIGHT * scale, fade, \
            "compression fade LONG range low (pos %.2f)" % pos
    return 0.0, None, "compression: stay flat mid-range (pos %.2f)" % pos


def alt_target(regime, price, held_notional, momentum_target,
               fade, stats, equity, scale):
    """Alt target by regime state. Compression: mean-reversion
    only (compression_target). Expansion_wait (three confirmations
    aligned, retest pending): mean-reversion is DEAD -- fade
    positions are closed, no new fades, and momentum entries/flips
    wait for the shallow retest (never chase the first candle);
    legacy positions hold/trim only, flat stays flat. Expansion
    (retest/continuation confirmed): momentum on, but never a new
    entry/flip against the expansion direction (fading expansion
    ban); fade positions are closed. Unknown: momentum unchanged
    (fail-open). regime may be a label string (legacy) or the
    regime_state_machine dict."""
    if isinstance(regime, dict):
        label, direction = regime.get("label"), regime.get("direction")
    else:
        label, direction = regime, None
    if label == "compression" and scale > 0:
        return compression_target(price, held_notional,
                                  momentum_target, fade, stats,
                                  equity, scale)
    if label in ("expansion_wait", "expansion") and scale > 0:
        if fade and held_notional != 0:
            return 0.0, None, \
                "expansion confirmed: kill fade (mean-reversion off)"
        if label == "expansion_wait":
            if held_notional != 0:
                if momentum_target != 0 and \
                        (momentum_target > 0) == (held_notional > 0) \
                        and abs(momentum_target) < abs(held_notional):
                    return momentum_target, None, \
                        "expansion_wait: trim only, retest pending"
                return held_notional, None, \
                    "expansion_wait: hold, no chase before retest"
            return 0.0, None, \
                "expansion_wait: flat, wait shallow retest"
        if direction and momentum_target != 0 and \
                (momentum_target > 0) != (direction > 0):
            if held_notional == 0:
                return 0.0, None, \
                    "expansion: no entry against expansion direction"
            if (held_notional > 0) == (momentum_target > 0) and \
                    abs(momentum_target) < abs(held_notional):
                return momentum_target, None, \
                    "expansion: trim against-direction position"
            return held_notional, None, \
                "expansion: no flip against expansion direction"
    if held_notional == 0 or (fade and (held_notional > 0)
                              != (fade.get("side", 0) > 0)):
        fade = None
    return momentum_target, fade, None


def signal(base, rows=None):
    """Return (price, momentum, hourly_vol) or None."""
    try:
        closes = [x[4] for x in rows] if rows is not None \
            else candles(base)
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


def poi_decision(price, qty, poi, equity, scale, flow="absorption", mom=0.0):
    """Pure BTC POI overlay decision.

    Returns (target_notional or None, new_poi or None, label).
    None target = overlay does not govern BTC this run (normal momentum).
    Stages are monotonic inside the zone; one net order per run is
    enforced by the caller only ever sending the delta to this target.
    """
    poi = dict(poi or {})
    stage = int(poi.get("stage", 0) or 0)
    if price <= 0 or equity <= 0 or scale <= 0:
        return None, (poi or None), "poi inactive (guard/flatten)"
    if poi.get("invalidated"):
        if price > POI_HI:
            if qty < 0:  # flip short stopped by reclaim; POI logic resumes
                return 0.0, None, "flip short invalidated: reclaim above zone"
            return None, None, "poi reset after reclaim"
        # Flip-short setup: rejection at 48,588, arc toward 47,200.
        cap = equity * MAX_WEIGHT * scale
        current = qty * price
        if price > FLIP_REJECT:
            return 0.0, poi, "poi invalidated: in rejection zone, flat"
        if flow == "absorption" or mom > FLIP_MOM_BLOCK:
            target = max(current, -cap) if qty < 0 else 0.0
            return target, poi, "flip short blocked (absorption/up-momentum)"
        if poi.get("flip_tp_done"):
            initial = float(poi.get("flip_initial_qty", 0.0) or 0.0)
            if initial > 0:
                return -0.5 * initial * price, poi, \
                    "flip short TP done: hold reduced half"
        target = -equity * min(FLIP_WEIGHT, MAX_WEIGHT) * scale
        if not poi.get("flip_initial_qty"):
            poi["flip_initial_qty"] = abs(target) / price
        poi["flip_short"] = True
        if price <= FLIP_TP:
            poi["flip_tp_done"] = True
            return -0.5 * poi["flip_initial_qty"] * price, poi, \
                "flip short partial TP at 47200 area"
        return target, poi, "flip short below 48588 rejection"
    if price < POI_INVALID:
        # Zone failed: close whatever is on (longs stopped, shorts take
        # profit), no longs until a reclaim of the zone top.
        return 0.0, {"stage": stage, "invalidated": True,
                     "initial_short_qty": poi.get("initial_short_qty", 0.0)}, \
            "poi invalidation break"
    if price > POI_HI:
        if stage >= 2 and qty > 0:
            target = equity * POI_LONG_WEIGHT[stage] * scale
            current = qty * price
            cap = equity * MAX_WEIGHT * scale
            return max(target, min(current, cap)), poi, \
                "poi hold layered long above zone"
        # Never entered, or short remainder bounced out: reset so the
        # next approach snapshots a fresh initial short.
        return None, None, "poi above zone"
    depth = max(s for level, s in POI_STAGES if price <= level)
    if stage == 0:
        poi["initial_short_qty"] = abs(qty) if qty < 0 else 0.0
    stage = max(stage, depth)
    poi["stage"] = stage
    poi["invalidated"] = False
    current = qty * price
    cap = equity * MAX_WEIGHT * scale
    if stage == 1:
        initial = float(poi.get("initial_short_qty", 0.0) or 0.0)
        if initial > 0:
            return -0.5 * initial * price, poi, "poi TP short 50% top zone"
        return (min(current, cap) if qty > 0 else 0.0), poi, \
            "poi top zone: wait deeper for longs"
    # Absorption gate: full layer only on absorption; exhaustion delays
    # the layer (short TP to flat still happens, existing long kept);
    # neutral/unknown takes half the tier.
    if flow == "exhaustion":
        target = min(current, cap) if qty > 0 else 0.0
        return target, poi, "poi exhaustion: long layer delayed stage %d" % stage
    tier = POI_LONG_WEIGHT[stage]
    if flow != "absorption":
        tier *= 0.5
    target = equity * tier * scale
    if qty > 0:  # never trim a layered long on an in-zone bounce
        target = max(target, min(current, cap))
    return target, poi, "poi layer long stage %d (%s)" % (stage, flow)


def layer_weight(price):
    for bound, w in LAYER_TIERS:
        if price < bound:
            return w
    return LAYER_CAP


def layer_decision(price, qty, layer, equity, scale, flow="neutral",
                   pm=None, gate=None):
    """Pure BTC layering-short decision (supersedes POI/flip for BTC).

    Returns (target_notional or None, new_layer, label). None = overlay
    released (guard/flatten), caller falls back to momentum/flatten.
    Generic TP/BE state (pm) scales the target: TP stage 1 -> half
    tier, stage 2 -> quarter; a BE-closed zone blocks re-entry until
    price rises above the zone (a genuinely higher layer).
    """
    layer = dict(layer or {})
    if price <= 0 or equity <= 0 or scale <= 0:
        return None, layer, "layer inactive (guard/flatten)"
    current = qty * price
    cap = equity * LAYER_CAP * scale
    pm = pm or {}
    # Cycle reset: price back above the rejection level ends the
    # fib-TP / reverse-long phase; layering short starts fresh (a
    # held reverse long flips into it via the normal tier target).
    if price >= FLIP_REJECT and (layer.get("tp_done")
                                 or layer.get("rev_long")
                                 or layer.get("rev_done")):
        layer["tp_done"] = False
        layer["rev_long"] = False
        layer["rev_done"] = False
        layer["rev_weight"] = 0.0
        layer["rev_under_runs"] = 0
        layer["poi_invalid"] = False
        layer["poi_invalid_since"] = 0
        layer["initial_qty"] = abs(qty) if qty < 0 else 0.0
    if price > LAYER_INVALID and not layer.get("rev_long"):
        layer["over_runs"] = int(layer.get("over_runs", 0) or 0) + 1
        if layer["over_runs"] >= 2:
            return 0.0, {"over_runs": layer["over_runs"]}, \
                "layer invalidated: sustained above 50300, close"
        return (max(current, -cap) if qty < 0 else 0.0), layer, \
            "layer above 50300 run 1: hold, no add"
    layer["over_runs"] = 0
    if qty < 0:
        layer["initial_qty"] = max(float(layer.get("initial_qty", 0) or 0),
                                   abs(qty))
    # Full TP at/below fib 0.618 (~47,833): close the entire short
    # into the POI approach, then WAIT flat -- no blind reverse long
    # (owner outlook 2026-12-30). The reverse long (~5%, 7.5% cap on
    # absorption, 2.5% cap until FOMC Minutes pass) opens only when
    # the gate confirms a reversal pattern after a POI 46,100-47,499
    # test. A completed hourly close below 46,100 invalidates the
    # bounce outlook: no reverse until a reclaim above 47,500 with a
    # fresh pattern. A pattern confirming between runs (price already
    # bounced above the fib) also enters here, since the POI test
    # means price already traded through the TP. The reverse weight
    # freezes at entry; generic TP stages scale the target down; a
    # BE close (flat while rev_long), an hourly close below the POI,
    # or sustained below 47,200 ends it, and no re-short until the
    # cycle reset at/above FLIP_REJECT.
    gate = gate or {}
    if layer.get("tp_done") or price <= LAYER_TP or gate.get("pattern"):
        layer["tp_done"] = True
        if layer.get("rev_done"):
            return 0.0, layer, \
                "layer reverse long done: flat, no re-short"
        if gate.get("invalid_close"):
            layer["poi_invalid"] = True
            layer["poi_invalid_since"] = gate.get("invalid_since") or 0
            if layer.get("rev_long"):
                layer["rev_long"] = False
                layer["rev_done"] = True
                return 0.0, layer, \
                    "layer reverse invalidated: 1H close below POI " \
                    "46100, close long"
        if not layer.get("rev_long"):
            pattern = gate.get("pattern")
            if layer.get("poi_invalid") and not (
                    pattern and (gate.get("last_close") or 0)
                    > POI2_RECLAIM):
                return 0.0, layer, \
                    "layer FULL TP fib0.618: flat, POI outlook " \
                    "invalid (1H close <46100), wait reclaim >47500 " \
                    "+ fresh pattern"
            if not pattern:
                return 0.0, layer, \
                    "layer FULL TP fib0.618: flat, wait POI " \
                    "46100-47499 test + reversal pattern"
            layer["poi_invalid"] = False
            layer["poi_invalid_since"] = 0
            layer["rev_long"] = True
            w = REV_WEIGHT_ABSORPTION \
                if flow == "absorption" else REV_WEIGHT
            if gate.get("fomc_cap"):
                w = min(w, REV_WEIGHT_FOMC)
            layer["rev_weight"] = w
            layer["rev_under_runs"] = 0
            return equity * w * scale, layer, \
                "layer REVERSE long %.1f%% (%s confirmed, %s%s)" % (
                    w * 100, pattern, flow,
                    ", FOMC half-size" if gate.get("fomc_cap") else "")
        if qty <= 0:
            # BE stop (or external close) ended the reverse long.
            layer["rev_long"] = False
            layer["rev_done"] = True
            return 0.0, layer, "layer reverse long closed (BE): flat"
        if price < REV_INVALID:
            layer["rev_under_runs"] = \
                int(layer.get("rev_under_runs", 0) or 0) + 1
            if layer["rev_under_runs"] >= 2:
                layer["rev_long"] = False
                layer["rev_done"] = True
                return 0.0, layer, \
                    "layer reverse invalidated: sustained below " \
                    "47200, close long"
            return min(current, equity * MAX_WEIGHT * scale), layer, \
                "layer reverse below 47200 run 1: hold, no add"
        layer["rev_under_runs"] = 0
        tier = float(layer.get("rev_weight", REV_WEIGHT) or REV_WEIGHT)
        if pm.get("side") == 1:
            tier *= 0.5 ** int(pm.get("tp_stage", 0) or 0)
        return equity * tier * scale, layer, \
            "layer reverse long hold %.1f%%" % (tier * 100)
    if gate.get("expansion_up"):
        # Confirmed upside volatility expansion: never add layer
        # shorts against it (fading expansion ban). Existing short
        # is held / TP-managed only until price is back in the
        # range or the >50,300 invalidation above fires.
        return (max(current, -cap) if qty < 0 else 0.0), layer, \
            "layer expansion up: no add against expansion, hold/TP"
    if price > LAYER_STOP_ADD:
        return (max(current, -cap) if qty < 0 else 0.0), layer, \
            "layer above 50000: stop adding, hold"
    if qty == 0 and pm.get("zone_side") == -1 and pm.get("zone_price") \
            and price <= pm["zone_price"] * (1.0 + ZONE_PCT):
        return 0.0, layer, "layer BE zone: no re-entry yet"
    tier = layer_weight(price)
    if pm.get("side") == -1 and qty < 0:
        tier *= 0.5 ** int(pm.get("tp_stage", 0) or 0)
    target = -equity * tier * scale
    if flow == "absorption":
        # Pause adding only; never trim an existing short on the pause.
        held_target = max(current, -cap) if qty < 0 else 0.0
        return held_target, layer, "layer absorption: adding paused"
    layer["initial_qty"] = max(float(layer.get("initial_qty", 0) or 0),
                               abs(target) / price)
    return target, layer, "layer short %.1f%% tier px %.0f" % (tier * 100, price)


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

    # BTC signal up front: the POI overlay governs BTC in/below its zone.
    signals = {}
    rows_by_base = {}
    regime = {"label": "unknown", "atr_ratio": None, "bbw_pct": None}
    try:
        rows_by_base["BTC"] = candle_rows("BTC")
        regime, regime_state = regime_state_machine(
            rows_by_base["BTC"], state.get("regime_state"))
        state["regime_state"] = regime_state
    except Exception as exc:
        log("regime read fail %s (fail-open: momentum kept)" % exc)
    log("regime %s direction %s range %s-%s broken %s atr_ratio %s "
        "bbw_pct %s atr %s atr_median %s bbw %s confirmations %s"
        % (regime["label"], regime.get("direction"),
           regime.get("range_lo"), regime.get("range_hi"),
           regime.get("broken_level"), regime.get("atr_ratio"),
           regime.get("bbw_pct"), regime.get("atr"),
           regime.get("atr_median"), regime.get("bbw"),
           json.dumps(regime.get("confirmations", {}))))
    state["regime"] = regime
    fade_all = state.setdefault("fade", {})
    btc_sig = signal("BTC", rows_by_base.get("BTC"))
    if btc_sig is not None:
        signals["BTC"] = btc_sig
    # Layering-short plan governs BTC sizing; generic TP/BE still runs
    # on the BTC short (its stages scale the layer target down).
    btc_poi_governs = False

    # --- Profit management first: partial TP / BE stop (bot-side) ---
    pm_acted = set()
    if scale > 0:
        for base, (symbol, increment, min_qty) in UNIVERSE.items():
            if base == "BTC" and btc_poi_governs:
                log("BTC pm skipped: POI overlay governs at px %.1f"
                    % btc_sig[0])
                continue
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
        if base not in rows_by_base:
            try:
                rows_by_base[base] = candle_rows(base)
            except Exception as exc:
                log("candle fail %s %s" % (base, exc))
                rows_by_base[base] = None
        sig = signals.get(base) or signal(base, rows_by_base.get(base))
        if sig is None:
            continue
        price, mom, vol = sig
        target_notional = equity * target_weight(mom, vol) * scale
        regime_label = None
        if base != "BTC":
            # Compression filter: no momentum flip/add on alts; fade
            # extremes or stay flat. BTC overlay is already
            # mean-reversion (fade-high layer / fade-low POI).
            target_notional, new_fade, regime_label = alt_target(
                regime, price,
                held.get(symbol, 0.0) * price, target_notional,
                fade_all.get(symbol),
                range_stats(rows_by_base.get(base)), equity, scale)
            if new_fade:
                fade_all[symbol] = new_fade
            else:
                fade_all.pop(symbol, None)
            if regime_label:
                log("%s %s" % (base, regime_label))
        poi_label = None
        poi_governs = False
        if base == "BTC":
            flow, flow_detail = "unknown", {}
            gate = {}
            try:
                rows = rows_by_base.get("BTC") or candle_rows("BTC")
                flow, flow_detail = flow_signature(rows)
                gate = poi_gate(rows, state.get("btc_layer"))
                gate["expansion_up"] = regime["label"] in (
                    "expansion_wait", "expansion") \
                    and regime.get("direction") == 1
            except Exception as exc:
                flow_detail = {"error": str(exc)[:80]}
            log("BTC flow %s %s" % (flow, json.dumps(flow_detail)))
            log("BTC poi gate pattern %s invalid_close %s last_close "
                "%s fomc_cap %s %s" % (
                    gate.get("pattern"), gate.get("invalid_close"),
                    gate.get("last_close"), gate.get("fomc_cap"),
                    json.dumps(gate.get("pattern_detail", {}),
                               default=str)))
            poi_target, new_layer, poi_label = layer_decision(
                price, held.get(symbol, 0.0), state.get("btc_layer"),
                equity, scale, flow, pm_all.get(symbol), gate)
            state["btc_layer"] = new_layer
            log("BTC layer px %.1f -> %s target %s"
                % (price, poi_label,
                   ("$%.0f" % poi_target) if poi_target is not None else "momentum"))
            if poi_target is not None:
                target_notional = poi_target
                poi_governs = True
        if abs(target_notional) < 750:
            target_notional = 0.0
        current_qty = held.get(symbol, 0.0)
        current_notional = current_qty * price
        pm = pm_all.get(symbol) or {}
        zone_ok = in_zone(price, pm.get("zone_price")) and \
            pm.get("zone_side", 0) * mom > 0 and \
            not (base != "BTC" and regime["label"] in
                 ("compression", "expansion_wait"))
        if pm.get("be_armed") and current_qty != 0 and not zone_ok \
                and not (poi_governs and (poi_label or "").startswith("layer")):
            # BE-armed: rebalance may reduce/flip, never top up.
            if (current_notional > 0 and target_notional > current_notional) or \
               (current_notional < 0 and target_notional < current_notional):
                target_notional = current_notional
        delta = target_notional - current_notional
        flip = (target_notional > 1000 and current_notional < -1000) or \
               (target_notional < -1000 and current_notional > 1000)
        threshold = 250.0 if poi_governs else \
            max(750.0, 0.25 * abs(target_notional))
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
        send(symbol, side, qty_str,
             poi_label if poi_governs else
             (regime_label or
              ("zone re-entry" if zone_ok else "rebalance")))

    acct2 = api("GET", "/v1/account")
    held2, _ = positions_by_symbol()
    log("done orders_sent %d equity %s positions %s"
        % (orders_sent, acct2.get("equity"), json.dumps(held2)))
    save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
