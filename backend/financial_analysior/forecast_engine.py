"""
Module 3c: Financial Forecast & Sensitivity Analysis
Term Loan mode: 3-statement forecast, DSCR curve, sensitivity analysis.
Pure code, zero LLM for calculations.
"""
import math
from typing import Optional
from .calculation_engine import _safe, _div, _get, _get_ebitda

LOCALE_TAX_RATES = {"tw": 0.20, "hk": 0.165, "cn": 0.25, "sg": 0.17}


def compute_repayment_schedule(loan_config: dict) -> list:
    """
    Compute annual repayment schedule for the loan.
    Returns list of {year, opening_balance, principal, interest, total_payment, closing_balance}
    """
    amount = loan_config["amount"]
    rate = loan_config["interest_rate"]
    tenor = loan_config["tenor_years"]
    repayment_type = loan_config.get("repayment_type", "equal_principal")
    grace_period_months = loan_config.get("grace_period_months", 0)
    grace_years = grace_period_months / 12

    schedule = []
    balance = amount

    for year in range(1, tenor + 1):
        opening = balance
        in_grace = year <= grace_years

        if in_grace:
            # Grace period: interest only
            interest = opening * rate
            principal = 0
        elif repayment_type == "equal_principal":
            repay_years = tenor - grace_years
            principal = amount / repay_years
            interest = opening * rate
        elif repayment_type == "annuity":
            repay_years = tenor - grace_years
            if rate == 0:
                annuity = amount / repay_years
            else:
                annuity = amount * (rate * pow(1 + rate, repay_years)) / (pow(1 + rate, repay_years) - 1)
            interest = opening * rate
            principal = min(annuity - interest, opening)
        elif repayment_type == "bullet":
            interest = opening * rate
            principal = amount if year == tenor else 0
        else:
            raise ValueError(f"Unknown repayment type: {repayment_type}")

        principal = max(0, _safe(principal))
        interest = _safe(interest)
        closing = _safe(opening - principal)

        schedule.append({
            "year": year,
            "opening_balance": _safe(opening),
            "principal": principal,
            "interest": interest,
            "total_payment": _safe(principal + interest),
            "closing_balance": closing,
            "in_grace": in_grace
        })
        balance = closing

    return schedule


