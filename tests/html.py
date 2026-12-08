"""Read what a page shows, the way a test needs it.

Templates mark what a user sees with two attributes:
- `data-row="<id>"` on an element that belongs to one listed item (a table row
  and its expanded details share the same id);
- `data-field="<name>"` on an element whose visible text is one value.

`rows(html)` returns one dict per item, in page order: {"id": ..., field: text}.
"""
from html.parser import HTMLParser

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}


class _RowParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: dict[str, dict] = {}
        self.stack: list[tuple[str, str | None, str | None]] = []  # (tag, row id, field)
        self.texts: dict[int, list[str]] = {}  # stack depth -> text of an open field

    def handle_starttag(self, tag, attrs):
        if tag in VOID_TAGS:
            return
        attrs = dict(attrs)
        row = attrs.get("data-row") or (self.stack[-1][1] if self.stack else None)
        field = attrs.get("data-field")
        if attrs.get("data-row"):
            self.rows.setdefault(row, {"id": row})
        self.stack.append((tag, row, field))
        if field:
            self.texts[len(self.stack)] = []

    def handle_endtag(self, tag):
        if tag in VOID_TAGS or not self.stack:
            return
        depth = len(self.stack)
        _, row, field = self.stack.pop()
        if field and row:
            self.rows[row][field] = " ".join("".join(self.texts.pop(depth)).split())

    def handle_data(self, data):
        for parts in self.texts.values():
            parts.append(data)


def rows(html: str) -> list[dict]:
    parser = _RowParser()
    parser.feed(html)
    return list(parser.rows.values())


def row(html: str, row_id: str) -> dict:
    found = [r for r in rows(html) if r["id"] == row_id]
    assert found, f"no row {row_id!r} on the page"
    return found[0]
