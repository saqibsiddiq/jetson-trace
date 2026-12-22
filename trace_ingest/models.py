from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TableRow:
    """One row of a datasheet spec table, exactly as read from the PDF."""

    filename: str
    page: int  # 1-based PDF page number
    row_index: int  # 1-based row index within that page's table (header = 0)
    spec_type: str
    label: str
    value: str
    bbox: tuple[float, float, float, float] | None = None

    @property
    def excerpt(self) -> str:
        return f"{self.spec_type} | {self.label} | {self.value}"


@dataclass
class DocumentRead:
    filename: str
    path: str
    sha256: str
    page_count: int
    pdf_title: str
    producer: str
    text_layer: bool
    layout: str  # 'spec_table_v1' or 'unsupported'
    title: str = ""
    title_page: int = 1
    summary: str = ""
    summary_page: int = 1
    rows: list[TableRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)   # blocking: the document is excluded
    notes: list[str] = field(default_factory=list)    # informational (e.g. a cover page with no table)


@dataclass
class Fact:
    """A single normalized value with its provenance. The workbook's source of truth."""

    product_id: str
    attribute_id: str
    mode: str  # 'Default', 'Base', 'Super'
    value: object  # int | float | str | bool | None (None only for parse errors)
    unit: str | None
    raw_label: str
    raw_value: str
    filename: str
    page: int | None  # mandatory for every populated fact
    excerpt: str
    method: str  # table_cell | summary_regex | rule_inference | catalog_link | document_metadata
    qualifiers: list[str] = field(default_factory=list)
    review_status: str = "auto_extracted"  # auto_extracted | needs_review | parse_error | verified
    evidence_id: str = ""


@dataclass
class Issue:
    severity: str  # error | warning | info
    kind: str
    product_id: str
    attribute_id: str
    message: str
    evidence: str = ""
