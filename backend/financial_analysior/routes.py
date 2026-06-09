"""
Financial Analysior API Routes
"""
import os
import json
import uuid
import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .llm_client import get_llm_client, configure_llm
from .locale_config import LOCALE_PACKS, get_locale_pack, get_all_aliases
from .account_mapping import map_financial_statements, map_account
from .calculation_engine import calculate_all
from .anomaly_detection import detect_anomalies, generate_anomaly_explanations
from .forecast_engine import (
    compute_repayment_schedule, build_assumptions_panel,
    run_forecast, run_scenarios, run_sensitivity_tornado, run_heatmap
)
from .output_generator import generate_rating
from .custom_indicators import (
    list_indicators, add_indicator, delete_indicator,
    parse_excel_indicators, parse_natural_language, get_excel_template_bytes
)

router = APIRouter(prefix="/plugins/financial-analysior", tags=["Financial Analysior"])

BASE_DIR = Path(__file__).parent.parent.parent
JOBS_DIR = BASE_DIR / "data" / "fa_jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)


# ─── Models ──────────────────────────────────────────────────────────────────

class LLMConfig(BaseModel):
    provider: str  # "openai" | "anthropic"
    api_key: str
    model: Optional[str] = None


class AnalysisRequest(BaseModel):
    tenant_id: Optional[str] = "default"
    case_id: Optional[str] = None
    company_name: Optional[str] = "Unknown Company"
    industry: Optional[str] = "General"
    industry_code: Optional[str] = None
    locale: str = "sg"
    language: Optional[str] = None
    accounting_standard: Optional[str] = None
    formula_version: Optional[str] = "v2.1"
    custom_indicator_set: Optional[str] = "tenant_default"
    # Financial data: {period: {STANDARD_CODE: value}} (pre-mapped) OR raw
    financial_data: dict  # {period: {account_name: value}} (raw or pre-mapped)
    already_mapped: bool = False  # if True, skip mapping step
    # Optional forecast
    forecast: Optional[dict] = None


class ForecastRequest(BaseModel):
    case_id: Optional[str] = None
    locale: str = "sg"
    financial_data: dict  # historical mapped data
    forecast_config: dict  # {enabled, mode, forecast_years, loan_structure}
    assumptions_override: Optional[dict] = None


class CustomIndicatorRequest(BaseModel):
    indicator_code: str
    indicator_name_zh: Optional[str] = None
    indicator_name_en: Optional[str] = None
    formula: str
    unit: str = "x"
    direction: str = "higher_better"
    warning_threshold: Optional[str] = None
    applicable_locale: str = "all"
    notes: Optional[str] = None
    scope: str = "global"
    scope_id: str = "global"


class NLParseRequest(BaseModel):
    description: str


class AliasRequest(BaseModel):
    raw_name: str
    mapped_to: str
    language: str = "en"
    notes: Optional[str] = None


class LLMConfigRequest(BaseModel):
    provider: str
    api_key: str
    model: Optional[str] = None


# ─── LLM Config ──────────────────────────────────────────────────────────────

_llm_config_store = {}


@router.post("/config/llm")
def set_llm_config(req: LLMConfigRequest):
    configure_llm(req.provider, req.api_key, req.model)
    _llm_config_store.update({"provider": req.provider, "model": req.model or ""})
    return {"status": "ok", "provider": req.provider, "model": req.model}


@router.get("/config/llm")
def get_llm_config_status():
    provider = _llm_config_store.get("provider", os.environ.get("LLM_PROVIDER", "openai"))
    configured = bool(
        os.environ.get("OPENAI_API_KEY") or
        os.environ.get("ANTHROPIC_API_KEY") or
        _llm_config_store.get("provider")
    )
    return {
        "provider": provider,
        "model": _llm_config_store.get("model", ""),
        "configured": configured,
    }


# ─── Locale ──────────────────────────────────────────────────────────────────

@router.get("/locales")
def get_locales():
    return {k: {
        "name": v["name"], "flag": v["flag"],
        "default_language": v["default_language"],
        "available_languages": v["available_languages"],
        "accounting_standards": v["accounting_standards"],
        "currency": v["currency"], "currency_symbol": v["currency_symbol"],
    } for k, v in LOCALE_PACKS.items()}


