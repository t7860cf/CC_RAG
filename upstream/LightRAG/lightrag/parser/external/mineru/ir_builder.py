"""MinerU IR builder: ``content_list.json`` (+ images/) → :class:`IRDoc`.

Input contract: a ``*.mineru_raw/`` directory containing at least
``content_list.json``. Optional sibling resources (``images/``,
``middle.json``, ``full.md``, ``layout.pdf``) are kept as-is; this builder
only reads the content list and image asset bytes.

Conversion rules (informed by spec §3-§六):

- ``text`` items with ``text_level>0`` and ``title`` / ``section_header``
  start a NEW block. The heading text is rendered with a markdown ``#``
  prefix matching the level (``# foo``, ``## bar`` …) as the first line of
  the new block's content.
- All other items (``text``, ``list``, ``code``, ``table``, ``image``,
  ``equation``) are MERGED into the current block — their text / placeholder
  is appended (newline-separated) to the heading's block. This mirrors the
  native docx parser's "split-by-heading, merge-everything-under-heading"
  behavior (see ``parser/docx/parse_document.py``).
- Content emitted before the first heading lands in a synthetic
  ``Preface/Uncategorized`` block at level 0.
- ``list`` items joined with ``\n``; ``code`` body taken from ``code_body``
  if present.
- ``table`` → IRTable + ``{{TBL:k}}`` placeholder. MinerU HTML tables are
  preserved verbatim on ``IRTable.html`` so merged cells (``rowspan`` /
  ``colspan``) survive in ``tables.json``; the block placeholder receives
  only the table's inner HTML to avoid nested ``<table>`` wrappers. ``rows``
  is reserved for explicit 2D-array / non-HTML compatibility inputs. A real
  HTML ``<thead>`` populates ``table_header`` (per spec §5); otherwise the
  adapter does not guess a header row.
- ``image`` / ``picture`` / ``drawing`` → IRDrawing + ``{{IMG:k}}`` placeholder.
  Asset bytes are referenced via ``img_path`` relative to the raw dir.
- ``equation`` → IREquation. ``is_block`` is decided by whether
  ``text_format=="block"`` (MinerU explicit flag) OR ``text_level==0`` with
  no inline neighbours; otherwise inline. The latex string is preserved
  verbatim (including any ``$$``/``$`` wrappers) so ``blocks.jsonl``'s
  ``<equation>`` body matches MinerU's raw output; the writer strips the
  wrappers when persisting ``equations.json`` content.
- ``page_idx`` + ``bbox`` → ``IRPosition(type="bbox", anchor=page, range=[x0,y0,x1,y1])``.
  Empty/missing bbox is acceptable; positions accumulate on the merged block.
- ``IRDoc.split_option`` records the MinerU engine version when available.
- ``IRDoc.bbox_attributes`` defaults to ``{"origin":"LEFTTOP","max":1000}``
  reflecting MinerU's PDF coordinate convention. Operators may override
  via ``MINERU_BBOX_ATTRIBUTES`` (JSON string).
"""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from lightrag.parser._markdown import (
    render_heading_line,
    strip_heading_markdown_prefix,
)
from lightrag.sidecar.ir import (
    AssetSpec,
    IRBlock,
    IRDoc,
    IRDrawing,
    IREquation,
    IRPosition,
    IRTable,
)
from lightrag.utils import logger


PREFACE_HEADING = "Preface/Uncategorized"
CONTENT_LIST_FILENAME = "content_list.json"
CONTENT_LIST_V2_FILENAME = "content_list_v2.json"
_DECORATION_ITEM_TYPES = {
    "header",
    "footer",
    "page_header",
    "page_footer",
    "page_number",
}
_DECORATION_BBOX_OVERLAP_THRESHOLD = 0.8


@dataclass(frozen=True)
class _DecorationMark:
    text: str
    page_anchor: str | None
    bbox: tuple[float, float, float, float]


