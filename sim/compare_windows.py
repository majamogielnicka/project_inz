"""
    Porownanie wariantow kappa, beta i okna filtru dla jednej spolki w jednym
    5-dniowym okresie (domyslnie PKN.WA); kazdy wariant zmienia jeden parametr.
    Zapisuje: results/windows_<ticker>/.
    Wymaga backtest.py; zaden inny plik go nie importuje.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # wykresy tylko do plikow, bez okna
import matplotlib.pyplot as plt
import pandas as pd
import yfinance as yf

from helpers.config import DATA_PERIOD
from sim.backtest import backtest, summarize

# zestawy: jeden parametr zmieniany wzgledem bazowego; R = 5 i L = 5 stale
BASE = {"kappa": 1.0, "beta": 0.2, "window": 30}
VARIANTS = [
    ("bazowy", {}),
    ("kappa = 0,5", {"kappa": 0.5}),
    ("kappa = 5", {"kappa": 5.0}),
    ("beta = 0,1", {"beta": 0.1}),
    ("beta = 0,3", {"beta": 0.3}),
    ("okno = 60", {"window": 60}),
    ("okno = 120", {"window": 120}),
]
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def parse_args():
    parser = argparse.ArgumentParser(description="Porownanie zestawow parametrow w jednym 5-dniowym oknie")
    parser.add_argument("ticker", nargs="?", default="PKN.WA")
    parser.add_argument("--start", default="2026-07-07", help="pierwszy dzien decyzji")
    parser.add_argument("--days", type=int, default=5)
    return parser.parse_args()


def main():
    args = parse_args()
    closes = yf.Ticker(args.ticker).history(period=DATA_PERIOD, interval="1d")["Close"].dropna()
    dates = [str(d.date()) for d in closes.index]
    prices = [float(p) for p in closes.values]
    start = next(i for i, d in enumerate(dates) if d >= args.start)
    end = start + args.days  # indeks sesji wyceny (dzien N+1)
    OUT = RESULTS_DIR / f"windows_{args.ticker.replace('.', '_')}"
    OUT.mkdir(parents=True, exist_ok=True)

    rows, curves = [], {}
    for name, change in VARIANTS:
        p = {**BASE, **change}
        window = max(p["window"], 5 + 5 + 1)
        result = backtest(prices[:end + 1], args.days, window, 5, [1, 2, 3, 4, 5],
                          p["kappa"], 10000.0, 0.0, p["beta"])
        s = summarize(result)
        days = pd.DataFrame(result["days"])
        first = days.iloc[0]
        # MAE 1 dzien: bledy prognozy 1-dniowej z dni decyzji (ceny znane do wyceny)
        mae_1d = s["mae_1d"]
        rows.append({
            "zestaw": name, "kappa": p["kappa"], "beta": p["beta"], "okno": p["window"],
            "MAE_1d": mae_1d,
            "plan_pred_%": first["plan_profit_pred_pct"],
            "wynik_%": s["return_pct"],
            "wynik_zl": s["profit"],
            "kupna": s["buys"], "sprzedaze": s["sells"],
            "min_akcje": s["min_stocks"],
            "min_gotowka": days["cash_after"].min(),
        })
        curves[name] = days["value_after"].values
        days.to_csv(OUT / f"{name.replace(' ', '_').replace(',', '').replace('=', '')}_days.csv", index=False)

    table = pd.DataFrame(rows).set_index("zestaw")
    table.to_csv(OUT / "summary.csv")
    print(table.round(3).T.to_string())

    figure, (ax_value, ax_bar) = plt.subplots(2, 1, figsize=(9, 8), height_ratios=[3, 2])
    x = list(range(1, args.days + 1))
    for name, values in curves.items():
        ax_value.plot(x, values - 10000, marker="o", label=name, linewidth=2.5 if name == "bazowy" else 1.2)
    ax_value.axhline(0, color="gray", linewidth=1)
    ax_value.set_xlabel("Sesja po dniu startu")
    ax_value.set_ylabel("Zysk portfela [zł]")
    ax_value.set_title(f"{args.ticker}: wynik 5 decyzji dla różnych zestawów parametrów")
    ax_value.legend(fontsize=8)
    ax_bar.bar(table.index, table["wynik_%"], color=["tab:blue" if n == "bazowy" else "tab:gray" for n in table.index])
    ax_bar.axhline(0, color="gray", linewidth=1)
    ax_bar.set_ylabel("Wynik po 5 decyzjach [%]")
    ax_bar.tick_params(axis="x", labelsize=8, rotation=30)
    figure.tight_layout()
    figure.savefig(OUT / "comparison.png", dpi=120)
    plt.close(figure)
    print(f"\nWyniki zapisane w {OUT}")


if __name__ == "__main__":
    main()
