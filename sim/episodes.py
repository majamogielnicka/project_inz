"""
    Wiele 5-dniowych okien: od kazdej daty startu nowy portfel, rozklad zwrotow dla kilku kappa
    (domyslnie PKO.WA).
    Zapisuje: results/episodes.csv, episodes_summary.csv, episodes.png.
    Wymaga backtest.py; zaden inny plik go nie importuje.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # wykresy tylko do plikow, bez okna
import matplotlib.pyplot as plt
import pandas as pd
import yfinance as yf

from helpers.config import NUM_OF_FILTERS, FILTER_WINDOW, DATA_PERIOD
from sim.backtest import backtest

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Wiele 5-dniowych okien: od kazdej daty startu swiezy portfel, "
                    "decyzje aplikacji przez N sesji, wycena po sesji N+1")
    parser.add_argument("tickers", nargs="*", default=["PKO.WA"])
    parser.add_argument("--from", dest="date_from", default="2026-07-01", help="pierwsza data startu")
    parser.add_argument("--to", dest="date_to", default="2026-10-31", help="ostatnia data startu")
    parser.add_argument("--days", type=int, default=5, help="liczba decyzji w jednym oknie")
    parser.add_argument("--kappas", type=float, nargs="+", default=[0.5, 1.0, 5.0])
    parser.add_argument("--horizon", type=int, default=5, help="horyzont L")
    parser.add_argument("--window", type=int, default=FILTER_WINDOW, help="okno filtru [sesje]")
    parser.add_argument("--filters", type=int, default=NUM_OF_FILTERS, help="liczba filtrow")
    parser.add_argument("--cash", type=float, default=10000.0)
    parser.add_argument("--stocks", type=float, default=0.0)
    parser.add_argument("--beta", type=float, default=0.10, help="limit transakcji jako czesc portfela")
    return parser.parse_args()


def run_episodes(ticker: str, args) -> list[dict]:
    """
        Dla kazdej sesji z przedzialu [--from, --to] jako dnia startu: swiezy portfel,
        `days` decyzji (dni 1..N), wycena po cenie zamkniecia sesji N+1.

        zwraca: liste slownikow, po jednym na okno i wartosc kappa
    """
    closes = yf.Ticker(ticker).history(period=DATA_PERIOD, interval="1d")["Close"].dropna()
    dates = [str(timestamp.date()) for timestamp in closes.index]
    prices = [float(price) for price in closes.values]
    filter_orders = list(range(1, args.filters + 1))
    window = max(args.window, args.horizon + args.filters + 1)

    episodes = []
    for start, date in enumerate(dates):
        # okno musi miec historie dla filtru i sesje N+1 do wyceny ostatniej decyzji
        if not args.date_from <= date <= args.date_to or start < window or start + args.days >= len(prices):
            continue
        for kappa in args.kappas:
            # ucinamy ceny po sesji N+1, wiec backtest symuluje dokladnie dni start..start+N-1
            result = backtest(prices[:start + args.days + 1], args.days, window, args.horizon,
                              filter_orders, kappa, args.cash, args.stocks, args.beta)
            days = result["days"]
            end_value = days[-1]["value_after"]
            planned = [day for day in days if day["plan_profit_real_pct"] is not None]
            episodes.append({
                "ticker": ticker,
                "kappa": kappa,
                "start": date,
                "last_decision": dates[start + args.days - 1],
                "valuation": dates[start + args.days],
                "end_value": end_value,
                "profit": end_value - args.cash - args.stocks * prices[start],
                "return_pct": 100 * (end_value / days[0]["value_before"] - 1),
                "buys": sum(day["trade"] > 1e-9 for day in days),
                "sells": sum(day["trade"] < -1e-9 for day in days),
                # przewidywany zysk planu z pierwszego dnia okna (plan na L dni)
                "first_plan_pred_pct": days[0]["plan_profit_pred_pct"],
                "first_plan_real_pct": days[0]["plan_profit_real_pct"],
                "plans_evaluated": len(planned),
            })
    return episodes


def main():
    args = parse_args()
    RESULTS_DIR.mkdir(exist_ok=True)

    episodes = []
    for ticker in args.tickers:
        print(f"{ticker}: okna {args.days}-dniowe, starty {args.date_from} .. {args.date_to}...")
        episodes += run_episodes(ticker, args)
    table = pd.DataFrame(episodes)
    table.to_csv(RESULTS_DIR / "episodes.csv", index=False)

    summary = table.groupby(["ticker", "kappa"]).agg(
        okna=("return_pct", "size"),
        dodatnie_pct=("return_pct", lambda values: 100 * (values > 0).mean()),
        sredni_zwrot_pct=("return_pct", "mean"),
        mediana_pct=("return_pct", "median"),
        najgorsze_pct=("return_pct", "min"),
        najlepsze_pct=("return_pct", "max"),
        sredni_zysk=("profit", "mean"),
    )
    summary.to_csv(RESULTS_DIR / "episodes_summary.csv")
    print(f"\nPortfel startowy: gotowka {args.cash:.0f}, akcje {args.stocks:.0f}; "
          f"{args.days} decyzji, wycena po sesji {args.days + 1}\n")
    print(summary.round(2).to_string())

    # wykres: rozklad zwrotow z okien dla kazdej spolki i kappa
    groups = [(f"{ticker}\nkappa={kappa:g}", group["return_pct"].values)
              for (ticker, kappa), group in table.groupby(["ticker", "kappa"])]
    figure, ax = plt.subplots(figsize=(max(6, 1.6 * len(groups)), 5))
    ax.boxplot([values for _, values in groups], tick_labels=[name for name, _ in groups])
    ax.axhline(0, color="gray", linewidth=1)
    ax.set_ylabel(f"Zwrot po {args.days} decyzjach [%]")
    ax.set_title(f"Rozkład zwrotów z okien {args.days}-dniowych (starty {args.date_from} .. {args.date_to})")
    figure.tight_layout()
    figure.savefig(RESULTS_DIR / "episodes.png", dpi=120)
    plt.close(figure)
    print(f"\nWyniki zapisane w {RESULTS_DIR}")


if __name__ == "__main__":
    main()