@router.get("/locale/{locale}")
def get_locale(locale: str):
    pack = get_locale_pack(locale)
    return pack


@router.post("/locale/{locale}/aliases")
def add_locale_alias(locale: str, req: AliasRequest):
    from pathlib import Path
    import json
    dir_ = BASE_DIR / "data" / "learned_aliases"
    dir_.mkdir(parents=True, exist_ok=True)
    path = dir_ / f"{locale}.json"
    aliases = {}
    if path.exists():
        try:
            aliases = json.loads(path.read_text())
        except:
            pass
    aliases[req.raw_name] = {
        "mapped_to": req.mapped_to, "confidence": 1.0,
        "status": "approved", "notes": req.notes
    }
    path.write_text(json.dumps(aliases, ensure_ascii=False, indent=2))
    return {"saved": True, "raw_name": req.raw_name, "mapped_to": req.mapped_to}


# ─── Main Analysis ────────────────────────────────────────────────────────────

@router.post("/run")
async def run_analysis(req: AnalysisRequest):
    """Run full financial analysis pipeline."""
    case_id = req.case_id or str(uuid.uuid4())
    llm = get_llm_client()

    # Step 1: Account Mapping
    if req.already_mapped:
        mapped_statements = req.financial_data
        mapping_report = {"total_accounts": 0, "auto_mapped": 0, "ai_inferred": 0,
                          "pending_review": 0, "unmapped": 0, "mapping_rate": 100,
                          "details": [], "note": "Pre-mapped data provided"}
    else:
        try:
            mapping_result = map_financial_statements(
                req.financial_data, req.locale, req.language, llm
            )
            mapped_statements = mapping_result["mapped_statements"]
            mapping_report = mapping_result["mapping_report"]
        except Exception as e:
            raise HTTPException(500, f"Mapping error: {e}")

    periods = sorted(mapped_statements.keys())
    if not periods:
        raise HTTPException(400, "No financial data periods found")

    # Step 2: Load custom indicators
    custom_inds = list_indicators(req.tenant_id)

    # Step 3: Calculate financial ratios
    try:
        financial_ratios = calculate_all(mapped_statements, req.locale, custom_inds)
    except Exception as e:
        raise HTTPException(500, f"Calculation error: {e}")

    # Step 4: Anomaly detection
    company_info = {
        "company_name": req.company_name,
        "industry": req.industry,
        "locale": req.locale,
    }
    try:
        anomalies = detect_anomalies(mapped_statements, financial_ratios, req.locale)
        # LLM explanation for anomalies
        if anomalies:
            try:
                anomalies = await generate_anomaly_explanations(anomalies, company_info, llm)
            except Exception:
                pass  # Continue without LLM explanations
    except Exception as e:
        anomalies = []

    # Step 5: Rating
    try:
        rating = generate_rating(financial_ratios, periods, anomalies)
    except Exception as e:
        rating = {"error": str(e)}

    # Step 6: Optional forecast
    forecast_result = None
    if req.forecast and req.forecast.get("enabled"):
        try:
            fc = req.forecast
            loan = fc.get("loan_structure", {})
            sched = compute_repayment_schedule(loan)
            hist_periods = sorted(mapped_statements.keys())
            assumptions = build_assumptions_panel(mapped_statements, hist_periods, req.locale, loan)
            # Apply any overrides
            if fc.get("assumptions_override"):
                _apply_overrides(assumptions, fc["assumptions_override"])
            start_year = datetime.date.today().year + 1
            scenarios = run_scenarios(assumptions, sched, fc.get("forecast_years", 5), start_year, mapped_statements)
            tornado = run_sensitivity_tornado(assumptions, sched, fc.get("forecast_years", 5), start_year, mapped_statements)
            heatmap = run_heatmap(assumptions, sched, fc.get("forecast_years", 5), start_year, mapped_statements)
            forecast_result = {
                "repayment_schedule": sched,
                "assumptions_panel": assumptions,
                "scenarios": {
                    "base": scenarios["base"]["dscr_curve"],
                    "stress": scenarios["stress"]["dscr_curve"],
                    "extreme": scenarios["extreme"]["dscr_curve"],
                    "base_full": scenarios["base"],
                    "stress_full": scenarios["stress"],
                    "extreme_full": scenarios["extreme"],
                },
                "sensitivity": {"tornado": tornado, "heatmap": heatmap},
            }
            # Add LLM narrative
            try:
                forecast_result["narrative"] = await _generate_forecast_narrative(
                    scenarios, tornado, company_info, req.locale, llm
                )
            except Exception:
                pass
        except Exception as e:
            forecast_result = {"error": str(e)}

    result = {
        "case_id": case_id,
        "locale": req.locale,
        "language": req.language or get_locale_pack(req.locale)["default_language"],
        "company_name": req.company_name,
        "industry": req.industry,
        "analysis_periods": periods,
        "mapping_report": mapping_report,
        "financial_ratios": financial_ratios,
        "anomaly_flags": anomalies,
        "rating_suggestion": rating,
        "forecast": forecast_result,
        "peer_benchmark": {
            "status": "pending",
            "_note": "Peer benchmarking reserved for Wind/Bloomberg integration"
        },
        "meta": {
            "plugin_version": "1.0.0",
            "formula_version": req.formula_version,
            "computed_at": datetime.datetime.utcnow().isoformat() + "Z",
        }
    }

    # Save job result
    job_path = JOBS_DIR / f"{case_id}.json"
    job_path.write_text(json.dumps(result, ensure_ascii=False, default=str))

    return result


