"""
Module 5: Output & Rating
Generates structured output and rating suggestion (default_v1 weights).
"""
from .calculation_engine import _safe, _div

# default_v1 rating weights
DEFAULT_WEIGHTS = {
    "debt_service": 0.30,
    "profitability": 0.20,
    "cash_flow": 0.20,
    "capital_structure": 0.15,
    "growth": 0.15,
}

RATING_BANDS = [
    (90, "AAA"), (85, "AA+"), (80, "AA"), (75, "AA-"), (70, "A+"),
    (65, "A"), (60, "A-"), (55, "BBB+"), (50, "BBB"), (45, "BBB-"),
    (40, "BB+"), (35, "BB"), (30, "BB-"), (25, "B+"), (20, "B"),
    (0, "B-"),
]


def _get_latest(ratios: dict, category: str, code: str, periods: list):
    """Get the latest period value for a specific indicator."""
    cat = ratios.get(category, {})
    ind = cat.get(code, {})
    for period in reversed(sorted(periods)):
        if period in ind:
            return ind[period].get("value")
    return None


def score_debt_service(ratios: dict, periods: list) -> dict:
    dscr = _get_latest(ratios, "debt_service", "DSCR", periods) or 0
    icr = _get_latest(ratios, "debt_service", "ICR", periods) or 0
    cr = _get_latest(ratios, "debt_service", "CURRENT_RATIO", periods) or 0
    net_lev = _get_latest(ratios, "debt_service", "NET_LEVERAGE", periods)

    # DSCR scoring (0-40 points)
    if dscr >= 2.0:
        dscr_score = 40
    elif dscr >= 1.5:
        dscr_score = 35
    elif dscr >= 1.25:
        dscr_score = 28
    elif dscr >= 1.0:
        dscr_score = 18
    elif dscr >= 0.75:
        dscr_score = 10
    else:
        dscr_score = 5

    # ICR scoring (0-30 points)
    if icr >= 5:
        icr_score = 30
    elif icr >= 3:
        icr_score = 24
    elif icr >= 2:
        icr_score = 17
    elif icr >= 1:
        icr_score = 10
    else:
        icr_score = 3

    # Current ratio (0-15 points)
    if cr >= 2:
        cr_score = 15
    elif cr >= 1.5:
        cr_score = 12
    elif cr >= 1.2:
        cr_score = 9
    elif cr >= 1.0:
        cr_score = 6
    else:
        cr_score = 2

    # Net leverage (0-15 points)
    if net_lev is None or net_lev < 0:
        nlev_score = 15  # net cash
    elif net_lev < 1:
        nlev_score = 13
    elif net_lev < 2:
        nlev_score = 10
    elif net_lev < 3:
        nlev_score = 7
    elif net_lev < 5:
        nlev_score = 4
    else:
        nlev_score = 1

    total = dscr_score + icr_score + cr_score + nlev_score
    return {"score": total, "max": 100, "normalized": total, "details": {
        "DSCR": {"value": dscr, "score": dscr_score},
        "ICR": {"value": icr, "score": icr_score},
        "CurrentRatio": {"value": cr, "score": cr_score},
        "NetLeverage": {"value": net_lev, "score": nlev_score},
    }}


def score_profitability(ratios: dict, periods: list) -> dict:
    gm = _get_latest(ratios, "profitability", "GROSS_MARGIN", periods) or 0
    ebitda_m = _get_latest(ratios, "profitability", "EBITDA_MARGIN", periods) or 0
    roe = _get_latest(ratios, "profitability", "ROE", periods) or 0
    net_m = _get_latest(ratios, "profitability", "NET_MARGIN", periods) or 0

    def _score(val, thresholds):
        for threshold, pts in thresholds:
            if val >= threshold:
                return pts
        return thresholds[-1][1]

    gm_score = _score(gm, [(40, 30), (30, 24), (20, 17), (10, 10), (0, 5)])
    ebitda_score = _score(ebitda_m, [(20, 25), (15, 20), (10, 14), (5, 8), (0, 3)])
    roe_score = _score(roe, [(20, 25), (15, 20), (10, 14), (5, 8), (0, 3)])
    net_m_score = _score(net_m, [(10, 20), (7, 15), (4, 10), (0, 5)])

    total = gm_score + ebitda_score + roe_score + net_m_score
    return {"score": total, "max": 100, "normalized": total, "details": {
        "GrossMargin": {"value": gm, "score": gm_score},
        "EBITDAMargin": {"value": ebitda_m, "score": ebitda_score},
        "ROE": {"value": roe, "score": roe_score},
        "NetMargin": {"value": net_m, "score": net_m_score},
    }}


def score_cash_flow(ratios: dict, periods: list) -> dict:
    cf_conv = _get_latest(ratios, "cash_flow_quality", "CF_CONVERSION", periods) or 0
    fcf_margin = _get_latest(ratios, "cash_flow_quality", "FCF_MARGIN", periods) or 0
    ocf_ni = _get_latest(ratios, "cash_flow_quality", "OCF_TO_NI", periods) or 0

    cf_score = max(0, min(40, int(cf_conv * 40)))
    fcf_score = max(0, min(30, int((fcf_margin + 5) / 15 * 30)))
    ocf_score = max(0, min(30, int(min(ocf_ni, 1.5) / 1.5 * 30)))

    total = cf_score + fcf_score + ocf_score
    return {"score": total, "max": 100, "normalized": total, "details": {
        "CFConversion": {"value": cf_conv, "score": cf_score},
        "FCFMargin": {"value": fcf_margin, "score": fcf_score},
        "OCFtoNI": {"value": ocf_ni, "score": ocf_score},
    }}


