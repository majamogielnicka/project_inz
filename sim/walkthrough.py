"""
    Symulacja krok po kroku dla jednej spolki: wypisuje w konsoli wagi, prognozy, plan i transakcje.
    Niczego nie zapisuje.
    Nie uzywa backtest.py (ma wlasna petle); zaden inny plik go nie importuje.
"""
import argparse

import numpy as np
import yfinance as yf

from estimation.ckf import run_ckf, train_filter
from control.cost_function import plan_from_ckf
from helpers.config import KAPPA, NUM_OF_FILTERS, FILTER_WINDOW, DATA_PERIOD


def parse_args():
    parser = argparse.ArgumentParser(description="Symulacja krok po kroku od wybranego dnia")
    parser.add_argument("ticker")
    parser.add_argument("--start", required=True, help="pierwszy dzien decyzji, np. 2026-09-01")
    parser.add_argument("--days", type=int, default=5, help="ile kolejnych sesji symulowac")
    parser.add_argument("--horizon", type=int, default=5, help="horyzont L")
    parser.add_argument("--window", type=int, default=FILTER_WINDOW, help="okno filtru [sesje]")
    parser.add_argument("--filters", type=int, default=NUM_OF_FILTERS, help="liczba filtrow")
    parser.add_argument("--kappa", type=float, default=KAPPA)
    parser.add_argument("--cash", type=float, default=10000.0)
    parser.add_argument("--stocks", type=float, default=0.0)
    parser.add_argument("--beta", type=float, default=0.10, help="limit transakcji jako czesc portfela")
    return parser.parse_args()


def fmt(values) -> str:
    return "[" + ", ".join(f"{value:.2f}" for value in values) + "]"


def main():
    args = parse_args()
    closes = yf.Ticker(args.ticker).history(period=DATA_PERIOD, interval="1d")["Close"].dropna()
    dates = [timestamp.date() for timestamp in closes.index]
    prices = [float(price) for price in closes.values]
    filter_orders = list(range(1, args.filters + 1))

    # indeks pierwszej sesji w dniu startu lub pozniej
    first = next(i for i, date in enumerate(dates) if str(date) >= args.start)
    cash, stocks = args.cash, args.stocks

    print(f"{args.ticker}: L={args.horizon}, okno={args.window} sesji, filtry={filter_orders}, "
          f"kappa={args.kappa}, beta={args.beta}")
    print(f"Portfel na start: gotowka {cash:.2f}, akcje {stocks:.2f}")

    for k in range(first, min(first + args.days, len(prices) - 1)):
        print("\n" + "=" * 78)
        print(f"DZIEN DECYZJI {dates[k]}  (cena zamkniecia S_k = {prices[k]:.2f})")
        print("=" * 78)

        # 1. dane: tylko ceny znane do dnia k
        history = prices[k - args.window + 1:k + 1]
        print(f"1. Dane: {args.window} sesji od {dates[k - args.window + 1]} do {dates[k]}")

        # 2. ocena filtrow na ostatnich L dniach okna
        weights, forecasts_on_window, window_prices = run_ckf(history, filter_orders, args.kappa, args.horizon)
        print(f"2. Ocena filtrow: uczone do {dates[k - args.horizon]}, prognoza na "
              f"{dates[k - args.horizon + 1]}..{dates[k]}")
        print(f"   faktyczne ceny:   {fmt(window_prices)}")
        for order in filter_orders:
            sse = float(np.sum((np.asarray(window_prices) - np.asarray(forecasts_on_window[order])) ** 2))
            print(f"   R={order}: prognoza {fmt(forecasts_on_window[order])}  "
                  f"suma kw. bledow {sse:8.2f}  waga {weights[order]:.3f}")

        # 3-4. prognoza zespolu i plan MPC
        value = cash + stocks * prices[k]
        plan = plan_from_ckf(history, cash, stocks, filter_orders, args.kappa, weights,
                             args.horizon, args.beta)
        # filtry uczone od nowa na calym oknie (do dnia k) prognozuja kolejne L dni
        print(f"3. Prognoza: filtry uczone do {dates[k]}, prognoza na kolejne {args.horizon} sesji")
        for order in filter_orders:
            kf, _ = train_filter(order, history, args.kappa)
            print(f"   R={order}: {fmt([kf.forecast(step) for step in range(1, args.horizon + 1)])}"
                  f"  x waga {weights[order]:.3f}")
        print(f"   zespol (suma wazona): {fmt(plan['prices'][1:])}")
        if plan["status"] != "ok":
            print(f"4. Solver nie znalazl planu ({plan['status']}), brak transakcji")
            trade = 0.0
        else:
            print(f"4. Plan MPC (V_k = {value:.2f}, limit transakcji {args.beta * value:.2f}):")
            print(f"   u = {fmt(plan['u_sequence'])}")
            print(f"   N = {fmt(plan['N_sequence'])}")
            print(f"   przewidywany zysk planu: {plan['objective']:.2f} "
                  f"({100 * plan['objective'] / value:.2f}%)")
            trade = plan["u_sequence"][0]

        # 5. wykonanie tylko pierwszej decyzji
        action = "KUP" if trade > 1e-9 else "SPRZEDAJ" if trade < -1e-9 else "TRZYMAJ"
        cash -= trade * prices[k]
        stocks += trade
        print(f"5. Wykonane: {action} {abs(trade):.2f} akcji po {prices[k]:.2f} "
              f"-> gotowka {cash:.2f}, akcje {stocks:.2f}")

        # 6. rozliczenie po prawdziwej cenie nastepnej sesji
        next_value = cash + stocks * prices[k + 1]
        print(f"6. Nastepna sesja {dates[k + 1]}: S = {prices[k + 1]:.2f} "
              f"(prognoza {plan['prices'][1]:.2f}), wartosc portfela {next_value:.2f} "
              f"({next_value - value:+.2f})")

    print(f"\nPortfel na koniec: gotowka {cash:.2f}, akcje {stocks:.2f}")


if __name__ == "__main__":
    main()