class MinerUIRBuilder:
    """Stateless except for env-driven config. Reusable across calls."""

    def __init__(self) -> None:
        self.engine_version = os.getenv("MINERU_ENGINE_VERSION", "").strip()
        self.ir_granularity = os.getenv("MINERU_IR_GRANULARITY", "").strip().lower()
        # Mirror MinerURawClient.__init__: when this is set, the downloader
        # stores ALL referenced images (including relative ones) under
        # ``images/<basename>``. The builder has to look in the same place.
        self.image_url_template = os.getenv("MINERU_IMAGE_URL_TEMPLATE", "").strip()
        self.bbox_attributes = self._load_bbox_attributes_env()

    def _load_bbox_attributes_env(self) -> dict[str, Any]:
        default = {"origin": "LEFTTOP", "max": 1000}
        raw = os.getenv("MINERU_BBOX_ATTRIBUTES", "").strip()
        if not raw:
            return default
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning(
                "[mineru_ir_builder] MINERU_BBOX_ATTRIBUTES is not valid JSON "
                "(%s); falling back to default %s",
                exc,
                default,
            )
            return default
        if not isinstance(parsed, dict):
            logger.warning(
                "[mineru_ir_builder] MINERU_BBOX_ATTRIBUTES must decode to a JSON "
                "object, got %s; falling back to default %s",
                type(parsed).__name__,
                default,
            )
            return default
        return parsed

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def normalize_from_workdir(
        self,
        raw_dir: Path,
        *,
        document_name: str,
    ) -> IRDoc:
        """Read ``raw_dir/content_list.json`` and emit an IRDoc.

        ``document_name`` is the canonical filename (e.g. ``foo.pdf``) used
        for ``meta.document_name``; resolved by the caller from the parser
        hint chain.
        """
        content_list_path = raw_dir / "content_list.json"
        if not content_list_path.is_file():
            raise FileNotFoundError(
                f"MinerU raw bundle missing content_list.json at {raw_dir}"
            )
        content_list = json.loads(content_list_path.read_text(encoding="utf-8"))
        if not isinstance(content_list, list):
            raise ValueError(
                f"MinerU content_list.json malformed (not a JSON array) at {raw_dir}"
            )
        if self.ir_granularity == "paragraph":
            content_list_v2 = self._read_content_list_v2(raw_dir)
            if content_list_v2 is not None:
                return self._normalize_content_list_v2(
                    content_list_v2,
                    raw_dir,
                    document_name=document_name,
                    content_list=content_list,
                )

        return self._normalize_content_list(
            content_list, raw_dir, document_name=document_name
        )

    def _read_content_list_v2(self, raw_dir: Path) -> list[list[dict[str, Any]]] | None:
        path = raw_dir / CONTENT_LIST_V2_FILENAME
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            logger.warning(
                "[mineru_ir_builder] %s malformed (%s); falling back to %s",
                CONTENT_LIST_V2_FILENAME,
                exc,
                CONTENT_LIST_FILENAME,
            )
            return None
        if not isinstance(payload, list):
            logger.warning(
                "[mineru_ir_builder] %s is not a JSON array; falling back to %s",
                CONTENT_LIST_V2_FILENAME,
                CONTENT_LIST_FILENAME,
            )
            return None
        pages: list[list[dict[str, Any]]] = []
        for page in payload:
            if not isinstance(page, list):
                return None
            pages.append([item for item in page if isinstance(item, dict)])
        return pages

    # ------------------------------------------------------------------
    # Core
    # ------------------------------------------------------------------

    def _normalize_content_list(
        self,
        content_list: list[Any],
        raw_dir: Path,
        *,
        document_name: str,
    ) -> IRDoc:
        document_format = Path(document_name).suffix.lower().lstrip(".")

        blocks: list[IRBlock] = []
        assets: list[AssetSpec] = []
        seen_assets: dict[str, str] = {}  # ref → suggested_name
        doc_title = ""
        placeholder_counter = 0
        heading_levels: list[int] = []
        for item in content_list:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or item.get("label") or "").lower()
            heading_text, heading_level = _detect_heading(item, item_type)
            if heading_text:
                heading_levels.append(heading_level)
        flat_heading_levels = len(set(heading_levels)) == 1 and len(heading_levels) > 1
        flat_heading_x_tolerance = 12.0

        def _next_key(prefix: str) -> str:
            nonlocal placeholder_counter
            placeholder_counter += 1
            return f"{prefix}{placeholder_counter}"

        # Heading hierarchy stack — index = level-1 (level 1 lives at [0]).
        heading_stack: list[str] = []

        # Current-block accumulator. The block is materialized when the next
        # heading arrives (or at end-of-document). The initial block is the
        # synthetic "Preface/Uncategorized" container at level 0.
        cb_lines: list[str] = []
        cb_tables: list[IRTable] = []
        cb_drawings: list[IRDrawing] = []
        cb_equations: list[IREquation] = []
        # Positions are split into two channels:
        # - ``cb_page_set`` collects ``page_idx`` of bbox-less items; at flush
        #   each unique page becomes one anchor-only summary ``IRPosition``.
        # - ``cb_bbox_positions`` keeps one fine-grained position per item that
        #   carried a parseable bbox (anchor + range), in source order, with
        #   no deduplication.
        cb_page_set: set[str] = set()
        cb_bbox_positions: list[IRPosition] = []
        cb_heading = PREFACE_HEADING
        cb_level = 0
        cb_parents: list[str] = []
        cb_has_body_payload = False
        flat_group_heading: str | None = None
        flat_group_x: float | None = None

        def _heading_x(item: dict) -> float | None:
            bbox = item.get("bbox")
            if not isinstance(bbox, list) or len(bbox) < 1:
                return None
            try:
                return float(bbox[0])
            except (TypeError, ValueError):
                return None

        def _current_block_x() -> float | None:
            if not cb_bbox_positions:
                return None
            first_range = cb_bbox_positions[0].range
            if not first_range:
                return None
            try:
                return float(first_range[0])
            except (TypeError, ValueError):
                return None

        def _same_flat_heading_track(left: float | None, right: float | None) -> bool:
            if left is None or right is None:
                return False
            return abs(left - right) <= flat_heading_x_tolerance

        def _record_position(item: dict) -> None:
            """Route an item's positional info into the right channel.

            Items with a parseable ``bbox`` produce one fine-grained
            IRPosition appended to ``cb_bbox_positions`` (no dedupe).
            Otherwise, ``page_idx`` (if any) is added to ``cb_page_set``
            and emitted as a single anchor-only summary entry at flush.
            """
            bbox_pos = _extract_bbox_position(item)
            if bbox_pos is not None:
                cb_bbox_positions.append(bbox_pos)
                return
            page = _extract_page_anchor(item)
            if page is not None:
                cb_page_set.add(page)

        def _flush_block() -> None:
            """Emit the in-flight block if it carries any content."""
            nonlocal cb_lines, cb_tables, cb_drawings, cb_equations
            nonlocal cb_page_set, cb_bbox_positions
            nonlocal cb_has_body_payload
            has_payload = bool(cb_lines or cb_tables or cb_drawings or cb_equations)
            if not has_payload:
                return
            content = "\n".join(line for line in cb_lines if line)
            if not content.strip() and not (cb_tables or cb_drawings or cb_equations):
                # Reset and skip — nothing meaningful to emit.
                cb_lines = []
                cb_page_set = set()
                cb_bbox_positions = []
                cb_has_body_payload = False
                return
            positions = [
                IRPosition(type="bbox", anchor=p)
                for p in _sort_page_anchors(cb_page_set)
            ] + list(cb_bbox_positions)
            blocks.append(
                IRBlock(
                    content_template=content,
                    heading=cb_heading,
                    level=cb_level,
                    parent_headings=list(cb_parents),
                    positions=positions,
                    tables=list(cb_tables),
                    drawings=list(cb_drawings),
                    equations=list(cb_equations),
                    merge_boundary=(
                        cb_heading != PREFACE_HEADING
                        and cb_has_body_payload
                        and (flat_heading_levels or cb_level >= 2 or bool(cb_parents))
                    ),
                )
            )
            cb_lines = []
            cb_tables = []
            cb_drawings = []
            cb_equations = []
            cb_page_set = set()
            cb_bbox_positions = []
            cb_has_body_payload = False

        def _open_block(
            heading: str, level: int, parents: list[str], raw_heading: str | None = None
        ) -> None:
            nonlocal cb_heading, cb_level, cb_parents, cb_has_body_payload
            cb_heading = heading
            cb_level = level
            cb_parents = parents
            cb_has_body_payload = False
            # Render the heading line into the block body so the merged
            # text reads like markdown (``# Foo`` / ``## Bar`` / …). Levels
            # are capped at 6 ``#`` and headings already carrying a markdown
            # prefix are left untouched (see ``render_heading_line``).
            cb_lines.append(render_heading_line(level, raw_heading or heading))

        def _append_text(text: str) -> bool:
            """Append ``text`` to the current block body and return whether
            anything was actually written. Callers use the return value to
            decide whether to also record the item's source position — an
            empty text item must NOT leak its ``page_idx`` to the block.
            """
            nonlocal cb_has_body_payload
            if not text:
                return False
            cb_lines.append(text)
            cb_has_body_payload = True
            return True

        for item_index, item in enumerate(content_list):
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or item.get("label") or "").lower()

            heading_text, heading_level = _detect_heading(item, item_type)
            if heading_text:
                clean_heading = strip_heading_markdown_prefix(heading_text)
                explicit_parents = _explicit_parent_headings(item)
                if explicit_parents is None:
                    if flat_heading_levels:
                        heading_x = _heading_x(item)
                        previous_was_group_heading = (
                            cb_heading != PREFACE_HEADING and not cb_has_body_payload
                        )
                        previous_x = _current_block_x()
                        if previous_was_group_heading:
                            if _same_flat_heading_track(previous_x, heading_x):
                                flat_group_heading = None
                                flat_group_x = None
                            else:
                                flat_group_heading = cb_heading
                                flat_group_x = previous_x
                        elif _same_flat_heading_track(flat_group_x, heading_x):
                            flat_group_heading = None
                            flat_group_x = None
                        parents = [flat_group_heading] if flat_group_heading else []
                    else:
                        # Heading hierarchy is updated unconditionally so deeper
                        # parents resolve correctly once the next real body item
                        # opens a fresh block.
                        heading_stack = heading_stack[: max(heading_level - 1, 0)]
                        parents = [h for h in heading_stack if h]
                else:
                    parents = explicit_parents
                    heading_stack = list(parents)
                if flat_heading_levels and explicit_parents is None:
                    heading_stack = list(parents)
                heading_stack.append(clean_heading)

                # Every recognized heading starts its own block: flush the
                # in-flight block (whether it had body or was a bare heading)
                # and open a fresh one. A heading with no following body thus
                # becomes a standalone block whose content is just the heading
                # line, matching the native docx parser's behaviour.
                _flush_block()
                _open_block(clean_heading, heading_level, parents, heading_text)
                _record_position(item)

                if not doc_title and heading_level == 1:
                    doc_title = clean_heading
                continue

            if item_type == "text":
                if _append_text(_coerce_text(item)):
                    _record_position(item)
                continue

            if item_type == "list":
                text = _coerce_list_text(item)
                if _append_text(text):
                    _record_position(item)
                continue

            if item_type == "code":
                if _append_text(item.get("code_body") or _coerce_text(item)):
                    _record_position(item)
                continue

            if item_type == "equation":
                latex_raw = _coerce_text(item)
                if not latex_raw:
                    # Spec compliance fix: empty equation must not enter sidecar.
                    continue
                # Preserve MinerU's raw latex (including any ``$$``/``$``
                # wrappers); the writer strips them when emitting
                # equations.json so blocks.jsonl shows the raw form while
                # the per-equation sidecar holds clean latex.
                latex = latex_raw.strip()
                is_block = _is_block_equation(item)
                caption = str(item.get("caption") or "")
                placeholder = _next_key("eq")
                token = "EQ" if is_block else "EQI"
                cb_equations.append(
                    IREquation(
                        placeholder_key=placeholder,
                        latex=latex,
                        is_block=is_block,
                        caption=caption,
                        footnotes=_as_str_list(item.get("footnotes")),
                        self_ref=_content_list_self_ref(item_index) if is_block else "",
                    )
                )
                cb_lines.append(f"{{{{{token}:{placeholder}}}}}")
                cb_has_body_payload = True
                _record_position(item)
                continue

            if item_type == "table":
                table = self._build_ir_table(item)
                if table is None:
                    # Empty body — _build_ir_table already logged the drop.
                    # Skip placeholder allocation and position recording so
                    # the misidentified item leaves no trace in the IR.
                    continue
                placeholder = _next_key("tb")
                table.placeholder_key = placeholder
                table.self_ref = _content_list_self_ref(item_index)
                cb_tables.append(table)
                cb_lines.append(f"{{{{TBL:{placeholder}}}}}")
                cb_has_body_payload = True
                _record_position(item)
                continue

            if item_type in {"image", "picture", "drawing"}:
                drawing, asset = self._build_ir_drawing(item, raw_dir, seen_assets)
                placeholder = _next_key("im")
                drawing.placeholder_key = placeholder
                drawing.self_ref = _content_list_self_ref(item_index)
                if asset is not None and asset.ref not in {a.ref for a in assets}:
                    assets.append(asset)
                cb_drawings.append(drawing)
                cb_lines.append(f"{{{{IMG:{placeholder}}}}}")
                cb_has_body_payload = True
                _record_position(item)
                continue

            # Fallback: serialize unknown items as plain text so we don't
            # silently drop information. Position only recorded when the
            # fallback actually contributed text — empty unknown items must
            # not leak their page_idx into the current block.
            if _append_text(_coerce_text(item)):
                _record_position(item)

        _flush_block()

        if not doc_title:
            doc_title = Path(document_name).stem or document_name

        split_option: dict[str, Any] = {}
        if self.engine_version:
            split_option["engine_version"] = self.engine_version
        # Reserved hook for later: detect OCR flag from middle.json / config.

        return IRDoc(
            document_name=document_name,
            document_format=document_format,
            doc_title=doc_title,
            split_option=split_option,
            blocks=blocks,
            assets=assets,
            bbox_attributes=dict(self.bbox_attributes),
        )

    def _normalize_content_list_v2(
        self,
        pages: list[list[dict[str, Any]]],
        raw_dir: Path,
        *,
        document_name: str,
        content_list: list[Any],
    ) -> IRDoc:
        document_format = Path(document_name).suffix.lower().lstrip(".")

        blocks: list[IRBlock] = []
        assets: list[AssetSpec] = []
        seen_assets: dict[str, str] = {}
        doc_title = ""
        placeholder_counter = 0
        heading_stack: list[str] = []
        current_heading = PREFACE_HEADING
        current_level = 0
        current_parents: list[str] = []
        deferred_aside_blocks: list[IRBlock] = []
        pending_heading_line = ""
        pending_heading_positions: list[IRPosition] = []
        carry_heading_lines: list[str] = []
        carry_heading_positions: list[IRPosition] = []
        aside_heading = ""
        aside_level = 0
        aside_parents: list[str] = []
        aside_pending_heading_line = ""
        aside_pending_heading_positions: list[IRPosition] = []
        aside_left_min = 0.0
        aside_top_limit = 0.0
        aside_last_bottom = 0.0
        aside_vertical_gap_limit = 0.0
        decoration_marks = _content_list_decoration_marks(content_list)

        def _next_key(prefix: str) -> str:
            nonlocal placeholder_counter
            placeholder_counter += 1
            return f"{prefix}{placeholder_counter}"

        def _positions_for(item: dict) -> list[IRPosition]:
            bbox_pos = _extract_bbox_position(item)
            if bbox_pos is not None:
                return [bbox_pos]
            page = _extract_page_anchor(item)
            if page is None:
                return []
            return [IRPosition(type="bbox", anchor=page)]

        def _emit_block(
            content_lines: list[str],
            positions: list[IRPosition],
            *,
            heading: str,
            level: int,
            parents: list[str],
            tables: list[IRTable] | None = None,
            drawings: list[IRDrawing] | None = None,
            equations: list[IREquation] | None = None,
            merge_boundary: bool = False,
            session_type: str = "body",
        ) -> None:
            content = "\n".join(line for line in content_lines if line)
            if not content.strip() and not (tables or drawings or equations):
                return
            block = IRBlock(
                content_template=content,
                heading=heading,
                level=level,
                parent_headings=list(parents),
                positions=list(positions),
                tables=list(tables or []),
                drawings=list(drawings or []),
                equations=list(equations or []),
                merge_boundary=merge_boundary,
                session_type=session_type,
            )
            if session_type == "aside":
                deferred_aside_blocks.append(block)
            else:
                blocks.append(block)

        def _flush_deferred_asides() -> None:
            if not deferred_aside_blocks:
                return
            blocks.extend(deferred_aside_blocks)
            deferred_aside_blocks.clear()

        def _flush_pending_heading_only() -> None:
            nonlocal pending_heading_line, pending_heading_positions
            if not pending_heading_line:
                return
            _emit_block(
                [pending_heading_line],
                pending_heading_positions,
                heading=current_heading,
                level=current_level,
                parents=current_parents,
            )
            pending_heading_line = ""
            pending_heading_positions = []

        def _body_prefix() -> tuple[list[str], list[IRPosition], bool]:
            nonlocal pending_heading_line, pending_heading_positions
            nonlocal carry_heading_lines, carry_heading_positions
            lines = list(carry_heading_lines)
            positions = list(carry_heading_positions)
            carry_heading_lines = []
            carry_heading_positions = []
            if not pending_heading_line:
                return lines, positions, False
            lines.append(pending_heading_line)
            positions.extend(pending_heading_positions)
            pending_heading_line = ""
            pending_heading_positions = []
            return lines, positions, current_heading != PREFACE_HEADING

        def _aside_prefix() -> tuple[list[str], list[IRPosition], bool]:
            nonlocal aside_pending_heading_line, aside_pending_heading_positions
            if not aside_pending_heading_line:
                return [], [], False
            lines = [aside_pending_heading_line]
            positions = list(aside_pending_heading_positions)
            aside_pending_heading_line = ""
            aside_pending_heading_positions = []
            return lines, positions, True

        def _flush_pending_aside_heading_only() -> None:
            nonlocal aside_pending_heading_line, aside_pending_heading_positions
            if not aside_pending_heading_line:
                return
            _emit_block(
                [aside_pending_heading_line],
                aside_pending_heading_positions,
                heading=aside_heading,
                level=aside_level,
                parents=aside_parents,
                merge_boundary=True,
                session_type="aside",
            )
            aside_pending_heading_line = ""
            aside_pending_heading_positions = []

        def _item_with_page(item: dict, page_index: int) -> dict[str, Any]:
            copied = dict(item)
            copied.setdefault("page_idx", page_index)
            return copied

        def _page_extent(page: list[dict[str, Any]]) -> tuple[float, float]:
            width = 0.0
            height = 0.0
            for page_item in page:
                bbox = _bbox_tuple(page_item)
                if bbox is None:
                    continue
                width = max(width, bbox[2])
                height = max(height, bbox[3])
            return width or 1000.0, height or 1000.0

        def _is_top_right_aside_heading(
            item: dict[str, Any],
            *,
            page_width: float,
            page_height: float,
        ) -> bool:
            if current_heading == PREFACE_HEADING:
                return False
            bbox = _bbox_tuple(item)
            if bbox is None:
                return False
            return bbox[0] >= page_width * 0.45 and bbox[1] <= page_height * 0.35

        def _start_aside_heading(
            heading_text: str,
            heading_level: int,
            item: dict[str, Any],
            *,
            page_width: float,
            page_height: float,
        ) -> None:
            nonlocal aside_heading, aside_level, aside_parents
            nonlocal aside_pending_heading_line, aside_pending_heading_positions
            nonlocal aside_left_min, aside_top_limit
            nonlocal aside_last_bottom, aside_vertical_gap_limit
            _flush_pending_aside_heading_only()
            bbox = _bbox_tuple(item)
            clean_heading = strip_heading_markdown_prefix(heading_text)
            aside_heading = clean_heading
            aside_level = heading_level
            aside_parents = list(current_parents)
            aside_pending_heading_line = render_heading_line(heading_level, heading_text)
            aside_pending_heading_positions = _positions_for(item)
            aside_left_min = max(page_width * 0.45, (bbox[0] - 12.0) if bbox else 0.0)
            aside_top_limit = page_height * 0.35
            aside_last_bottom = bbox[3] if bbox else 0.0
            aside_vertical_gap_limit = max(18.0, page_height * 0.02)

        def _is_active_aside_item(item: dict[str, Any]) -> bool:
            if not aside_heading:
                return False
            bbox = _bbox_tuple(item)
            if bbox is None:
                return False
            if bbox[0] < aside_left_min or bbox[1] > aside_top_limit:
                return False
            if (
                aside_last_bottom
                and bbox[1] - aside_last_bottom > aside_vertical_gap_limit
            ):
                return False
            return True

        def _mark_active_aside_item(item: dict[str, Any]) -> None:
            nonlocal aside_last_bottom
            bbox = _bbox_tuple(item)
            if bbox is not None:
                aside_last_bottom = max(aside_last_bottom, bbox[3])

        for page_index, page in enumerate(pages):
            page_width, page_height = _page_extent(page)
            for item_index, raw_item in enumerate(page):
                item = _item_with_page(raw_item, page_index)
                item_type = str(item.get("type") or item.get("label") or "").lower()

                if item_type in {"page_header", "page_footer", "page_number"}:
                    continue
                if item_type in {"paragraph", "text"} and _is_v2_decoration_item(
                    item, decoration_marks
                ):
                    continue

                heading_text, heading_level = _detect_heading(item, item_type)
                if heading_text:
                    if _is_top_right_aside_heading(
                        item,
                        page_width=page_width,
                        page_height=page_height,
                    ):
                        _start_aside_heading(
                            heading_text,
                            heading_level,
                            item,
                            page_width=page_width,
                            page_height=page_height,
                        )
                        continue
                    _flush_pending_aside_heading_only()
                    _flush_deferred_asides()
                    if pending_heading_line:
                        if heading_level <= current_level:
                            carry_heading_lines.append(pending_heading_line)
                            carry_heading_positions.extend(pending_heading_positions)
                            pending_heading_line = ""
                            pending_heading_positions = []
                        else:
                            _flush_pending_heading_only()
                    clean_heading = strip_heading_markdown_prefix(heading_text)
                    heading_stack = heading_stack[: max(heading_level - 1, 0)]
                    current_parents = [h for h in heading_stack if h]
                    current_heading = clean_heading
                    current_level = heading_level
                    heading_stack.append(clean_heading)
                    pending_heading_line = render_heading_line(
                        heading_level, heading_text
                    )
                    pending_heading_positions = _positions_for(item)
                    if not doc_title and heading_level == 1:
                        doc_title = clean_heading
                    continue

                if item_type == "page_footnote":
                    text = _coerce_text(item)
                    if text:
                        _flush_pending_heading_only()
                        _emit_block(
                            [text],
                            _positions_for(item),
                            heading="Page footnotes",
                            level=0,
                            parents=[],
                            merge_boundary=True,
                            session_type="appendix",
                        )
                    continue

                session_type = "body"
                block_heading = current_heading
                block_level = current_level
                block_parents = current_parents
                if _is_active_aside_item(item):
                    _mark_active_aside_item(item)
                    lines, positions, starts_section = _aside_prefix()
                    session_type = "aside"
                    block_heading = aside_heading
                    block_level = aside_level
                    block_parents = aside_parents
                else:
                    lines, positions, starts_section = _body_prefix()
                positions.extend(_positions_for(item))

                if item_type in {"paragraph", "text"}:
                    text = _coerce_text(item)
                    if text:
                        lines.append(text)
                        _emit_block(
                            lines,
                            positions,
                            heading=block_heading,
                            level=block_level,
                            parents=block_parents,
                            merge_boundary=starts_section,
                            session_type=session_type,
                        )
                    continue

                if item_type == "list":
                    text = _coerce_list_text(item)
                    if text:
                        lines.append(text)
                        _emit_block(
                            lines,
                            positions,
                            heading=block_heading,
                            level=block_level,
                            parents=block_parents,
                            merge_boundary=starts_section,
                            session_type=session_type,
                        )
                    continue

                if item_type == "code":
                    text = item.get("code_body") or _coerce_text(item)
                    if text:
                        lines.append(text)
                        _emit_block(
                            lines,
                            positions,
                            heading=block_heading,
                            level=block_level,
                            parents=block_parents,
                            merge_boundary=starts_section,
                            session_type=session_type,
                        )
                    continue

                if item_type == "equation":
                    latex_raw = _coerce_text(item)
                    if not latex_raw:
                        continue
                    placeholder = _next_key("eq")
                    token = "EQ" if _is_block_equation(item) else "EQI"
                    equation = IREquation(
                        placeholder_key=placeholder,
                        latex=latex_raw.strip(),
                        is_block=_is_block_equation(item),
                        caption=str(item.get("caption") or ""),
                        footnotes=_as_str_list(item.get("footnotes")),
                        self_ref=_content_list_v2_self_ref(page_index, item_index),
                    )
                    lines.append(f"{{{{{token}:{placeholder}}}}}")
                    _emit_block(
                        lines,
                        positions,
                        heading=block_heading,
                        level=block_level,
                        parents=block_parents,
                        equations=[equation],
                        merge_boundary=starts_section,
                        session_type=session_type,
                    )
                    continue

                if item_type == "table":
                    table_item = dict(item)
                    if "table_body" not in table_item and "content" in table_item:
                        table_item["table_body"] = table_item.get("content")
                    table = self._build_ir_table(table_item)
                    if table is None:
                        continue
                    placeholder = _next_key("tb")
                    table.placeholder_key = placeholder
                    table.self_ref = _content_list_v2_self_ref(page_index, item_index)
                    lines.append(f"{{{{TBL:{placeholder}}}}}")
                    _emit_block(
                        lines,
                        positions,
                        heading=block_heading,
                        level=block_level,
                        parents=block_parents,
                        tables=[table],
                        merge_boundary=starts_section,
                        session_type=session_type,
                    )
                    continue

                if item_type in {"image", "picture", "drawing", "chart"}:
                    drawing, asset = self._build_ir_drawing(item, raw_dir, seen_assets)
                    placeholder = _next_key("im")
                    drawing.placeholder_key = placeholder
                    drawing.self_ref = _content_list_v2_self_ref(page_index, item_index)
                    if asset is not None and asset.ref not in {a.ref for a in assets}:
                        assets.append(asset)
                    lines.append(f"{{{{IMG:{placeholder}}}}}")
                    _emit_block(
                        lines,
                        positions,
                        heading=block_heading,
                        level=block_level,
                        parents=block_parents,
                        drawings=[drawing],
                        merge_boundary=starts_section,
                        session_type=session_type,
                    )
                    continue

                text = _coerce_text(item)
                if text:
                    lines.append(text)
                    _emit_block(
                        lines,
                        positions,
                        heading=block_heading,
                        level=block_level,
                        parents=block_parents,
                        merge_boundary=starts_section,
                        session_type=session_type,
                    )

        _flush_pending_heading_only()
        _flush_pending_aside_heading_only()
        _flush_deferred_asides()

        if not doc_title:
            doc_title = Path(document_name).stem or document_name

        split_option: dict[str, Any] = {"mineru_ir_granularity": "paragraph"}
        if self.engine_version:
            split_option["engine_version"] = self.engine_version

        return IRDoc(
            document_name=document_name,
            document_format=document_format,
            doc_title=doc_title,
            split_option=split_option,
            blocks=blocks,
            assets=assets,
            bbox_attributes=dict(self.bbox_attributes),
        )

    # ------------------------------------------------------------------
    # Tables / drawings
    # ------------------------------------------------------------------

    def _build_ir_table(self, item: dict) -> IRTable | None:
        rows: list[list[str]] | None = None
        html: str | None = None
        body_override: str | None = None
        body_field = item.get("rows")
        body = body_field if body_field is not None else item.get("table_body")

        if isinstance(body, list):
            rows = _normalize_grid(body)
        elif isinstance(body, str):
            stripped = body.strip()
            if _looks_like_html_table_payload(stripped):
                # MinerU's table model sometimes wraps output in a
                # ``<html><body>…</body></html>`` document; unwrap to the bare
                # ``<table>…</table>`` so the sidecar ``content`` stays a single
                # clean table and the writer does not nest ``<table>`` wrappers.
                html = _unwrap_html_table(stripped) or None
                if html:
                    # ``or None`` so a degenerate ``<table></table>`` (empty
                    # inner body) falls back to rendering ``table.html`` in the
                    # writer instead of emitting an empty ``body_override``.
                    body_override = _html_table_inner_body(html) or None
            elif stripped.startswith("[") and stripped.endswith("]"):
                try:
                    decoded = json.loads(stripped)
                    if isinstance(decoded, list):
                        rows = _normalize_grid(decoded)
                except json.JSONDecodeError:
                    pass
            if rows is None and html is None:
                # Non-HTML, non-JSON string (or JSON that failed to parse):
                # fall back to the raw payload as the html body.
                html = stripped or None
        elif isinstance(body, dict):
            grid = body.get("grid") or body.get("rows")
            if isinstance(grid, list):
                rows = _normalize_grid(grid)
            else:
                html = json.dumps(body, ensure_ascii=False)

        # MinerU occasionally emits table items with no usable body (e.g. when
        # a page number or blank region is misidentified as a table). Dropping
        # them here keeps the sidecar free of items that would later trip the
        # analyze worker's "missing table content" hard-failure path.
        if not _ir_table_body_has_content(rows, html):
            logger.debug(
                "[mineru_ir_builder] dropping empty table item "
                "(body type=%s, num_rows=%s, num_cols=%s)",
                type(body).__name__,
                item.get("num_rows"),
                item.get("num_cols"),
            )
            return None

        num_rows = int(item.get("num_rows") or (len(rows) if rows else 0) or 0)
        num_cols_default = max((len(r) for r in rows), default=0) if rows else 0
        num_cols = int(item.get("num_cols") or num_cols_default or 0)
        html_table_info: _HTMLTableInfo | None = None
        if html and (num_rows <= 0 or num_cols <= 0):
            html_table_info = _extract_html_table_info(html)
            if num_rows <= 0:
                num_rows = html_table_info.num_rows
            if num_cols <= 0:
                num_cols = html_table_info.num_cols

        captions = item.get("table_caption")
        caption = str(item.get("caption") or "")
        if not caption and isinstance(captions, list) and captions:
            caption = str(captions[0])

        # The header representation follows the table's format so merged-cell
        # semantics survive: HTML tables keep the raw ``<thead>…</thead>``
        # (preserving rowspan/colspan); grid/JSON tables keep a 2-D grid.
        table_header_raw = item.get("header")
        table_header: list[list[str]] | str | None = None
        if html:
            table_header = _extract_thead_html(html)
            # Fallback: an HTML table whose markup carries no ``<thead>`` but for
            # which MinerU supplied a separate ``header`` grid keeps that grid —
            # the writer renders it to a (span-less) ``<thead>`` rather than
            # silently dropping the recovered header.
            if (
                table_header is None
                and isinstance(table_header_raw, list)
                and table_header_raw
            ):
                table_header = _normalize_grid(table_header_raw)
            if table_header is None:
                table_header = _infer_html_table_header(html)
        elif isinstance(table_header_raw, list) and table_header_raw:
            table_header = _normalize_grid(table_header_raw)

        return IRTable(
            placeholder_key="",  # filled by caller
            rows=rows,
            html=html,
            num_rows=num_rows,
            num_cols=num_cols,
            caption=caption,
            footnotes=_as_str_list(item.get("table_footnote") or item.get("footnotes")),
            table_header=table_header,
            body_override=body_override,
        )

    def _build_ir_drawing(
        self,
        item: dict,
        raw_dir: Path,
        seen: dict[str, str],
    ) -> tuple[IRDrawing, AssetSpec | None]:
        nested = item.get("content")
        nested = nested if isinstance(nested, dict) else {}
        image_source = nested.get("image_source")
        image_source = image_source if isinstance(image_source, dict) else {}
        img_path = str(
            item.get("img_path")
            or item.get("path")
            or image_source.get("path")
            or image_source.get("img_path")
            or ""
        )
        src_val = str(item.get("src") or "")
        captions = item.get("image_caption") or item.get("captions")
        caption = str(item.get("caption") or "")
        if not caption and isinstance(captions, list) and captions:
            caption = str(captions[0])
        if not caption:
            caption = _coerce_structured_text(
                nested.get("image_caption") or nested.get("chart_caption")
            )
        footnotes = _as_str_list(item.get("image_footnote") or item.get("footnotes"))
        if not footnotes:
            footnotes = _coerce_structured_text_list(
                nested.get("image_footnote") or nested.get("chart_footnote")
            )

        fmt = Path(img_path).suffix.lower().lstrip(".") if img_path else ""
        if not fmt:
            fmt = str(item.get("format") or "")

        asset: AssetSpec | None = None
        ref = ""
        if img_path:
            ref = img_path
            if ref in seen:
                # Already declared by a previous block; reuse name.
                pass
            else:
                # Asset source: file on disk inside raw_dir. ``img_path`` is
                # untrusted (it comes from MinerU's content_list.json or a
                # downloaded zip), so we go through a safe resolver that
                # refuses to escape ``raw_dir`` and mirrors the downloader's
                # storage layout for absolute-URL / templated references.
                local_path = _safe_local_asset_path(
                    raw_dir,
                    img_path,
                    image_url_template=self.image_url_template,
                )
                suggested_name = _suggested_asset_name(img_path, fmt, len(seen))
                asset = AssetSpec(
                    ref=ref,
                    suggested_name=suggested_name,
                    source=local_path
                    if local_path is not None and local_path.is_file()
                    else None,
                )
                seen[ref] = suggested_name

        drawing = IRDrawing(
            placeholder_key="",  # filled by caller
            asset_ref=ref,
            fmt=fmt,
            caption=caption,
            footnotes=footnotes,
            src=src_val,
        )
        return drawing, asset


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------


