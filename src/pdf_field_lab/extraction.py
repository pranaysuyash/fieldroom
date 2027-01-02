"""Deterministic, source-grounded value extraction for document text.

This is a separate lane beside the fillable-field detector. The field lane asks
"what can be filled in?" and may correctly return zero targets on a printed
invoice. This lane asks "what useful facts are stated, and where?" Every value
carries its page, top-origin bounding box, source (native text or OCR), rule
method, raw text, optional normalized value, and a review state.

The first slice is intentionally rule-based and high precision. Extraction
never writes to the source PDF, never treats a suggestion as accepted, and
never logs raw values in warnings or audit records.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from .models import BBox
from .semantic_detect import _map_bbox_to_rotated, _normalize_page_rotation, _word_lines

EXTRACTION_SCHEMA = "pdf-field-lab.extraction.v1"
EXTRACTION_EXPORT_SCHEMA = "pdf-field-lab.extraction-export.v1"

ENTITY_TYPES: tuple[str, ...] = (
    "date",
    "amount",
    "email",
    "phone",
    "tax_id",
    "siret",
    "invoice_number",
    "receipt_number",
    "reference_id",
    "name",
    "text",
)
REVIEW_STATES: tuple[str, ...] = (
    "suggested",
    "accepted",
    "corrected",
    "rejected",
    "missing",
)

MIN_NATIVE_TEXT_CHARS = 40
MAX_VALUES_PER_PAGE = 200
# OCR defaults: 300 dpi with a full-page PSM keeps small total and date lines.
DEFAULT_OCR_DPI = 300
DEFAULT_OCR_PSM = 4
# One review suggestion per distinct value per page for these high-repeat types.
_SINGLE_VALUE_ENTITY_TYPES = frozenset(
    {"date", "amount", "tax_id", "siret", "invoice_number", "phone"}
)
# Amounts in these line contexts are breakdown or penalty text, not invoice
# totals or line amounts.
_AMOUNT_CONTEXT_SKIP = re.compile(
    r"(?i)\bDEEE\b|\bIndemnit[e\u00e9]\s+forfaitaire\b|\bau capital\b"
)
# Emails on electronic-address metadata lines or website footer lines are
# extra address text, not the invoice contact email.
_EMAIL_CONTEXT_SKIP = re.compile(r"(?i)\(EM\)|\bwww\.|https?://")
# A VAT number on a website footer line or a legal footer line with a postal
# address and a contact email is the company footer, not an invoice party tax
# id.
_TAX_ID_CONTEXT_SKIP = re.compile(
    r"(?i)\bwww\.|https?://|"
    r"(?=.*\S+@\S+\.\S+)(?=.*\b\d{1,4}\s+(?:[\w'\u2019.-]+\s+){0,3}"
    r"(?:rue|avenue|boulevard|street|road|stra(?:\u00df|ss)e|platz)\b)"
)
# A line-item row carries unit prices or a line date, not an invoice total or
# invoice date. A two-currency row is a unit price plus a line amount; a row
# with a `du <date>` and an amount is a dated service line.
_TOTAL_ROW_LABEL = re.compile(
    r"(?i)^\s*(?:total|sous[- ]total|subtotal|tva|vat|net|montant|taxe)\b"
)
_CURRENCY_IN_TEXT = re.compile(
    r"(?i)(?<![A-Za-z])(?:INR|USD|EUR|GBP|Rs\.?)(?![A-Za-z])|\u20b9|\$|\u20ac|\u00a3"
)
_LINE_DATE = re.compile(r"(?i)\bdu\s+\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b")
# A German label that OCR can leave on a line by itself, with the value on
# the next line (for example "Kauferreferenz" after a merged address line).
_GERMAN_LABEL_END = re.compile(
    r"(?i)(?:Rechnungsnummer|K(?:\u00e4|ae|a)uferreferenz|USt[\-\s]?[Il1]dNr\.?)\s*$"
)


def _is_line_item_row(line_text: str) -> bool:
    if _TOTAL_ROW_LABEL.match(line_text):
        return False
    currency_count = len(_CURRENCY_IN_TEXT.findall(line_text))
    if currency_count >= 2:
        return True
    return currency_count >= 1 and bool(_LINE_DATE.search(line_text))


@dataclass(frozen=True)
class ExtractedValue:
    """One suggested value with source provenance.

    ``review_state`` on a fresh extraction is always ``suggested``. Review
    decisions are stored separately so predictions and corrections never blur.
    """

    id: str
    entity_type: str
    raw_text: str
    normalized_value: str | None
    label: str | None
    page: int
    bbox: BBox
    source: str
    method: str
    confidence: float
    review_state: str = "suggested"
    field_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["bbox"] = self.bbox.as_dict()
        data["confidence"] = round(self.confidence, 3)
        return data


@dataclass
class ExtractionReport:
    schema: str
    source_sha256: str
    values: list[ExtractedValue] = field(default_factory=list)
    pages: list[dict[str, Any]] = field(default_factory=list)
    backend_status: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    preset: dict[str, Any] | None = None
    family: str | None = None
    line_items: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "source_sha256": self.source_sha256,
            "values": [value.as_dict() for value in self.values],
            "pages": self.pages,
            "backend_status": self.backend_status,
            "warnings": self.warnings,
            "preset": self.preset,
            "family": self.family,
            "line_items": self.line_items,
        }


@dataclass(frozen=True)
class _Rule:
    entity_type: str
    method: str
    confidence: float
    pattern: re.Pattern[str]
    normalize: Callable[[re.Match[str]], str | None]
    label_group: str | None = None
    raw_full: bool = False


def _valid_iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _normalize_iso(match: re.Match[str]) -> str | None:
    raw = match.group("value")
    parts = re.split(r"[-/.]", raw)
    if len(parts) != 3:
        return None
    if len(parts[0]) == 4:
        year, month, day = (int(part) for part in parts)
    else:
        day, month, year = (int(part) for part in parts)
    return _valid_iso(year, month, day)


_MONTH_FORMATS = (
    "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y",
    "%B %d %Y", "%b %d %Y",
)


def _normalize_month_name(match: re.Match[str]) -> str | None:
    raw = " ".join(match.group("value").split())
    raw = re.sub(r"\s*,\s*", ", ", raw)
    for fmt in _MONTH_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _normalize_email(match: re.Match[str]) -> str | None:
    return match.group("value").strip().lower()


def _digits(raw: str) -> str:
    return re.sub(r"\D", "", raw)


def _normalize_phone(match: re.Match[str]) -> str | None:
    raw = match.group("value")
    digits = _digits(raw)
    if not 7 <= len(digits) <= 15:
        return None
    return f"+{digits}" if raw.strip().startswith("+") else digits


def _amount_decimal_text(raw: str) -> str:
    """Turn a matched amount number into a dot-decimal string.

    A comma is a decimal separator when it is followed by one or two digits
    and there is no dot (for example "104,90"). Otherwise it is a thousands
    separator (for example "1,250.50" or "2,400").
    """
    if re.fullmatch(r"[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]{1,2})?", raw):
        raw = raw.replace(" ", "")
    if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?", raw):
        return raw.replace(".", "").replace(",", ".")
    if "." in raw:
        return raw.replace(",", "")
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+", raw):
        return raw.replace(",", "")
    if re.fullmatch(r"[0-9]+,[0-9]{1,2}", raw):
        return raw.replace(",", ".")
    return raw.replace(",", "")


def _normalize_amount(match: re.Match[str]) -> str | None:
    number = _amount_decimal_text(match.group("value"))
    try:
        amount = float(number)
    except ValueError:
        return None
    currency = match.group("currency").strip()
    currency = currency.replace("Rs.", "INR").replace("Rs", "INR").replace("$", "USD")
    currency = currency.replace("€", "EUR").replace("£", "GBP").upper()
    return f"{currency} {amount:.2f}"


def _normalize_bare_amount(match: re.Match[str]) -> str | None:
    number = _amount_decimal_text(match.group("value"))
    try:
        amount = float(number)
    except ValueError:
        return None
    return f"{amount:.2f}"


def _normalize_identifier(match: re.Match[str]) -> str | None:
    value = match.group("value").strip().strip(".,;:")
    if not value:
        return None
    # High precision: identifiers almost always carry at least one digit, and
    # reject plain label words such as "Date" or "Total".
    if not any(char.isdigit() for char in value):
        return None
    if value.lower() in {"no", "number", "date", "total", "amount"}:
        return None
    return value


def _normalize_tax_id(match: re.Match[str]) -> str | None:
    value = re.sub(r"\s+", "", match.group("value")).strip(".,;:").upper()
    if len(value) < 6 or not re.fullmatch(r"[A-Z0-9][A-Z0-9\-/]{4,29}", value):
        return None
    # A tax id always has at least one digit; a plain word after "VAT" is not one.
    if not any(char.isdigit() for char in value):
        return None
    return value


def _label_from(match: re.Match[str], group: str | None, fallback: str) -> str:
    if group:
        value = match.group(group)
        if value:
            return " ".join(value.split()).strip(" :#-")
    return fallback


_AMOUNT_NUMBER = r"(?:[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]{1,2})?|[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?|[0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]+)(?:\.[0-9]{1,2})?"
_CURRENCY = r"(?:₹|Rs\.?|INR|USD|EUR|GBP|\$|€|£)"
_MONTH_NAME = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)

_RULES: tuple[_Rule, ...] = (
    _Rule(
        "email", "rule.email.v1", 0.95,
        re.compile(r"(?<!\w)(?P<value>[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})(?!\w)"),
        _normalize_email,
    ),
    _Rule(
        "amount", "rule.amount.v1", 0.86,
        # A currency token that follows a number belongs to that number, so it
        # must not start a new amount (for example "100,00 EUR 10,00").
        re.compile(rf"(?<![0-9])(?<![0-9]\s)(?P<currency>{_CURRENCY})\s*(?P<value>{_AMOUNT_NUMBER})(?![0-9])"),
        _normalize_amount,
        raw_full=True,
    ),
    _Rule(
        "amount", "rule.amount.v1", 0.86,
        re.compile(rf"(?<![0-9A-Za-z])(?<![0-9]\s)(?P<value>{_AMOUNT_NUMBER})\s*(?P<currency>{_CURRENCY})(?!\w)"),
        _normalize_amount,
        raw_full=True,
    ),
    _Rule(
        "amount", "rule.amount.de_thousands", 0.86,
        # German dot-thousands with a comma decimal (for example "2.280,00").
        re.compile(r"(?<![\d.,])(?P<value>[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{2})(?![\d.,])"),
        _normalize_bare_amount,
    ),
    _Rule(
        "amount", "rule.amount.de_decimal", 0.84,
        # German amount rows with a German label or unit (for example
        # "Nettobetrag 2.940,00" or "USt. ... 558,60"). The last comma
        # decimal on the line is the row value; a unit price before it is not.
        re.compile(
            r"(?i)\b(?:Nettobetrag|Zwischensumme|Gesamtbetrag|Bruttobetrag|"
            r"Rechnungsbetrag|USt\.?|MwSt\.?|Umsatzsteuer|Mehrwertsteuer|Std\.?)"
            r"(?![A-Za-z]).*?(?P<value>[0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2})\s*$"
        ),
        _normalize_bare_amount,
    ),
    _Rule(
        "date", "rule.date.iso", 0.95,
        re.compile(r"(?<!\d)(?P<value>(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))(?!\d)"),
        _normalize_iso,
    ),
    _Rule(
        "date", "rule.date.day_first", 0.82,
        re.compile(r"(?<!\d)(?P<value>(?:0?[1-9]|[12]\d|3[01])[/.](?:0?[1-9]|1[0-2])[/.](?:19|20)\d{2})(?!\d)"),
        _normalize_iso,
    ),
    _Rule(
        "date", "rule.date.month_name", 0.88,
        re.compile(
            rf"(?<!\w)(?P<value>(?:{_MONTH_NAME}\s+\d{{1,2}}(?:\s*,\s*|\s+)(?:19|20)\d{{2}}|"
            rf"\d{{1,2}}\s+{_MONTH_NAME}\s+(?:19|20)\d{{2}}))(?!\w)"
        ),
        _normalize_month_name,
    ),
    _Rule(
        "tax_id", "rule.tax_id.gstin", 0.95,
        re.compile(r"(?<![A-Z0-9])(?P<value>\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9])(?![A-Z0-9])"),
        _normalize_tax_id,
        label_group=None,
    ),
    _Rule(
        "tax_id", "rule.tax_id.pan", 0.86,
        re.compile(r"(?<![A-Z0-9])(?P<value>[A-Z]{5}\d{4}[A-Z])(?![A-Z0-9])"),
        _normalize_tax_id,
    ),
    _Rule(
        "tax_id", "rule.tax_id.label_anchor", 0.88,
        re.compile(
            r"(?i)\b(?P<label>GSTIN|GST\s*(?:IN|No\.?|Number)|PAN|TIN|VAT\s*(?:No\.?|Number)?|"
            r"USt[\-\s]?[Il1]dNr\.?|USt[\-\s]?ID|"
            r"Tax\s*ID|CIN|UEN|ABN|EIN|Registration\s*(?:No\.?|Number))(?![A-Za-z])\s*[:#\-]?\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9\-/]{5,19})\b"
        ),
        _normalize_tax_id,
        label_group="label",
    ),
    _Rule(
        "tax_id", "rule.tax_id.vat_label", 0.9,
        re.compile(
            r"(?i)\b(?P<label>(?:TVA|VAT)(?:\s*(?:intra(?:communautaire)?|No\.?|Number))?)"
            r"(?![A-Za-z])\s*[:#\-]?\s*"
            r"(?P<value>[A-Z]{2}\s?\d{2}(?:\s?\d{3}){3})\b"
        ),
        _normalize_tax_id,
        label_group="label",
    ),
    _Rule(
        "siret", "rule.siret.v1", 0.9,
        re.compile(
            r"(?i)\b(?P<label>SIRET)\s*[:#\-]?\s*"
            r"(?P<value>\d{3}\s?\d{3}\s?\d{3}\s?\d{5})\b"
        ),
        _normalize_tax_id,
        label_group="label",
    ),
    _Rule(
        "invoice_number", "rule.identifier.invoice_number", 0.9,
        re.compile(
            r"(?i)\b(?P<label>(?:tax\s+)?invoice|bill|facture)\s*(?:no\.?|number|num|#|n\u00b0|n\u00ba)\s*[:#\-]?\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "invoice_number", "rule.identifier.invoice_number", 0.88,
        re.compile(
            r"(?i)\b(?P<label>(?:tax\s+)?invoice|bill|facture)\s*[:#]\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "receipt_number", "rule.identifier.receipt_number", 0.9,
        re.compile(
            r"(?i)\b(?P<label>receipt|rcpt)\s*(?:no\.?|number|num|#)\s*[:#\-]?\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "receipt_number", "rule.identifier.receipt_number", 0.88,
        re.compile(
            r"(?i)\b(?P<label>receipt|rcpt)\s*[:#]\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "reference_id", "rule.identifier.reference_id", 0.86,
        re.compile(
            r"(?i)\b(?P<label>ref(?:erence)?|order|document|doc|account)\s*(?:no\.?|number|num|#)\s*[:#\-]?\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "reference_id", "rule.identifier.reference_id", 0.86,
        re.compile(
            r"(?i)\b(?P<label>(?:n\u00b0\s*)?bon\s+de\s+commande)\s*[:#]\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "reference_id", "rule.identifier.reference_id", 0.86,
        re.compile(
            r"(?i)\b(?P<label>(?:(?:num[e\u00e9]ro|n[\u00b0o])\s+(?:de\s+)?)?dossier)"
            r"(?:\s*(?:n[\u00b0o]|no\.?|num[e\u00e9]ro)\s*[:#]?|\s*[:#])\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "invoice_number", "rule.identifier.invoice_number", 0.9,
        re.compile(
            r"(?i)\b(?P<label>Rechnungsnummer|Rechnungs[\-\s]?Nr\.?)\s*[:#\-]?\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "reference_id", "rule.identifier.reference_id", 0.86,
        re.compile(
            r"(?i)\b(?P<label>K(?:\u00e4|ae|a)uferreferenz)\s*[:#\-]?\s*"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9/_-]{1,29})\b"
        ),
        _normalize_identifier,
        label_group="label",
    ),
    _Rule(
        "phone", "rule.phone.label_anchor", 0.85,
        re.compile(
            r"(?i)\b(?:phone|mobile|tel(?:ephone)?|contact|whatsapp|call)\s*"
            r"(?:no\.?|number|#)?\s*[:：\-]?\s*(?P<value>\+?\d[\d \t().\-]{7,18}\d)"
        ),
        _normalize_phone,
    ),
    _Rule(
        "phone", "rule.phone.international", 0.85,
        re.compile(r"(?<!\w)(?P<value>\+\d{1,3}[\s.\-]?\d[\d\s.\-]{6,16}\d)(?!\w)"),
        _normalize_phone,
    ),
    _Rule(
        "phone", "rule.phone.national", 0.8,
        re.compile(r"(?<![\d+])(?P<value>0[1-9](?:[\s.\-]?\d{2}){4})(?![\d])"),
        _normalize_phone,
    ),
)


def _line_runs(line: list[dict[str, Any]]) -> list[tuple[dict[str, Any], int, int]]:
    """Join one visual line and map each character range back to its word."""
    cursor = 0
    runs: list[tuple[dict[str, Any], int, int]] = []
    for word in line:
        text = str(word["text"])
        if not text:
            continue
        if runs:
            cursor += 1
        start = cursor
        cursor += len(text)
        runs.append((word, start, cursor))
    return runs


def _span_bbox(
    runs: list[tuple[dict[str, Any], int, int]],
    start: int,
    end: int,
    *,
    page_width: float,
    page_height: float,
) -> BBox | None:
    words = [word for word, word_start, word_end in runs if word_end > start and word_start < end]
    if not words:
        return None
    x0 = max(0.0, min(float(word["x0"]) for word in words))
    top = max(0.0, min(float(word["top"]) for word in words))
    x1 = min(page_width, max(float(word["x1"]) for word in words))
    bottom = min(page_height, max(float(word["bottom"]) for word in words))
    if x1 <= x0 or bottom <= top:
        return None
    return BBox(round(x0, 3), round(top, 3), round(x1 - x0, 3), round(bottom - top, 3))


def _bbox_overlap_ratio(first: BBox, second: BBox) -> float:
    x0 = max(first.x, second.x)
    y0 = max(first.y, second.y)
    x1 = min(first.x + first.width, second.x + second.width)
    y1 = min(first.y + first.height, second.y + second.height)
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    smaller = min(first.width * first.height, second.width * second.height)
    return intersection / smaller if smaller else 0.0


_KIND_FOR_ENTITY = {
    "date": "date", "amount": "amount", "email": "email", "phone": "phone",
    "tax_id": "tax_id", "siret": "identifier", "invoice_number": "identifier", "receipt_number": "identifier",
    "reference_id": "identifier", "name": "name", "text": "text",
}
_EMAIL = r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
_KIND_VALUE_PATTERNS = {
    "date": rf"(?:{_MONTH_NAME}\s+\d{{1,2}}(?:\s*,\s*|\s+)(?:19|20)\d{{2}}|\d{{1,2}}\s+{_MONTH_NAME}\s+(?:19|20)\d{{2}}|(?:19|20)\d{{2}}[-/.](?:0?[1-9]|1[0-2])[-/.](?:0?[1-9]|[12]\d|3[01])|(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.](?:19|20)\d{{2}})",
    "amount": rf"(?:{_CURRENCY}\s*{_AMOUNT_NUMBER}|{_AMOUNT_NUMBER}\s*{_CURRENCY}|{_AMOUNT_NUMBER})",
    "email": _EMAIL,
    "phone": r"\+?\d[\d \t().\-]{6,18}\d",
    "tax_id": r"[A-Za-z0-9][A-Za-z0-9\-/]{4,29}",
    "identifier": r"[A-Za-z0-9][A-Za-z0-9/_-]{1,39}",
    "name": r"[A-Za-z][A-Za-z.'\-]*(?:\s+[A-Za-z][A-Za-z.'\-]*){0,9}",
    "text": r"[^\n]{1,120}",
}


def _parse_date_text(raw: str) -> str | None:
    text = raw.strip()
    match = re.fullmatch(r"((?:19|20)\d{2})[-/.](0?[1-9]|1[0-2])[-/.](0?[1-9]|[12]\d|3[01])", text)
    if match:
        return _valid_iso(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    match = re.fullmatch(r"(0?[1-9]|[12]\d|3[01])[-/.](0?[1-9]|1[0-2])[-/.](19|20)(\d{2})", text)
    if match:
        return _valid_iso(int(match.group(3) + match.group(4)), int(match.group(2)), int(match.group(1)))
    for fmt in _MONTH_FORMATS:
        try:
            return datetime.strptime(" ".join(text.split()), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_amount_text(raw: str) -> str | None:
    match = re.search(rf"(?P<currency>{_CURRENCY})?\s*(?P<value>{_AMOUNT_NUMBER})", raw.strip())
    if not match:
        return None
    number = _amount_decimal_text(match.group("value"))
    try:
        amount = float(number)
    except ValueError:
        return None
    currency = (match.group("currency") or "").strip()
    currency = currency.replace("Rs.", "INR").replace("Rs", "INR").replace("$", "USD")
    currency = currency.replace("€", "EUR").replace("£", "GBP").upper()
    return f"{currency} {amount:.2f}" if currency else f"{amount:.2f}"


def _normalize_kind(kind: str, raw: str) -> str | None:
    text = raw.strip()
    if kind == "date":
        return _parse_date_text(text)
    if kind == "amount":
        return _parse_amount_text(text)
    if kind == "email":
        match = re.fullmatch(_EMAIL, text)
        return match.group(0).lower() if match else None
    if kind == "phone":
        digits = _digits(text)
        if not 7 <= len(digits) <= 15:
            return None
        return f"+{digits}" if text.startswith("+") else digits
    if kind == "tax_id":
        cleaned = re.sub(r"\s+", "", text).strip(".,;:").upper()
        return cleaned if re.fullmatch(r"[A-Z0-9][A-Z0-9\-/]{4,29}", cleaned) else None
    if kind == "identifier":
        cleaned = text.strip().strip(".,;:")
        if not cleaned or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/_-]{1,39}", cleaned):
            return None
        return cleaned if any(char.isdigit() for char in cleaned) else None
    if kind == "name":
        cleaned = " ".join(text.split()).strip(" .,;:")
        if not 2 <= len(cleaned) <= 80:
            return None
        if sum(char.isalpha() for char in cleaned) < 2:
            return None
        return cleaned if re.fullmatch(r"[A-Za-z][A-Za-z.'\- ]*", cleaned) else None
    if kind == "text":
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 120 or not any(char.isalpha() for char in cleaned):
            return None
        return cleaned
    return None


@lru_cache(maxsize=None)
def _anchored_pattern(aliases: tuple[str, ...], kind: str) -> re.Pattern[str]:
    ordered = sorted({alias.strip().lower() for alias in aliases if alias.strip()}, key=len, reverse=True)
    alternatives = "|".join(re.escape(alias) for alias in ordered)
    value = _KIND_VALUE_PATTERNS[kind]
    return re.compile(rf"(?i)\b(?P<label>(?:{alternatives}))\s*[:#]\s*(?P<value>{value})")


PRESET_DEFS: dict[str, dict[str, Any]] = {
    "invoice_receipt": {
        "label": "Invoice or receipt",
        "fields": [
            {"field_id": "invoice_number", "label": "Invoice number", "entity_type": "invoice_number", "kind": "identifier",
             "aliases": ("invoice no", "invoice number", "tax invoice no", "invoice no.", "bill no", "bill number")},
            {"field_id": "receipt_number", "label": "Receipt number", "entity_type": "receipt_number", "kind": "identifier",
             "aliases": ("receipt no", "receipt number", "receipt no.")},
            {"field_id": "invoice_date", "label": "Invoice date", "entity_type": "date", "kind": "date",
             "aliases": ("invoice date", "bill date", "date of invoice")},
            {"field_id": "due_date", "label": "Due date", "entity_type": "date", "kind": "date",
             "aliases": ("due date", "payment due date", "due on")},
            {"field_id": "total_amount", "label": "Total amount", "entity_type": "amount", "kind": "amount",
             "aliases": ("total amount", "grand total", "amount due", "total payable", "invoice total", "net payable", "total")},
            {"field_id": "tax_amount", "label": "Tax amount", "entity_type": "amount", "kind": "amount",
             "aliases": ("tax amount", "gst amount", "vat amount", "total tax", "gst", "vat", "tax")},
            {"field_id": "tax_id", "label": "Tax ID", "entity_type": "tax_id", "kind": "tax_id",
             "aliases": ("gstin", "gst no", "gst number", "tax id", "vat no", "pan")},
            {"field_id": "seller_name", "label": "Seller name", "entity_type": "name", "kind": "name",
             "aliases": ("seller name", "supplier name", "vendor name", "company name", "billed by")},
            {"field_id": "contact_email", "label": "Email", "entity_type": "email", "kind": "email",
             "aliases": ("email", "e-mail", "contact email")},
            {"field_id": "contact_phone", "label": "Phone", "entity_type": "phone", "kind": "phone",
             "aliases": ("phone", "mobile", "phone no", "contact no", "telephone")},
        ],
    },
    "report": {
        "label": "Report",
        "fields": [
            {"field_id": "report_date", "label": "Report date", "entity_type": "date", "kind": "date",
             "aliases": ("report date", "date of report", "sample date", "collection date")},
            {"field_id": "reference_id", "label": "Reference number", "entity_type": "reference_id", "kind": "identifier",
             "aliases": ("reference no", "reference number", "ref no", "report id", "report no", "accession no", "lab no")},
            {"field_id": "patient_name", "label": "Patient name", "entity_type": "name", "kind": "name",
             "aliases": ("patient name", "name of patient", "patient")},
            {"field_id": "provider_name", "label": "Provider name", "entity_type": "name", "kind": "name",
             "aliases": ("provider name", "doctor", "physician", "referred by", "consultant", "pathologist")},
            {"field_id": "test_name", "label": "Test name", "entity_type": "text", "kind": "text",
             "aliases": ("test name", "investigation", "analyte", "test")},
            {"field_id": "test_value", "label": "Test value", "entity_type": "text", "kind": "text",
             "aliases": ("test value", "observed value", "result", "value")},
            {"field_id": "reference_range", "label": "Reference range", "entity_type": "text", "kind": "text",
             "aliases": ("reference range", "normal range", "ref range", "biological reference interval")},
            {"field_id": "contact_email", "label": "Email", "entity_type": "email", "kind": "email",
             "aliases": ("email", "e-mail", "contact email")},
            {"field_id": "contact_phone", "label": "Phone", "entity_type": "phone", "kind": "phone",
             "aliases": ("phone", "mobile", "phone no", "contact no", "telephone")},
            {"field_id": "total_amount", "label": "Total charges", "entity_type": "amount", "kind": "amount",
             "aliases": ("total charges", "total amount", "total")},
        ],
    },
}
PRESET_NAMES: tuple[str, ...] = tuple(PRESET_DEFS)


def _find_matching_value(existing: list[ExtractedValue], *, page_number: int,
                         bbox: BBox, normalized: str) -> ExtractedValue | None:
    for value in existing:
        if value.page != page_number or value.normalized_value != normalized:
            continue
        if _bbox_overlap_ratio(value.bbox, bbox) >= 0.6:
            return value
    return None


def _scan_anchored(
    words: list[dict[str, Any]],
    specs: list[dict[str, Any]],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
    existing: list[ExtractedValue],
    id_maker: Callable[[dict[str, Any]], str],
    method_for: Callable[[dict[str, Any]], str],
    confidence: float = 0.85,
) -> tuple[list[ExtractedValue], list[tuple[dict[str, Any], str]]]:
    added: list[ExtractedValue] = []
    hits: list[tuple[dict[str, Any], str]] = []
    seen: list[tuple[str, BBox]] = []

    def scan_line(line: list[dict[str, Any]]) -> None:
        runs = _line_runs(line)
        if not runs:
            return
        line_text = " ".join(str(word["text"]) for word in line if str(word["text"]))
        for spec in specs:
            for match in spec["pattern"].finditer(line_text):
                group_text = match.group("value")
                start, end = match.span("value")
                raw = group_text.strip()
                if not raw:
                    continue
                left_trim = len(group_text) - len(group_text.lstrip())
                right_trim = len(group_text) - len(group_text.rstrip())
                start += left_trim
                end -= right_trim
                normalized = _normalize_kind(spec["kind"], raw)
                if normalized is None:
                    continue
                bbox = _span_bbox(runs, start, end, page_width=page_width, page_height=page_height)
                if bbox is None:
                    continue
                if any(kind == spec["entity_type"] and _bbox_overlap_ratio(box, bbox) >= 0.6
                       for kind, box in seen):
                    continue
                seen.append((spec["entity_type"], bbox))
                found = _find_matching_value(
                    existing, page_number=page_number, bbox=bbox, normalized=normalized)
                if found is not None:
                    hits.append((spec, found.id))
                    continue
                value = ExtractedValue(
                    id=id_maker(spec),
                    entity_type=spec["entity_type"],
                    raw_text=raw,
                    normalized_value=normalized,
                    label=_label_from(match, "label", spec.get("label_fallback", spec["entity_type"])),
                    page=page_number,
                    bbox=bbox,
                    source=source,
                    method=method_for(spec),
                    confidence=confidence,
                    field_id=spec.get("field_id"),
                )
                added.append(value)
                hits.append((spec, value.id))

    lines = _word_lines(words)
    for line in lines:
        scan_line(line)
    for offset in (1, 2):
        for first, later in zip(lines, lines[offset:]):
            first_text = " ".join(str(word["text"]) for word in first if str(word["text"])).strip()
            if not first_text.endswith((":", "#")):
                continue
            scan_line([*first, *later])
    return added, hits


def _extract_preset_page(
    words: list[dict[str, Any]],
    *,
    preset_name: str,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
    existing: list[ExtractedValue],
) -> tuple[list[ExtractedValue], dict[str, list[str]]]:
    specs = [{
        "field_id": field_def["field_id"],
        "entity_type": field_def["entity_type"],
        "kind": field_def["kind"],
        "label_fallback": field_def["label"],
        "pattern": _anchored_pattern(field_def["aliases"], field_def["kind"]),
    } for field_def in PRESET_DEFS[preset_name]["fields"]]
    counter = 0

    def id_maker(spec: dict[str, Any]) -> str:
        nonlocal counter
        counter += 1
        return f"preset-{page_number}-{counter:03d}"

    added, hits = _scan_anchored(
        words, specs, page_number=page_number, page_width=page_width,
        page_height=page_height, source=source, existing=existing,
        id_maker=id_maker,
        method_for=lambda spec: f"preset.{preset_name}.{spec['field_id']}",
    )
    candidates: dict[str, list[str]] = {}
    for spec, value_id in hits:
        bucket = candidates.setdefault(spec["field_id"], [])
        if value_id not in bucket:
            bucket.append(value_id)
    return added, candidates


def _extract_family_page(
    words: list[dict[str, Any]],
    *,
    rules: list[dict[str, str]],
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
    existing: list[ExtractedValue],
) -> list[ExtractedValue]:
    specs: list[dict[str, Any]] = []
    for rule in rules or []:
        label = str(rule.get("label") or "").strip()
        entity_type = rule.get("entity_type")
        if not label or entity_type not in ENTITY_TYPES:
            continue
        kind = _KIND_FOR_ENTITY.get(entity_type, "text")
        specs.append({
            "entity_type": entity_type,
            "kind": kind,
            "label_fallback": label,
            "pattern": _anchored_pattern((label,), kind),
        })
    if not specs:
        return []
    counter = 0

    def id_maker(spec: dict[str, Any]) -> str:
        nonlocal counter
        counter += 1
        return f"family-{page_number}-{counter:03d}"

    added, _ = _scan_anchored(
        words, specs, page_number=page_number, page_width=page_width,
        page_height=page_height, source=source, existing=existing,
        id_maker=id_maker, method_for=lambda spec: "family.rule.v1",
        confidence=0.8,
    )
    return added


def _build_preset_result(
    preset_name: str,
    candidates: dict[str, list[str]],
    values: list[ExtractedValue],
) -> dict[str, Any]:
    by_id = {value.id: value for value in values}
    definition = PRESET_DEFS[preset_name]
    fields: list[dict[str, Any]] = []
    for field_def in definition["fields"]:
        ids = [value_id for value_id in candidates.get(field_def["field_id"], [])
               if value_id in by_id]
        entry: dict[str, Any] = {
            "field_id": field_def["field_id"],
            "label": field_def["label"],
            "value_ids": ids,
        }
        if not ids:
            entry.update(status="not_found", reason="No matching label and value found.")
        elif len(ids) == 1:
            value = by_id[ids[0]]
            entry.update(
                status="found",
                reason=f"Matched '{value.label or field_def['label']}' on page {value.page}.",
            )
        else:
            entry.update(
                status="ambiguous",
                reason=f"{len(ids)} candidate values matched; review each candidate.")
        fields.append(entry)
    return {"name": preset_name, "label": definition["label"], "fields": fields}


_LINE_ITEM_HEADER_WORDS = {
    "description": {"description", "item", "items", "particulars", "product", "service", "details"},
    "amount": {"amount", "total", "value"},
}
_LINE_ITEM_QUANTITY_WORDS = {"qty", "quantity", "units", "nos"}
_LINE_ITEM_RATE_WORDS = {"rate", "price", "unit"}
_LINE_ITEM_STOP_PREFIXES = (
    "subtotal", "sub total", "grand total", "total", "tax", "gst", "vat",
    "discount", "amount due", "balance due", "payment", "balance",
)
_LINE_ITEM_NUMBER = re.compile(
    rf"(?<![A-Za-z0-9/_-])(?:(?P<currency>{_CURRENCY})\s*)?(?P<value>{_AMOUNT_NUMBER})(?![0-9])"
)
MAX_LINE_ITEMS_PER_PAGE = 100
_TOTAL_TAX_COLUMN = re.compile(
    r"(?i)\b(?P<label>TOTAL\s+(?:TVA|VAT|TAX|GST)|(?:TVA|VAT|TAX|GST)\s+TOTAL)\b"
)
_COLUMN_AMOUNT_TOKEN = re.compile(
    rf"(?<![A-Za-z0-9])(?:(?P<currency>{_CURRENCY})\s*)?(?P<value>{_AMOUNT_NUMBER})(?![0-9])"
)
_COLUMN_TOTAL_VERTICAL_WINDOW = 40.0
_OCR_TOTAL_COLUMN = re.compile(r"(?i)\b(?P<label>TOTAL\s+(?:HT|TTC)|NET\s+A\s+PAYER)\b")
_CURRENCY_CODES = {
    "₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR",
    "$": "USD", "usd": "USD",
    "€": "EUR", "eur": "EUR",
    "£": "GBP", "gbp": "GBP",
}
# Currency codes count as words near punctuation or digits, but not inside an
# email, URL, or ordinary word (for example `sales@eur.com`).
_PAGE_CURRENCY_CODE = re.compile(
    r"(?i)(?<![A-Za-z@._/-])(?:Rs\.?|INR|USD|EUR|GBP)(?![A-Za-z@._/-])"
)


def _line_words_text(line: list[dict[str, Any]]) -> str:
    return " ".join(str(word["text"]) for word in line if str(word["text"])).strip()


def _is_line_item_header(text: str) -> bool:
    tokens = {re.sub(r"[^a-z]", "", token.lower()) for token in text.split()}
    tokens.discard("")
    has_description = bool(tokens & _LINE_ITEM_HEADER_WORDS["description"])
    has_amount = bool(tokens & _LINE_ITEM_HEADER_WORDS["amount"])
    has_numeric_column = bool(tokens & (_LINE_ITEM_QUANTITY_WORDS | _LINE_ITEM_RATE_WORDS))
    return has_description and has_amount and has_numeric_column


def _extract_line_items(
    words: list[dict[str, Any]],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
) -> list[dict[str, Any]]:
    """Group repeated table rows after a description/qty/rate/amount header.

    Rows are deterministic: the last number is the amount, an earlier bare
    integer is quantity, and another earlier number is unit price. Grouping
    stops at subtotal/tax/total lines or at the first row without an amount.
    """
    lines = _word_lines(words)
    items: list[dict[str, Any]] = []
    header_index: int | None = None
    for index, line in enumerate(lines):
        if _is_line_item_header(_line_words_text(line)):
            header_index = index
            break
    if header_index is None:
        return []

    for line in lines[header_index + 1:]:
        if len(items) >= MAX_LINE_ITEMS_PER_PAGE:
            break
        text = _line_words_text(line)
        if not text:
            continue
        lowered = text.lower().lstrip(" .,;:-")
        if any(lowered.startswith(prefix) and
               (len(lowered) == len(prefix) or not lowered[len(prefix)].isalnum())
               for prefix in _LINE_ITEM_STOP_PREFIXES):
            break
        matches = list(_LINE_ITEM_NUMBER.finditer(text))
        if not matches:
            if items:
                break
            continue
        first = matches[0]
        description = text[:first.start()].strip(" .,;:-|")
        if not description:
            if items:
                break
            continue
        last_match = matches[-1]
        if not (last_match.group("currency") or "." in last_match.group("value") or len(matches) >= 2):
            if items:
                break
            continue
        raw_tokens = [match.group(0).strip() for match in matches]
        amount = _parse_amount_text(raw_tokens[-1])
        if amount is None:
            if items:
                break
            continue
        earlier = matches[:-1]
        quantity: str | None = None
        unit_price: str | None = None
        for match in earlier:
            token = match.group(0).strip()
            if match.group("currency"):
                unit_price = _parse_amount_text(token)
            elif "." not in match.group("value"):
                quantity = match.group("value")
            else:
                unit_price = _parse_amount_text(token)
        runs = _line_runs(line)
        bbox = _span_bbox(runs, 0, len(text), page_width=page_width, page_height=page_height)
        if bbox is None:
            continue
        items.append({
            "page": page_number,
            "description": description,
            "quantity": quantity,
            "unit_price": unit_price,
            "amount": amount,
            "bbox": bbox.as_dict(),
            "source": source,
            "method": "relation.line_item.v1",
        })
    return items


def _column_tax_total_candidates(
    words: list[dict[str, Any]],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
) -> list[dict[str, Any]]:
    """Find a bare amount in a column under a TOTAL TVA/VAT/TAX header.

    The value has no currency token of its own. Column membership is decided
    by horizontal overlap with the header label on a line below the header.
    """
    lines = _word_lines(words)
    candidates: list[dict[str, Any]] = []
    for header_line in lines:
        runs = _line_runs(header_line)
        if not runs:
            continue
        header_text = " ".join(str(word["text"]) for word in header_line if str(word["text"]))
        for match in _TOTAL_TAX_COLUMN.finditer(header_text):
            columns = [word for word, start, end in runs
                       if end > match.start() and start < match.end()]
            if not columns:
                continue
            col_x0 = min(float(word["x0"]) for word in columns)
            col_x1 = max(float(word["x1"]) for word in columns)
            header_top = min(float(word["top"]) for word in columns)
            label = " ".join(match.group("label").split())
            for line in lines:
                line_top = min(float(word["top"]) for word in line)
                if not 2.0 <= line_top - header_top <= _COLUMN_TOTAL_VERTICAL_WINDOW:
                    continue
                line_runs = _line_runs(line)
                line_text = " ".join(str(word["text"]) for word in line if str(word["text"]))
                for token in _COLUMN_AMOUNT_TOKEN.finditer(line_text):
                    token_words = [word for word, start, end in line_runs
                                   if end > token.start() and start < token.end()]
                    if not token_words:
                        continue
                    x0 = min(float(word["x0"]) for word in token_words)
                    x1 = max(float(word["x1"]) for word in token_words)
                    if x1 < col_x0 or x0 > col_x1:
                        continue
                    bbox = _span_bbox(
                        line_runs, token.start(), token.end(),
                        page_width=page_width, page_height=page_height)
                    if bbox is None:
                        continue
                    raw = token.group(0).strip()
                    normalized = _parse_amount_text(raw)
                    if normalized is None:
                        continue
                    candidates.append({
                        "entity_type": "amount",
                        "raw_text": raw,
                        "normalized_value": normalized,
                        "label": label,
                        "page": page_number,
                        "bbox": bbox,
                        "source": source,
                        "method": "rule.amount.column_total",
                        "confidence": 0.84,
                    })
    return candidates


def _page_currency(words: list[dict[str, Any]]) -> str | None:
    """Return the single currency code printed on a page, if there is one.

    Symbols and codes count even when attached to a number. A page with more
    than one currency returns None, so the fallback never guesses a currency.
    """
    codes: set[str] = set()
    for word in words:
        text = str(word["text"])
        for symbol in ("₹", "$", "€", "£"):
            if symbol in text:
                codes.add(_CURRENCY_CODES[symbol])
        for match in _PAGE_CURRENCY_CODE.finditer(text):
            codes.add(_CURRENCY_CODES[match.group(0).lower()])
    return next(iter(codes)) if len(codes) == 1 else None


def _ocr_tax_total_candidates(
    words: list[dict[str, Any]],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
) -> list[dict[str, Any]]:
    """OCR-path fallback for a tax total under a misaligned TOTAL TVA header.

    Used only when column alignment found no tax-total value. The page must
    have exactly one tax-total header, and the value must be a bare decimal on
    a line just below it and near the header column. No currency is added.
    """
    if source != "ocr":
        return []
    lines = _word_lines(words)
    headers: list[tuple[list[dict[str, Any]], str]] = []
    for header_line in lines:
        runs = _line_runs(header_line)
        if not runs:
            continue
        header_text = " ".join(str(word["text"]) for word in header_line if str(word["text"]))
        for match in _TOTAL_TAX_COLUMN.finditer(header_text):
            columns = [word for word, start, end in runs
                       if end > match.start() and start < match.end()]
            if not columns:
                continue
            headers.append((columns, " ".join(match.group("label").split())))
    if len(headers) != 1:
        return []
    columns, label = headers[0]
    col_center = (
        min(float(word["x0"]) for word in columns)
        + max(float(word["x1"]) for word in columns)
    ) / 2.0
    header_top = min(float(word["top"]) for word in columns)
    best: tuple[float, str, list[tuple[dict[str, Any], int, int]], re.Match[str]] | None = None
    for line in lines:
        line_top = min(float(word["top"]) for word in line)
        if not 2.0 <= line_top - header_top <= _COLUMN_TOTAL_VERTICAL_WINDOW:
            continue
        line_runs = _line_runs(line)
        line_text = " ".join(str(word["text"]) for word in line if str(word["text"]))
        for token in _COLUMN_AMOUNT_TOKEN.finditer(line_text):
            if token.group("currency"):
                continue
            raw = token.group(0).strip()
            if "." not in raw and "," not in raw:
                continue
            token_words = [word for word, start, end in line_runs
                           if end > token.start() and start < token.end()]
            if not token_words:
                continue
            center = (
                min(float(word["x0"]) for word in token_words)
                + max(float(word["x1"]) for word in token_words)
            ) / 2.0
            distance = abs(center - col_center)
            if distance > 60.0:
                continue
            if best is None or distance < best[0]:
                best = (distance, raw, line_runs, token)
    if best is None:
        return []
    _, raw, line_runs, token = best
    normalized = _parse_amount_text(raw)
    if normalized is None:
        return []
    bbox = _span_bbox(
        line_runs, token.start(), token.end(),
        page_width=page_width, page_height=page_height)
    if bbox is None:
        return []
    return [{
        "entity_type": "amount",
        "raw_text": raw,
        "normalized_value": normalized,
        "label": label,
        "page": page_number,
        "bbox": bbox,
        "source": source,
        "method": "rule.amount.ocr_tax_total",
        "confidence": 0.8,
    }]


def _ocr_total_candidates(
    words: list[dict[str, Any]],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
) -> list[dict[str, Any]]:
    """OCR-path fallback for a bare total next to a total label.

    OCR can flatten columns and leave the currency token on another line.
    Only total labels anchor this rule, and a bare number keeps that label
    only when its horizontal span overlaps the label column. The page
    currency is added when the page prints exactly one currency token.
    """
    if source != "ocr":
        return []
    lines = _word_lines(words)
    currency = _page_currency(words)
    candidates: list[dict[str, Any]] = []
    for header_line in lines:
        runs = _line_runs(header_line)
        if not runs:
            continue
        header_text = " ".join(str(word["text"]) for word in header_line if str(word["text"]))
        for match in _OCR_TOTAL_COLUMN.finditer(header_text):
            columns = [word for word, start, end in runs
                       if end > match.start() and start < match.end()]
            if not columns:
                continue
            col_x0 = min(float(word["x0"]) for word in columns)
            col_x1 = max(float(word["x1"]) for word in columns)
            header_top = min(float(word["top"]) for word in columns)
            label = " ".join(match.group("label").split())
            for line in lines:
                line_top = min(float(word["top"]) for word in line)
                if not 0.0 <= line_top - header_top <= _COLUMN_TOTAL_VERTICAL_WINDOW:
                    continue
                line_runs = _line_runs(line)
                line_text = " ".join(str(word["text"]) for word in line if str(word["text"]))
                for token in _COLUMN_AMOUNT_TOKEN.finditer(line_text):
                    if token.group("currency"):
                        continue
                    token_words = [word for word, start, end in line_runs
                                   if end > token.start() and start < token.end()]
                    if not token_words:
                        continue
                    x0 = min(float(word["x0"]) for word in token_words)
                    x1 = max(float(word["x1"]) for word in token_words)
                    if x1 < col_x0 or x0 > col_x1:
                        continue
                    raw = token.group(0).strip()
                    # A bare total needs a decimal part; OCR noise such as a
                    # round reference number under a footer column is not one.
                    if "." not in raw and "," not in raw:
                        continue
                    normalized = _parse_amount_text(raw)
                    if normalized is None:
                        continue
                    if currency and " " not in normalized:
                        normalized = f"{currency} {normalized}"
                    bbox = _span_bbox(
                        line_runs, token.start(), token.end(),
                        page_width=page_width, page_height=page_height)
                    if bbox is None:
                        continue
                    candidates.append({
                        "entity_type": "amount",
                        "raw_text": raw,
                        "normalized_value": normalized,
                        "label": label,
                        "page": page_number,
                        "bbox": bbox,
                        "source": source,
                        "method": "rule.amount.ocr_total",
                        "confidence": 0.8,
                    })
    return candidates


def _extract_from_words(
    words: list[dict[str, Any]],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
    source: str,
) -> list[ExtractedValue]:
    values: list[ExtractedValue] = []
    seen: list[tuple[str, BBox]] = []
    seen_values: set[tuple[str, str]] = set()

    def scan(line_words: list[dict[str, Any]], rules: tuple[_Rule, ...]) -> None:
        runs = _line_runs(line_words)
        if not runs:
            return
        line_text = " ".join(str(word["text"]) for word in line_words if str(word["text"]))
        skip_amounts = bool(_AMOUNT_CONTEXT_SKIP.search(line_text))
        skip_emails = bool(_EMAIL_CONTEXT_SKIP.search(line_text))
        skip_tax_ids = bool(_TAX_ID_CONTEXT_SKIP.search(line_text))
        skip_line_items = _is_line_item_row(line_text)
        for rule in rules:
            if skip_amounts and rule.entity_type == "amount":
                continue
            if skip_emails and rule.entity_type == "email":
                continue
            if skip_tax_ids and rule.entity_type == "tax_id":
                continue
            if skip_line_items and rule.entity_type in {"amount", "date"}:
                continue
            for match in rule.pattern.finditer(line_text):
                if "value" not in rule.pattern.groupindex:
                    continue
                if rule.raw_full:
                    start, end = match.span(0)
                    group_text = match.group(0)
                else:
                    start, end = match.span("value")
                    group_text = match.group("value")
                if start < 0 or end <= start:
                    continue
                raw = group_text.strip()
                if not raw:
                    continue
                # Trim leading/trailing whitespace from the span before mapping.
                left_trim = len(group_text) - len(group_text.lstrip())
                right_trim = len(group_text) - len(group_text.rstrip())
                start += left_trim
                end -= right_trim
                normalized = rule.normalize(match)
                if normalized is None:
                    continue
                dedupe = rule.entity_type in _SINGLE_VALUE_ENTITY_TYPES
                if dedupe and (rule.entity_type, normalized) in seen_values:
                    continue
                bbox = _span_bbox(runs, start, end, page_width=page_width, page_height=page_height)
                if bbox is None:
                    continue
                if any(kind == rule.entity_type and _bbox_overlap_ratio(box, bbox) >= 0.6
                       for kind, box in seen):
                    continue
                if len(values) >= MAX_VALUES_PER_PAGE:
                    break
                seen.append((rule.entity_type, bbox))
                if dedupe:
                    seen_values.add((rule.entity_type, normalized))
                values.append(ExtractedValue(
                    id=f"ext-{page_number}-{len(values):04d}",
                    entity_type=rule.entity_type,
                    raw_text=raw,
                    normalized_value=normalized,
                    label=_label_from(match, rule.label_group,
                                      rule.entity_type.replace("_", " ")),
                    page=page_number,
                    bbox=bbox,
                    source=source,
                    method=rule.method,
                    confidence=rule.confidence,
                ))

    lines = _word_lines(words)
    for line in lines:
        scan(line, _RULES)
    # A label line ending in ':' or '#' can carry its value on the next line,
    # or on the line after that when the next line is an unrelated heading.
    label_rules = tuple(rule for rule in _RULES if rule.label_group)
    if label_rules:
        for offset in (1, 2):
            for first, later in zip(lines, lines[offset:]):
                first_text = " ".join(str(word["text"]) for word in first if str(word["text"])).strip()
                if not first_text.endswith((":", "#")) and not _GERMAN_LABEL_END.search(first_text):
                    continue
                scan([*first, *later], label_rules)
    column_candidates = _column_tax_total_candidates(
        words, page_number=page_number, page_width=page_width,
        page_height=page_height, source=source,
    )
    column_candidates.extend(_ocr_total_candidates(
        words, page_number=page_number, page_width=page_width,
        page_height=page_height, source=source,
    ))
    if not any(candidate["method"] == "rule.amount.column_total"
               for candidate in column_candidates):
        column_candidates.extend(_ocr_tax_total_candidates(
            words, page_number=page_number, page_width=page_width,
            page_height=page_height, source=source,
        ))
    for candidate in column_candidates:
        if len(values) >= MAX_VALUES_PER_PAGE:
            break
        key = (candidate["entity_type"], candidate["normalized_value"])
        if key in seen_values:
            continue
        bbox = candidate["bbox"]
        if any(kind == candidate["entity_type"] and _bbox_overlap_ratio(box, bbox) >= 0.6
               for kind, box in seen):
            continue
        seen.append((candidate["entity_type"], bbox))
        seen_values.add(key)
        values.append(ExtractedValue(
            id=f"ext-{page_number}-{len(values):04d}",
            entity_type=candidate["entity_type"],
            raw_text=candidate["raw_text"],
            normalized_value=candidate["normalized_value"],
            label=candidate["label"],
            page=candidate["page"],
            bbox=bbox,
            source=candidate["source"],
            method=candidate["method"],
            confidence=candidate["confidence"],
        ))
    return values


def _ocr_page_words(path: Path, page_number: int, dpi: int = 150,
                    psm: int = 6) -> tuple[list[dict[str, Any]], float, float]:
    """Return OCR words in PDF points plus the displayed page size in points."""
    import fitz
    from PIL import Image

    from .raster_cv import _extract_ocr_words

    document = fitz.open(str(path))
    try:
        page = document[page_number - 1]
        rect = page.rect
        scale = dpi / 72.0
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        raw_words = _extract_ocr_words(image, psm=psm)
    finally:
        document.close()
    words = [{
        "text": word["text"],
        "x0": float(word["x0"]) / scale,
        "top": float(word["top"]) / scale,
        "x1": float(word["x1"]) / scale,
        "bottom": float(word["bottom"]) / scale,
    } for word in raw_words]
    return words, float(rect.width), float(rect.height)


def _page_rotations(path: Path) -> dict[int, int]:
    rotations: dict[int, int] = {}
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path), strict=False)
        for page_number, page in enumerate(reader.pages, 1):
            rotations[page_number] = int(page.get("/Rotate", 0) or 0) % 360
    except Exception:
        pass
    return rotations


def extract_document(
    path: Path,
    *,
    source_sha256: str | None = None,
    warnings_out: list[str] | None = None,
    run_ocr: bool = True,
    ocr_dpi: int = DEFAULT_OCR_DPI,
    ocr_psm: int = DEFAULT_OCR_PSM,
    preset: str | None = None,
    family: str | None = None,
    family_rules: list[dict[str, str]] | None = None,
) -> ExtractionReport:
    """Extract review-only, source-grounded values from a PDF.

    Native text is used on pages with usable text. Pages without usable text
    fall back to local OCR when available; otherwise the page is reported as
    unsupported with an explicit warning. No raw value ever enters warnings.
    Optional scalar presets add schema fields with explicit found / not_found /
    ambiguous states. Optional family rules apply transparent label dictionaries
    learned from approved, family-scoped examples.
    """
    import pdfplumber

    if preset is not None and preset not in PRESET_DEFS:
        raise ValueError(f"preset must be one of: {', '.join(PRESET_NAMES)}")
    family_clean = family.strip() if isinstance(family, str) and family.strip() else None
    warnings: list[str] = []
    digest = source_sha256 or hashlib.sha256(path.read_bytes()).hexdigest()
    rotations = _page_rotations(path)
    values: list[ExtractedValue] = []
    pages: list[dict[str, Any]] = []
    preset_candidates: dict[str, list[str]] = {}
    line_items: list[dict[str, Any]] = []
    ocr_pages = 0
    native_pages = 0
    unsupported_pages = 0

    def extract_page(words: list[dict[str, Any]], page_number: int,
                     width: float, height: float, source: str,
                     rotation: int, norm_w: float, norm_h: float) -> list[ExtractedValue]:
        page_values = _extract_from_words(
            words, page_number=page_number, page_width=width,
            page_height=height, source=source)
        existing = list(page_values)
        if preset:
            added, candidates = _extract_preset_page(
                words, preset_name=preset, page_number=page_number,
                page_width=width, page_height=height, source=source, existing=existing)
            page_values.extend(added)
            existing.extend(added)
            for field_id, ids in candidates.items():
                preset_candidates.setdefault(field_id, []).extend(ids)
        if family_clean and family_rules:
            added = _extract_family_page(
                words, rules=family_rules, page_number=page_number,
                page_width=width, page_height=height, source=source, existing=existing)
            page_values.extend(added)
        if preset == "invoice_receipt":
            page_items = _extract_line_items(
                words, page_number=page_number, page_width=width,
                page_height=height, source=source)
            if rotation:
                for item in page_items:
                    box = item["bbox"]
                    item["bbox"] = _map_bbox_to_rotated(
                        BBox(box["x"], box["y"], box["width"], box["height"]),
                        rotation, norm_w, norm_h).as_dict()
            line_items.extend(page_items)
        if rotation:
            page_values = [
                _with_mapped_bbox(value, rotation, norm_w, norm_h)
                for value in page_values
            ]
        return page_values

    with pdfplumber.open(str(path)) as pdf:
        for page_number, page in enumerate(pdf.pages, 1):
            try:
                rotation = rotations.get(page_number, 0)
                raw_words = page.extract_words() or []
                text = page.extract_text() or ""
                non_space = len("".join(text.split()))
                page_width, page_height = float(page.width), float(page.height)
                if non_space >= MIN_NATIVE_TEXT_CHARS and len(raw_words) >= 2:
                    words, _, _, norm_width, norm_height = _normalize_page_rotation(
                        raw_words, [], [], rotation, page_width, page_height
                    )
                    extracted = extract_page(
                        words, page_number, norm_width, norm_height, "native_text",
                        rotation, norm_width, norm_height)
                    values.extend(extracted)
                    native_pages += 1
                    pages.append({
                        "page": page_number, "text_chars": non_space,
                        "strategy": "native_text", "status": "extracted",
                        "value_count": len(extracted),
                    })
                    continue

                if not run_ocr:
                    unsupported_pages += 1
                    pages.append({
                        "page": page_number, "text_chars": non_space,
                        "strategy": "none", "status": "text-poor-no-ocr", "value_count": 0,
                    })
                    warnings.append(f"Page {page_number} has too little text; OCR fallback is disabled.")
                    continue

                try:
                    ocr_words, ocr_width, ocr_height = _ocr_page_words(
                        path, page_number, dpi=ocr_dpi, psm=ocr_psm)
                except Exception as exc:
                    unsupported_pages += 1
                    pages.append({
                        "page": page_number, "text_chars": non_space,
                        "strategy": "ocr", "status": "ocr-unavailable", "value_count": 0,
                    })
                    warnings.append(
                        f"Page {page_number} has too little text and OCR is unavailable: {type(exc).__name__}."
                    )
                    continue

                extracted = extract_page(
                    ocr_words, page_number, ocr_width, ocr_height, "ocr",
                    0, ocr_width, ocr_height)
                values.extend(extracted)
                ocr_pages += 1
                pages.append({
                    "page": page_number, "text_chars": non_space,
                    "strategy": "ocr", "status": "extracted" if extracted else "ocr-no-values",
                    "value_count": len(extracted),
                })
                if not extracted:
                    warnings.append(f"Page {page_number} used OCR but produced no high-precision values.")
            except Exception as exc:
                unsupported_pages += 1
                pages.append({
                    "page": page_number, "text_chars": 0,
                    "strategy": "none", "status": "error", "value_count": 0,
                })
                warnings.append(f"Extraction failed on page {page_number}: {type(exc).__name__}.")

    values.sort(key=lambda item: (item.page, item.bbox.y, item.bbox.x, item.entity_type, item.id))
    report = ExtractionReport(
        schema=EXTRACTION_SCHEMA,
        source_sha256=digest,
        values=values,
        pages=pages,
        backend_status={
            "extraction_lane": "deterministic",
            "native_text_pages": str(native_pages),
            "ocr_pages": str(ocr_pages),
            "unsupported_pages": str(unsupported_pages),
            "preset": preset or "none",
            "family": family_clean or "none",
            "family_rule_count": str(len(family_rules or [])) if family_clean else "0",
            "line_item_count": str(len(line_items)),
            "model_used": "none",
        },
        warnings=warnings,
        preset=_build_preset_result(preset, preset_candidates, values) if preset else None,
        family=family_clean,
        line_items=line_items,
    )
    if warnings_out is not None:
        warnings_out.extend(warnings)
    return report


def _with_mapped_bbox(value: ExtractedValue, rotation: int,
                      upright_width: float, upright_height: float) -> ExtractedValue:
    mapped = _map_bbox_to_rotated(value.bbox, rotation, upright_width, upright_height)
    return ExtractedValue(
        id=value.id, entity_type=value.entity_type, raw_text=value.raw_text,
        normalized_value=value.normalized_value, label=value.label,
        page=value.page, bbox=mapped, source=value.source, method=value.method,
        confidence=value.confidence, review_state=value.review_state,
        field_id=value.field_id,
    )


def effective_value(value: dict[str, Any], review: dict[str, Any] | None) -> str | None:
    """Return the reviewer-facing value for one extracted suggestion."""
    review = review or {}
    state = review.get("state", value.get("review_state", "suggested"))
    if state == "corrected":
        return review.get("value")
    if state in {"rejected", "missing"}:
        return None
    return value.get("normalized_value") or value.get("raw_text")


def merge_reviews(extraction: dict[str, Any],
                  reviews: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Annotate a stored extraction payload with separate review decisions.

    The original prediction stays untouched; review state, corrected text, and
    relabeling live under review fields so provenance is never rewritten.
    """
    merged = dict(extraction)
    annotated: list[dict[str, Any]] = []
    for value in extraction.get("values", []):
        item = dict(value)
        review = reviews.get(value.get("id", ""), {})
        state = review.get("state", item.get("review_state", "suggested"))
        item["review_state"] = state
        item["final_value"] = effective_value(item, review)
        item["review_value"] = review.get("value") if state == "corrected" else None
        item["review_entity_type"] = review.get("entity_type")
        item["reviewed_at"] = review.get("recorded_at")
        item["reviewer"] = review.get("reviewer")
        annotated.append(item)
    merged["values"] = annotated
    merged["reviews"] = reviews
    merged["review_summary"] = _review_summary(annotated)
    return merged