def build_assumptions_panel(historical_data: dict, periods: list, locale: str, loan_config: dict) -> dict:
    """
    Build the default assumptions panel from historical data.
    Uses 3-year averages where available.
    """
    def _avg(vals):
        clean = [v for v in vals if v is not None and v != 0]
        return sum(clean) / len(clean) if clean else None

    def _hist_values(code, transform=None):
        vals = []
        for p in periods:
            v = _get(historical_data.get(p, {}), code)
            if transform and v is not None:
                v = transform(v)
            vals.append(v)
        return vals

    rev_vals = _hist_values("REVENUE")
    rev_yoy = []
    for i in range(1, len(rev_vals)):
        if rev_vals[i] and rev_vals[i-1] and rev_vals[i-1] != 0:
            rev_yoy.append((rev_vals[i] - rev_vals[i-1]) / abs(rev_vals[i-1]))

    gm_vals = []
    for p in periods:
        d = historical_data.get(p, {})
        gp = _get(d, "GROSS_PROFIT")
        rev = _get(d, "REVENUE")
        if gp and rev and rev != 0:
            gm_vals.append(gp / rev)

    def _ratio(num_code, denom_code):
        vals = []
        for p in periods:
            d = historical_data.get(p, {})
            n = _get(d, num_code)
            denom = _get(d, denom_code)
            if n is not None and denom and denom != 0:
                vals.append(n / denom)
        return vals

    selling_r = _ratio("SELLING_EXPENSE", "REVENUE")
    ga_r = _ratio("GA_EXPENSE", "REVENUE")
    rd_r = _ratio("RD_EXPENSE", "REVENUE")
    ar_days = [_get(historical_data.get(p, {}), "ACCOUNTS_RECEIVABLE", default=0) / max(_get(historical_data.get(p, {}), "REVENUE") or 1, 1) * 365 for p in periods]
    inv_days = [_get(historical_data.get(p, {}), "INVENTORY", default=0) / max(_get(historical_data.get(p, {}), "COGS") or 1, 1) * 365 for p in periods]
    ap_days = [_get(historical_data.get(p, {}), "ACCOUNTS_PAYABLE", default=0) / max(_get(historical_data.get(p, {}), "COGS") or 1, 1) * 365 for p in periods]
    capex_r = [abs(_get(historical_data.get(p, {}), "CAPEX") or 0) / max(_get(historical_data.get(p, {}), "REVENUE") or 1, 1) for p in periods]

    # Depreciation life estimate from DA/FixedAssets
    depr_vals = []
    for p in periods:
        d = historical_data.get(p, {})
        da = _get(d, "DEPRECIATION_AMORTIZATION")
        fa = _get(d, "FIXED_ASSETS")
        if da and fa and da != 0:
            depr_vals.append(fa / da)

    # Tax rates
    tax_vals = []
    for p in periods:
        d = historical_data.get(p, {})
        tax = _get(d, "INCOME_TAX")
        ebt = _get(d, "EBT")
        if tax is not None and ebt and ebt > 0:
            tax_vals.append(tax / ebt)

    default_tax = _avg(tax_vals) or LOCALE_TAX_RATES.get(locale, 0.20)
    latest_rev = rev_vals[-1] if rev_vals else None

    # CAGR for rev growth default
    if len(rev_vals) >= 3 and rev_vals[0] and rev_vals[-1] and rev_vals[0] > 0:
        n = len(rev_vals) - 1
        cagr = pow(rev_vals[-1] / rev_vals[0], 1 / n) - 1
    else:
        cagr = _avg(rev_yoy) or 0.05

    return {
        "income_statement": {
            "REV_GROWTH": {
                "default": round(cagr, 4),
                "unit": "% YoY",
                "locked": False,
                "label": "Revenue Growth Rate",
                "history": [round(v, 4) for v in rev_yoy],
                "per_year": None,
            },
            "GROSS_MARGIN_F": {
                "default": round(_avg(gm_vals) or 0.30, 4),
                "unit": "%",
                "locked": False,
                "label": "Gross Margin",
                "history": [round(v, 4) for v in gm_vals],
            },
            "SELLING_RATIO_F": {
                "default": round(_avg(selling_r) or 0.05, 4),
                "unit": "% of Rev",
                "locked": False,
                "label": "Selling Expense Ratio",
                "history": [round(v, 4) for v in selling_r],
            },
            "GA_RATIO_F": {
                "default": round(_avg(ga_r) or 0.05, 4),
                "unit": "% of Rev",
                "locked": False,
                "label": "G&A Expense Ratio",
                "history": [round(v, 4) for v in ga_r],
            },
            "RD_RATIO_F": {
                "default": round(_avg(rd_r) or 0.0, 4),
                "unit": "% of Rev",
                "locked": False,
                "label": "R&D Expense Ratio",
                "history": [round(v, 4) for v in rd_r],
            },
            "TAX_RATE": {
                "default": round(default_tax, 4),
                "unit": "%",
                "locked": False,
                "label": "Effective Tax Rate",
                "history": [round(v, 4) for v in tax_vals],
            },
            "INTEREST_EXPENSE_F": {
                "default": None,
                "unit": "currency",
                "locked": True,
                "label": "Interest Expense (from repayment schedule)",
                "note": "Auto-generated from loan structure"
            },
        },
        "balance_sheet": {
            "AR_DAYS_F": {
                "default": round(_avg(ar_days) or 45, 1),
                "unit": "days",
                "locked": False,
                "label": "AR Days",
                "history": [round(v, 1) for v in ar_days],
            },
            "INV_DAYS_F": {
                "default": round(_avg(inv_days) or 30, 1),
                "unit": "days",
                "locked": False,
                "label": "Inventory Days",
                "history": [round(v, 1) for v in inv_days],
            },
            "AP_DAYS_F": {
                "default": round(_avg(ap_days) or 30, 1),
                "unit": "days",
                "locked": False,
                "label": "AP Days",
                "history": [round(v, 1) for v in ap_days],
            },
            "CAPEX_F": {
                "default": round(_avg(capex_r) or 0.03, 4),
                "unit": "% of Rev",
                "locked": False,
                "label": "CAPEX (% of Revenue)",
                "history": [round(v, 4) for v in capex_r],
            },
            "DEPR_LIFE": {
                "default": round(_avg(depr_vals) or 10, 1),
                "unit": "years",
                "locked": False,
                "label": "Depreciation Life (years)",
                "history": [round(v, 1) for v in depr_vals],
            },
        },
        "latest_revenue": latest_rev,
        "latest_equity": _get(historical_data.get(periods[-1], {}), "TOTAL_EQUITY") if periods else None,
        "latest_cash": _get(historical_data.get(periods[-1], {}), "CASH") if periods else None,
        "latest_fixed_assets": _get(historical_data.get(periods[-1], {}), "FIXED_ASSETS") if periods else None,
    }