def _detect_heading(item: dict, item_type: str) -> tuple[str, int]:
    """Return ``(heading_text, level)`` if ``item`` is a heading, else ``("", 0)``.

    A heading is either an explicit ``title``/``section_header`` block, or a
    ``text`` block whose ``text_level`` is positive (MinerU's convention).
    """
    if item_type in {"title", "section_header"}:
        text = _coerce_text(item).strip()
        content = item.get("content")
        content_level = content.get("level") if isinstance(content, dict) else None
        level = max(int(item.get("text_level") or item.get("level") or content_level or 1), 1)
        return text, level
    if item_type == "text":
        try:
            tl = int(item.get("text_level") or 0)
        except (TypeError, ValueError):
            tl = 0
        if tl > 0:
            return _coerce_text(item).strip(), tl
    return "", 0


def _coerce_text(item: dict) -> str:
    for key in ("text", "content", "body", "code_body"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val
        if isinstance(val, (dict, list)):
            text = _coerce_structured_text(val)
            if text:
                return text
    return ""


def _coerce_list_text(item: dict) -> str:
    items = item.get("list_items")
    content = item.get("content")
    if not isinstance(items, list) and isinstance(content, dict):
        nested = content.get("list_items") or content.get("list_content")
        if isinstance(nested, list):
            items = nested
    if isinstance(items, list):
        parts = [_coerce_structured_text(part) for part in items]
        return "\n".join(part for part in parts if part)
    return _coerce_text(item)


def _coerce_structured_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [_coerce_structured_text(item) for item in value]
        return " ".join(part for part in parts if part)
    if not isinstance(value, dict):
        return ""
    for key in (
        "title_content",
        "paragraph_content",
        "page_footnote_content",
        "list_content",
        "list_items",
        "item_content",
        "content",
        "text",
    ):
        if key not in value:
            continue
        text = _coerce_structured_text(value.get(key))
        if text:
            return text
    return ""


def _coerce_structured_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [text for item in value if (text := _coerce_structured_text(item))]
    text = _coerce_structured_text(value)
    return [text] if text else []


def _content_list_decoration_marks(content_list: list[Any]) -> list[_DecorationMark]:
    marks: list[_DecorationMark] = []
    for item in content_list:
        if not isinstance(item, dict):
            continue
        item_type = str(item.get("type") or item.get("label") or "").lower()
        if item_type not in _DECORATION_ITEM_TYPES:
            continue
        text = _normalize_decoration_text(_coerce_text(item))
        bbox = _bbox_tuple(item)
        if not text or bbox is None:
            continue
        marks.append(
            _DecorationMark(
                text=text,
                page_anchor=_extract_page_anchor(item),
                bbox=bbox,
            )
        )
    return marks


def _is_v2_decoration_item(item: dict, marks: list[_DecorationMark]) -> bool:
    if not marks:
        return False
    text = _normalize_decoration_text(_coerce_text(item))
    bbox = _bbox_tuple(item)
    if not text or bbox is None:
        return False
    page_anchor = _extract_page_anchor(item)
    for mark in marks:
        if mark.text != text:
            continue
        if mark.page_anchor != page_anchor:
            continue
        if _bbox_overlap_ratio(mark.bbox, bbox) >= _DECORATION_BBOX_OVERLAP_THRESHOLD:
            return True
    return False


def _normalize_decoration_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x) for x in value if str(x).strip()]
    s = str(value).strip()
    return [s] if s else []