def score_capital_structure(ratios: dict, periods: list) -> dict:
    debt_r = _get_latest(ratios, "debt_service", "DEBT_RATIO", periods) or 0
    d2e = _get_latest(ratios, "capital_structure", "DEBT_TO_EQUITY", periods) or 0

    # Lower is better
    if debt_r <= 30:
        dr_score = 50
    elif debt_r <= 50:
        dr_score = 40
    elif debt_r <= 65:
        dr_score = 28
    elif debt_r <= 80:
        dr_score = 15
    else:
        dr_score = 5

    if d2e <= 0.5:
        de_score = 50
    elif d2e <= 1.0:
        de_score = 40
    elif d2e <= 1.5:
        de_score = 28
    elif d2e <= 2.5:
        de_score = 15
    else:
        de_score = 5

    total = dr_score + de_score
    return {"score": total, "max": 100, "normalized": total, "details": {
        "DebtRatio": {"value": debt_r, "score": dr_score},
        "DebtToEquity": {"value": d2e, "score": de_score},
    }}


def score_growth(ratios: dict, periods: list) -> dict:
    rev_yoy = None
    ni_yoy = None
    # Find latest available YoY
    for p in sorted(periods, reverse=True):
        if rev_yoy is None:
            v = ratios.get("growth", {}).get("REV_YOY", {}).get(p, {}).get("value")
            if v is not None:
                rev_yoy = v
        if ni_yoy is None:
            v = ratios.get("growth", {}).get("NI_YOY", {}).get(p, {}).get("value")
            if v is not None:
                ni_yoy = v

    rev_yoy = rev_yoy or 0
    ni_yoy = ni_yoy or 0

    # Higher is better
    rev_score = min(50, max(0, int((rev_yoy + 10) / 30 * 50)))
    ni_score = min(50, max(0, int((ni_yoy + 10) / 30 * 50)))

    total = rev_score + ni_score
    return {"score": total, "max": 100, "normalized": total, "details": {
        "RevenueYoY": {"value": rev_yoy, "score": rev_score},
        "NetIncomeYoY": {"value": ni_yoy, "score": ni_score},
    }}


def generate_rating(ratios: dict, periods: list, anomalies: list, weights: dict = None) -> dict:
    w = weights or DEFAULT_WEIGHTS

    ds = score_debt_service(ratios, periods)
    prof = score_profitability(ratios, periods)
    cf = score_cash_flow(ratios, periods)
    cap = score_capital_structure(ratios, periods)
    growth = score_growth(ratios, periods)

    composite = _safe(
        ds["normalized"] * w["debt_service"] +
        prof["normalized"] * w["profitability"] +
        cf["normalized"] * w["cash_flow"] +
        cap["normalized"] * w["capital_structure"] +
        growth["normalized"] * w["growth"]
    )

    # Anomaly penalty
    high_anomalies = sum(1 for a in anomalies if a["severity"] == "high")
    med_anomalies = sum(1 for a in anomalies if a["severity"] == "medium")
    penalty = high_anomalies * 5 + med_anomalies * 2
    composite = max(0, composite - penalty)

    band = RATING_BANDS[-1][1]
    for threshold, rating in RATING_BANDS:
        if composite >= threshold:
            band = rating
            break

    ci_low = max(0, composite - 4)
    ci_high = min(100, composite + 4)

    key_positives = []
    key_risks = []

    ds_score = ds["normalized"]
    if ds_score >= 70:
        key_positives.append("Strong debt service capacity with healthy DSCR")
    elif ds_score < 40:
        key_risks.append("Weak debt service coverage — DSCR below comfort zone")

    prof_score = prof["normalized"]
    if prof_score >= 70:
        key_positives.append("Above-average profitability margins")
    elif prof_score < 40:
        key_risks.append("Thin profitability margins limiting financial buffer")

    cf_score = cf["normalized"]
    if cf_score >= 70:
        key_positives.append("Good cash flow quality and conversion")
    elif cf_score < 40:
        key_risks.append("Poor OCF quality relative to reported earnings")

    if high_anomalies > 0:
        key_risks.append(f"{high_anomalies} high-severity anomaly(ies) detected requiring further investigation")
    if med_anomalies > 2:
        key_risks.append(f"{med_anomalies} medium-severity anomalies — monitor closely")

    return {
        "composite_score": composite,
        "band": band,
        "confidence_interval": [ci_low, ci_high],
        "breakdown": {
            "debt_service_score": ds["normalized"],
            "profitability_score": prof["normalized"],
            "cash_flow_score": cf["normalized"],
            "capital_structure_score": cap["normalized"],
            "growth_score": growth["normalized"],
        },
        "score_details": {
            "debt_service": ds["details"],
            "profitability": prof["details"],
            "cash_flow": cf["details"],
            "capital_structure": cap["details"],
            "growth": growth["details"],
        },
        "anomaly_penalty": penalty,
        "key_positives": key_positives,
        "key_risks": key_risks,
        "_model_note": "Rating model weights configurable. Current: default_v1.",
        "weights_used": w,
    }