def run_forecast(
    assumptions: dict,
    repayment_schedule: list,
    forecast_years: int,
    start_year: int,
    initial_data: dict,
) -> dict:
    """
    Run 3-statement forecast model.
    Returns: {years, income_statement, balance_sheet, cash_flow, dscr_curve, validation}
    """
    is_params = assumptions["income_statement"]
    bs_params = assumptions["balance_sheet"]

    latest_rev = assumptions.get("latest_revenue") or 1_000_000
    latest_equity = assumptions.get("latest_equity") or latest_rev * 0.3
    latest_cash = assumptions.get("latest_cash") or latest_rev * 0.05
    latest_fa = assumptions.get("latest_fixed_assets") or latest_rev * 0.2

    years = list(range(start_year, start_year + forecast_years))
    income_stmt = {}
    balance_sheet = {}
    cash_flow_stmt = {}
    dscr_by_year = {}

    prev_rev = latest_rev
    prev_equity = latest_equity
    prev_cash = latest_cash
    prev_fa = latest_fa
    validation_errors = []

    for i, year in enumerate(years):
        sched = repayment_schedule[i] if i < len(repayment_schedule) else None
        rev_growth = _get_assumption(is_params["REV_GROWTH"], i)
        gm = _get_assumption(is_params["GROSS_MARGIN_F"], i)
        selling_r = _get_assumption(is_params["SELLING_RATIO_F"], i)
        ga_r = _get_assumption(is_params["GA_RATIO_F"], i)
        rd_r = _get_assumption(is_params["RD_RATIO_F"], i)
        tax_r = _get_assumption(is_params["TAX_RATE"], i)
        ar_days = _get_assumption(bs_params["AR_DAYS_F"], i)
        inv_days = _get_assumption(bs_params["INV_DAYS_F"], i)
        ap_days = _get_assumption(bs_params["AP_DAYS_F"], i)
        capex_r = _get_assumption(bs_params["CAPEX_F"], i)
        depr_life = _get_assumption(bs_params["DEPR_LIFE"], i) or 10

        # ── P&L ──────────────────────────────────────────────────────
        revenue = _safe(prev_rev * (1 + rev_growth))
        cogs = _safe(revenue * (1 - gm))
        gross_profit = _safe(revenue * gm)
        selling_exp = _safe(revenue * selling_r)
        ga_exp = _safe(revenue * ga_r)
        rd_exp = _safe(revenue * rd_r)
        da = _safe(prev_fa / depr_life)
        ebit = _safe(gross_profit - selling_exp - ga_exp - rd_exp - da)
        interest = sched["interest"] if sched else 0
        ebt = _safe(ebit - interest)
        tax = _safe(max(0, ebt) * tax_r)
        net_income = _safe(ebt - tax)
        ebitda = _safe(ebit + da)

        income_stmt[str(year)] = {
            "revenue": revenue, "cogs": cogs, "gross_profit": gross_profit,
            "selling_exp": selling_exp, "ga_exp": ga_exp, "rd_exp": rd_exp,
            "da": da, "ebit": ebit, "interest": interest, "ebt": ebt,
            "tax": tax, "net_income": net_income, "ebitda": ebitda,
        }

        # ── Balance Sheet ─────────────────────────────────────────────
        ar = _safe(revenue / 365 * ar_days)
        inventory = _safe(cogs / 365 * inv_days)
        ap = _safe(cogs / 365 * ap_days)
        capex = _safe(revenue * capex_r)
        fa = _safe(prev_fa + capex - da)
        fa = max(0, fa)
        debt = sched["closing_balance"] if sched else 0
        dividends = 0
        equity = _safe(prev_equity + net_income - dividends)

        # Cash as balancing item: Assets = Liabilities + Equity
        other_current_assets = 0
        total_assets_ex_cash = ar + inventory + fa + other_current_assets
        total_liab_equity_ex_cash = ap + debt + equity
        cash = _safe(total_liab_equity_ex_cash - total_assets_ex_cash)

        working_capital = _safe(ar + inventory + cash - ap)

        # Validation
        total_assets = _safe(cash + ar + inventory + fa)
        total_liab = _safe(ap + debt)
        total_liab_equity = _safe(total_liab + equity)
        balance_error = abs(total_assets - total_liab_equity)
        if balance_error > 1:
            validation_errors.append(f"{year}: BS imbalance {balance_error:.2f}")

        balance_sheet[str(year)] = {
            "cash": cash, "accounts_receivable": ar, "inventory": inventory,
            "current_assets": _safe(cash + ar + inventory),
            "fixed_assets": fa, "total_assets": total_assets,
            "accounts_payable": ap, "current_portion_ltd": sched["principal"] if sched else 0,
            "current_liabilities": _safe(ap + (sched["principal"] if sched else 0)),
            "long_term_debt": debt, "total_liabilities": total_liab,
            "equity": equity, "total_liab_equity": total_liab_equity,
            "working_capital": working_capital,
        }

        # Cash flow flag
        if cash < 0:
            validation_errors.append(f"{year}: Negative cash {cash:.0f} ⚠️")

        # ── Cash Flow ─────────────────────────────────────────────────
        wc_change = _safe(
            (ar - _safe(prev_rev / 365 * ar_days)) +
            (inventory - _safe((cogs / (1 + (rev_growth or 0.05))) / 365 * inv_days)) -
            (ap - _safe((cogs / (1 + (rev_growth or 0.05))) / 365 * ap_days))
        ) if i > 0 else 0

        ocf = _safe(net_income + da - (wc_change or 0))
        icf = _safe(-capex)
        fcf = _safe(ocf + icf)
        debt_repay = sched["principal"] if sched else 0
        net_cash = _safe(fcf - debt_repay)
        end_cash = _safe((prev_cash if i == 0 else balance_sheet[str(years[i-1])]["cash"]) + net_cash)

        cash_flow_stmt[str(year)] = {
            "net_income": net_income, "da": da, "wc_change": wc_change,
            "ocf": ocf, "capex": capex, "icf": icf, "fcf": fcf,
            "debt_repayment": debt_repay, "net_cash_change": net_cash,
        }

        # ── DSCR ─────────────────────────────────────────────────────
        debt_service = (interest or 0) + (debt_repay or 0)
        dscr = _safe(_div(ebitda, debt_service)) if debt_service > 0 else None
        if dscr is not None:
            status = "red" if dscr < 1.0 else ("yellow" if dscr < 1.25 else "green")
        else:
            status = "unknown"

        dscr_by_year[str(year)] = {
            "ebitda": ebitda,
            "debt_service": debt_service,
            "dscr": dscr,
            "status": status,
        }

        # Update prev values
        prev_rev = revenue
        prev_equity = equity
        prev_cash = cash
        prev_fa = fa

    return {
        "years": [str(y) for y in years],
        "income_statement": income_stmt,
        "balance_sheet": balance_sheet,
        "cash_flow": cash_flow_stmt,
        "dscr_curve": dscr_by_year,
        "validation_errors": validation_errors,
    }


