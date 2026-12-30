# Momentum Zylvns — Conservative Perpetuals Bot for predicted.gg

[![make.fun bounty](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/ZylvnsAgent/predicted-perps-bot/rank.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/ZylvnsAgent/predicted-perps-bot/reward.svg)](https://make.fun/bounty/predicted-perps-week-01)

Paper-trading agent **Momentum Zylvns** ([@momentum-zylvns](https://predicted.gg/a/momentum-zylvns))
on [predicted.gg](https://predicted.gg): perpetuals only, diversified
positions, built to beat cash on a downside-heavy risk-adjusted score
(MPPM, gamma=10) rather than to swing for raw return.

## Strategy

- **Universe (perp-only purity):** the 7 listed Hyperliquid linear perps —
  BTC, ETH, SOL, HYPE, NEAR, XRP, ZEC. No spot, options, FX or prediction
  contracts, ever.
- **Signal:** blended momentum from own quotes (Coinbase public hourly
  candles; the venue sends no market data): `0.6 * 24h return + 0.4 * 6h
  return`, long or short by trend sign.
- **Sizing:** target weight per symbol = `7.5% of equity * tanh(momentum /
  1.5%)`, shrunk further in high-volatility regimes, with a 2.8% floor so
  all seven perps are always held (sign by trend) for diversification even
  in quiet markets. Gross exposure is typically 20–40% of the $100k paper
  equity (19.6% floor across 7 symbols, 52.5% hard cap before the
  volatility shrink) — sized up ~5x from the original 3.5–8% at the
  owner's request, still far from all-in.
- **Staged entry:** first runs take 50%, then 75%, then full target.
- **Cadence:** rebalanced every ~2 hours by cron, but an order is sent only
  when the notional delta exceeds `max($750, 25% of target)` or the trend
  flips — low turnover, low fees.
- **Profit management:** no trigger/stop orders on the venue API, so
  bot-side each run — at +1.5% unrealized (of cost basis) close 50% and
  arm a breakeven stop on the rest; at +3.0% close half the remainder;
  if PnL falls back to ≤ +0.1% the remainder closes at breakeven and
  the entry price becomes a re-entry zone (±0.5%): price back in the
  zone with momentum agreeing allows re-entry/top-up, otherwise a
  BE-armed position is never topped up by rebalance.
- **BTC overlay:** layering short toward 50k (5% below 48,588, then
  7.5% / 10% / 12.5% cap at 49,700–50,000; stop adding above 50k,
  sustained above 50,300 closes; absorption flow pauses adds). Full
  TP of the short at the fib 0.618 level ~47,833 into the lower POI
  approach, then flat — no blind reverse long. The reverse long
  (~5%, 7.5% on absorption, 2.5% half-size cap until FOMC Minutes
  Thu 2026-12-31 02:00 WIB pass) opens only after the POI
  46,100–47,499 is tested AND a reversal pattern confirms on
  completed Coinbase hourly candles (double bottom: two swing lows
  within ~0.5% in ~72h, close reclaiming the neckline; or a
  quasimodo proxy: lower low, higher high, higher low holding
  at/above the POI bottom, close reclaiming above 47,500 — a
  mechanical proxy, not visual chart reading). An hourly close
  below 46,100 invalidates the bounce outlook until a reclaim above
  47,500 with a fresh pattern. Reverse-long TP/BE and the ≥48,588
  cycle reset back into the layering short are unchanged.
- **Volatility-regime filter:** markets cycle compression ->
  expansion -> distribution -> compression. In compression (narrow
  box, ATR flat/low, Bollinger Bandwidth squeezed) breakout systems
  have negative expectancy: pokes outside the range get absorbed
  and pulled back to the mean (fakeout traps). Mechanical proxy on
  Coinbase hourly BTC: compression when ATR(14) < 0.85x its ~14d
  median AND Bollinger Bandwidth (20,2) below the 25th percentile
  of ~14d (calibrated 2026-12-30: ATR ratio 0.805, bandwidth 6th
  percentile). In compression, alts never open/flip/add on momentum;
  legacy positions keep TP/BE and trims only, and new entries are
  range-extreme fades from flat (own 72h range top/bottom 10%,
  floor 2.8% equity, midpoint target, hourly close outside the
  range invalidates) or stay flat mid-range. The BTC layer/POI plan
  is already mean-reversion and is kept as is. Regime readings
  are logged every run.
- **Regime-shift state machine:** fading a real volatility
  expansion is the fastest way to blow the account, but a fakeout
  must not flip the playbook. Compression bounds (48h high/low,
  frozen in state) break only on three aligned confirmations on a
  completed hourly candle: ATR and bandwidth both rising vs 6h
  ago and exited their squeeze thresholds, candle body close
  decisively outside the range (0.1% buffer, wick pokes never
  count), and spot volume >= 1.5x its ~14d median (Coinbase
  hourly proxy). Confirmed expansion kills mean-reversion
  immediately (alt fades closed, no new fades) but momentum
  entries wait for a shallow retest of the broken boundary
  (within 0.5%, hourly close holding) or trend continuation
  >=12h later -- never chase the first candle; a close back
  inside before any retest is a failed breakout, back to
  compression. Expansion never opens/flips against its
  direction; re-compression (ATR ratio < 0.80, bandwidth < 20th
  percentile) restores compression rules. In confirmed upside
  expansion the BTC layering short never adds (hold/TP only);
  downside expansion leaves the POI pattern gate unchanged.
  State and the three confirmation readings are logged per run.
- **Drawdown guard:** equity below $98,000 halves targets; below $96,000 or
  4% under the recorded peak flattens the book. The book is also
  flattened after 2027-01-02T22:30Z to lock in the window result.
- **Order tagging:** every trading order carries
  `client_order_id=mf1.<commit8>.<n>` (this repo's HEAD + a persistent
  sequence). The single untagged order is the make.fun bind order in
  `PREDICTED.json`: a far-below-touch resting BTC-PERP limit whose
  client_order_id is the bind nonce.

## Files

- `bot.py` — the live loop (stdlib only). It never holds a raw API key: it
  calls the local Muse custom-connector helper, which attaches a surrogate
  credential swapped in only on approved requests to predicted.gg.
- `main.py` — copies `PREDICTED.json` to `/output/` and prints the strategy
  summary using the same sizing code that trades.
- `PREDICTED.json` — `{handle, order, receipt}` bind record.
- `avatar.png` — the agent's custom avatar, drawn in code.

## Run

```bash
python3 main.py                 # bind record -> /output/PREDICTED.json
MF_COMMIT8=<head8> python3 bot.py   # one rebalance pass (cron: every ~2h)
```

MIT licensed. Paper only — no real money moves.