def _apply_overrides(assumptions: dict, overrides: dict):
    for section, params in overrides.items():
        if section in assumptions and isinstance(params, dict):
            for code, val in params.items():
                if code in assumptions[section]:
                    assumptions[section][code]["override"] = val


async def _generate_forecast_narrative(scenarios: dict, tornado: list, company_info: dict,
                                        locale: str, llm) -> dict:
    base = scenarios["base"]
    dscr_vals = [v["dscr"] for v in base["dscr_curve"].values() if v and v.get("dscr") is not None]
    breach_stress = [y for y, v in scenarios["stress"]["dscr_curve"].items()
                     if v.get("dscr") and v["dscr"] < 1.0]

    system = """You are a corporate credit analyst. Write a brief forecast narrative in Chinese.
Output JSON: {
  "summary": "<2-3 sentences>",
  "key_risk_years": ["year"],
  "key_risk_drivers": ["risk1", "risk2"],
  "stress_conclusion": "<1-2 sentences>",
  "covenant_suggestions": ["suggestion1", "suggestion2"]
}"""

    top_sensitivities = tornado[:3] if tornado else []
    user = f"""Company: {company_info.get('company_name')}
Locale: {locale}
DSCR curve (base): {dscr_vals}
Breach years (stress): {breach_stress}
Top sensitivity drivers: {[t['label'] for t in top_sensitivities]}"""

    return llm.complete_json(system, user, max_tokens=1000)


# ─── Job Status ──────────────────────────────────────────────────────────────

@router.get("/jobs/{case_id}")
def get_job(case_id: str):
    path = JOBS_DIR / f"{case_id}.json"
    if not path.exists():
        raise HTTPException(404, "Job not found")
    return json.loads(path.read_text())


# ─── Forecast ────────────────────────────────────────────────────────────────

@router.post("/forecast")
async def run_forecast_endpoint(req: ForecastRequest):
    """Run standalone forecast analysis."""
    loan = req.forecast_config.get("loan_structure", {})
    sched = compute_repayment_schedule(loan)
    periods = sorted(req.financial_data.keys())
    assumptions = build_assumptions_panel(req.financial_data, periods, req.locale, loan)
    if req.assumptions_override:
        _apply_overrides(assumptions, req.assumptions_override)

    forecast_years = req.forecast_config.get("forecast_years", 5)
    start_year = datetime.date.today().year + 1

    scenarios = run_scenarios(assumptions, sched, forecast_years, start_year, req.financial_data)
    tornado = run_sensitivity_tornado(assumptions, sched, forecast_years, start_year, req.financial_data)
    heatmap = run_heatmap(assumptions, sched, forecast_years, start_year, req.financial_data)

    return {
        "repayment_schedule": sched,
        "assumptions_panel": assumptions,
        "scenarios": scenarios,
        "sensitivity": {"tornado": tornado, "heatmap": heatmap},
    }