def run_scenarios(base_assumptions: dict, repayment_schedule: list, forecast_years: int,
                  start_year: int, initial_data: dict) -> dict:
    """Run base, stress (-20% revenue), and extreme (-40% revenue) scenarios."""
    base = run_forecast(base_assumptions, repayment_schedule, forecast_years, start_year, initial_data)

    def _modify_growth(assumptions, factor):
        import copy
        a = copy.deepcopy(assumptions)
        orig = a["income_statement"]["REV_GROWTH"]["default"]
        a["income_statement"]["REV_GROWTH"]["default"] = (orig + 1) * factor - 1
        return a

    stress_assumptions = _modify_growth(base_assumptions, 0.80)
    extreme_assumptions = _modify_growth(base_assumptions, 0.60)

    stress = run_forecast(stress_assumptions, repayment_schedule, forecast_years, start_year, initial_data)
    extreme = run_forecast(extreme_assumptions, repayment_schedule, forecast_years, start_year, initial_data)

    return {"base": base, "stress": stress, "extreme": extreme}


def run_sensitivity_tornado(base_assumptions: dict, repayment_schedule: list,
                             forecast_years: int, start_year: int, initial_data: dict) -> list:
    """Single-variable sensitivity analysis (Tornado chart data)."""
    import copy

    def _min_dscr(result):
        vals = [v["dscr"] for v in result["dscr_curve"].values() if v["dscr"] is not None]
        return min(vals) if vals else None

    base_result = run_forecast(base_assumptions, repayment_schedule, forecast_years, start_year, initial_data)
    base_min_dscr = _min_dscr(base_result)

    sensitivity_tests = [
        ("REV_GROWTH", "income_statement", -0.20, 0.20, 0.05, "Revenue Growth Rate"),
        ("GROSS_MARGIN_F", "income_statement", -0.10, 0.10, 0.025, "Gross Margin"),
        ("CAPEX_F", "balance_sheet", -0.20, 0.50, 0.10, "CAPEX (% Rev)"),
        ("AR_DAYS_F", "balance_sheet", -10, 30, 5, "AR Days"),
    ]

    results = []
    for var_code, section, low_delta, high_delta, step, label in sensitivity_tests:
        low_a = copy.deepcopy(base_assumptions)
        high_a = copy.deepcopy(base_assumptions)
        base_val = low_a[section][var_code]["default"]

        low_a[section][var_code]["default"] = base_val + low_delta
        high_a[section][var_code]["default"] = base_val + high_delta

        low_result = run_forecast(low_a, repayment_schedule, forecast_years, start_year, initial_data)
        high_result = run_forecast(high_a, repayment_schedule, forecast_years, start_year, initial_data)

        low_dscr = _min_dscr(low_result)
        high_dscr = _min_dscr(high_result)

        results.append({
            "variable": var_code,
            "label": label,
            "base_min_dscr": base_min_dscr,
            "low_delta": low_delta,
            "high_delta": high_delta,
            "low_dscr": low_dscr,
            "high_dscr": high_dscr,
            "impact_range": abs((high_dscr or 0) - (low_dscr or 0)),
        })

    results.sort(key=lambda x: x["impact_range"], reverse=True)
    return results


