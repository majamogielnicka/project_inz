import numpy as np
from scipy.optimize import linprog

from helpers.messages import RELAXATION_FAILED

LP_INFEASIBLE = 2  # kod statusu linprog: ograniczenia sa sprzeczne


def compute_delta_s(prices: list[float]) -> list[float]:
    """
        Delta_S_{k+1} = S_{k+1} - S_k

        przyjmuje: prices: [S_k, ..., S_{k+L}] - L+1 cen
        zwraca: wektor roznic cen, rozmiar (L,)
    """
    return np.diff(np.asarray(prices, dtype=float)).tolist()


def compute_account_value(money_input: float, number_of_stocks: float, price_of_stock_in_current_moment: float) -> float:
    """
        V_k = M_k + N_k * S_k

        zwraca: wartosc konta
    """
    return money_input + number_of_stocks * price_of_stock_in_current_moment


def compute_expected_profit(trades: list[float], stocks_before_trade: list[float], delta_s: list[float]) -> float:
    """
        FUNKCJA CELU

        sum_l (u_l + N_l) * Delta_S_{l+1}

        przyjmuje:
            trades: ile akcji kupic/sprzedac w kazdym dniu
            stocks_before_trade: liczba posiadanych akcji przed transakcja
            delta_s: roznice cen z compute_delta_s
        zwraca: zysk lub strata konta po L dniach; V_{k+L} - V_k
    """
    return float(np.dot(np.add(trades, stocks_before_trade), delta_s))


def compute_value_after_horizon(account_value: float, trades: list[float],
                                stocks_before_trade: list[float], delta_s: list[float]) -> float:
    """
        V_{k+L} = V_k + compute_expected_profit

        przyjmuje: account_value: obecna wartosc konta, reszta jak w compute_expected_profit
        zwraca: wartosc konta po L dniach
    """
    return account_value + compute_expected_profit(trades, stocks_before_trade, delta_s)


def build_lp_cost_vector(delta_s: list[float]) -> np.ndarray:
    """
        Wspolczynniki funkcji celu dla linprog. Zmienne: x = [u_0..u_{L-1}, N_0..N_{L-1}].
        Minus, bo linprog minimalizuje, a my maksymalizujemy zysk.

        przyjmuje: delta_s: roznice cen (L)
        zwraca: wektor c, rozmiar (2L,)
    """
    delta_s = np.asarray(delta_s, dtype=float)

    return -np.concatenate([delta_s, delta_s])  # np.concatenate: skleja tablice w jedna


