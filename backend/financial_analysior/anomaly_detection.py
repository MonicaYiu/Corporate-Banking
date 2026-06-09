"""
Module 4: Anomaly Detection
Rules-based detection (code, no LLM) + LLM explanation generation.
"""
from typing import Optional
from .calculation_engine import _safe, _div, _get, _get_ebitda

ANOMALY_RULES = [
    {
        "id": "A01",
        "name": "营收现金背离",
        "name_en": "Revenue-Cash Divergence",
        "severity": "high",
        "requires_periods": 2,
        "check": "rev_cash_divergence",
        "threshold": {"rev_yoy_min": 0.10, "ocf_yoy_max": -0.10},
    },
    {
        "id": "A02",
        "name": "利润现金背离",
        "name_en": "Profit-Cash Divergence",
        "severity": "high",
        "requires_periods": 2,
        "check": "profit_cash_divergence",
        "threshold": {"consecutive_years": 2},
    },
    {
        "id": "A03",
        "name": "毛利率骤降",
        "name_en": "Gross Margin Sharp Decline",
        "severity": "high",
        "requires_periods": 2,
        "check": "gross_margin_drop",
        "threshold": {"drop_ppt": 5.0},
    },
    {
        "id": "A04",
        "name": "短债长用",
        "name_en": "Short-term Debt for Long-term Use",
        "severity": "high",
        "requires_periods": 1,
        "check": "st_debt_heavy",
        "threshold": {"st_ratio_min": 0.70, "current_ratio_max": 1.2},
    },
    {
        "id": "A05",
        "name": "存货异常积压",
        "name_en": "Abnormal Inventory Buildup",
        "severity": "medium",
        "requires_periods": 2,
        "check": "inventory_buildup",
        "threshold": {"inv_days_yoy_min": 0.30},
    },
    {
        "id": "A06",
        "name": "应收异常扩大",
        "name_en": "Abnormal AR Expansion",
        "severity": "medium",
        "requires_periods": 2,
        "check": "ar_expansion",
        "threshold": {"ar_days_yoy_min": 0.40},
    },
    {
        "id": "A07",
        "name": "杠杆快速上升",
        "name_en": "Rapid Leverage Increase",
        "severity": "medium",
        "requires_periods": 2,
        "check": "leverage_surge",
        "threshold": {"debt_ratio_yoy_ppt": 10.0},
    },
    {
        "id": "A08",
        "name": "现金流转化率低",
        "name_en": "Low Cash Flow Conversion",
        "severity": "medium",
        "requires_periods": 2,
        "check": "low_cf_conversion",
        "threshold": {"cf_conv_max": 0.60, "consecutive_years": 2},
    },
    {
        "id": "A09",
        "name": "FCF持续为负",
        "name_en": "Persistent Negative FCF",
        "severity": "medium",
        "requires_periods": 3,
        "check": "negative_fcf",
        "threshold": {"consecutive_years": 3},
    },
    {
        "id": "A10",
        "name": "CAPEX异常突增",
        "name_en": "Abnormal CAPEX Spike",
        "severity": "medium",
        "requires_periods": 2,
        "check": "capex_spike",
        "threshold": {"capex_yoy_min": 1.0},
    },
    {
        "id": "A11",
        "name": "净资产侵蚀",
        "name_en": "Net Asset Erosion",
        "severity": "high",
        "requires_periods": 2,
        "check": "equity_erosion",
        "threshold": {"equity_yoy_max": -0.20},
    },
    {
        "id": "A12",
        "name": "DSCR低于警戒线",
        "name_en": "DSCR Below Warning Threshold",
        "severity": "high",
        "requires_periods": 1,
        "check": "low_dscr",
        "threshold": {"dscr_min": 1.0},
    },
]


def _pct_get(d: dict, code: str):
    val = _get(d, code)
    return float(val) / 100 if val is not None else None