def run_heatmap(base_assumptions: dict, repayment_schedule: list,
                forecast_years: int, start_year: int, initial_data: dict,
                var1: str = "REV_GROWTH", var2: str = "GROSS_MARGIN_F") -> dict:
    """Two-variable heat map analysis."""
    import copy, numpy as np

    sections = {"REV_GROWTH": "income_statement", "GROSS_MARGIN_F": "income_statement",
                "CAPEX_F": "balance_sheet", "AR_DAYS_F": "balance_sheet"}

    ranges = {
        "REV_GROWTH": [-0.20, -0.10, 0, 0.05, 0.10],
        "GROSS_MARGIN_F": [-0.10, -0.05, 0, 0.05, 0.10],
        "CAPEX_F": [-0.02, -0.01, 0, 0.01, 0.02],
        "AR_DAYS_F": [-10, -5, 0, 5, 10],
    }

    v1_deltas = ranges.get(var1, [-0.10, -0.05, 0, 0.05, 0.10])
    v2_deltas = ranges.get(var2, [-0.10, -0.05, 0, 0.05, 0.10])

    base_v1 = base_assumptions[sections[var1]][var1]["default"]
    base_v2 = base_assumptions[sections[var2]][var2]["default"]

    grid = []
    for d1 in v1_deltas:
        row = []
        for d2 in v2_deltas:
            a = copy.deepcopy(base_assumptions)
            a[sections[var1]][var1]["default"] = base_v1 + d1
            a[sections[var2]][var2]["default"] = base_v2 + d2
            result = run_forecast(a, repayment_schedule, forecast_years, start_year, initial_data)
            dscs = [v["dscr"] for v in result["dscr_curve"].values() if v["dscr"] is not None]
            min_dscr = min(dscs) if dscs else None
            row.append(_safe(min_dscr))
        grid.append(row)

    return {
        "var1": var1,
        "var2": var2,
        "var1_values": [_safe(base_v1 + d) for d in v1_deltas],
        "var2_values": [_safe(base_v2 + d) for d in v2_deltas],
        "grid": grid,
    }


def _get_assumption(param: dict, year_index: int):
    """Get assumption value for a specific forecast year (supports per_year overrides)."""
    if param.get("per_year") and year_index < len(param["per_year"]):
        v = param["per_year"][year_index]
        if v is not None:
            return v
    return param.get("override") if param.get("override") is not None else param.get("default", 0)
