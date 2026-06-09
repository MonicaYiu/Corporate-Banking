"""
Module 2: Account Mapping Engine
Maps raw financial statement accounts to standard codes.
Step 1: Exact alias match
Step 2: Fuzzy match (normalize whitespace/punctuation/simplified-traditional)
Step 3: LLM semantic inference
Step 4: Confidence routing
Step 5: Auto-learning (submit inferred results for review)
"""
import re
import json
from pathlib import Path
from typing import Optional
from .locale_config import get_all_aliases, STANDARD_ACCOUNT_CODES, get_locale_pack

BASE_DIR = Path(__file__).parent.parent.parent
LEARNED_ALIASES_DIR = BASE_DIR / "data" / "learned_aliases"
LEARNED_ALIASES_DIR.mkdir(parents=True, exist_ok=True)


def _normalize(text: str) -> str:
    """Normalize text for fuzzy matching."""
    text = text.strip()
    # Remove punctuation and spaces
    text = re.sub(r"[\s\-_\(\)（）【】\[\]、，,。.·•]", "", text)
    # Simplified <-> Traditional rough conversions (common chars)
    simp_to_trad = {
        "资": "資", "产": "產", "负": "負", "债": "債", "账": "帳",
        "货": "貨", "财": "財", "费": "費", "损": "損", "益": "益",
        "营": "營", "业": "業", "额": "額", "总": "總", "净": "淨",
        "现": "現", "币": "幣", "权": "權", "益": "益", "股": "股",
        "长": "長", "短": "短", "应": "應", "收": "收", "付": "付",
        "销": "銷", "购": "購", "折": "折", "旧": "舊", "摊": "攤",
        "偿": "償", "还": "還", "贷": "貸", "款": "款", "利": "利",
        "润": "潤", "税": "稅", "所": "所", "得": "得", "流": "流",
        "动": "動", "固": "固", "投": "投", "资": "資", "经": "經",
        "筹": "籌", "管": "管", "理": "理", "研": "研", "发": "發",
    }
    result = ""
    for ch in text:
        result += simp_to_trad.get(ch, ch)
    return result.lower()


def _load_learned_aliases(locale: str) -> dict:
    path = LEARNED_ALIASES_DIR / f"{locale}.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except:
            return {}
    return {}


def _save_learned_alias(locale: str, raw_name: str, mapped_to: str, confidence: float):
    aliases = _load_learned_aliases(locale)
    aliases[raw_name] = {"mapped_to": mapped_to, "confidence": confidence, "status": "pending"}
    (LEARNED_ALIASES_DIR / f"{locale}.json").write_text(
        json.dumps(aliases, ensure_ascii=False, indent=2)
    )


def map_account(
    raw_name: str,
    locale: str,
    language: str = None,
    context: dict = None,
    llm_client=None
) -> dict:
    """
    Map a raw account name to a standard code.
    Returns: {mapped_to, confidence, method, note}
    """
    pack = get_locale_pack(locale)
    lang = language or pack["default_language"]

    # Step 1: Exact alias match (all languages combined)
    all_aliases = get_all_aliases(locale, lang)
    learned = _load_learned_aliases(locale)

    if raw_name in all_aliases:
        return {
            "raw_name": raw_name,
            "mapped_to": all_aliases[raw_name],
            "confidence": 1.0,
            "method": "exact",
            "note": None
        }

    # Check learned aliases
    if raw_name in learned and learned[raw_name].get("status") == "approved":
        return {
            "raw_name": raw_name,
            "mapped_to": learned[raw_name]["mapped_to"],
            "confidence": 0.95,
            "method": "learned",
            "note": "AI-learned mapping"
        }

    # Step 2: Fuzzy match (normalize)
    norm_raw = _normalize(raw_name)
    for alias, code in all_aliases.items():
        if _normalize(alias) == norm_raw:
            return {
                "raw_name": raw_name,
                "mapped_to": code,
                "confidence": 0.92,
                "method": "fuzzy",
                "note": f"Matched via fuzzy normalization to '{alias}'"
            }

    # Step 3: LLM semantic inference
    if llm_client:
        try:
            result = _llm_infer(raw_name, locale, lang, context, llm_client)
            confidence = result.get("confidence", 0.5)

            # Save for auto-learning
            if result.get("mapped_to") and confidence >= 0.7:
                _save_learned_alias(locale, raw_name, result["mapped_to"], confidence)

            return {
                "raw_name": raw_name,
                "mapped_to": result.get("mapped_to"),
                "confidence": confidence,
                "method": "llm",
                "note": result.get("reasoning", "AI semantic inference")
            }
        except Exception as e:
            pass

    # Fallback: unmapped
    return {
        "raw_name": raw_name,
        "mapped_to": None,
        "confidence": 0.0,
        "method": "failed",
        "note": "Could not map account"
    }


