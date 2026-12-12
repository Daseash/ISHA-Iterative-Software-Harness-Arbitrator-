"""Deterministic SEARCH/REPLACE edit-block parser and unified-diff converter."""
from __future__ import annotations

import difflib
import re
from pathlib import Path

_BLOCK_RE = re.compile(
    r"(?:^|\n)([^\n]*?)\n<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)\n>>>>>>> REPLACE",
    re.S,
)


def has_search_replace(text: str) -> bool:
    """Return True when ``text`` contains at least one SEARCH/REPLACE edit block."""
    return bool(text and "<<<<<<< SEARCH" in text and ">>>>>>> REPLACE" in text)


def _clean_rel_path(raw_header: str) -> str:
    h = (raw_header or "").strip()
    h = re.sub(r"^(?:File\s*:\s*|###+\s*|---+\s*)", "", h, flags=re.I).strip()
    h = h.strip("`*\"' ")
    if h.startswith(("a/", "b/")):
        h = h[2:]
    if h.startswith("./"):
        h = h[2:]
    return h.replace("\\", "/")


def _apply_single_block(content: str, search: str, replace: str) -> str | None:
    if not search:
        return None
    if content.count(search) == 1:
        return content.replace(search, replace, 1)

    orig_lines = content.splitlines()
    search_lines = search.splitlines()
    if not search_lines:
        return None
    norm_search = [ln.rstrip() for ln in search_lines]
    n = len(norm_search)
    matches: list[int] = []
    for idx in range(len(orig_lines) - n + 1):
        if [ln.rstrip() for ln in orig_lines[idx : idx + n]] == norm_search:
            matches.append(idx)
    if len(matches) != 1:
        return None
    start = matches[0]
    rep_lines = replace.splitlines() if replace else []
    updated = orig_lines[:start] + rep_lines + orig_lines[start + n :]
    trailing_nl = "\n" if content.endswith("\n") else ""
    return "\n".join(updated) + trailing_nl


def search_replace_to_unified_diff(text: str, repo_path: str | Path) -> str:
    """Convert SEARCH/REPLACE blocks in ``text`` into a POSIX-LF unified diff."""
    if not has_search_replace(text) or not repo_path:
        return ""
    root = Path(repo_path)
    if not root.is_dir():
        return ""

    by_file: dict[str, list[tuple[str, str]]] = {}
    for header, search, replace in _BLOCK_RE.findall(text):
        rel = _clean_rel_path(header)
        if not rel or ".." in Path(rel).parts:
            continue
        by_file.setdefault(rel, []).append((search, replace))

    diff_chunks: list[str] = []
    for rel, blocks in by_file.items():
        target = root / rel
        if not target.is_file():
            continue
        orig = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        cur = orig
        for search, replace in blocks:
            nxt = _apply_single_block(cur, search, replace)
            if nxt is not None:
                cur = nxt
        if cur == orig:
            continue
        udiff = list(
            difflib.unified_diff(
                orig.splitlines(),
                cur.splitlines(),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                lineterm="",
            )
        )
        if udiff:
            diff_chunks.append(f"diff --git a/{rel} b/{rel}\n" + "\n".join(udiff))

    return ("\n".join(diff_chunks) + "\n") if diff_chunks else ""
