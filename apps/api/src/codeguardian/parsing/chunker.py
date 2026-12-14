"""Split files into LLM-sized chunks at top-level definition boundaries (doc 01 C6)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from codeguardian.parsing import treesitter

CHARS_PER_TOKEN = 3.5


def estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / CHARS_PER_TOKEN))


@dataclass(frozen=True)
class Chunk:
    file_id: str
    path: str
    start_line: int
    end_line: int
    text: str  # redacted

    @property
    def chunk_id(self) -> str:
        return f"{self.file_id}:{self.start_line}-{self.end_line}"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()

    @property
    def est_tokens(self) -> int:
        return estimate_tokens(self.text)


def _boundaries(path: str, language: str, text: str, n_lines: int) -> list[tuple[int, int]]:
    tree = treesitter.parse(path, language, text)
    if tree is None or not tree.root_node.children:
        return [(i, i) for i in range(1, n_lines + 1)]
    spans = treesitter.top_level_spans(tree)
    units: list[tuple[int, int]] = []
    cursor = 1
    for start, end, _ in spans:
        start = max(start, cursor)
        if start > cursor:  # blank lines / comments before this node join it
            start = cursor
        end = max(end, start)
        units.append((start, end))
        cursor = end + 1
    if cursor <= n_lines:
        units.append((cursor, n_lines))
    return units


def chunk_file(
    file_id: str, path: str, language: str, text: str, target_tokens: int
) -> list[Chunk]:
    lines = text.split("\n")
    n = len(lines)
    if estimate_tokens(text) <= target_tokens:
        return [Chunk(file_id, path, 1, n, text)]
    max_chars = int(target_tokens * CHARS_PER_TOKEN)
    chunks: list[Chunk] = []
    cur_start: int | None = None
    cur_end = 0
    cur_chars = 0

    def flush() -> None:
        nonlocal cur_start, cur_chars
        if cur_start is not None:
            body = "\n".join(lines[cur_start - 1 : cur_end])
            chunks.append(Chunk(file_id, path, cur_start, cur_end, body))
        cur_start, cur_chars = None, 0

    for start, end in _boundaries(path, language, text, n):
        unit_chars = sum(len(lines[i - 1]) + 1 for i in range(start, end + 1))
        if unit_chars > max_chars:
            # A single huge definition: split it by lines.
            flush()
            s = start
            while s <= end:
                acc, e = 0, s
                while e <= end and acc + len(lines[e - 1]) + 1 <= max_chars:
                    acc += len(lines[e - 1]) + 1
                    e += 1
                e = max(e - 1, s)
                chunks.append(Chunk(file_id, path, s, e, "\n".join(lines[s - 1 : e])))
                s = e + 1
            continue
        if cur_chars + unit_chars > max_chars:
            flush()
        if cur_start is None:
            cur_start = start
        cur_end = end
        cur_chars += unit_chars
    flush()
    return chunks


def number_lines(text: str, start_line: int) -> str:
    width = len(str(start_line + text.count("\n")))
    return "\n".join(
        f"{str(i).rjust(width)} | {line}" for i, line in enumerate(text.split("\n"), start_line)
    )
