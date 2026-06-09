"""
Module 3b: Custom Indicators Engine
Supports Excel upload and natural language description.
"""
import json
import uuid
from pathlib import Path
from typing import Optional
from .locale_config import STANDARD_ACCOUNT_CODES

BASE_DIR = Path(__file__).parent.parent.parent
CUSTOM_DIR = BASE_DIR / "data" / "custom_indicators"
CUSTOM_DIR.mkdir(parents=True, exist_ok=True)


def _load(scope: str, scope_id: str = "global") -> list:
    path = CUSTOM_DIR / scope / scope_id / "indicators.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except:
            return []
    return []


def _save(scope: str, scope_id: str, indicators: list):
    path = CUSTOM_DIR / scope / scope_id / "indicators.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(indicators, ensure_ascii=False, indent=2))


def list_indicators(tenant_id: str = None, case_id: str = None) -> list:
    """Return all applicable custom indicators (global + tenant + case)."""
    result = _load("global")
    if tenant_id:
        result = result + _load("tenant", tenant_id)
    if case_id:
        result = result + _load("case", case_id)
    return result


def add_indicator(indicator: dict, scope: str = "global",
                  scope_id: str = "global") -> dict:
    """Add or update a custom indicator."""
    indicators = _load(scope, scope_id)
    # Remove existing with same code
    indicators = [i for i in indicators if i["indicator_code"] != indicator["indicator_code"]]
    indicator["id"] = indicator.get("id") or str(uuid.uuid4())
    indicators.append(indicator)
    _save(scope, scope_id, indicators)
    return indicator


def delete_indicator(code: str, scope: str = "global", scope_id: str = "global") -> bool:
    indicators = _load(scope, scope_id)
    before = len(indicators)
    indicators = [i for i in indicators if i["indicator_code"] != code]
    _save(scope, scope_id, indicators)
    return len(indicators) < before


def parse_excel_indicators(file_bytes: bytes) -> list:
    """Parse Excel template for custom indicators."""
    import openpyxl
    import io

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ws = wb.active

    headers = None
    indicators = []

    for row in ws.iter_rows(values_only=True):
        if headers is None:
            headers = [str(c).strip() if c else "" for c in row]
            continue
        if not any(row):
            continue
        row_dict = dict(zip(headers, [str(v).strip() if v is not None else "" for v in row]))

        code = row_dict.get("indicator_code", "").strip()
        formula = row_dict.get("formula", "").strip()
        if not code or not formula:
            continue

        indicator = {
            "indicator_code": code,
            "indicator_name_zh": row_dict.get("indicator_name_zh", code),
            "indicator_name_en": row_dict.get("indicator_name_en", code),
            "formula": formula,
            "unit": row_dict.get("unit", "x"),
            "direction": row_dict.get("direction", "higher_better"),
            "warning_threshold": row_dict.get("warning_threshold", ""),
            "applicable_locale": row_dict.get("applicable_locale", "all"),
            "notes": row_dict.get("notes", ""),
        }
        indicators.append(indicator)

    return indicators


async def parse_natural_language(description: str, llm_client) -> dict:
    """Parse natural language description into a structured custom indicator."""
    system = f"""You are a financial analyst assistant. Convert the user's natural language description of a financial indicator into a structured definition.

Available standard account codes:
{json.dumps(STANDARD_ACCOUNT_CODES[:40], ensure_ascii=False)}
(... and more)

Formula syntax: Use standard account codes with arithmetic operators (+, -, *, /, parentheses).
Example: OPERATING_CASH_FLOW / (SHORT_TERM_DEBT + CURRENT_PORTION_LTD)

Respond ONLY with valid JSON:
{{
  "indicator_code": "<UPPER_SNAKE_CASE>",
  "indicator_name_zh": "<Chinese name>",
  "indicator_name_en": "<English name>",
  "formula": "<formula using standard codes>",
  "unit": "x|%|days|currency",
  "direction": "higher_better|lower_better",
  "warning_threshold": "<e.g. <1.0 or >80%>",
  "applicable_locale": "all|tw,hk|cn|sg",
  "parsed_from": "<mapping of user terms to standard codes>",
  "ambiguities": ["<list of ambiguous terms that need clarification>"],
  "confidence": <0.0-1.0>
}}"""

    return llm_client.complete_json(system, description, max_tokens=1000)


def get_excel_template_bytes() -> bytes:
    """Generate a sample Excel template for custom indicators."""
    import openpyxl
    import io

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Custom Indicators"

    headers = [
        "indicator_code", "indicator_name_zh", "indicator_name_en",
        "formula", "unit", "direction", "warning_threshold",
        "applicable_locale", "notes"
    ]

    # Style headers
    from openpyxl.styles import Font, PatternFill, Alignment
    header_fill = PatternFill(start_color="1A5276", end_color="1A5276", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[chr(64 + col)].width = 22

    # Sample row
    sample = [
        "CORE_DEBT_COVERAGE", "核心负债覆盖率", "Core Debt Coverage Ratio",
        "=OPERATING_CASH_FLOW/(SHORT_TERM_DEBT+CURRENT_PORTION_LTD)",
        "x", "higher_better", "<1.0", "all", "Core coverage excluding finance leases"
    ]
    for col, val in enumerate(sample, 1):
        ws.cell(row=2, column=col, value=val)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
