"""
    Silnik symulacji: backtest (CKF + MPC dzien po dniu) i summarize (metryki).
    Sam niczego nie uruchamia ani nie zapisuje.
    Importuja go: run_simulation, compare_params, compare_windows, episodes.
"""
import numpy as np

from estimation.ckf import run_ckf
from control.cost_function import plan_from_ckf, compute_delta_s, compute_expected_profit


def backtest(prices: list[float], test_days: int, window: int, horizon: int,
             filter_orders: list[int], kappa: float, cash: float, stocks: float,
             spend_fraction: float) -> dict:
    """
        Symulacja wsteczna z przesuwnym horyzontem: w kazdym z `test_days` ostatnich dni
        uruchamia CKF + MPC tylko na cenach znanych do tego dnia, wykonuje pierwsza
        decyzje u_k po cenie S_k i przechodzi do dnia k+1 z prawdziwa cena.

        przyjmuje:
            prices: cala historia cen (od najstarszej)
            test_days: liczba symulowanych dni
            window: liczba sesji, na ktorych pracuje filtr w kazdym dniu
            horizon: L, dlugosc prognozy i okna oceny filtrow
            cash, stocks: stan portfela na poczatku symulacji
            spend_fraction: beta, limit transakcji jako czesc wartosci portfela
        zwraca: slownik
            days: lista slownikow, po jednym na dzien (cena, decyzja, portfel, prognoza)
            forecast_errors: bledy prognozy, forecast_errors[l-1] = bledy prognozy na l dni naprzod
    """
    prices = [float(price) for price in prices]
    first_day = len(prices) - test_days - 1
    if first_day + 1 < window:
        raise ValueError(f"Za malo danych: potrzeba {window + test_days} sesji, jest {len(prices)}")

    days = []
    forecast_errors = [[] for _ in range(horizon)]

    for k in range(first_day, len(prices) - 1):
        # filtr widzi tylko ceny do dnia k wlacznie
        history = prices[k - window + 1:k + 1]
        weights, _, _ = run_ckf(history, filter_orders, kappa, horizon)
        plan = plan_from_ckf(history, cash, stocks, filter_orders, kappa, weights, horizon, spend_fraction)
        forecast = plan["prices"][1:]

        # bledy prognozy liczymy tylko dla dni, ktore juz znamy
        for step in range(1, horizon + 1):
            if k + step < len(prices):
                forecast_errors[step - 1].append(prices[k + step] - forecast[step - 1])

        price_today, price_tomorrow = prices[k], prices[k + 1]
        value_before = cash + stocks * price_today

        # zysk calego planu na L dni: przewidywany przez model i rzeczywisty
        # (te same decyzje u_l, N_l, ale prawdziwe ceny z kolejnych L sesji)
        plan_profit_pred_pct, plan_profit_real_pct = None, None
        if plan["status"] == "ok" and k + horizon < len(prices):
            real_delta_s = compute_delta_s(prices[k:k + horizon + 1])
            real_profit = compute_expected_profit(plan["u_sequence"], plan["N_sequence"], real_delta_s)
            plan_profit_pred_pct = 100 * plan["objective"] / value_before
            plan_profit_real_pct = 100 * real_profit / value_before

        # realizowana jest tylko pierwsza decyzja (zasada przesuwnego horyzontu)
        trade = plan["u_sequence"][0] if plan["status"] == "ok" else 0.0

        cash -= trade * price_today
        stocks += trade
        value_after = cash + stocks * price_tomorrow

        days.append({
            "day": k - first_day,
            "price": price_today,
            "next_price": price_tomorrow,
            "forecast_next": forecast[0],
            "trade": trade,
            "stocks_after": stocks,
            "cash_after": cash,
            "value_before": value_before,
            "value_after": value_after,
            "plan_profit_pred_pct": plan_profit_pred_pct,
            "plan_profit_real_pct": plan_profit_real_pct,
            "solver_status": plan["status"],
            "best_order": max(weights, key=weights.get),
            # wagi wszystkich filtrow z tego dnia, np. w1 = waga filtru rzedu 1
            **{f"w{order}": weight for order, weight in weights.items()},
        })

    return {"days": days, "forecast_errors": forecast_errors}


def summarize(result: dict) -> dict:
    """
        Liczy podsumowanie symulacji: zysk oraz bledy prognozy.

        przyjmuje: result: wynik backtest
        zwraca: slownik z metrykami
    """
    days = result["days"]
    start_value = days[0]["value_before"]
    end_value = days[-1]["value_after"]

    one_day_errors = np.asarray(result["forecast_errors"][0])
    predicted_moves = np.array([day["forecast_next"] - day["price"] for day in days])
    actual_moves = np.array([day["next_price"] - day["price"] for day in days])
    trades = np.array([day["trade"] for day in days])
    # tylko dni, dla ktorych znamy ceny z calego horyzontu planu
    planned = [day for day in days if day["plan_profit_real_pct"] is not None]
    plan_pred = np.array([day["plan_profit_pred_pct"] for day in planned])
    plan_real = np.array([day["plan_profit_real_pct"] for day in planned])

    return {
        "start_value": start_value,
        "end_value": end_value,
        "profit": end_value - start_value,
        "return_pct": 100 * (end_value / start_value - 1),
        "plan_pred_pct": float(np.mean(plan_pred)),
        "plan_real_pct": float(np.mean(plan_real)),
        # odsetek planow, ktore na prawdziwych cenach faktycznie przyniosly zysk
        "plan_profitable_pct": float(100 * np.mean(plan_real > 0)),
        "mae_1d": float(np.mean(np.abs(one_day_errors))),
        "rmse_1d": float(np.sqrt(np.mean(one_day_errors ** 2))),
        "mape_1d_pct": float(100 * np.mean(np.abs(one_day_errors) / np.array([d["next_price"] for d in days]))),
        # trafiony kierunek: prognoza i rzeczywistosc maja ten sam znak zmiany ceny
        "direction_hit_pct": float(100 * np.mean(np.sign(predicted_moves) == np.sign(actual_moves))),
        "mae_per_step": [float(np.mean(np.abs(errors))) for errors in result["forecast_errors"]],
        "buys": int(np.sum(trades > 1e-9)),
        "sells": int(np.sum(trades < -1e-9)),
        "min_stocks": float(min(day["stocks_after"] for day in days)),
        "solver_failures": sum(day["solver_status"] != "ok" for day in days),
    }
