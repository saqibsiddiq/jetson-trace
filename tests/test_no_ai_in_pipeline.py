"""Static guarantee: the ingestion package imports no AI/ML/network libraries."""

import ast
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "trace_ingest"
ALLOWED = {
    "__future__",
    "argparse",
    "collections",
    "dataclasses",
    "datetime",
    "hashlib",
    "json",
    "pathlib",
    "re",
    "sys",
    "textwrap",  # standard-library text layout for Excel row heights
    "typing",
    "pdfplumber",
    "openpyxl",
}
FORBIDDEN_TEXT = [
    "openai",
    "anthropic",
    "genai",
    "generativelanguage",
    "transformers",
    "torch",
    "tesseract",
    "easyocr",
    "langchain",
    "requests",
    "urllib",
    "http.client",
    "socket",
]


def test_only_allowed_imports():
    for f in PKG.glob("*.py"):
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module.split(".")[0]]
            else:
                continue
            for n in names:
                assert n in ALLOWED, f"{f.name} imports {n}"


def test_no_ai_or_network_identifiers():
    for f in PKG.glob("*.py"):
        text = f.read_text().lower()
        for bad in FORBIDDEN_TEXT:
            assert bad not in text, f"{f.name} mentions {bad}"