def _explicit_parent_headings(item: dict) -> list[str] | None:
    if "parent_headings" not in item:
        return None
    return _as_str_list(item.get("parent_headings"))


@dataclass
class _HTMLTableInfo:
    num_rows: int = 0
    num_cols: int = 0


class _HTMLTableInfoParser(HTMLParser):
    """Count ``<tr>`` rows and their (colspan-aware) column widths.

    Used only to recover ``num_rows`` / ``num_cols`` when MinerU did not supply
    them; the ``<thead>`` header itself is preserved verbatim by
    :func:`_extract_thead_html`, not reconstructed here.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # ``col_count`` (sum of colspans) for each completed top-level ``<tr>``.
        self.row_col_counts: list[int] = []
        self._tr_depth = 0
        self._cell_depth = 0
        self._row_col_count = 0
        self._cell_colspan = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "tr":
            if self._tr_depth == 0:
                self._row_col_count = 0
            self._tr_depth += 1
            return
        if tag in {"td", "th"} and self._tr_depth > 0:
            if self._cell_depth == 0:
                self._cell_colspan = _cell_span(attrs, "colspan")
            self._cell_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"td", "th"} and self._cell_depth > 0:
            self._cell_depth -= 1
            if self._cell_depth == 0:
                self._row_col_count += self._cell_colspan
                self._cell_colspan = 1
            return
        if tag == "tr" and self._tr_depth > 0:
            self._tr_depth -= 1
            # ``col_count > 0`` ⇔ the row held at least one cell (colspan ≥ 1),
            # so an empty ``<tr></tr>`` is skipped exactly as before.
            if self._tr_depth == 0 and self._row_col_count > 0:
                self.row_col_counts.append(self._row_col_count)
                self._row_col_count = 0


def _cell_span(attrs: list[tuple[str, str | None]], name: str) -> int:
    """Read a ``colspan``/``rowspan`` attribute as an int ``>= 1`` (default 1)."""
    for key, value in attrs:
        if key.lower() != name:
            continue
        try:
            return max(int(value or "1"), 1)
        except ValueError:
            return 1
    return 1


def _extract_html_table_info(html: str) -> _HTMLTableInfo:
    parser = _HTMLTableInfoParser()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception as exc:  # pragma: no cover - HTMLParser is forgiving.
        logger.debug("[mineru_ir_builder] failed to parse table HTML: %s", exc)
        return _HTMLTableInfo()
    return _HTMLTableInfo(
        num_rows=len(parser.row_col_counts),
        num_cols=max(parser.row_col_counts, default=0),
    )


class _HTMLTableRowsParser(HTMLParser):
    """Collect the first two table rows for conservative header recovery."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "tr" and len(self.rows) < 2:
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"td", "th"} and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row and len(self.rows) < 2:
                self.rows.append(self._row)
            self._row = None
            self._cell = None