def _llm_infer(raw_name: str, locale: str, lang: str, context: dict, llm_client) -> dict:
    locale_names = {"tw": "Taiwan (IFRS)", "hk": "Hong Kong (HKFRS)",
                    "cn": "China Mainland (CAS)", "sg": "Singapore (SFRS)"}
    system = f"""You are a financial accounting expert specializing in {locale_names.get(locale, locale)} accounting standards.
Map the given account name to the most appropriate standard code.

Standard codes available:
{json.dumps(STANDARD_ACCOUNT_CODES, ensure_ascii=False)}

Respond ONLY with valid JSON:
{{"mapped_to": "<CODE or null>", "confidence": <0.0-1.0>, "reasoning": "<brief reason>"}}

If the account doesn't match any standard code, set mapped_to to null and confidence to 0.1."""

    context_str = ""
    if context:
        context_str = f"\nContext: parent_account={context.get('parent')}, amount={context.get('amount')}, industry={context.get('industry')}"

    user = f"Account name: {raw_name}\nLocale: {locale_names.get(locale, locale)}{context_str}"

    return llm_client.complete_json(system, user, max_tokens=500)


def map_financial_statements(
    raw_statements: dict,
    locale: str,
    language: str = None,
    llm_client=None
) -> dict:
    """
    Map all accounts in raw financial statements to standard codes.
    raw_statements: {period: {statement_type: {account_name: value}}}
    Returns: {
        mapped_statements: {period: {STANDARD_CODE: value}},
        mapping_report: {total, auto_mapped, ai_inferred, pending_review, unmapped, details}
    }
    """
    mapped_statements = {}
    details = []
    total = auto_mapped = ai_inferred = pending_review = unmapped_count = 0

    for period, statements in raw_statements.items():
        mapped_statements[period] = {}
        for stmt_type, accounts in statements.items():
            if not isinstance(accounts, dict):
                continue
            for raw_name, value in accounts.items():
                if not isinstance(value, (int, float)) and value is None:
                    continue
                try:
                    value = float(value) if value is not None else None
                except (ValueError, TypeError):
                    continue

                result = map_account(raw_name, locale, language, llm_client=llm_client)
                total += 1

                confidence = result["confidence"]
                method = result["method"]
                mapped_to = result["mapped_to"]

                if confidence >= 0.9:
                    status = "auto"
                    auto_mapped += 1
                elif confidence >= 0.7:
                    status = "ai_inferred"
                    ai_inferred += 1
                elif confidence >= 0.5:
                    status = "pending_review"
                    pending_review += 1
                else:
                    status = "unmapped"
                    unmapped_count += 1

                if mapped_to and value is not None:
                    # Aggregate if same code appears multiple times
                    if mapped_to in mapped_statements[period]:
                        mapped_statements[period][mapped_to] += value
                    else:
                        mapped_statements[period][mapped_to] = value

                details.append({
                    "period": period,
                    "raw_name": raw_name,
                    "mapped_to": mapped_to,
                    "confidence": round(confidence, 3),
                    "method": method,
                    "status": status,
                    "note": result.get("note"),
                    "value": value
                })

    mapping_report = {
        "total_accounts": total,
        "auto_mapped": auto_mapped,
        "ai_inferred": ai_inferred,
        "pending_review": pending_review,
        "unmapped": unmapped_count,
        "mapping_rate": round((auto_mapped + ai_inferred) / total * 100, 1) if total > 0 else 0,
        "details": details
    }

    return {
        "mapped_statements": mapped_statements,
        "mapping_report": mapping_report
    }