def build_lp_problem(account_value: float, current_stocks: float, prices: list[float],
                     spend_lower: float, spend_upper: float) -> dict:
    """
        Sklada macierze LP dla linprog. Zmienne: x = [u_0..u_{L-1}, N_0..N_{L-1}].
        - equality_matrix, equality_values: N_0 = obecna liczba akcji, N_l = N_{l-1} + u_{l-1}
        - inequality_matrix, inequality_limits (3L x 2L):
            konto nie spada ponizej zera w zadnym dniu (V >= 0),
            wydatek u_l * S_l w przedziale [spend_lower, spend_upper]
        - variable_limits: u_l i N_l bez ograniczen (dozwolona krotka sprzedaz)

        przyjmuje:
            account_value: obecna wartosc konta [$]
            current_stocks: obecna liczba akcji
            prices: [S_k, ..., S_{k+L}] - dzisiejsza cena + prognoza
            spend_lower (<0), spend_upper (>0): limit wydatku na jeden dzien [$]
        zwraca: slownik z macierzami cost_vector, equality_matrix, equality_values, inequality_matrix, inequality_limits, variable_limits oraz L
    """
    prices = np.asarray(prices, dtype=float)
    delta_s = np.diff(prices)
    horizon = len(delta_s)  # L
    price_at_decision = prices[:-1]  # cena w dniu, w ktorym podejmujemy decyzje

    shifted = np.eye(horizon, k=-1)
    equality_matrix = np.hstack([-shifted, np.eye(horizon) - shifted])  
    equality_values = np.zeros(horizon)             
    equality_values[0] = current_stocks

    # -T diag(d): np.tril(np.ones) to macierz trojkatna dolna z jedynek
    negative_profit_matrix = -np.tril(np.ones((horizon, horizon))) * delta_s
    # W = diag(S_k, S_hat_{k+1}, ..., S_hat_{k+L-1}), 0 - macierz zerowa L x L
    price_matrix = np.diag(price_at_decision)
    zeros = np.zeros((horizon, horizon))
    inequality_matrix = np.vstack([
        np.hstack([negative_profit_matrix, negative_profit_matrix]),  # V >= 0
        np.hstack([price_matrix, zeros]),                              # u_l S_l <= spend_upper
        np.hstack([-price_matrix, zeros]),                             # -u_l S_l <= -spend_lower
    ])
    inequality_limits = np.concatenate([
        np.full(horizon, float(account_value)),
        np.full(horizon, float(spend_upper)),
        np.full(horizon, -float(spend_lower)),
    ])

    # linprog domyslnie zaklada zmienne >= 0, wiec trzeba jawnie zdjac ograniczenia
    variable_limits = [(None, None)] * (2 * horizon)
    return {"cost_vector": build_lp_cost_vector(delta_s), "equality_matrix": equality_matrix, "equality_values": equality_values,
            "inequality_matrix": inequality_matrix, "inequality_limits": inequality_limits, "variable_limits": variable_limits, "L": horizon}


def run_linprog(problem: dict):
    """
        Uruchamia linprog na slowniku z build_lp_problem.

        zwraca: wynik linprog (status: 0 - znaleziono rozwiazanie, 2 - ograniczenia sprzeczne)
    """
    # linprog: solver programowania liniowego, "highs" to jego szybka metoda
    return linprog(problem["cost_vector"], A_ub=problem["inequality_matrix"], b_ub=problem["inequality_limits"],
                   A_eq=problem["equality_matrix"], b_eq=problem["equality_values"],
                   bounds=problem["variable_limits"], method="highs")


def relax_spend_limits(problem: dict) -> tuple[dict, dict] | None:
    """
        Rozluznia limity wydatku, gdy LP nie ma rozwiazania. Pomocnicze LP szuka najmniejszych luzow
        (w sumie po horyzoncie), przy ktorych ograniczenia przestaja byc sprzeczne:
            min sum_l (s_up_l + s_low_l)
            spend_lower - s_low_l <= u_l * S_l <= spend_upper + s_up_l,   s_up, s_low >= 0
        Ograniczenia krytyczne (V >= 0 oraz N_l = N_{l-1} + u_{l-1}) zostaja bez zmian.

        przyjmuje: problem: slownik z build_lp_problem
        zwraca: (problem z rozluznionymi limitami, luzy), gdzie luzy to slownik
            upper, lower: o ile $ podniesiono limit kupna / sprzedazy w kazdym dniu, rozmiar (L,)
            albo None, gdy samo rozluznienie limitow wydatku nie wystarcza
    """
    horizon = problem["L"]
    constraints = problem["inequality_matrix"]
    limits = problem["inequality_limits"]

    # luzy wchodza tylko do wierszy limitow wydatku (ostatnie 2L), wiersze V >= 0 maja zera
    slack_matrix = np.vstack([np.zeros((horizon, 2 * horizon)), -np.eye(2 * horizon)])
    result = run_linprog({
        "cost_vector": np.concatenate([np.zeros(2 * horizon), np.ones(2 * horizon)]),
        "inequality_matrix": np.hstack([constraints, slack_matrix]),
        "inequality_limits": limits,
        "equality_matrix": np.hstack([problem["equality_matrix"], np.zeros((horizon, 2 * horizon))]),
        "equality_values": problem["equality_values"],
        "variable_limits": problem["variable_limits"] + [(0, None)] * (2 * horizon),
    })
    if not result.success:
        return None

    slacks = result.x[2 * horizon:]
    # minimalny zapas, zeby blad zaokraglen nie zrobil z dokladnych luzow znow sprzecznych ograniczen
    margin = 1e-6 * max(1.0, float(np.max(np.abs(limits))))
    slacks = np.where(slacks > margin, slacks, 0.0)
    relaxed_limits = limits.copy()
    relaxed_limits[horizon:] += slacks + margin

    return ({**problem, "inequality_limits": relaxed_limits},
            {"upper": slacks[:horizon].tolist(), "lower": slacks[horizon:].tolist()})