def _infer_html_table_header(html: str) -> list[list[str]] | None:
    """Recover MinerU's label row when simple-table HTML omits ``thead``.

    MinerU commonly serializes every cell as ``td``. Promote the first row only
    when it is label-dominant and the following row is more data-like. Ambiguous
    text-only tables remain headerless and therefore fail closed downstream.
    """
    parser = _HTMLTableRowsParser()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception as exc:  # pragma: no cover - HTMLParser is forgiving.
        logger.debug("[mineru_ir_builder] failed to inspect table header: %s", exc)
        return None
    if len(parser.rows) < 2 or len(parser.rows[0]) < 2:
        return None
    first, second = parser.rows[:2]
    if len(first) != len(second) or any(not cell for cell in first):
        return None

    def text_cell_count(row: list[str]) -> int:
        return sum(bool(re.search(r"[A-Za-z\u4e00-\u9fff]", cell)) for cell in row)

    first_text_cells = text_cell_count(first)
    second_text_cells = text_cell_count(second)
    if first_text_cells < 2 or second_text_cells >= first_text_cells:
        return None
    return [first]


def _extract_thead_html(html: str) -> str | None:
    """Return the first top-level ``<thead …>…</thead>`` substring verbatim.

    The raw markup is kept so merged-cell semantics (``rowspan`` / ``colspan``)
    survive into ``tables.json`` and, later, into every repeated header chunk
    of a split table. Returns ``None`` when the table has no ``<thead>`` or the
    ``<thead>`` carries no visible text (a blank spacer row, which would
    otherwise emit empty ``<th>`` headers).
    """
    stripped = (html or "").strip()
    lower = stripped.lower()
    start = _find_html_tag(lower, "thead")
    if start < 0:
        return None
    close = lower.find("</thead>", start)
    if close < 0:
        return None
    thead = stripped[start : close + len("</thead>")]
    # Blank check: drop a header whose cells hold no non-whitespace text.
    if not re.sub(r"<[^>]+>", "", thead).strip():
        return None
    return thead


