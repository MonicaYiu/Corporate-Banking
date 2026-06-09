"""
Module 3a: Financial Calculation Engine
Pure code, zero LLM. 60+ built-in financial indicators.
Every indicator output includes formula version, input values, and source tracing.
"""
from typing import Optional
import math

FORMULA_VERSION = "v2.1"

# Safe division helper
def _div(a, b, default=None):
    if b is None or b == 0 or a is None:
        return default
    return a / b

def _pct(a, b):
    v = _div(a, b)
    return round(v * 100, 4) if v is not None else None

def _safe(v, decimals=4):
    if v is None:
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return round(v, decimals)


def _get(data: dict, *keys, default=None):
    """Get value from data dict, trying multiple keys."""
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default


def _indicator(code: str, formula_str: str, value, inputs: dict, unit: str = "x",
                direction: str = "higher_better", category: str = "misc") -> dict:
    return {
        "code": code,
        "value": _safe(value),
        "unit": unit,
        "direction": direction,
        "category": category,
        "formula": formula_str,
        "formula_version": FORMULA_VERSION,
        "inputs": {k: _safe(v) if isinstance(v, float) else v
                   for k, v in inputs.items() if v is not None},
    }


def calculate_all(
    periods_data: dict,
    locale: str = "sg",
    custom_indicators: list = None,
) -> dict:
    """
    Calculate all 60+ financial indicators for all periods.
    periods_data: {period_key: {STANDARD_CODE: value, ...}}
    Returns: {category: {indicator_code: {period: indicator_result}}}
    """
    all_periods = sorted(periods_data.keys())
    results = {
        "debt_service": {},
        "profitability": {},
        "efficiency": {},
        "growth": {},
        "capital_structure": {},
        "cash_flow_quality": {},
        "industry": {},
        "custom": {},
    }

    # Calculate per-period indicators
    for period in all_periods:
        d = periods_data[period]

        # ── Derived values ──────────────────────────────────────────
        revenue = _get(d, "REVENUE")
        cogs = _get(d, "COGS")
        gross_profit = _get(d, "GROSS_PROFIT") or (_safe(revenue - cogs) if revenue and cogs else None)

        # EBIT: prefer direct, else derive from gross_profit
        ebit = _get(d, "EBIT")
        if ebit is None and gross_profit is not None:
            op_exp = _get(d, "OPERATING_EXPENSES")
            da = _get(d, "DEPRECIATION_AMORTIZATION", default=0)
            if op_exp is not None:
                ebit = _safe(gross_profit - op_exp)

        # CN locale: EBIT = Operating Profit (excludes investment income)
        if locale == "cn":
            cn_ebit = _get(d, "EBIT")
            inv_income = _get(d, "INVESTMENT_INCOME", default=0)
            non_op_income = _get(d, "NON_OPERATING_INCOME", default=0)
            non_op_exp = _get(d, "NON_OPERATING_EXPENSE", default=0)
            if cn_ebit is not None:
                ebit = _safe(cn_ebit - inv_income - non_op_income + non_op_exp)

        da = _get(d, "DEPRECIATION_AMORTIZATION", default=0)
        ebitda = _safe((ebit or 0) + (da or 0)) if ebit is not None else None

        # Interest: CN uses extracted interest from FINANCE_COST
        interest = _get(d, "INTEREST_EXPENSE")
        if interest is None and locale == "cn":
            interest = _get(d, "FINANCE_COST")  # approximation if not broken out

        ebt = _get(d, "EBT")
        net_income = _get(d, "NET_INCOME")
        tax = _get(d, "INCOME_TAX")

        cash = _get(d, "CASH")
        ar = _get(d, "ACCOUNTS_RECEIVABLE")
        notes_recv = _get(d, "NOTES_RECEIVABLE", default=0)

        # TW/CN: AR includes notes receivable
        ar_adj = ar
        if locale in ("tw", "cn") and ar is not None:
            ar_adj = _safe(ar + (notes_recv or 0))

        inventory = _get(d, "INVENTORY")
        current_assets = _get(d, "CURRENT_ASSETS")
        fixed_assets = _get(d, "FIXED_ASSETS")
        total_assets = _get(d, "TOTAL_ASSETS")
        intangibles = _get(d, "INTANGIBLE_ASSETS", default=0)
        goodwill = _get(d, "GOODWILL", default=0)

        ap = _get(d, "ACCOUNTS_PAYABLE")
        notes_pay = _get(d, "NOTES_PAYABLE", default=0)

        # CN: AP includes notes payable
        ap_adj = ap
        if locale == "cn" and ap is not None:
            ap_adj = _safe(ap + (notes_pay or 0))

        st_debt = _get(d, "SHORT_TERM_DEBT", default=0)
        current_liabilities = _get(d, "CURRENT_LIABILITIES")
        lt_debt = _get(d, "LONG_TERM_DEBT", default=0)
        current_ltd = _get(d, "CURRENT_PORTION_LTD", default=0)
        total_liabilities = _get(d, "TOTAL_LIABILITIES")
        total_equity = _get(d, "TOTAL_EQUITY")

        # SG: total debt includes trade finance
        trade_finance = _get(d, "TRADE_FINANCE", default=0) if locale == "sg" else 0
        total_debt = _safe((st_debt or 0) + (lt_debt or 0) + (current_ltd or 0) + (trade_finance or 0))
        interest_bearing_debt = total_debt

        net_debt = _safe((total_debt or 0) - (cash or 0)) if total_debt is not None and cash is not None else None
        working_capital = _safe((current_assets or 0) - (current_liabilities or 0)) if current_assets and current_liabilities else None

        ocf = _get(d, "OPERATING_CASH_FLOW")
        icf = _get(d, "INVESTING_CASH_FLOW")
        fcf_raw = _get(d, "FREE_CASH_FLOW")
        capex = _get(d, "CAPEX", default=0)
        capex = abs(capex) if capex else 0

        fcf = _safe((ocf or 0) - capex) if ocf is not None else None

        selling_exp = _get(d, "SELLING_EXPENSE", default=0)
        ga_exp = _get(d, "GA_EXPENSE", default=0)
        rd_exp = _get(d, "RD_EXPENSE", default=0)

        lease_liability = _get(d, "LEASE_LIABILITY", default=0)

        # DSCR denominator
        # TW/HK/SG: add current lease liability to debt service
        dscr_denom_add = lease_liability if locale in ("tw", "hk", "sg") else 0

        # ─ A. Debt Service Coverage ─────────────────────────────────
        # DSCR
        dscr_num = ebitda
        dscr_denom = _safe((interest or 0) + (current_ltd or 0) + (dscr_denom_add or 0)) if (interest or current_ltd) else None
        dscr = _div(dscr_num, dscr_denom)
        _add(results, "debt_service", "DSCR", period, _indicator(
            "DSCR",
            f"EBITDA / (Interest + CurrentLTD{' + CurrentLease' if dscr_denom_add else ''})",
            dscr,
            {"EBITDA": ebitda, "Interest": interest, "CurrentLTD": current_ltd, "Lease": dscr_denom_add},
            "x"
        ))

        # ICR
        icr = _div(ebit, interest)
        _add(results, "debt_service", "ICR", period, _indicator(
            "ICR", "EBIT / Interest Expense", icr,
            {"EBIT": ebit, "Interest": interest}, "x"
        ))

        # FCCR
        fccr_denom = _safe((interest or 0) + (lease_liability or 0) + (current_ltd or 0))
        fccr = _div(ebitda, fccr_denom)
        _add(results, "debt_service", "FCCR", period, _indicator(
            "FCCR", "EBITDA / (Interest + Lease + CurrentLTD)", fccr,
            {"EBITDA": ebitda, "Interest": interest, "Lease": lease_liability, "CurrentLTD": current_ltd}, "x"
        ))

        # Current Ratio
        cr = _div(current_assets, current_liabilities)
        _add(results, "debt_service", "CURRENT_RATIO", period, _indicator(
            "CURRENT_RATIO", "Current Assets / Current Liabilities", cr,
            {"CurrentAssets": current_assets, "CurrentLiabilities": current_liabilities}, "x"
        ))

        # Quick Ratio
        qr_num = _safe((current_assets or 0) - (inventory or 0)) if current_assets and inventory else current_assets
        qr = _div(qr_num, current_liabilities)
        _add(results, "debt_service", "QUICK_RATIO", period, _indicator(
            "QUICK_RATIO", "(Current Assets - Inventory) / Current Liabilities", qr,
            {"CurrentAssets": current_assets, "Inventory": inventory, "CurrentLiabilities": current_liabilities}, "x"
        ))

        # Cash Ratio
        cash_r = _div(cash, current_liabilities)
        _add(results, "debt_service", "CASH_RATIO", period, _indicator(
            "CASH_RATIO", "Cash / Current Liabilities", cash_r,
            {"Cash": cash, "CurrentLiabilities": current_liabilities}, "x"
        ))

        # Debt Ratio
        debt_r = _div(total_debt, total_assets)
        _add(results, "debt_service", "DEBT_RATIO", period, _indicator(
            "DEBT_RATIO", "Total Debt / Total Assets", debt_r,
            {"TotalDebt": total_debt, "TotalAssets": total_assets}, "%",
            "lower_better"
        ))

        # Net Debt Ratio
        ndr = _div(net_debt, total_assets)
        _add(results, "debt_service", "NET_DEBT_RATIO", period, _indicator(
            "NET_DEBT_RATIO", "(Total Debt - Cash) / Total Assets", ndr,
            {"NetDebt": net_debt, "TotalAssets": total_assets}, "%", "lower_better"
        ))

        # Net Leverage
        net_lev = _div(net_debt, ebitda)
        _add(results, "debt_service", "NET_LEVERAGE", period, _indicator(
            "NET_LEVERAGE", "(Total Debt - Cash) / EBITDA", net_lev,
            {"NetDebt": net_debt, "EBITDA": ebitda}, "x", "lower_better"
        ))

        # LT Debt Ratio
        lt_dr = _div(lt_debt, total_assets)
        _add(results, "debt_service", "LT_DEBT_RATIO", period, _indicator(
            "LT_DEBT_RATIO", "LT Debt / Total Assets", lt_dr,
            {"LTDebt": lt_debt, "TotalAssets": total_assets}, "%", "lower_better"
        ))

        # ─ B. Profitability ─────────────────────────────────────────
        gross_m = _pct(gross_profit, revenue)
        _add(results, "profitability", "GROSS_MARGIN", period, _indicator(
            "GROSS_MARGIN", "Gross Profit / Revenue × 100", gross_m,
            {"GrossProfit": gross_profit, "Revenue": revenue}, "%"
        ))

        ebitda_m = _pct(ebitda, revenue)
        _add(results, "profitability", "EBITDA_MARGIN", period, _indicator(
            "EBITDA_MARGIN", "EBITDA / Revenue × 100", ebitda_m,
            {"EBITDA": ebitda, "Revenue": revenue}, "%"
        ))

        ebit_m = _pct(ebit, revenue)
        _add(results, "profitability", "EBIT_MARGIN", period, _indicator(
            "EBIT_MARGIN", "EBIT / Revenue × 100", ebit_m,
            {"EBIT": ebit, "Revenue": revenue}, "%"
        ))

        net_m = _pct(net_income, revenue)
        _add(results, "profitability", "NET_MARGIN", period, _indicator(
            "NET_MARGIN", "Net Income / Revenue × 100", net_m,
            {"NetIncome": net_income, "Revenue": revenue}, "%"
        ))

        roa = _pct(net_income, total_assets)
        _add(results, "profitability", "ROA", period, _indicator(
            "ROA", "Net Income / Total Assets × 100", roa,
            {"NetIncome": net_income, "TotalAssets": total_assets}, "%"
        ))

        roe = _pct(net_income, total_equity)
        _add(results, "profitability", "ROE", period, _indicator(
            "ROE", "Net Income / Total Equity × 100", roe,
            {"NetIncome": net_income, "TotalEquity": total_equity}, "%"
        ))

        # ROIC
        tax_r = _div(tax, ebt) if ebt and ebt != 0 else 0.2
        roic_num = _safe((ebit or 0) * (1 - (tax_r or 0))) if ebit else None
        roic_denom = _safe((total_equity or 0) + (net_debt or 0)) if total_equity else None
        roic = _pct(roic_num, roic_denom)
        _add(results, "profitability", "ROIC", period, _indicator(
            "ROIC", "EBIT×(1-Tax) / (Equity + Net Debt) × 100", roic,
            {"EBIT": ebit, "TaxRate": _safe(tax_r, 4), "Equity": total_equity, "NetDebt": net_debt}, "%"
        ))

        selling_r = _pct(selling_exp, revenue)
        _add(results, "profitability", "SELLING_RATIO", period, _indicator(
            "SELLING_RATIO", "Selling Expense / Revenue × 100", selling_r,
            {"SellingExp": selling_exp, "Revenue": revenue}, "%", "lower_better"
        ))

        ga_r = _pct(ga_exp, revenue)
        _add(results, "profitability", "GA_RATIO", period, _indicator(
            "GA_RATIO", "GA Expense / Revenue × 100", ga_r,
            {"GAExp": ga_exp, "Revenue": revenue}, "%", "lower_better"
        ))

        rd_r = _pct(rd_exp, revenue) if rd_exp else None
        _add(results, "profitability", "RD_RATIO", period, _indicator(
            "RD_RATIO", "R&D Expense / Revenue × 100", rd_r,
            {"RDExp": rd_exp, "Revenue": revenue}, "%"
        ))

        opex_total = _safe((selling_exp or 0) + (ga_exp or 0) + (rd_exp or 0))
        opex_r = _pct(opex_total, revenue)
        _add(results, "profitability", "OPEX_RATIO", period, _indicator(
            "OPEX_RATIO", "(Selling+GA+RD) / Revenue × 100", opex_r,
            {"OpEx": opex_total, "Revenue": revenue}, "%", "lower_better"
        ))

        # CN core EBIT
        if locale == "cn":
            inv_income = _get(d, "INVESTMENT_INCOME", default=0)
            core_ebit = _safe((ebit or 0) - (inv_income or 0)) if ebit is not None else None
            core_ebit_m = _pct(core_ebit, revenue)
            _add(results, "profitability", "CORE_EBIT_MARGIN", period, _indicator(
                "CORE_EBIT_MARGIN", "Core EBIT / Revenue × 100 (excl. investment income)", core_ebit_m,
                {"CoreEBIT": core_ebit, "Revenue": revenue}, "%"
            ))

        # ─ C. Operating Efficiency ──────────────────────────────────
        ar_days = _safe(_div(_safe((ar_adj or 0) * 365), revenue))
        _add(results, "efficiency", "AR_DAYS", period, _indicator(
            "AR_DAYS",
            f"{'(AR + Notes Recv)' if locale in ('tw','cn') else 'AR'} / Revenue × 365",
            ar_days,
            {"AR": ar_adj, "Revenue": revenue}, "days", "lower_better"
        ))

        ar_turn = _div(revenue, ar_adj)
        _add(results, "efficiency", "AR_TURNOVER", period, _indicator(
            "AR_TURNOVER", "Revenue / AR", ar_turn,
            {"Revenue": revenue, "AR": ar_adj}, "x"
        ))

        inv_days = _safe(_div(_safe((inventory or 0) * 365), cogs))
        _add(results, "efficiency", "INV_DAYS", period, _indicator(
            "INV_DAYS", "Inventory / COGS × 365", inv_days,
            {"Inventory": inventory, "COGS": cogs}, "days", "lower_better"
        ))

        inv_turn = _div(cogs, inventory)
        _add(results, "efficiency", "INV_TURNOVER", period, _indicator(
            "INV_TURNOVER", "COGS / Inventory", inv_turn,
            {"COGS": cogs, "Inventory": inventory}, "x"
        ))

        ap_days = _safe(_div(_safe((ap_adj or 0) * 365), cogs))
        _add(results, "efficiency", "AP_DAYS", period, _indicator(
            "AP_DAYS",
            f"{'(AP + Notes Pay)' if locale == 'cn' else 'AP'} / COGS × 365",
            ap_days,
            {"AP": ap_adj, "COGS": cogs}, "days"
        ))

        ccc = _safe((ar_days or 0) + (inv_days or 0) - (ap_days or 0)) if ar_days and inv_days and ap_days else None
        _add(results, "efficiency", "CCC", period, _indicator(
            "CCC", "AR_DAYS + INV_DAYS - AP_DAYS", ccc,
            {"AR_DAYS": ar_days, "INV_DAYS": inv_days, "AP_DAYS": ap_days}, "days", "lower_better"
        ))

        asset_turn = _div(revenue, total_assets)
        _add(results, "efficiency", "ASSET_TURNOVER", period, _indicator(
            "ASSET_TURNOVER", "Revenue / Total Assets", asset_turn,
            {"Revenue": revenue, "TotalAssets": total_assets}, "x"
        ))

        fa_turn = _div(revenue, fixed_assets)
        _add(results, "efficiency", "FA_TURNOVER", period, _indicator(
            "FA_TURNOVER", "Revenue / Fixed Assets", fa_turn,
            {"Revenue": revenue, "FixedAssets": fixed_assets}, "x"
        ))

        wc_turn = _div(revenue, working_capital)
        _add(results, "efficiency", "WC_TURNOVER", period, _indicator(
            "WC_TURNOVER", "Revenue / Working Capital", wc_turn,
            {"Revenue": revenue, "WorkingCapital": working_capital}, "x"
        ))

        wc_rev = _div(working_capital, revenue)
        _add(results, "efficiency", "WC_TO_REV", period, _indicator(
            "WC_TO_REV", "Working Capital / Revenue", wc_rev,
            {"WorkingCapital": working_capital, "Revenue": revenue}, "x"
        ))

        # ─ E. Capital Structure ──────────────────────────────────────
        eq_mult = _div(total_assets, total_equity)
        _add(results, "capital_structure", "EQUITY_MULTIPLIER", period, _indicator(
            "EQUITY_MULTIPLIER", "Total Assets / Total Equity", eq_mult,
            {"TotalAssets": total_assets, "TotalEquity": total_equity}, "x", "lower_better"
        ))

        ibr = _div(interest_bearing_debt, total_assets)
        _add(results, "capital_structure", "INTEREST_BEARING_RATIO", period, _indicator(
            "INTEREST_BEARING_RATIO", "Interest Bearing Debt / Total Assets", ibr,
            {"IBDebt": interest_bearing_debt, "TotalAssets": total_assets}, "%", "lower_better"
        ))

        st_debt_r = _div(st_debt, interest_bearing_debt)
        _add(results, "capital_structure", "ST_DEBT_RATIO", period, _indicator(
            "ST_DEBT_RATIO", "ST Debt / Total Interest Bearing Debt", st_debt_r,
            {"STDebt": st_debt, "IBDebt": interest_bearing_debt}, "%", "lower_better"
        ))

        _add(results, "capital_structure", "NET_DEBT", period, _indicator(
            "NET_DEBT", "Total Debt - Cash", net_debt,
            {"TotalDebt": total_debt, "Cash": cash}, "currency", "lower_better"
        ))

        net_debt_ebitda = _div(net_debt, ebitda)
        _add(results, "capital_structure", "NET_DEBT_EBITDA", period, _indicator(
            "NET_DEBT_EBITDA", "Net Debt / EBITDA", net_debt_ebitda,
            {"NetDebt": net_debt, "EBITDA": ebitda}, "x", "lower_better"
        ))

        gross_lev = _div(total_debt, ebitda)
        _add(results, "capital_structure", "GROSS_LEVERAGE", period, _indicator(
            "GROSS_LEVERAGE", "Total Debt / EBITDA", gross_lev,
            {"TotalDebt": total_debt, "EBITDA": ebitda}, "x", "lower_better"
        ))

        d2e = _div(total_debt, total_equity)
        _add(results, "capital_structure", "DEBT_TO_EQUITY", period, _indicator(
            "DEBT_TO_EQUITY", "Total Debt / Total Equity", d2e,
            {"TotalDebt": total_debt, "TotalEquity": total_equity}, "x", "lower_better"
        ))

        tnw = _safe((total_equity or 0) - (intangibles or 0) - (goodwill or 0)) if total_equity else None
        _add(results, "capital_structure", "TANGIBLE_NET_WORTH", period, _indicator(
            "TANGIBLE_NET_WORTH", "Total Equity - Intangibles - Goodwill", tnw,
            {"TotalEquity": total_equity, "Intangibles": intangibles, "Goodwill": goodwill}, "currency"
        ))

        # ─ F. Cash Flow Quality ──────────────────────────────────────
        cf_conv = _div(ocf, ebitda)
        _add(results, "cash_flow_quality", "CF_CONVERSION", period, _indicator(
            "CF_CONVERSION", "OCF / EBITDA", cf_conv,
            {"OCF": ocf, "EBITDA": ebitda}, "x"
        ))

        _add(results, "cash_flow_quality", "FCF", period, _indicator(
            "FCF", "OCF - CAPEX", fcf,
            {"OCF": ocf, "CAPEX": capex}, "currency"
        ))

        fcf_m = _pct(fcf, revenue)
        _add(results, "cash_flow_quality", "FCF_MARGIN", period, _indicator(
            "FCF_MARGIN", "FCF / Revenue × 100", fcf_m,
            {"FCF": fcf, "Revenue": revenue}, "%"
        ))

        fcf_debt = _div(fcf, interest_bearing_debt)
        _add(results, "cash_flow_quality", "FCF_TO_DEBT", period, _indicator(
            "FCF_TO_DEBT", "FCF / Interest Bearing Debt", fcf_debt,
            {"FCF": fcf, "IBDebt": interest_bearing_debt}, "x"
        ))

        ocf_ni = _div(ocf, net_income)
        _add(results, "cash_flow_quality", "OCF_TO_NI", period, _indicator(
            "OCF_TO_NI", "OCF / Net Income", ocf_ni,
            {"OCF": ocf, "NetIncome": net_income}, "x"
        ))

        capex_int = _pct(capex, revenue)
        _add(results, "cash_flow_quality", "CAPEX_INTENSITY", period, _indicator(
            "CAPEX_INTENSITY", "CAPEX / Revenue × 100", capex_int,
            {"CAPEX": capex, "Revenue": revenue}, "%", "lower_better"
        ))

        maint_capex = _pct(da, revenue)
        _add(results, "cash_flow_quality", "MAINTENANCE_CAPEX", period, _indicator(
            "MAINTENANCE_CAPEX", "Depreciation / Revenue × 100 (proxy)", maint_capex,
            {"D&A": da, "Revenue": revenue}, "%"
        ))

        growth_capex = _safe(capex - (da or 0)) if capex else None
        _add(results, "cash_flow_quality", "GROWTH_CAPEX", period, _indicator(
            "GROWTH_CAPEX", "CAPEX - Depreciation", growth_capex,
            {"CAPEX": capex, "DA": da}, "currency"
        ))

    # ─ D. Growth Trends (require multi-period) ──────────────────────
    _calc_growth(results, periods_data, all_periods)

    # ─ Custom Indicators ────────────────────────────────────────────
    if custom_indicators:
        for period in all_periods:
            d = periods_data[period]
            for ci in custom_indicators:
                try:
                    val = _eval_custom_formula(ci["formula"], d)
                    _add(results, "custom", ci["indicator_code"], period, _indicator(
                        ci["indicator_code"],
                        ci["formula"],
                        val,
                        {},
                        ci.get("unit", "x"),
                        ci.get("direction", "higher_better"),
                        "custom"
                    ))
                except Exception as e:
                    _add(results, "custom", ci["indicator_code"], period, {
                        "code": ci["indicator_code"],
                        "value": None,
                        "error": str(e),
                        "formula": ci["formula"]
                    })

    return results


