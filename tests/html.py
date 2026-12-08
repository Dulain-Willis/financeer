"""Read what a page shows, the way a test needs it.

Templates mark what a user sees with two attributes:
- `data-row="<id>"` on an element that belongs to one listed item (a table row
  and its expanded details share the same id);
- `data-field="<name>"` on an element whose visible text is one value. On an
  `<input>` the value is what is typed in it; on a `<select>` it is the text
  of the selected option.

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
        self.selected_option: list[str] | None = None  # text of a selected <option> being read
        self.selected_text = ""  # text of the last selected <option>

    def _row_of(self, attrs) -> str | None:
        return attrs.get("data-row") or (self.stack[-1][1] if self.stack else None)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input":
            row, field = self._row_of(attrs), attrs.get("data-field")
            if field and row:
                self.rows.setdefault(row, {"id": row})[field] = attrs.get("value") or ""
            return
        if tag in VOID_TAGS:
            return
        row = self._row_of(attrs)
        field = attrs.get("data-field")
        if attrs.get("data-row"):
            self.rows.setdefault(row, {"id": row})
        self.stack.append((tag, row, field))
        if field:
            self.texts[len(self.stack)] = []
        if tag == "option" and "selected" in attrs:
            self.selected_option = []

    def handle_endtag(self, tag):
        if tag in VOID_TAGS or not self.stack:
            return
        depth = len(self.stack)
        open_tag, row, field = self.stack.pop()
        if open_tag == "option" and self.selected_option is not None:
            self.selected_text, self.selected_option = "".join(self.selected_option), None
        if field and row:
            text = self.texts.pop(depth)
            if open_tag == "select":
                text, self.selected_text = [self.selected_text], ""
            self.rows[row][field] = " ".join("".join(text).split())

    def handle_data(self, data):
        if self.selected_option is not None:
            self.selected_option.append(data)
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