def detect_anomalies(periods_data: dict, calculated_ratios: dict, locale: str = "sg") -> list:
    """
    Run all anomaly detection rules.
    Returns list of triggered anomalies.
    """
    all_periods = sorted(periods_data.keys())
    triggered = []

    for rule in ANOMALY_RULES:
        if len(all_periods) < rule["requires_periods"]:
            continue

        results = _run_check(rule, periods_data, calculated_ratios, all_periods, locale)
        if results:
            triggered.extend(results)

    return triggered


def _run_check(rule: dict, periods_data: dict, ratios: dict, all_periods: list, locale: str) -> list:
    check = rule["check"]
    thresh = rule["threshold"]
    findings = []

    if check == "rev_cash_divergence":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            rev_cur = _get(periods_data[p_cur], "REVENUE")
            rev_prev = _get(periods_data[p_prev], "REVENUE")
            ocf_cur = _get(periods_data[p_cur], "OPERATING_CASH_FLOW")
            ocf_prev = _get(periods_data[p_prev], "OPERATING_CASH_FLOW")
            if not all([rev_cur, rev_prev, ocf_cur, ocf_prev]):
                continue
            rev_yoy = (rev_cur - rev_prev) / abs(rev_prev)
            ocf_yoy = (ocf_cur - ocf_prev) / abs(ocf_prev) if ocf_prev != 0 else None
            if ocf_yoy is None:
                continue
            if rev_yoy > thresh["rev_yoy_min"] and ocf_yoy < thresh["ocf_yoy_max"]:
                findings.append(_make_finding(rule, p_cur, {
                    "revenue_yoy": f"{rev_yoy*100:+.1f}%",
                    "ocf_yoy": f"{ocf_yoy*100:+.1f}%",
                    "revenue": rev_cur,
                    "ocf": ocf_cur
                }))

    elif check == "profit_cash_divergence":
        consecutive = 0
        for p in all_periods:
            ni = _get(periods_data[p], "NET_INCOME")
            ocf = _get(periods_data[p], "OPERATING_CASH_FLOW")
            if ni is not None and ocf is not None and ni > 0 and ocf < 0:
                consecutive += 1
            else:
                consecutive = 0
            if consecutive >= thresh.get("consecutive_years", 2):
                findings.append(_make_finding(rule, p, {
                    "net_income": ni,
                    "ocf": ocf,
                    "consecutive_years": consecutive
                }))
                break

    elif check == "gross_margin_drop":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            gm_cur = _pct_calc(periods_data[p_cur], "GROSS_PROFIT", "REVENUE")
            gm_prev = _pct_calc(periods_data[p_prev], "GROSS_PROFIT", "REVENUE")
            if gm_cur is None or gm_prev is None:
                continue
            drop = gm_prev - gm_cur
            if drop > thresh["drop_ppt"]:
                findings.append(_make_finding(rule, p_cur, {
                    "gross_margin_current": f"{gm_cur:.1f}%",
                    "gross_margin_previous": f"{gm_prev:.1f}%",
                    "drop_ppt": f"{drop:.1f}ppt"
                }))

    elif check == "st_debt_heavy":
        for p in all_periods:
            d = periods_data[p]
            st = _get(d, "SHORT_TERM_DEBT", default=0)
            lt = _get(d, "LONG_TERM_DEBT", default=0)
            cltd = _get(d, "CURRENT_PORTION_LTD", default=0)
            total_debt = (st or 0) + (lt or 0) + (cltd or 0)
            ca = _get(d, "CURRENT_ASSETS")
            cl = _get(d, "CURRENT_LIABILITIES")
            if total_debt == 0 or not ca or not cl:
                continue
            st_ratio = st / total_debt
            cr = ca / cl
            if st_ratio > thresh["st_ratio_min"] and cr < thresh["current_ratio_max"]:
                findings.append(_make_finding(rule, p, {
                    "st_debt_ratio": f"{st_ratio*100:.1f}%",
                    "current_ratio": f"{cr:.2f}x",
                    "st_debt": st,
                    "total_debt": total_debt
                }))

    elif check == "inventory_buildup":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            inv_days_cur = _inv_days(periods_data[p_cur])
            inv_days_prev = _inv_days(periods_data[p_prev])
            if inv_days_cur is None or inv_days_prev is None or inv_days_prev == 0:
                continue
            change = (inv_days_cur - inv_days_prev) / inv_days_prev
            if change > thresh["inv_days_yoy_min"]:
                findings.append(_make_finding(rule, p_cur, {
                    "inv_days_current": f"{inv_days_cur:.0f} days",
                    "inv_days_previous": f"{inv_days_prev:.0f} days",
                    "change": f"+{change*100:.0f}%"
                }))

    elif check == "ar_expansion":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            ar_cur = _ar_days(periods_data[p_cur])
            ar_prev = _ar_days(periods_data[p_prev])
            if ar_cur is None or ar_prev is None or ar_prev == 0:
                continue
            change = (ar_cur - ar_prev) / ar_prev
            if change > thresh["ar_days_yoy_min"]:
                findings.append(_make_finding(rule, p_cur, {
                    "ar_days_current": f"{ar_cur:.0f} days",
                    "ar_days_previous": f"{ar_prev:.0f} days",
                    "change": f"+{change*100:.0f}%"
                }))

    elif check == "leverage_surge":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            dr_cur = _debt_ratio(periods_data[p_cur])
            dr_prev = _debt_ratio(periods_data[p_prev])
            if dr_cur is None or dr_prev is None:
                continue
            change_ppt = (dr_cur - dr_prev) * 100
            if change_ppt > thresh["debt_ratio_yoy_ppt"]:
                findings.append(_make_finding(rule, p_cur, {
                    "debt_ratio_current": f"{dr_cur*100:.1f}%",
                    "debt_ratio_previous": f"{dr_prev*100:.1f}%",
                    "change_ppt": f"+{change_ppt:.1f}ppt"
                }))

    elif check == "low_cf_conversion":
        consecutive = 0
        last_p = None
        for p in all_periods:
            ocf = _get(periods_data[p], "OPERATING_CASH_FLOW")
            ebitda = _get_ebitda(periods_data[p])
            if ocf is not None and ebitda and ebitda != 0:
                conv = ocf / ebitda
                if conv < thresh["cf_conv_max"]:
                    consecutive += 1
                    last_p = p
                else:
                    consecutive = 0
        if consecutive >= thresh.get("consecutive_years", 2) and last_p:
            findings.append(_make_finding(rule, last_p, {
                "consecutive_years": consecutive,
                "threshold": f"{thresh['cf_conv_max']*100:.0f}%"
            }))

    elif check == "negative_fcf":
        consecutive = 0
        last_p = None
        for p in all_periods:
            ocf = _get(periods_data[p], "OPERATING_CASH_FLOW")
            capex = abs(_get(periods_data[p], "CAPEX") or 0)
            if ocf is not None:
                fcf = ocf - capex
                if fcf < 0:
                    consecutive += 1
                    last_p = p
                else:
                    consecutive = 0
        if consecutive >= thresh.get("consecutive_years", 3) and last_p:
            findings.append(_make_finding(rule, last_p, {"consecutive_years_negative_fcf": consecutive}))

    elif check == "capex_spike":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            capex_cur = abs(_get(periods_data[p_cur], "CAPEX") or 0)
            capex_prev = abs(_get(periods_data[p_prev], "CAPEX") or 0)
            if capex_prev == 0:
                continue
            change = (capex_cur - capex_prev) / capex_prev
            if change > thresh["capex_yoy_min"]:
                findings.append(_make_finding(rule, p_cur, {
                    "capex_current": capex_cur,
                    "capex_previous": capex_prev,
                    "change": f"+{change*100:.0f}%"
                }))

    elif check == "equity_erosion":
        for i in range(1, len(all_periods)):
            p_cur = all_periods[i]
            p_prev = all_periods[i - 1]
            eq_cur = _get(periods_data[p_cur], "TOTAL_EQUITY")
            eq_prev = _get(periods_data[p_prev], "TOTAL_EQUITY")
            if eq_cur is None or eq_prev is None or eq_prev == 0:
                continue
            change = (eq_cur - eq_prev) / abs(eq_prev)
            if change < thresh["equity_yoy_max"]:
                findings.append(_make_finding(rule, p_cur, {
                    "equity_current": eq_cur,
                    "equity_previous": eq_prev,
                    "change": f"{change*100:.1f}%"
                }))

    elif check == "low_dscr":
        for p in all_periods:
            d = periods_data[p]
            ebitda = _get_ebitda(d)
            interest = _get(d, "INTEREST_EXPENSE")
            cltd = _get(d, "CURRENT_PORTION_LTD", default=0)
            if ebitda is None or not (interest or cltd):
                continue
            dscr_denom = (interest or 0) + (cltd or 0)
            if dscr_denom == 0:
                continue
            dscr = ebitda / dscr_denom
            if dscr < thresh["dscr_min"]:
                findings.append(_make_finding(rule, p, {
                    "dscr": f"{dscr:.2f}x",
                    "ebitda": ebitda,
                    "debt_service": dscr_denom,
                    "threshold": f"{thresh['dscr_min']}x"
                }))

    return findings


