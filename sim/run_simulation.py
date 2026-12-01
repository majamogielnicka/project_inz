"""
    Symulacja wielu spolek dla jednego zestawu parametrow (domyslnie 6 spolek, ostatnie 55 sesji).
    Zapisuje: results/<ticker>.png, results/<ticker>_days.csv, results/summary.csv.
    Wymaga backtest.py; zaden inny plik go nie importuje.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # wykresy tylko do plikow, bez okna
import matplotlib.pyplot as plt
import pandas as pd

from data.stock_data import get_stock_data, StockDataError
from helpers.config import KAPPA, NUM_OF_FILTERS, FILTER_WINDOW, DATA_PERIOD
from sim.backtest import backtest, summarize

DEFAULT_TICKERS = ["AAPL", "MSFT", "NVDA", "KO", "CDR.WA", "PKO.WA"]
RESULTS_DIR = Path(__file__).resolve().parent / "results"

# kolumny wypisywane w konsoli i ich polskie nazwy
COLUMN_NAMES = {
    "profit": "zysk",
    "return_pct": "zwrot [%]",
    "plan_pred_pct": "plan przewidywany [%]",
    "plan_real_pct": "plan rzeczywisty [%]",
    "plan_profitable_pct": "plany z zyskiem [%]",
    "mae_1d": "MAE 1 dzień",
    "mape_1d_pct": "MAPE 1 dzień [%]",
    "direction_hit_pct": "trafny kierunek [%]",
    "buys": "kupna",
    "sells": "sprzedaże",
}


def parse_args():
    parser = argparse.ArgumentParser(description="Symulacja wsteczna CKF + MPC dla wielu spolek")
    parser.add_argument("tickers", nargs="*", default=DEFAULT_TICKERS)
    parser.add_argument("--days", type=int, default=55, help="liczba symulowanych dni")
    parser.add_argument("--horizon", type=int, default=5, help="horyzont L")
    parser.add_argument("--window", type=int, default=FILTER_WINDOW, help="okno filtru [sesje]")
    parser.add_argument("--filters", type=int, default=NUM_OF_FILTERS, help="liczba filtrow")
    parser.add_argument("--kappa", type=float, default=KAPPA)
    parser.add_argument("--cash", type=float, default=10000.0)
    parser.add_argument("--stocks", type=float, default=0.0)
    parser.add_argument("--beta", type=float, default=0.10, help="limit transakcji jako czesc portfela")
    return parser.parse_args()


def save_plot(ticker: str, days: pd.DataFrame, path: Path):
    """
        Zapisuje wykres: cena i prognoza na 1 dzien, wartosc portfela, decyzje.
    """
    figure, (ax_price, ax_value, ax_trade) = plt.subplots(3, 1, figsize=(10, 9), sharex=True,
                                                          height_ratios=[3, 2, 1])
    ax_price.plot(days["day"] + 1, days["next_price"], label="cena rzeczywista")
    ax_price.plot(days["day"] + 1, days["forecast_next"], "--", label="prognoza na 1 dzień")
    ax_price.set_ylabel("Cena")
    ax_price.legend()
    ax_price.set_title(ticker)

    ax_value.plot(days["day"] + 1, days["value_after"], label="strategia MPC")
    ax_value.set_ylabel("Wartość portfela")
    ax_value.legend()

    colors = ["tab:green" if trade >= 0 else "tab:red" for trade in days["trade"]]
    ax_trade.bar(days["day"], days["trade"], color=colors)
    ax_trade.set_ylabel("u_k")
    ax_trade.set_xlabel("Dzień symulacji")

    figure.tight_layout()
    figure.savefig(path, dpi=120)
    plt.close(figure)


def main():
    args = parse_args()
    filter_orders = list(range(1, args.filters + 1))
    # filtr musi miec dosc sesji, zeby ocenic modele na oknie L
    window = max(args.window, args.horizon + args.filters + 1)
    RESULTS_DIR.mkdir(exist_ok=True)

    summaries = []
    for ticker in args.tickers:
        print(f"{ticker}: symulacja {args.days} dni...")
        try:
            prices = get_stock_data(ticker, DATA_PERIOD, "1d", "Close")
        except StockDataError as error:
            print(f"  pominiety: {error}")
            continue

        result = backtest(prices, args.days, window, args.horizon, filter_orders, args.kappa,
                          args.cash, args.stocks, args.beta)
        summary = summarize(result)

        days = pd.DataFrame(result["days"])
        file_name = ticker.replace("^", "").replace("=", "_")
        days.to_csv(RESULTS_DIR / f"{file_name}_days.csv", index=False)
        save_plot(ticker, days, RESULTS_DIR / f"{file_name}.png")

        mae_per_step = summary.pop("mae_per_step")
        summary.update({f"mae_{step}d": mae for step, mae in enumerate(mae_per_step, start=1)})
        summaries.append({"ticker": ticker, **summary})

    if not summaries:
        return

    table = pd.DataFrame(summaries).set_index("ticker")
    table.to_csv(RESULTS_DIR / "summary.csv")

    print()
    print(table[list(COLUMN_NAMES)].rename(columns=COLUMN_NAMES).rename_axis("spółka").round(2).to_string())
    print()
    print(f"Sredni zwrot strategii: {table['return_pct'].mean():.2f}%")
    print(f"Sredni zysk planu na {args.horizon} dni: przewidywany {table['plan_pred_pct'].mean():.2f}%, "
          f"rzeczywisty {table['plan_real_pct'].mean():.2f}%")
    print(f"Wyniki zapisane w {RESULTS_DIR}")


if __name__ == "__main__":
    main()
