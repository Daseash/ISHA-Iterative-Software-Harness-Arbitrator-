# ISHA — Autonomous Software Engineering Agent

*Zero-cost, deterministic autonomous SWE harness: hybrid BM25/AST + ONNX fault localization, mandatory TDD `RED -> GREEN` verification, isolated Docker regression testing, and Platt-calibrated patch arbitration.*

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SWE-bench Lite](https://img.shields.io/badge/SWE--bench%20Lite-27.3%25%20(82%2F300)-2EA043)](#benchmarks)
[![SWE-bench Verified-mini](https://img.shields.io/badge/Verified--mini-26.0%25%20(26%2F100)-2EA043)](#benchmarks)
[![Runtime Footprint](https://img.shields.io/badge/Cost-%240.00%20%7C%20~270%20MB%20CPU%20RAM-blue)](#local-cpu-specialist-models)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Live Portal & Benchmark Explorer:** https://isha-agent.vercel.app

---

## How It Works

Instead of letting a single LLM edit live files in an unbounded loop, ISHA runs a deterministic **4-stage closed loop** inside isolated Git worktrees and Docker containers:

```text
GitHub Issue / CI Failure Log
   │
   ▼
[1. Find]         BM25 + Tree-sitter AST call graph + INT8 ONNX reranker (<50ms)
   │
   ▼
[2. Prove (RED)]  Synthesize reproduction test + deterministic pytest exit-code/stderr check
   │              (halts with zero code edits if bug is unreproducible)
   ▼
[3. Fix (GREEN)]  2-way parallel candidate tournament in isolated Git worktrees
   │              (<2ms AST syntax gate -> Docker pytest -> 5-turn repair loop)
   ▼
[4. Judge (LAYA)] Platt-calibrated INT8 ONNX verifier (ECE = 0.0214) + 8 invariants
                  + SQLite negative veto ledger (blocks repeat failures at cos > 0.92)
```

### Core Engineering Safeguards
- **Mandatory `RED -> GREEN` Contract:** Synthesizes a reproduction test first and verifies deterministically via `pytest` exit codes and `stderr` that it fails for the target defect (not a syntax or import typo). If the unpatched repo passes, execution halts with zero edits.
- **Pre-Sandbox AST Gate (`<2ms`):** Validates Python syntax, indentation, and imports in memory before paying 5–15s Docker startup overhead.
- **2-Way Strategy Tournament:** Races two distinct prompting strategies across free cloud LPUs—`minimal_diff` (Groq / GPT-OSS 120B) and `call_site` (Gemini 3.8 Flash)—with a strictly bounded 5-turn traceback repair loop.
- **Calibrated Arbitration & Memory:** Scores surviving diffs with **LAYA** (`ECE = 0.0214`, exponential churn penalty, and 8 structural invariants) while a local SQLite vector ledger (`checkpoints.db`) vetoes retries with `cosine similarity > 0.92` to prior failures.
- **Branch Isolation:** All edits run inside ephemeral Git worktrees and Docker containers—never mutating your active working branch unless `--apply` is passed.

---

## Local CPU Specialist Models

ISHA intentionally limits local ML to the **two stages where neural ranking and probability calibration beat heuristics**, keeping the rest of the pipeline deterministic. Both INT8 ONNX models auto-download from [`Maddy-Das`](https://huggingface.co/Maddy-Das) into `models_cache/` on first run and execute on pure CPU (~270 MB total RAM, no CUDA or PyTorch required):

| Model | Stage / Role | Base & Details | Size (INT8 ONNX) | CPU Latency |
| --- | --- | --- | :---: | :---: |
| [`Maddy-Das/isha-loc-reranker-v1-int8-onnx`](https://huggingface.co/Maddy-Das/isha-loc-reranker-v1-int8-onnx) | **Find** — Fault Reranker | Fine-tuned `BAAI/bge-reranker-base` ranking `(issue, symbol/call-site)` pairs at `$0` API cost | 110 MB | `<25ms` |
| [`Maddy-Das/isha-laya-verifier-v1-int8-onnx`](https://huggingface.co/Maddy-Das/isha-laya-verifier-v1-int8-onnx) | **Judge** — LAYA Arbitrator | 5-head Platt-calibrated patch verifier (`ECE = 0.0214` across 546 live runs) + 8 structural invariants | 160 MB | `<10ms` |

---

## Benchmarks

Evaluated inside isolated Docker containers on official SWE-bench suites at **$0.00 inference cost** and **0 GB local VRAM**:

| Benchmark / Partition | Resolved | Solve Rate | Notes |
| --- | :---: | :---: | --- |
| **SWE-bench Lite (Full)** | **82 / 300** | **27.3%** | `0` unbacked IDs; exact match with `scripts/score.py` |
| **SWE-bench Verified-mini** | **26 / 100** | **26.0%** | Pass@1, `ISHA_MEMORY_FROZEN=1` |
| Django Subset | 57 / 114 | 50.0% | Strongest framework specialization |
| Sessions 1–4 + Rescues (Django Focus) | 58 / 120 | 48.3% | Peak session: 19 / 30 (63.3%) |
| Sessions 5–10 (General SWE) | 24 / 180 | 13.3% | SymPy, scikit-learn, pytest, seaborn, requests, Sphinx, Astropy, Matplotlib, Pylint |

*Ground-truth Docker test logs are committed in `results/` and `submission/evaluation/lite/20261105_isha/results/results.json` (archived from the v2 evaluation run; run `python scripts/score.py` to inspect per-instance outputs).*

```bash
# Verify committed SWE-bench scores locally
python scripts/score.py

# Run the offline robustness, AST & security test suite (205/205 passing)
ISHA_FORCE_OFFLINE=1 pytest --ignore=tests/dummy_repo
```

---

## Quickstart

### 1. Install
```bash
git clone [https://github.com/Daseash/ISHA-Iterative-Software-Harness-Arbitrator-.git](https://github.com/Daseash/ISHA-Iterative-Software-Harness-Arbitrator-.git) isha-agent
cd isha-agent
pip install -r requirements.txt
pip install -e .
cp .env.example .env
```

### 2. Configure API Keys & Mode (`ISHA_MODE`)
Add your free-tier keys in `.env` (`GEMINI_API_KEY` / `GOOGLE_API_KEY` and `GROQ_API_KEY`):
- **`hybrid` (Default):** Local CPU INT8 ONNX models (`loc-reranker` + `LAYA`) paired with free-tier Groq & Gemini coders.
- **`cloud` (Fallback):** Cloud APIs with pure BM25/AST + heuristic fallbacks (zero local model downloads).

### 3. Run
```bash
# Verify toolchain, Docker, and API keys
isha doctor

# Fix an issue in isolated sandbox mode
isha fix . --issue "Fix ZeroDivisionError in calculate_total"

# Fix from a failing CI log or GitHub PR
isha fix . --ci-log ./ci_failure.log --multi
isha fix --pr-url [https://github.com/owner/repo/pull/123](https://github.com/owner/repo/pull/123) --post-pr-comment

# Apply a verified patch directly to the working tree
isha fix . --issue "Fix ZeroDivisionError in calculate_total" --apply
```

---

## IDE & CLI Integration (FastMCP)

ISHA exposes 5 native MCP tools over `stdio`: `isha_status`, `isha_localize`, `isha_tournament`, `isha_verify_patch`, and `isha_solve`. Without API keys, `isha_localize` and `isha_verify_patch` still run 100% locally.

**Terminal / CLI Agents (Claude Code, Gemini CLI):**
```bash
# Run from inside the cloned isha-agent directory
claude mcp add isha \
  -e GEMINI_API_KEY=your-free-gemini-key \
  -e GROQ_API_KEY=your-free-groq-key \
  -- python -m src.mcp_server
```

**IDEs & Desktop Apps (Cursor, VS Code, Windsurf, Zed, Claude Desktop, Antigravity):**
```json
{
  "mcpServers": {
    "isha": {
      "command": "python",
      "args": ["-m", "src.mcp_server"],
      "cwd": "/absolute/path/to/isha-agent",
      "env": {
        "GEMINI_API_KEY": "your-free-gemini-key",
        "GROQ_API_KEY": "your-free-groq-key"
      }
    }
  }
}
```
Verify in chat by asking: *"Run `isha_status` to check if keys are configured."*

---

## Repository Structure

```text
ISHA-Iterative-Software-Harness-Arbitrator-/
├── src/
│   ├── agents/       # 2-candidate tournament & deterministic state machine
│   ├── approval/     # LAYA Platt-calibrated decision gate (ECE = 0.0214)
│   ├── bench/        # Official SWE-bench Docker evaluation harness
│   ├── gateway/      # Model router (ISHA_MODE=hybrid|cloud)
│   ├── ingestion/    # Tree-sitter AST syntax & symbol parser
│   ├── models/       # Auto-downloading INT8 ONNX loader (loc-reranker + LAYA)
│   ├── rag/          # BM25 lexical + ONNX reranked fault localization
│   ├── tools/        # Patch engine, AST auto-aligner, Git worktrees
│   └── cli.py        # CLI entrypoint (`isha fix`, `isha doctor`, `isha bench`)
├── docker/           # SWE-bench runtime & sandbox containers
├── results/          # Ground-truth Docker evaluation logs
├── scripts/          # Benchmark runners & scoring ledger (`score.py`)
├── tests/            # Offline robustness, security & regression test suite
├── website/          # Live benchmark portal (isha-agent.vercel.app)
└── pyproject.toml    # Package, pytest, and pyright configuration
```

## License

MIT License — see [LICENSE](LICENSE).