def _make_finding(rule: dict, period: str, data_points: dict) -> dict:
    return {
        "rule_id": rule["id"],
        "anomaly_type": rule["name"],
        "anomaly_type_en": rule["name_en"],
        "severity": rule["severity"],
        "period": period,
        "data_points": data_points,
        "llm_explanation": None,  # Filled by LLM later
    }


def _pct_calc(d, num_key, denom_key):
    n = _get(d, num_key)
    denom = _get(d, denom_key)
    if n is None or not denom:
        return None
    return n / denom * 100


def _inv_days(d):
    inv = _get(d, "INVENTORY")
    cogs = _get(d, "COGS")
    if inv is None or not cogs:
        return None
    return inv / cogs * 365


def _ar_days(d):
    ar = _get(d, "ACCOUNTS_RECEIVABLE")
    rev = _get(d, "REVENUE")
    if ar is None or not rev:
        return None
    return ar / rev * 365


def _debt_ratio(d):
    st = _get(d, "SHORT_TERM_DEBT", default=0)
    lt = _get(d, "LONG_TERM_DEBT", default=0)
    cltd = _get(d, "CURRENT_PORTION_LTD", default=0)
    total_debt = (st or 0) + (lt or 0) + (cltd or 0)
    total_assets = _get(d, "TOTAL_ASSETS")
    if not total_assets:
        return None
    return total_debt / total_assets