def _looks_like_html_table_payload(body: str) -> bool:
    lower = (body or "").lstrip().lower()
    return any(
        _starts_with_html_tag(lower, tag)
        for tag in ("table", "thead", "tbody", "tfoot", "tr", "html", "body")
    )


def _unwrap_html_table(payload: str) -> str:
    """Strip a ``<html>/<body>`` document wrapper that MinerU's table model
    sometimes emits, returning the outermost ``<table…>…</table>`` span. Keeps
    a single clean ``<table>`` so the writer does not nest tables and the
    non-greedy ``TABLE_TAG_RE`` is not truncated at an inner ``</table>``.
    Falls back to the stripped payload when no ``<table>`` element exists."""
    stripped = (payload or "").strip()
    lower = stripped.lower()
    start = _find_table_open(lower)
    if start < 0:
        return stripped
    close = lower.rfind("</table>")
    if close < start:
        return stripped
    return stripped[start : close + len("</table>")]


def _find_table_open(lower: str) -> int:
    """First index of a real ``<table`` start tag (not e.g. ``<tablefoo``).
    Returns -1 when none is present."""
    return _find_html_tag(lower, "table")


def _find_html_tag(lower: str, tag: str) -> int:
    """First index of a real ``<tag`` start tag (not e.g. ``<tablefoo`` for
    ``tag="table"``). ``lower`` must already be lower-cased. Returns -1 when
    none is present."""
    needle = f"<{tag}"
    idx = 0
    while True:
        idx = lower.find(needle, idx)
        if idx < 0:
            return -1
        nxt = idx + len(needle)
        if nxt >= len(lower) or lower[nxt] in {" ", "\t", "\r", "\n", ">", "/"}:
            return idx
        idx = nxt