def _add(results: dict, category: str, code: str, period: str, data: dict):
    if code not in results[category]:
        results[category][code] = {}
    results[category][code][period] = data


def _calc_growth(results: dict, periods_data: dict, all_periods: list):
    """Calculate YoY and CAGR growth metrics."""
    if len(all_periods) < 2:
        return

    def _yoy(metric_fn, code, name, category="growth"):
        for i in range(1, len(all_periods)):
            cur_period = all_periods[i]
            prev_period = all_periods[i - 1]
            cur_val = metric_fn(periods_data[cur_period])
            prev_val = metric_fn(periods_data[prev_period])
            if cur_val is not None and prev_val is not None and prev_val != 0:
                yoy = _safe((cur_val - prev_val) / abs(prev_val) * 100)
            else:
                yoy = None
            _add(results, category, code, cur_period, _indicator(
                code, f"{name} YoY %", yoy,
                {"current": cur_val, "previous": prev_val}, "%"
            ))

    _yoy(lambda d: _get(d, "REVENUE"), "REV_YOY", "Revenue")
    _yoy(lambda d: _get_ebitda(d), "EBITDA_YOY", "EBITDA")
    _yoy(lambda d: _get(d, "NET_INCOME"), "NI_YOY", "Net Income")
    _yoy(lambda d: _get(d, "OPERATING_CASH_FLOW"), "OCF_YOY", "OCF")
    _yoy(lambda d: _get(d, "TOTAL_EQUITY"), "EQUITY_YOY", "Total Equity")

    # CAGR (need 4+ periods for 3Y CAGR)
    if len(all_periods) >= 4:
        start = all_periods[-4]
        end = all_periods[-1]
        for metric_fn, code, name in [
            (lambda d: _get(d, "REVENUE"), "REV_CAGR_3Y", "Revenue 3Y CAGR"),
            (_get_ebitda, "EBITDA_CAGR_3Y", "EBITDA 3Y CAGR"),
        ]:
            start_val = metric_fn(periods_data[start])
            end_val = metric_fn(periods_data[end])
            if start_val and end_val and start_val > 0 and end_val > 0:
                cagr = _safe((pow(end_val / start_val, 1 / 3) - 1) * 100)
            else:
                cagr = None
            _add(results, "growth", code, end, _indicator(
                code, f"{name} = (End/Start)^(1/3) - 1", cagr,
                {"start": start_val, "end": end_val, "periods": 3}, "%"
            ))

    # Margin trend
    if len(all_periods) >= 2:
        for margin_fn, code, name in [
            (lambda d: _pct(_get(d, "GROSS_PROFIT"), _get(d, "REVENUE")), "GROSS_MARGIN_TREND", "Gross Margin"),
            (lambda d: _pct(_get(d, "NET_INCOME"), _get(d, "REVENUE")), "NET_MARGIN_TREND", "Net Margin"),
        ]:
            vals = [(p, margin_fn(periods_data[p])) for p in all_periods]
            valid = [(p, v) for p, v in vals if v is not None]
            if len(valid) >= 2:
                first_v = valid[0][1]
                last_v = valid[-1][1]
                if last_v > first_v + 1:
                    trend = "improving"
                elif last_v < first_v - 1:
                    trend = "deteriorating"
                else:
                    trend = "stable"
                _add(results, "growth", code, all_periods[-1], {
                    "code": code,
                    "value": trend,
                    "unit": "trend",
                    "formula": f"{name} trend across periods",
                    "data_points": {p: v for p, v in valid}
                })