async def generate_anomaly_explanations(anomalies: list, company_info: dict, llm_client) -> list:
    """Add LLM explanations to detected anomalies."""
    if not anomalies or not llm_client:
        return anomalies

    system = """You are a corporate credit analyst. For the given financial anomaly, provide:
1. 2-3 possible explanations (in Chinese)
2. 3 follow-up questions for the analyst to ask management (in Chinese)
3. Brief industry context note (in Chinese)

Respond ONLY with valid JSON:
{
  "possible_explanations": ["...", "..."],
  "analyst_questions": ["...", "..."],
  "industry_context": "..."
}"""

    for anomaly in anomalies:
        try:
            user = f"""Company: {company_info.get('company_name', 'Unknown')}
Industry: {company_info.get('industry', 'Unknown')}
Locale: {company_info.get('locale', 'Unknown')}
Anomaly: {anomaly['anomaly_type']} ({anomaly['anomaly_type_en']})
Severity: {anomaly['severity']}
Period: {anomaly['period']}
Data Points: {anomaly['data_points']}"""

            result = llm_client.complete_json(system, user, max_tokens=1000)
            anomaly["possible_explanations"] = result.get("possible_explanations", [])
            anomaly["analyst_questions"] = result.get("analyst_questions", [])
            anomaly["industry_context"] = result.get("industry_context", "")
        except Exception as e:
            anomaly["possible_explanations"] = [f"LLM explanation unavailable: {e}"]
            anomaly["analyst_questions"] = []
            anomaly["industry_context"] = ""

    return anomalies
