import re
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml.etree import XMLSyntaxError

from .models import Clause, Rule

MAX_BYTES = 2 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_CONTRACT_CHARS = 17_000
MAX_PLAYBOOK_CHARS = 7_000
MAX_CLAUSES = 40
MAX_RULES = 24
NUMBERED = re.compile(r"^\s*(\d+(?:\.\d+)*)(?:[.)]\s+|\s+(?=[A-Za-z]))")
REFERENCE = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s+)?(?:what (?:your|the) agent should catch|"
    r"reference findings|expected findings|answer key|reference answers)\b",
    re.I,
)
PACK_PLAYBOOK = re.compile(r"^\d+[.)]\s+.+?\bcontract playbook\s*$", re.I)
PACK_CONTRACT = re.compile(r"^\d+[.)]\s+sample counterparty[- ]proposed contract\s*$", re.I)
PACK_TITLE = re.compile(r"^track\s+b\b.*sample input pack", re.I)
RULE_SECTION = re.compile(r"^(?:[\w’' -]+\s+)?(?:playbook|rules|policy)\s*:?\s*$", re.I)


class DocumentError(ValueError):
    pass


def read_document(filename: str, data: bytes) -> list[str]:
    if not data or len(data) > MAX_BYTES:
        raise DocumentError("Upload a nonempty file smaller than 2 MB.")
    suffix = PurePath(filename).suffix.lower()
    try:
        if suffix == ".txt":
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            lines = data.decode(encoding).splitlines()
        elif suffix == ".docx":
            with ZipFile(BytesIO(data)) as archive:
                if sum(item.file_size for item in archive.infolist()) > MAX_UNCOMPRESSED_BYTES:
                    raise DocumentError("This DOCX expands beyond the 20 MB processing limit.")
                if "word/document.xml" not in archive.namelist():
                    raise DocumentError("This file is missing its DOCX document body.")
            lines = []
            for block in Document(BytesIO(data)).iter_inner_content():
                if isinstance(block, Paragraph):
                    lines.extend(block.text.splitlines())
                elif isinstance(block, Table):
                    for row in block.rows:
                        cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                        lines.append(" | ".join(cell for cell in cells if cell))
        else:
            raise DocumentError("Upload a DOCX or UTF-8 TXT file.")
    except (UnicodeError, BadZipFile, KeyError, ValueError, PackageNotFoundError, XMLSyntaxError, OSError, RuntimeError) as exc:
        if isinstance(exc, DocumentError):
            raise
        raise DocumentError("The document could not be read. Check its format and save a fresh copy.") from exc
    lines = [line.strip() for line in lines if line.strip()]
    if not lines or any(re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", line) for line in lines):
        raise DocumentError("The document has no readable text or contains binary data.")
    return lines


def _body(lines: list[str], role: str) -> list[str]:
    safe = []
    for line in lines:
        if REFERENCE.match(line.lstrip("#* ")):
            break
        safe.append(line)
    if any(PACK_TITLE.match(line) for line in safe[:3]):
        playbook = next((index for index, line in enumerate(safe) if PACK_PLAYBOOK.match(line)), None)
        contract = next((index for index, line in enumerate(safe) if PACK_CONTRACT.match(line)), None)
        if playbook is None or contract is None or playbook >= contract:
            raise DocumentError("The sample pack is missing its playbook or contract heading.")
        if role == "playbook":
            return [line.split(" | ", 1)[0] for line in safe[playbook + 1:contract]]
        body = safe[contract + 1:]
        if body and body[0].lower().startswith("this is a simplified vendor services agreement as proposed"):
            body = body[1:]
        return body
    return safe


def parse_contract(lines: list[str]) -> list[Clause]:
    body = _body(lines, "contract")
    if sum(map(len, body)) > MAX_CONTRACT_CHARS:
        raise DocumentError(f"Use a contract excerpt of up to {MAX_CONTRACT_CHARS:,} characters.")
    groups: list[tuple[str, list[str]]] = []
    if any(NUMBERED.match(line) for line in body):
        for line in body:
            match = NUMBERED.match(line)
            if match:
                groups.append((match[1], [line]))
            elif groups:
                groups[-1][1].append(line)
            else:
                groups.append(("Preamble", [line]))
    else:
        groups = [(str(index), [line]) for index, line in enumerate(body, 1)]
    if not groups or len(groups) > MAX_CLAUSES:
        raise DocumentError(f"Provide a contract with 1 to {MAX_CLAUSES} clauses or paragraphs.")
    return [
        Clause(id=f"C{index:02}", number=number, text="\n".join(parts))
        for index, (number, parts) in enumerate(groups, 1)
    ]


def parse_playbook(lines: list[str]) -> list[Rule]:
    body = _body(lines, "playbook")
    if sum(map(len, body)) > MAX_PLAYBOOK_CHARS:
        raise DocumentError(f"Use a playbook of up to {MAX_PLAYBOOK_CHARS:,} characters.")
    rules: list[str] = []
    for line in body:
        first = line.split(" | ", 1)[0]
        text = re.sub(r"^(?:[-•*]\s+|\d+[.)]\s+)", "", first).strip()
        if text.lower().startswith("rationale:"):
            continue
        if not text or text.lower() in {"rule", "rules", "requirement", "policy"} or RULE_SECTION.fullmatch(text):
            continue
        rules.append(text)
    if not rules or len(rules) > MAX_RULES:
        raise DocumentError(
            f"Provide 1 to {MAX_RULES} playbook rules. Use one rule per line, bullets, or a Rule table."
        )
    return [Rule(id=f"R{index:02}", text=text) for index, text in enumerate(rules, 1)]