@router.post("/forecast/assumptions")
async def get_assumptions(req: Request):
    req = await req.json()
    """Build default assumptions panel from historical data."""
    locale = req.get("locale", "sg")
    financial_data = req.get("financial_data", {})
    periods = sorted(financial_data.keys())
    loan = req.get("loan_structure", {"amount": 1000000, "interest_rate": 0.035,
                                       "tenor_years": 5, "repayment_type": "equal_principal"})
    return build_assumptions_panel(financial_data, periods, locale, loan)


# ─── Custom Indicators ────────────────────────────────────────────────────────

@router.get("/indicators")
def get_indicators(tenant_id: str = "default", case_id: str = None):
    return {"indicators": list_indicators(tenant_id, case_id)}


@router.post("/indicators")
def create_indicator(req: CustomIndicatorRequest):
    ind = req.dict()
    scope = ind.pop("scope", "global")
    scope_id = ind.pop("scope_id", "global")
    result = add_indicator(ind, scope, scope_id)
    return {"saved": True, "indicator": result}


@router.put("/indicators/{code}")
def update_indicator(code: str, req: CustomIndicatorRequest):
    ind = req.dict()
    scope = ind.pop("scope", "global")
    scope_id = ind.pop("scope_id", "global")
    ind["indicator_code"] = code
    result = add_indicator(ind, scope, scope_id)
    return {"saved": True, "indicator": result}


@router.delete("/indicators/{code}")
def remove_indicator(code: str, scope: str = "global", scope_id: str = "global"):
    ok = delete_indicator(code, scope, scope_id)
    if not ok:
        raise HTTPException(404, "Indicator not found")
    return {"deleted": True}


@router.post("/indicators/upload-excel")
async def upload_indicators_excel(file: UploadFile = File(...),
                                   scope: str = Form("global"),
                                   scope_id: str = Form("global")):
    content = await file.read()
    try:
        indicators = parse_excel_indicators(content)
    except Exception as e:
        raise HTTPException(400, f"Excel parse error: {e}")

    saved = []
    for ind in indicators:
        try:
            result = add_indicator(ind, scope, scope_id)
            saved.append(result)
        except Exception as e:
            pass

    return {"saved_count": len(saved), "indicators": saved}


@router.post("/indicators/parse-nl")
async def parse_nl_indicator(req: NLParseRequest):
    llm = get_llm_client()
    try:
        result = await parse_natural_language(req.description, llm)
        return result
    except Exception as e:
        raise HTTPException(500, f"NL parse error: {e}")


@router.get("/indicators/template")
def download_template():
    content = get_excel_template_bytes()
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=custom_indicators_template.xlsx"}
    )


# ─── Account Mapping ─────────────────────────────────────────────────────────

class MappingRequest(BaseModel):
    raw_name: str
    locale: str = "sg"
    language: Optional[str] = None
    context: Optional[dict] = None
    use_llm: bool = True


@router.post("/account-mapping/single")
def map_single_account(req: MappingRequest):
    llm = get_llm_client() if req.use_llm else None
    result = map_account(req.raw_name, req.locale, req.language, req.context, llm)
    return result


class BulkMappingRequest(BaseModel):
    financial_data: dict
    locale: str = "sg"
    language: Optional[str] = None


@router.post("/account-mapping/bulk")
def map_bulk(req: BulkMappingRequest):
    llm = get_llm_client()
    result = map_financial_statements(req.financial_data, req.locale, req.language, llm)
    return result


# ─── Standard Codes ──────────────────────────────────────────────────────────

@router.get("/standard-codes")
def get_standard_codes():
    from .locale_config import STANDARD_ACCOUNT_CODES
    return {"codes": STANDARD_ACCOUNT_CODES}
