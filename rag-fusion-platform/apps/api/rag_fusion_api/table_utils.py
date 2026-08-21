from __future__ import annotations

from html.parser import HTMLParser
from typing import Any


class _TableHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict[str, Any]]] = []
        self._current_row: list[dict[str, Any]] | None = None
        self._current_cell: dict[str, Any] | None = None
        self._cell_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._current_row = []
            return
        if tag not in {"td", "th"} or self._current_row is None:
            return
        attr_map = {key: value for key, value in attrs}
        self._current_cell = {
            "text": "",
            "rowspan": _positive_int(attr_map.get("rowspan"), 1),
            "colspan": _positive_int(attr_map.get("colspan"), 1),
        }
        self._cell_text = []

    def handle_data(self, data: str) -> None:
        if self._current_cell is not None:
            self._cell_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._current_cell is not None and self._current_row is not None:
            self._current_cell["text"] = " ".join("".join(self._cell_text).split())
            self._current_row.append(self._current_cell)
            self._current_cell = None
            self._cell_text = []
            return
        if tag == "tr" and self._current_row is not None:
            if any(str(cell.get("text") or "").strip() for cell in self._current_row):
                self.rows.append(self._current_row)
            self._current_row = None


def table_rows_from_html(value: str) -> list[list[dict[str, Any]]]:
    text = str(value or "").strip()
    if "<table" not in text.lower():
        return []
    parser = _TableHtmlParser()
    parser.feed(text)
    parser.close()
    return parser.rows


def table_rows_from_markdown(value: str) -> list[list[dict[str, Any]]]:
    rows: list[list[dict[str, Any]]] = []
    for line in str(value or "").splitlines():
        stripped = line.strip()
        if not stripped or set(stripped.replace("|", "").replace(" ", "")) <= {"-"}:
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells:
            rows.append([{"text": cell, "rowspan": 1, "colspan": 1} for cell in cells])
    return rows


def _positive_int(value: object, default: int) -> int:
    try:
        result = int(str(value))
    except (TypeError, ValueError):
        return default
    return result if result > 0 else default