def _get_ebitda(d: dict):
    ebit = _get(d, "EBIT")
    da = _get(d, "DEPRECIATION_AMORTIZATION", default=0)
    if ebit is not None:
        return _safe(ebit + (da or 0))
    return None


def _eval_custom_formula(formula: str, data: dict):
    """Safely evaluate a custom indicator formula using standard account codes."""
    import re
    # Build a safe namespace from data
    namespace = {k: v for k, v in data.items() if isinstance(v, (int, float))}
    # Also add derived values
    namespace["EBITDA"] = _get_ebitda(data) or 0
    namespace["WORKING_CAPITAL"] = (
        _safe((_get(data, "CURRENT_ASSETS") or 0) - (_get(data, "CURRENT_LIABILITIES") or 0))
        if _get(data, "CURRENT_ASSETS") and _get(data, "CURRENT_LIABILITIES") else 0
    )
    # Replace IF(...) with ternary - basic support
    formula = re.sub(r"=IF\(locale=\w+,\s*(.+?),\s*(.+?)\)", r"\1", formula)
    formula = formula.strip().lstrip("=")
    # Safe eval
    allowed = set(namespace.keys()) | {"abs", "max", "min", "pow", "round"}
    safe_ns = {k: namespace.get(k, 0) for k in allowed if k in namespace}
    safe_ns.update({"abs": abs, "max": max, "min": min, "pow": pow, "round": round})
    result = eval(formula, {"__builtins__": {}}, safe_ns)
    return _safe(float(result))