def _starts_with_html_tag(lower: str, tag: str) -> bool:
    prefix = f"<{tag}"
    if not lower.startswith(prefix):
        return False
    if len(lower) == len(prefix):
        return True
    return lower[len(prefix)] in {" ", "\t", "\r", "\n", ">", "/"}


def _html_table_inner_body(html: str) -> str:
    stripped = (html or "").strip()
    lower = stripped.lower()
    if not _starts_with_html_tag(lower, "table"):
        return stripped
    open_end = _open_tag_end(stripped)
    close_start = lower.rfind("</table>")
    if open_end < 0 or close_start <= open_end:
        return stripped
    return stripped[open_end + 1 : close_start].strip()


def _open_tag_end(html: str) -> int:
    """Index of the ``>`` closing the leading tag, skipping quoted attribute
    values so a ``>`` inside an attribute (e.g. ``<table data-x="a>b">``) does
    not terminate the tag early. Returns -1 when no closing ``>`` is found."""
    quote: str | None = None
    for idx, ch in enumerate(html):
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in {'"', "'"}:
            quote = ch
        elif ch == ">":
            return idx
    return -1


def _content_list_self_ref(index: int) -> str:
    return f"{CONTENT_LIST_FILENAME}#/{index}"


def _content_list_v2_self_ref(page_index: int, item_index: int) -> str:
    return f"{CONTENT_LIST_V2_FILENAME}#/{page_index}/{item_index}"