def solve_mpc_step(account_value: float, current_stocks: float, prices: list[float],
                   spend_lower: float, spend_upper: float, relax_if_infeasible: bool = False) -> dict:
    """
        Rozwiazuje LP z build_lp_problem (te same argumenty).

        przyjmuje dodatkowo:
            relax_if_infeasible: gdy ograniczenia sa sprzeczne, rozluznij limity wydatku
                (tylko w tym kroku, o najmniejsza potrzebna wartosc) i rozwiaz ponownie
        zwraca: slownik
            status: "ok" albo komunikat bledu solvera (wtedy brak reszty kluczy)
            relaxation: None albo luzy z relax_spend_limits, jesli limity trzeba bylo rozluznic
            u_sequence: ile akcji kupic/sprzedac w kazdym dniu, rozmiar (L,)
            N_sequence: liczba akcji przed transakcja w kazdym dniu, rozmiar (L,)
            objective: przewidywany zysk
            V_after: przewidywana wartosc konta po L dniach
    """
    problem = build_lp_problem(account_value, current_stocks, prices, spend_lower, spend_upper)
    result = run_linprog(problem)

    relaxation = None
    # przy ujemnej wartosci konta jedynym wyjsciem bylby duzy zakup na kredyt, wiec nie rozluzniamy
    if relax_if_infeasible and account_value >= 0 and result.status == LP_INFEASIBLE:
        relaxed = relax_spend_limits(problem)
        if relaxed is None:
            return {"status": RELAXATION_FAILED.format(error=result.message)}
        problem, relaxation = relaxed
        result = run_linprog(problem)

    if not result.success:
        return {"status": result.message}

    horizon = problem["L"]
    trades = result.x[:horizon].tolist()
    stocks_before_trade = result.x[horizon:].tolist()
    delta_s = compute_delta_s(prices)
    return {"status": "ok", "relaxation": relaxation, "u_sequence": trades, "N_sequence": stocks_before_trade,
            "objective": compute_expected_profit(trades, stocks_before_trade, delta_s),
            "V_after": compute_value_after_horizon(account_value, trades, stocks_before_trade, delta_s)}


def plan_from_ckf(price_history: list[float], money: float, number_of_stocks: float,
                  filter_orders: list[int], kappa: float,
                  weights: dict, days: int, spend_fraction: float = 0.10,
                  relax_if_infeasible: bool = False) -> dict:
    """
        Liczy prognoze cen na `days` dni i uruchamia
        solve_mpc_step z limitem wydatku +-spend_fraction * wartosc konta na dzien.

        przyjmuje:
            price_history: historia cen, ostatnia = dzisiejsza
            money: gotowka, number_of_stocks: liczba akcji
            weights: wagi modeli z run_ckf
            relax_if_infeasible: jak w solve_mpc_step
        zwraca: to samo co solve_mpc_step plus klucz
            prices: [dzisiejsza cena, prognoza...], rozmiar (days+1,)
    """
    from estimation.ckf import forecast_future_ckf

    forecast = forecast_future_ckf(price_history, filter_orders=filter_orders, kappa=kappa,
                                   weights=weights, days=days)
    prices = [price_history[-1]] + list(forecast)
    account_value = compute_account_value(money, number_of_stocks, prices[0])
    limit = spend_fraction * account_value
    plan = solve_mpc_step(account_value, number_of_stocks, prices, -limit, limit, relax_if_infeasible)
    plan["prices"] = prices
    return plan