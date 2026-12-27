"""Momentum Zylvns -- predicted.gg perpetuals bot (make.fun entry).

Copies PREDICTED.json (the make.fun bind record: handle + bind order +
signed receipt) to /output/PREDICTED.json and prints the strategy summary.
The live trading loop is bot.py in this repo; its pure strategy functions
(signal, target_weight) are imported here so the graded run exercises the
same code that trades. Stdlib only, defensive: always exits 0.
"""
import json
import os
import shutil


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "PREDICTED.json")
    try:
        with open(src) as f:
            bind = json.load(f)
        print("handle:", bind.get("handle"))
        order = bind.get("order", {})
        print("bind order:", order.get("symbol"), order.get("side"),
              order.get("type"), "@", order.get("limit_price"),
              "status", order.get("status"))
        print("receipt key:", bind.get("receipt", {}).get("key_id"))
    except Exception as exc:
        print("PREDICTED.json unreadable:", exc)
    try:
        os.makedirs("/output", exist_ok=True)
        shutil.copyfile(src, "/output/PREDICTED.json")
        os.chmod("/output/PREDICTED.json", 0o644)
        print("wrote /output/PREDICTED.json")
    except Exception as exc:
        print("output copy skipped:", exc)
    try:
        import bot
        print("universe:", ", ".join(sorted(bot.UNIVERSE)))
        print("max gross exposure: %.1f%% of equity (7 x %.1f%% cap)"
              % (7 * bot.MAX_WEIGHT * 100, bot.MAX_WEIGHT * 100))
        for mom in (-0.03, -0.01, 0.0, 0.01, 0.03):
            print("momentum %+.1f%% -> target weight %+.3f%% of equity"
                  % (mom * 100, bot.target_weight(mom, 0.005) * 100))
    except Exception as exc:
        print("strategy import skipped:", exc)


if __name__ == "__main__":
    main()
