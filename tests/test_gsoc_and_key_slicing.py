"""Unit tests for disjoint key slicing and Top-5 GSoC PR draft generation."""
from __future__ import annotations

import json
from pathlib import Path

from scripts.run_gsoc_pr_drafts import render_pr_draft
from scripts.slice_keys import slice_list


def test_slice_list_disjoint_halves():
    gem = [f"gem-{i}" for i in range(20)]
    s0 = slice_list(gem, slot=0, slots=2)
    s1 = slice_list(gem, slot=1, slots=2)
    assert len(s0) == 10
    assert len(s1) == 10
    assert set(s0) & set(s1) == set()

    groq = [f"gsk-{i}" for i in range(4)]
    g0 = slice_list(groq, slot=0, slots=2)
    g1 = slice_list(groq, slot=1, slots=2)
    assert len(g0) == 2
    assert len(g1) == 2
    assert set(g0) & set(g1) == set()


def test_render_pr_draft_contains_disclosure_and_diff():
    entry = {
        "slug": "astropy__21068",
        "repo": "astropy/astropy",
        "issue": 21068,
        "policy": "Astropy AI policy",
    }
    md = render_pr_draft(entry, "Use UTF-8 for HTML", "diff --git a/x.py b/x.py\n+utf-8\n", True, "5 passed")
    assert "Closes https://github.com/astropy/astropy/issues/21068" in md
    assert "ISHA autonomous software engineering harness" in md
    assert "`PASS`" in md
    assert "```diff" in md


def test_gsoc_top5_issues_json_valid():
    data = json.loads(Path("data/gsoc_top5_issues.json").read_text(encoding="utf-8"))
    assert len(data) == 5
    assert all({"slug", "repo", "issue", "policy", "test_hint"} <= set(row) for row in data)
