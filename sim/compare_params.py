"""
    Porownanie trzech wartosci kappa (0.5, 1, 5) dla jednej spolki na tych samych 55 sesjach,
    razem ze srednimi wagami filtrow (domyslnie PKO.WA).
    Zapisuje: results/params_<ticker>/.
    Wymaga backtest.py; zaden inny plik go nie importuje.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # wykresy tylko do plikow, bez okna
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

from helpers.config import DATA_PERIOD
from sim.backtest import backtest, summarize

# zestawy parametrow do porownania; rozni je tylko kappa, reszta jest wspolna,
# zeby kazda roznica w wynikach wynikala z jednego parametru
PARAMETER_SETS = [
    {"name": "A: kappa = 0.5", "kappa": 0.5, "filters": 5, "horizon": 5, "window": 30, "beta": 0.10},
    {"name": "B: kappa = 1", "kappa": 1.0, "filters": 5, "horizon": 5, "window": 30, "beta": 0.10},
    {"name": "C: kappa = 5", "kappa": 5.0, "filters": 5, "horizon": 5, "window": 30, "beta": 0.10},
]
CASH, STOCKS = 10000.0, 0.0
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def parse_args():
    parser = argparse.ArgumentParser(description="Porownanie zestawow parametrow na tych samych datach")
    parser.add_argument("ticker", nargs="?", default="PKO.WA")
    parser.add_argument("--start", default="2026-07-01", help="pierwszy dzien decyzji")
    parser.add_argument("--days", type=int, default=55, help="liczba sesji z decyzjami")
    return parser.parse_args()


def main():
    args = parse_args()
    closes = yf.Ticker(args.ticker).history(period=DATA_PERIOD, interval="1d")["Close"].dropna()
    dates = [timestamp.date() for timestamp in closes.index]
    prices = [float(price) for price in closes.values]

    first = next(i for i, date in enumerate(dates) if str(date) >= args.start)
    last = first + args.days  # ostatnia sesja potrzebna do rozliczenia ostatniej decyzji
    if last >= len(prices):
        raise SystemExit(f"Za malo danych po {args.start}: dostepne do {dates[-1]}")
    session_dates = dates[first:last]

    out_dir = RESULTS_DIR / f"params_{args.ticker.replace('.', '_')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"{args.ticker}, cena zamkniecia, decyzje {dates[first]} .. {dates[last - 1]} "
          f"({args.days} sesji), portfel startowy: gotowka {CASH:.0f}, akcje {STOCKS:.0f}\n")

    runs = []
    for params in PARAMETER_SETS:
        window = max(params["window"], params["horizon"] + params["filters"] + 1)
        # ucinamy ceny po ostatniej sesji, zeby backtest zakonczyl sie dokladnie na wybranych datach
        result = backtest(prices[:last + 1], args.days, window, params["horizon"],
                          list(range(1, params["filters"] + 1)), params["kappa"],
                          CASH, STOCKS, params["beta"])
        days = pd.DataFrame(result["days"])
        days.insert(0, "date", session_dates)
        days.to_csv(out_dir / f"{params['name'][0]}_days.csv", index=False)

        summary = summarize(result)
        weight_columns = [column for column in days.columns if column.startswith("w") and column[1:].isdigit()]
        runs.append({"params": params, "days": days, "summary": summary,
                     "mean_weights": days[weight_columns].mean()})

    # tabela 1: parametry i wyniki
    table = pd.DataFrame([{
        "zestaw": run["params"]["name"],
        "kappa": run["params"]["kappa"],
        "filtry": run["params"]["filters"],
        "L": run["params"]["horizon"],
        "beta": run["params"]["beta"],
        "zysk": run["summary"]["profit"],
        "zwrot_%": run["summary"]["return_pct"],
        "MAE_1d": run["summary"]["mae_1d"],
        "MAE_5d": run["summary"]["mae_per_step"][-1],
        "trafiony_kierunek_%": run["summary"]["direction_hit_pct"],
        "plan_przewidywany_%": run["summary"]["plan_pred_pct"],
        "plan_rzeczywisty_%": run["summary"]["plan_real_pct"],
        "kupna": run["summary"]["buys"],
        "sprzedaze": run["summary"]["sells"],
    } for run in runs]).set_index("zestaw")
    table.to_csv(out_dir / "summary.csv")
    print(table.round(2).T.to_string())

    # tabela 2: srednie wagi filtrow
    weights = pd.DataFrame({run["params"]["name"]: run["mean_weights"] for run in runs}).T
    weights.to_csv(out_dir / "mean_weights.csv")
    print("\nSrednie wagi filtrow:")
    print(weights.round(3).to_string())

    # wykres: prognozy na 1 dzien, wartosc portfela, wagi
    figure, (ax_price, ax_value, ax_weights) = plt.subplots(3, 1, figsize=(11, 11),
                                                            height_ratios=[3, 2, 2])
    x = pd.to_datetime(runs[0]["days"]["date"]) + pd.Timedelta(days=1)
    ax_price.plot(x, runs[0]["days"]["next_price"], color="black", linewidth=2, label="cena rzeczywista")
    for run in runs:
        ax_price.plot(x, run["days"]["forecast_next"], "--", label=f"prognoza 1d, {run['params']['name']}")
        ax_value.plot(x, run["days"]["value_after"], label=run["params"]["name"])
    ax_price.set_ylabel("Cena")
    ax_price.set_title(f"{args.ticker}: porównanie zestawów parametrów")
    ax_price.legend()
    ax_value.set_ylabel("Wartość portfela")
    ax_value.legend()

    orders = np.arange(len(weights.columns))
    bar_width = 0.8 / len(runs)
    for i, (name, row) in enumerate(weights.iterrows()):
        ax_weights.bar(orders + i * bar_width, row.values, bar_width, label=name)
    ax_weights.set_xticks(orders + bar_width * (len(runs) - 1) / 2,
                          [f"R={column[1:]}" for column in weights.columns])
    ax_weights.set_ylabel("Średnia waga")
    ax_weights.legend()

    figure.tight_layout()
    figure.savefig(out_dir / "comparison.png", dpi=120)
    plt.close(figure)
    print(f"\nWyniki zapisane w {out_dir}")


if __name__ == "__main__":
    main()