def _review_summary(values: list[dict[str, Any]]) -> dict[str, int]:
    summary = {state: 0 for state in REVIEW_STATES}
    for value in values:
        state = value.get("review_state", "suggested")
        summary[state] = summary.get(state, 0) + 1
    return summary


def build_export(
    extraction: dict[str, Any],
    reviews: dict[str, dict[str, Any]],
    *,
    session_id: str,
    generated_at: str,
) -> dict[str, Any]:
    """Build the versioned JSON export with provenance and review state.

    All suggested values are exported with their review state so nothing is
    silently hidden. Consumers can filter on ``final_value`` and
    ``review_state``; rejected and missing values carry a null final value.
    """
    exported: list[dict[str, Any]] = []
    for value in extraction.get("values", []):
        review = reviews.get(value.get("id", ""), {})
        state = review.get("state", "suggested")
        exported.append({
            "id": value.get("id"),
            "entity_type": review.get("entity_type") or value.get("entity_type"),
            "detected_entity_type": value.get("entity_type"),
            "label": value.get("label"),
            "raw_text": value.get("raw_text"),
            "normalized_value": value.get("normalized_value"),
            "final_value": effective_value(value, review),
            "page": value.get("page"),
            "bbox": value.get("bbox"),
            "source": value.get("source"),
            "method": value.get("method"),
            "confidence": value.get("confidence"),
            "review_state": state,
            "corrected": state == "corrected",
            "reviewed_at": review.get("recorded_at"),
            "reviewer": review.get("reviewer"),
        })
    summary = _review_summary(exported)
    return {
        "schema": EXTRACTION_EXPORT_SCHEMA,
        "generated_at": generated_at,
        "session_id": session_id,
        "source_sha256": extraction.get("source_sha256"),
        "extraction_schema": extraction.get("schema", EXTRACTION_SCHEMA),
        "review_summary": summary,
        "accepted_or_corrected": sum(
            1 for item in exported if item["review_state"] in {"accepted", "corrected"}
        ),
        "preset": extraction.get("preset"),
        "family": extraction.get("family"),
        "line_items": extraction.get("line_items", []),
        "values": exported,
        "notes": [
            "Values are review-only suggestions until a person accepts or corrects them.",
            "Rejected and missing values keep provenance and carry a null final value.",
            "CSV export is not part of this schema; nested or repeated data needs JSON.",
        ],
    }
