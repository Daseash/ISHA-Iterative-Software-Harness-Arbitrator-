"use client";

import React from "react";
import { TikTikColorList } from "../components/v1/skiper24";
import type { Project } from "../components/v1/skiper24";
import { Navbar_001 } from "../components/v1/skiper13";

// All audited benchmark and framework ecosystem suites
export const statsProjects: Project[] = [
  {
    id: "swebench-s4",
    name: "SWE-bench Lite S4 Peak",
    description: "18 / 30 official resolutions in Session 4 (65 / 300 full Lite-300, 0 unbacked).",
    badge: "Official Docker Ladder",
    bgColor: "#38bdf8", // Sky blue matching skiper24 screenshot
    image: "/images/stats/swebench.svg",
    date: "60.0% Peak",
    metric: "18 / 30 S4 • 65 / 300 Total",
    auditProof: "python scripts/score.py (results/ & submission/.../results.json)",
  },
  {
    id: "verified-mini",
    name: "SWE-bench Verified-mini",
    description: "13 / 75 Docker-verified (Shards 0–2, ISHA_MEMORY_FROZEN=1, pass@1; Shard 3 running).",
    badge: "Memory-Frozen Pass@1",
    bgColor: "#0284c7",
    image: "/images/stats/swebench.svg",
    date: "17.3% (13/75)",
    metric: "13 / 75 Verified-mini • $0.00",
    auditProof: "results/verified-mini-012/harness_report.json & verified-quarantined-012/harness_report.json",
  },
  {
    id: "django-suite",
    name: "Django Web Framework",
    description: "44 verified Docker resolutions across Django ORM & migrations.",
    badge: "ORM & Query Compilers",
    bgColor: "#059669", // Rich Emerald Green
    image: "/images/stats/django.svg",
    date: "44 Resolved",
    metric: "38.6% Solve Rate (44/114)",
    auditProof: "python scripts/score.py (scans results/ & submission/)",
  },
  {
    id: "sympy-algebra",
    name: "SymPy Symbolic Algebra",
    description: "6 symbolic calculus, branch cut, and factorization fixes verified.",
    badge: "Calculus & Branches",
    bgColor: "#d97706", // Amber Orange
    image: "/images/stats/sympy.svg",
    date: "6 Resolved",
    metric: "SymPy 13471, 13647, 14774, 22714, 24152, 24213",
    auditProof: "results/lite300-s8/harness_report.json & s9/harness_report.json",
  },
  {
    id: "pytest-tools",
    name: "Pytest Test Framework",
    description: "3 AST assertion rewriting and fixture introspection fixes verified.",
    badge: "AST Assertion Rewriting",
    bgColor: "#2563eb", // Royal Developer Blue
    image: "/images/stats/pytest.svg",
    date: "3 Resolved",
    metric: "Pytest 5227, 7373, 11143",
    auditProof: "results/golden/pytest-dev__pytest-11143/report.json",
  },
  {
    id: "golden7-suite",
    name: "Golden-7 Safety Net",
    description: "Mandatory locked 7-repo regression net passing in ~18s.",
    badge: "100% CI Locked Net",
    bgColor: "#7c3aed", // Deep Security Violet
    image: "/images/stats/golden7.svg",
    date: "7 / 7 PASS",
    metric: "100% Deterministic Pass",
    auditProof: "python scripts/verify_golden.py",
  },
  {
    id: "laya-engine",
    name: "LAYA Decision Arbitrator",
    description: "Probabilistic calibrated arbitrator with 0% false approvals.",
    badge: "Calibrated Arbitrator",
    bgColor: "#db2777", // Rose Pink
    image: "/images/stats/laya.svg",
    date: "ECE = 0.0214",
    metric: "Zero False Approvals",
    auditProof: "data/laya_combiner.json & src/review/calibration.py",
  },
  {
    id: "ast-hygiene",
    name: "AST Invariant Hygiene Engine",
    description: "8 empirical container invariants eliminating host syntax aborts.",
    badge: "Static AST Gates",
    bgColor: "#0d9488", // Dark Teal
    image: "/images/stats/ast.svg",
    date: "100% AST Pass",
    metric: "227 / 227 Schema-Clean Rows",
    auditProof: "python scripts/lint_all_preds.py & src/bench/gates.py",
  },
  {
    id: "pareto-cost",
    name: "Pareto Cost Frontier",
    description: "Zero-cost rotating key pool across Groq, Gemini, OpenRouter & Cerebras.",
    badge: "Economic Efficiency",
    bgColor: "#ca8a04", // Frontier Golden Ochre
    image: "/images/stats/cost.svg",
    date: "$0.00 / Task",
    metric: "Infinite ROI vs Devin $35",
    auditProof: "scripts/cost_report.py & src/key_pools.py",
  },
  {
    id: "tournament-race",
    name: "Parallel Tournament & TDD",
    description: "3 strategy worktrees with closed-loop pytest repair rounds.",
    badge: "Multi-Candidate Racing",
    bgColor: "#4f46e5", // Tournament Indigo
    image: "/images/stats/tournament.svg",
    date: "3 Worktrees",
    metric: "Closed Loop TDD Repair",
    auditProof: "src/agents/dispatch.py & src/agents/candidates.py",
  },
  {
    id: "robustness-safety",
    name: "Robustness & Deterministic Safety Net",
    description: "205 automated offline pytest tests: AST alignment, memory vetoes, retry budgets, and server security.",
    badge: "205 / 205 Pytest Verified",
    bgColor: "#15803d", // Deep Emerald Green
    image: "/images/stats/pytest.svg",
    date: "100% Pass",
    metric: "Zero Test Failures",
    auditProof: "ISHA_FORCE_OFFLINE=1 pytest --ignore=tests/dummy_repo",
  },
  {
    id: "memory-ledger",
    name: "Institutional Memory Ledger",
    description: "SQLite WAL store with dense semantic cosine similarity veto.",
    badge: "Persistent Experience Veto",
    bgColor: "#be123c", // Ruby Crimson
    image: "/images/stats/memory.svg",
    date: "546 Outcomes",
    metric: "Cos > 0.92 Repeat Veto",
    auditProof: "isha-agent/src/memory/store.py & tests/test_veto.py",
  },
];

export const StatsPage: React.FC = () => {
  return (
    <main className="relative w-full h-screen overflow-hidden select-none">
      {/* Floating Home Navbar Anchored to Top-Right as requested */}
      <Navbar_001 position="right" />

      {/* Skiper24 TikTikColorList Archive Scroll Experience */}
      <TikTikColorList
        projects={statsProjects}
        showPreview={true}
        previewSize="lg"
        enableSound={true}
        infiniteScroll={true}
        scrollThreshold={45}
      />
    </main>
  );
};

export default StatsPage;
