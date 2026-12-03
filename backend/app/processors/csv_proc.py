from __future__ import annotations

import csv
from pathlib import Path

from app.processors.common import (
    MAX_CELL_CHARS, ChunkBuilder, ProcessingError, ProcessingResult, ProcessorContext, clean_text,
    present,
)
from app.processors.timestamp_sniff import summarize_timestamp_values

# Evidence CSVs can contain very large fields. This is a process-wide csv module setting.
csv.field_size_limit(10 * 1024 * 1024)

_SAMPLE_ROWS = 2000
_ROWS_PER_CHUNK = 10
_MAX_COLUMNS_ANALYSED = 500


def _sniff(sample: str) -> type[csv.Dialect] | csv.Dialect:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        return csv.excel


def _unique_names(raw: list[str]) -> list[str]:
    names: list[str] = []
    seen: dict[str, int] = {}
    for i, cell in enumerate(raw, start=1):
        name = clean_text(cell.strip()) or f"col_{i}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        names.append(name)
    return names


class CsvProcessor:
    name = "csv"
    version = "1"

    def process(self, path: Path, ctx: ProcessorContext) -> ProcessingResult:
        result = ProcessingResult()
        builder = ChunkBuilder()
        ns = "csv"
        has_header = bool(ctx.config.get("has_header", True))

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                sample = f.read(64 * 1024)
                f.seek(0)
                dialect = _sniff(sample)
                reader = csv.reader(f, dialect)

                names: list[str] = []
                header_pending = True
                data_rows = blank_rows = ragged = 0
                ragged_examples: list[int] = []
                max_width = 0
                samples: list[list[str]] = []
                group: list[str] = []
                group_start = 1

                for cells in reader:
                    if not any(c.strip() for c in cells):
                        blank_rows += 1
                        continue
                    if header_pending:
                        header_pending = False
                        if has_header:
                            names = _unique_names(cells)
                            continue
                        names = [f"col_{i}" for i in range(1, len(cells) + 1)]
                    data_rows += 1
                    max_width = max(max_width, len(cells))
                    if len(cells) != len(names):
                        ragged += 1
                        if len(ragged_examples) < 5:
                            ragged_examples.append(data_rows)
                    if len(samples) < _SAMPLE_ROWS:
                        samples.append(cells)
                    if not builder.truncated:
                        text = " | ".join(
                            f"{names[i] if i < len(names) else f'col_{i + 1}'}: {clean_text(c)[:MAX_CELL_CHARS]}"
                            for i, c in enumerate(cells)
                            if c.strip()
                        )
                        group.append(text)
                        if len(group) >= _ROWS_PER_CHUNK:
                            builder.add({"rows": [group_start, data_rows]}, "\n".join(group))
                            group, group_start = [], data_rows + 1
                if group:
                    builder.add({"rows": [group_start, data_rows]}, "\n".join(group))
        except csv.Error as exc:
            raise ProcessingError("CORRUPT_FILE", f"CSV parse error: {exc}")
        except UnicodeDecodeError:
            raise ProcessingError("CORRUPT_FILE", "The file is not valid UTF-8 text")

        if not names:
            raise ProcessingError("CORRUPT_FILE", "The CSV file contains no rows")

        candidates = []
        for idx, name in enumerate(names[:_MAX_COLUMNS_ANALYSED]):
            column_values = [row[idx] if idx < len(row) else "" for row in samples]
            summary = summarize_timestamp_values(column_values)
            if summary:
                candidates.append({"column": name, **summary})

        if ragged:
            result.warnings.append(
                f"{ragged} row(s) have a different number of fields than the header "
                f"(first at data rows {ragged_examples})."
            )
        if len(names) > _MAX_COLUMNS_ANALYSED:
            result.warnings.append(
                f"Timestamp detection looked at the first {_MAX_COLUMNS_ANALYSED} of {len(names)} columns."
            )

        delimiter = getattr(dialect, "delimiter", ",")
        result.metadata += [
            present(ns, "delimiter", delimiter),
            present(ns, "has_header", has_header),
            present(ns, "row_count", data_rows),
            present(ns, "column_count", len(names)),
            present(ns, "columns", names),
            present(ns, "max_row_width", max_width),
            present(ns, "ragged_rows", ragged),
            present(ns, "blank_rows", blank_rows),
            present(ns, "timestamp_candidates", candidates),
        ]
        builder.finish(result, ns)
        result.summary = {"rows": data_rows, "columns": len(names), "chunks": len(result.chunks)}
        return result

# Public aliases: event extraction must name and parse columns exactly as analysis did.
unique_names = _unique_names
sniff_dialect = _sniff