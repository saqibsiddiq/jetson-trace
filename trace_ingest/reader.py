"""PDF reading: text layer, title, summary paragraph and ruled spec tables.

Uses pdfplumber (pdfminer.six) only: character positions, font sizes and ruling lines.
No OCR, no ML layout models.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pdfplumber

from .models import DocumentRead, TableRow
from .normalize import clean

HEADER = ("spec type", "attribute", "value")

# Header words for generic spec tables (matched after lower-casing and trimming).
LABEL_WORDS = {"attribute", "parameter", "parameters", "specification", "specifications", "spec", "feature",
               "features", "item", "property", "name", "characteristic", "characteristics", "description"}
VALUE_WORDS = {"value", "values", "details", "detail", "data", "rating", "specification", "specifications",
               "description", "typical", "typ", "typ."}
GROUP_WORDS = {"spec type", "category", "group", "section", "type", "class"}
UNIT_WORDS = {"unit", "units"}
LABEL_VALUE = re.compile(r"^(?P<label>[A-Za-z][A-Za-z0-9 /&()+.,'-]{1,48}?)\s*[:：]\s+(?P<value>\S.{0,118})$")


def interpret_table(rows: list[list[str]], last_roles: dict | None):
    """Work out which column holds the label, value, group and unit.

    Returns (roles, body_rows, kind) or (None, [], "") if the table isn't a spec table.
    Deterministic rules only: known header words, headerless two-column tables, and continuation tables that
    repeat the previous table's column count without repeating its header.
    """
    head = [c.lower().strip(" :") for c in rows[0]]
    n = len(head)
    if tuple(head) == HEADER:
        return {"ncols": 3, "group": 0, "label": 1, "value": 2}, rows[1:], "spec_table_v1"
    label = next((i for i, h in enumerate(head) if h in LABEL_WORDS), None)
    value = next((i for i, h in enumerate(head) if h in VALUE_WORDS and i != label), None)
    if label is not None and value is not None:
        roles = {"ncols": n, "label": label, "value": value}
        g = next((i for i, h in enumerate(head) if h in GROUP_WORDS and i not in (label, value)), None)
        u = next((i for i, h in enumerate(head) if h in UNIT_WORDS), None)
        if g is not None:
            roles["group"] = g
        if u is not None:
            roles["unit"] = u
        return roles, rows[1:], "generic_table"
    if last_roles and n == last_roles["ncols"]:
        return last_roles, rows, "generic_table"          # continuation on a later page, header not repeated
    pairs = [r for r in rows if len(r) == 2 and r[0] and r[1]]
    if n == 2 and len(pairs) >= 2 and len(pairs) >= 0.6 * len(rows) and \
            sum(bool(re.fullmatch(r"[-+]?[\d.,]+", r[0])) for r in pairs) <= len(pairs) // 4:
        return {"ncols": 2, "label": 0, "value": 1}, rows, "headerless_2col"
    return None, [], ""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _lines(words: list[dict], tol: float = 2.0) -> list[list[dict]]:
    """Group words into visual lines by their top coordinate."""
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def read_document(path: Path) -> DocumentRead:
    doc = DocumentRead(
        filename=path.name,
        path=str(path),
        sha256=sha256(path),
        page_count=0,
        pdf_title="",
        producer="",
        text_layer=False,
        layout="unsupported",
    )
    try:
        pdf = pdfplumber.open(path)
    except Exception as exc:  # corrupt / encrypted PDFs are reported, not fatal
        doc.errors.append(f"cannot open PDF: {exc}")
        return doc

    with pdf:
        doc.page_count = len(pdf.pages)
        doc.pdf_title = str(pdf.metadata.get("Title", "") or "")
        doc.producer = str(pdf.metadata.get("Producer", "") or "")
        header_found = False
        last_roles = None
        kinds: set[str] = set()
        text_pages: list[tuple[int, list]] = []
        for pno, page in enumerate(pdf.pages, start=1):
            words = page.extract_words(extra_attrs=["size", "fontname"])
            if words:
                doc.text_layer = True
            tables = page.find_tables()
            table_tops = [t.bbox[1] for t in tables]

            # Title and summary: page 1 text above the first table / "Specifications" heading.
            if pno == 1 and words:
                limit = min(table_tops) if table_tops else page.height
                above = [
                    w for w in words if w["top"] < limit - 1
                ]  # top, not bottom: tables may start flush under the text
                if above:
                    biggest = max(w["size"] for w in above)
                    title_words = [w for w in above if abs(w["size"] - biggest) < 0.5]
                    title_top = min(w["top"] for w in title_words)
                    doc.title = " ".join(
                        w["text"]
                        for w in _lines([w for w in title_words if abs(w["top"] - title_top) < 2])[0]
                    )
                    body = [w for w in above if w not in title_words and w["size"] < biggest]
                    body_lines = []
                    for line in _lines(body):
                        text = " ".join(w["text"] for w in line)
                        if text.strip().lower() == "specifications":
                            break
                        body_lines.append(text)
                    doc.summary = clean(" ".join(body_lines))

            for t in tables:
                rows = [[clean(c or "") for c in r] for r in (t.extract() or [])]
                rows = [r for r in rows if any(r)]
                if not rows:
                    continue
                roles, body, kind = interpret_table(rows, last_roles)
                if roles is None:
                    doc.notes.append(f"page {pno}: table not recognised as a specification table (skipped)")
                    continue
                last_roles = roles
                kinds.add(kind)
                header_found = True
                initial_rows = len(doc.rows)
                group = ""
                offset = len(rows) - len(body)
                for i, cells in enumerate(body, start=offset):
                    if len(cells) != roles["ncols"]:
                        doc.errors.append(f"page {pno} row {i}: expected {roles['ncols']} cells, got {len(cells)}")
                        continue
                    filled = [c for c in cells if c]
                    # A row with a single filled cell (or one value repeated across merged cells) is a section heading.
                    if len(set(filled)) == 1 and roles["ncols"] > 1 and not (cells[roles["label"]] and cells[roles["value"]]):
                        group = filled[0]
                        continue
                    label, value = cells[roles["label"]], cells[roles["value"]]
                    if roles.get("unit") is not None and cells[roles["unit"]] and value:
                        value = f"{value} {cells[roles['unit']]}"
                    spec_type = cells[roles["group"]] if roles.get("group") is not None else group
                    if not label and not value:
                        continue
                    if not label or not value:
                        doc.notes.append(f"page {pno} row {i}: incomplete row skipped ({label or value!r})")
                        continue
                    bbox = None
                    try:
                        cell_boxes = [c for c in t.rows[i].cells if c]
                        bbox = (cell_boxes[0][0], cell_boxes[0][1], cell_boxes[-1][2], cell_boxes[-1][3])
                    except Exception:
                        pass
                    doc.rows.append(TableRow(path.name, pno, i, spec_type, label, value, bbox))
                if len(doc.rows) == initial_rows and kind == "spec_table_v1":
                    doc.errors.append(f"page {pno}: header without spec rows")
            if not tables:
                doc.notes.append(f"page {pno}: no ruled table on this page")
                text_pages.append((pno, words))

        # Fallback for documents without spec tables: "Label: Value" lines in the text layer.
        if not doc.rows and text_pages:
            for pno, words in text_pages:
                for line in _lines(words):
                    text = clean(" ".join(w["text"] for w in line))
                    m = LABEL_VALUE.match(text)
                    if m and text != doc.title:
                        doc.rows.append(TableRow(path.name, pno, len(doc.rows) + 1, "", clean(m["label"]),
                                                 clean(m["value"]), None))
            if len(doc.rows) >= 3:
                header_found = True
                kinds.add("label_value_text")
            else:
                doc.rows.clear()

        if header_found and doc.rows and not doc.errors:
            doc.layout = "spec_table_v1" if kinds == {"spec_table_v1"} else "+".join(sorted(kinds))
        elif not doc.text_layer:
            doc.errors.append(
                "no text layer (scanned PDF?) — OCR is out of scope for this deterministic pipeline"
            )
        elif not header_found:
            doc.errors.append(
                "no specification table or 'Label: Value' lines found — layout not supported"
            )
    return doc


_MODE_RE = re.compile(r"^(?P<base>.+?),\s*(?P<mode>[A-Za-z][\w ]*?)\s+mode(?P<tail>\s*\(.*\))?$", re.I)


def split_mode(label: str) -> tuple[str, str | None]:
    """'Max AI Performance, Super mode (TOPS)' -> ('Max AI Performance (TOPS)', 'Super')."""
    m = _MODE_RE.match(label)
    if not m:
        return label, None
    base = m.group("base") + (m.group("tail") or "")
    return clean(base), m.group("mode").strip().title()