def _normalize_grid(grid: Any) -> list[list[str]]:
    out: list[list[str]] = []
    if not isinstance(grid, list):
        return out
    for row in grid:
        if not isinstance(row, list):
            continue
        out_row: list[str] = []
        for cell in row:
            if isinstance(cell, dict):
                out_row.append(str(cell.get("text", "")).strip())
            else:
                out_row.append(str(cell).strip())
        out.append(out_row)
    return out


def _ir_table_body_has_content(rows: list[list[str]] | None, html: str | None) -> bool:
    """True iff the parsed table body carries any visible cell text or HTML."""
    if html and html.strip():
        return True
    if rows:
        for row in rows:
            for cell in row:
                if isinstance(cell, str) and cell.strip():
                    return True
    return False


def _is_block_equation(item: dict) -> bool:
    """Heuristic: MinerU's ``text_format`` distinguishes block vs inline.

    Fallback when absent: treat as block (most MinerU equation items in
    PDF context represent display equations); inline equations are usually
    embedded inside ``text`` items rather than first-class ``equation``
    items.
    """
    fmt = str(item.get("text_format") or "").lower()
    if fmt in {"inline", "inline_equation"}:
        return False
    if fmt in {"block", "block_equation", "display"}:
        return True
    return True


def _extract_page_anchor(item: dict) -> str | None:
    """Return a 1-based page anchor from MinerU's ``page_idx`` / ``page``.

    Always returns a string so ``blocks.jsonl`` carries a uniform anchor
    type across Roman / letter / numeric page labels. Integers are bumped
    to 1-based (``page_idx=0`` → ``"1"``); strings are stripped and passed
    through verbatim. Returns ``None`` when no usable page info is present.
    """
    page_raw = item.get("page_idx")
    if page_raw is None:
        page_raw = item.get("page")
    if isinstance(page_raw, bool):
        # bool is a subclass of int — guard so True/False don't sneak in.
        return None
    if isinstance(page_raw, int):
        return str(page_raw + 1 if page_raw >= 0 else page_raw)
    if isinstance(page_raw, str) and page_raw.strip():
        return page_raw.strip()
    return None


def _sort_page_anchors(pages: set[str]) -> list[str]:
    """Order page anchors using book pagination convention.

    Non-numeric labels (Roman preface pages ``i``/``ii``/``iv``…, letter
    pages like ``A``, ``B-1``) come first in lexical order; numeric labels
    follow, sorted by their integer value so ``"2"`` precedes ``"10"``.
    Mixing both kinds is safe — the bucketed key avoids the ``TypeError``
    that ``sorted({"ii", "1"})`` raises when ints and strings mix.
    """
    non_numeric = sorted(p for p in pages if not p.isdigit())
    numeric = sorted((p for p in pages if p.isdigit()), key=int)
    return non_numeric + numeric


def _extract_bbox_position(item: dict) -> IRPosition | None:
    """Build a fine-grained ``IRPosition`` when ``bbox`` is parseable.

    Returns ``None`` when ``bbox`` is missing or malformed; the caller then
    falls back to page-only tracking via :func:`_extract_page_anchor`.
    """
    bbox = item.get("bbox")
    if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
        return None
    try:
        coords = [float(x) for x in bbox[:4]]
    except (TypeError, ValueError):
        return None
    return IRPosition(type="bbox", anchor=_extract_page_anchor(item), range=coords)


def _bbox_tuple(item: dict) -> tuple[float, float, float, float] | None:
    bbox = item.get("bbox")
    if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
        return None
    try:
        x0, y0, x1, y1 = (float(x) for x in bbox[:4])
    except (TypeError, ValueError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def _bbox_overlap_ratio(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
) -> float:
    ix0 = max(left[0], right[0])
    iy0 = max(left[1], right[1])
    ix1 = min(left[2], right[2])
    iy1 = min(left[3], right[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    intersection = (ix1 - ix0) * (iy1 - iy0)
    left_area = (left[2] - left[0]) * (left[3] - left[1])
    right_area = (right[2] - right[0]) * (right[3] - right[1])
    return intersection / min(left_area, right_area)


def _safe_local_asset_path(
    raw_dir: Path,
    img_path: str,
    *,
    image_url_template: str = "",
) -> Path | None:
    """Resolve ``img_path`` to a concrete file location inside ``raw_dir``.

    ``img_path`` comes from MinerU's ``content_list.json`` and is therefore
    untrusted. This resolver mirrors :meth:`MinerURawClient._fetch_one_image`
    storage rules so the builder always looks where the downloader wrote
    the file:

    - absolute http(s) URLs and absolute filesystem paths
      → ``raw_dir/images/<basename>``;
    - any ref when ``MINERU_IMAGE_URL_TEMPLATE`` is configured (the
      downloader routes ALL refs — including relative ones — through
      :meth:`_image_dest_rel`) → ``raw_dir/images/<basename>``;
    - otherwise relative paths resolve under ``raw_dir`` with ``..``
      traversal refused and a final ``Path.relative_to`` check.

    Returns ``None`` when the candidate is unsafe or cannot be expressed
    inside ``raw_dir``. The caller treats ``None`` the same as "file missing"
    — the drawing tag still gets written, but no bytes are copied.
    """
    if not img_path:
        return None

    if img_path.startswith(("http://", "https://")):
        name = Path(urlparse(img_path).path).name
        return raw_dir / "images" / name if name else None

    if os.path.isabs(img_path):
        # Absolute filesystem path in img_path is never trusted to point
        # outside raw_dir; mirror the downloader's basename rule.
        name = Path(img_path).name
        return raw_dir / "images" / name if name else None

    if image_url_template:
        # Templated mode: downloader stored every ref (incl. relative) at
        # images/<basename>, so we must look there too.
        name = Path(img_path).name
        return raw_dir / "images" / name if name else None

    normalized = os.path.normpath(img_path)
    if normalized.startswith("..") or os.path.isabs(normalized):
        return None
    candidate = (raw_dir / normalized).resolve()
    try:
        candidate.relative_to(raw_dir.resolve())
    except ValueError:
        return None
    return candidate


def _suggested_asset_name(img_path: str, fmt: str, seen_count: int) -> str:
    """Pick an in-assets-dir filename for an asset.

    For URL refs, use the URL path's basename so we get a useful filename
    (``foo.png`` rather than the whole URL). For local refs, the regular
    basename. Falls back to ``image-<n>[.fmt]`` when nothing usable.
    """
    if img_path.startswith(("http://", "https://")):
        name = Path(urlparse(img_path).path).name
    else:
        name = Path(img_path).name
    if name:
        return name
    return f"image-{seen_count + 1}{('.' + fmt) if fmt else ''}"


__all__ = ["MinerUIRBuilder"]
