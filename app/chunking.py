"""Split Markdown into source-preserving parent and child passages."""
import re

from app.ingest import split_text


def parent_child_chunks(markdown: str, parent_chars: int, child_chars: int, overlap: int,
                        strategy: str = "heading") -> list[dict]:
    if parent_chars < child_chars or child_chars <= 0 or not 0 <= overlap < child_chars:
        raise ValueError("Kích thước parent, child hoặc overlap không hợp lệ")
    if not markdown.strip():
        return []
    if strategy not in ("heading", "page"):
        raise ValueError("Chiến lược chia đoạn phải là heading hoặc page")
    sections = []
    current = []
    heading = None
    fence = None
    for line in markdown.splitlines(keepends=True):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token[0]
            elif token[0] == fence:
                fence = None
        match = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line) if fence is None and not marker else None
        if match:
            if current:
                sections.append((heading, "".join(current)))
            heading = match.group(1).strip()
            current = []
        current.append(line)
    if current:
        sections.append((heading, "".join(current)))
    if strategy == "page":
        sections = [(None, markdown)]
    parents = []
    for title, section in sections:
        for part in split_text(section, parent_chars, 0):
            children = split_text(part, child_chars, overlap)
            if children:
                parents.append({"heading": title, "content": part, "children": children})
    return parents
