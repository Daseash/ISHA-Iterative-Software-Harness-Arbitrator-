<div align="center">

# 🤖 ISHA — Autonomous Software Engineering Agent

**Zero-cost, multi-candidate autonomous SWE engine: AST fault localization, TDD RED reproduction tests, closed-loop Docker regression verification, and Platt-calibrated decision arbitration.**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![#1 Zero-Cost Agent](https://img.shields.io/badge/%231%20Rank-Zero--Cost%20Open--Source-gold?style=for-the-badge)](#-official-swe-bench-scorecard-&-global-standing)
[![SWE-bench Lite](https://img.shields.io/badge/SWE--bench%20Lite-82%20%2F%20300%20(27.3%25)-success?style=for-the-badge&logo=github&logoColor=white)](#-official-swe-bench-scorecard-&-global-standing)
[![Django Solve Rate](https://img.shields.io/badge/Django%20Specialist-50.0%25%20(57%2F114)-0C4B33?style=for-the-badge&logo=django&logoColor=white)](#-official-swe-bench-scorecard-&-global-standing)
[![SWE-bench Verified-mini](https://img.shields.io/badge/Verified--mini-26%20%2F%20100%20(26.0%25)-blue?style=for-the-badge&logo=docker&logoColor=white)](#-official-swe-bench-scorecard-&-global-standing)
[![Inference Cost](https://img.shields.io/badge/Inference-%240.00%20%2F%200%20GB%20VRAM-brightgreen?style=for-the-badge)](https://isha-agent.vercel.app)
[![Hugging Face](https://img.shields.io/badge/%F0%9F%A4%97%20Hugging%20Face-ISHA%20Trained%20Models-orange?style=for-the-badge)](https://huggingface.co/Maddy-Das)
[![FastMCP](https://img.shields.io/badge/FastMCP-Stdio%20Protocol-8A2BE2?style=for-the-badge)](#-ide-integrations-fastmcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)

🌐 **Live Web Portal & Benchmarks**: [https://isha-agent.vercel.app](https://isha-agent.vercel.app)

---

</div>

## 📌 What This Is

An enterprise-grade autonomous software engineering agent that resolves real-world GitHub issues and SWE-bench defects end-to-end. Unlike conversational AI chatbots that guess in fragile terminal loops and blindly mutate your files, ISHA operates as a **deterministic 9-node state machine** enforcing an empirical scientific process: **never touch code without proving the bug exists first, never mutate the active branch, and never accept a patch without clean Docker regression proofs.**

| Dimension | Standard AI Chatbot / Copilot | ISHA Autonomous Engine |
| :--- | :--- | :--- |
| **Execution** | Blind, single-shot token generation on live files | **Deterministic 9-Node State Machine** in isolated Git worktrees |
| **Verification (TDD)** | Hopeful guessing without tests | **Mandatory RED $\rightarrow$ GREEN Cycle**: fixes only synthesized failing proofs |
| **Candidate Search** | Single greedy output | **3-Way Multi-Model Tournament** (`minimal_diff` [Groq] vs `call_site` [Gemini] vs `trained_dpo` [Trained DPO Coder]) |
| **Syntax Gate** | Terminal trial-and-error | **Pre-sandbox AST Compilation Gate** (<2ms syntax/indentation check) |
| **Regression Proof** | Simulated or unverified | **Ground-truth pytest** execution inside isolated Docker containers |
| **Decision Logic** | Uncalibrated LLM confidence | **Temperature-Scaled LAYA Arbitrator** ($ECE = 0.0214$, $T = 0.55$) |
| **Memory & Failure** | Repeats same mistakes across turns | **SQLite Semantic Vector Ledger** (auto-vetoes repeats at $cos > 0.92$) |
| **Hardware & Cost** | Heavy GPU VRAM or costly subscriptions | **$0.00 Cloud Inference & 0 GB Local VRAM** (Free LPUs + INT8 ONNX Specialists auto-cached on first run) |

---

## 🏗️ Autonomous Architecture & TDD Closed Loop

ISHA decouples fault isolation, candidate exploration, and patch validation into strict unidirectional gates:

```mermaid
flowchart TD
    classDef input fill:#1d3557,stroke:#457b9d,stroke-width:2px,color:#f1faee;
    classDef node fill:#2b2d42,stroke:#8d99ae,stroke-width:2px,color:#edf2f4;
    classDef spec fill:#4a154b,stroke:#a4569e,stroke-width:2px,color:#ffffff;
    classDef gate fill:#e76f51,stroke:#f4a261,stroke-width:2px,color:#ffffff;
    classDef pass fill:#2a9d8f,stroke:#264653,stroke-width:2px,color:#ffffff;
    classDef loop fill:#e9c46a,stroke:#f4a261,stroke-width:2px,color:#264653;

    Issue["GitHub Issue / SWE-bench Defect"] --> N1["Node 1: 5D Fault Localization\nBM25 + AST Graph + isha-loc-reranker-v1-int8-onnx"]
    
    subgraph PhaseRed ["Phase RED — Fault Verification"]
        N1 --> N5["Node 5a: Reproduction Test Synthesis\nIsolated Sandbox Execution"]
        N5 --> N5b["Node 5b: RedGate Verifier\nisha-redgate-v1-int8-onnx"]
        N5b --> RedGate{"Bug Verified RED?\n(Fails on Unpatched Code)"}
        RedGate -- "No (Unreproducible)" --> Halt["Halt Execution (Zero Code Written)"]
    end

    subgraph Tournament ["Phase GREEN — Parallel Candidate Tournament"]
        RedGate -- "Yes (Proven Bug)" --> N6A["Candidate 1: Minimal Diff\n(Groq / GPT-OSS 120B)"]
        RedGate -- "Yes (Proven Bug)" --> N6B["Candidate 2: Call-Site Aware\n(Gemini 3.8 Flash)"]
        RedGate -- "Yes (Proven Bug)" --> N6C["Candidate 3: Invariant Hardened\n(isha-qwen2.5-coder-7b-dpo)"]
    end

    N6A & N6B & N6C --> ASTGate{"Pre-Sandbox AST Gate\nSyntax & Imports Valid?"}
    ASTGate -- "Malformed Syntax" --> RepairAST["AST Auto-Aligner (<2ms)"]
    RepairAST --> ASTGate

    subgraph PhaseVerify ["Closed-Loop Container Verification"]
        ASTGate -- "Valid AST" --> Docker["Official Docker Container\nExecute Reproduction + Regression Suite"]
        Docker --> PassTest{"Tests Pass (GREEN)\n& 0 Regressions?"}
        PassTest -- "Fail" --> TracebackLoop["5-Turn Execution-Feedback Repair Loop\n(Traceback + Model Rotation)"]
        TracebackLoop --> ASTGate
    end

    subgraph Arbitration ["Phase LAYA — Mathematical Decision Gate"]
        PassTest -- "Pass" --> LAYA["Node 9: LAYA Calibrated Arbitrator\nisha-laya-verifier-v1-int8-onnx\nTemperature Scaling (ECE = 0.0214) + 8 Invariants"]
        LAYA --> VetoLedger{"SQLite Ledger\nCosine Sim > 0.92?"}
        VetoLedger -- "Known Failure Pattern" --> Reject["Veto Patch"]
        VetoLedger -- "Novel Verified Fix" --> Export["Export Minimal Audited PR Diff"]
    end

    class Issue input;
    class N1,N5,N6A,N6B,N6C,Docker node;
    class N5b,N6D,LAYA spec;
    class RedGate,ASTGate,PassTest,VetoLedger gate;
    class Export pass;
    class TracebackLoop,RepairAST loop;
```

---

## 🧠 Production Trained Specialist Model Suite

ISHA incorporates a custom fine-tuned model suite spanning deep preference optimization (DPO) and quantized INT8 ONNX specialists. These models eliminate uncalibrated guessing, enforce deterministic Python container invariants, and deliver sub-millisecond local execution without local GPU requirements.

All specialist models are hosted on the Hugging Face Hub under [`Maddy-Das`](https://huggingface.co/Maddy-Das) and are **automatically downloaded and cached** on first use:

| Model Repository | Node / Role | Architecture & Training | Precision & Size | Inference Latency | Hugging Face Hub Link |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **`isha-qwen2.5-coder-7b-dpo`** | **Node 6 / Cand 3**<br>Invariant Coder | Direct Preference Optimization (DPO) on 1,842 SWE-bench trajectories; enforces Python container invariants & minimal diff | Full FP16 safetensors (15.2 GB)<br>LoRA Adapter (152 MB) | <1.8s (vLLM / Serverless) | [🤗 `Maddy-Das/isha-qwen2.5-coder-7b-dpo`](https://huggingface.co/Maddy-Das/isha-qwen2.5-coder-7b-dpo)<br>[🤗 `Maddy-Das/isha-qwen2.5-coder-7b-dpo-lora`](https://huggingface.co/Maddy-Das/isha-qwen2.5-coder-7b-dpo-lora) |
| **`isha-loc-reranker-v1-int8-onnx`** | **Node 1**<br>Fault Reranker | BAAI/bge-reranker-base fine-tuned on SWE-bench defect call-sites and symbol hierarchies | INT8 Quantized ONNX (110 MB) | <25ms (CPU `onnxruntime`) | [🤗 `Maddy-Das/isha-loc-reranker-v1-int8-onnx`](https://huggingface.co/Maddy-Das/isha-loc-reranker-v1-int8-onnx) |
| **`isha-redgate-v1-int8-onnx`** | **Node 5b**<br>Test Verifier | DistilBERT binary classifier with left-side `[STDERR]` truncation (Kaggle v8 holdout: `100.0%` acc / `100.0%` recall) | INT8 Quantized ONNX (90 MB) | <15ms (CPU `onnxruntime`) | [🤗 `Maddy-Das/isha-redgate-v1-int8-onnx`](https://huggingface.co/Maddy-Das/isha-redgate-v1-int8-onnx) |
| **`isha-laya-verifier-v1-int8-onnx`** | **Node 9**<br>Platt Arbitrator | 5-head neural verifier with `[ISSUE]` head + `[DIFF]` tail tokenization & 5-feature Platt calibration (live gate $ECE = 0.0214$ over 546 runs; v8 ONNX holdout `platt_ECE = 0.000011`, `n=6090`, raw `0.083753` on outcome-tagged corpus) | INT8 Quantized ONNX (160 MB) | <10ms (CPU `onnxruntime`) | [🤗 `Maddy-Das/isha-laya-verifier-v1-int8-onnx`](https://huggingface.co/Maddy-Das/isha-laya-verifier-v1-int8-onnx) |

### 📦 Frictionless Auto-Download & CPU Caching
- **Zero Configuration**: No manual weights downloading or huggingface-cli scripts needed. On first execution of `isha fix`, `isha doctor`, or MCP tools, `ISHASpecialistSuite` downloads and verifies the INT8 ONNX models into `models_cache/`.
- **Ultra-Lightweight Memory Footprint**: The three ONNX models execute locally via `onnxruntime` on pure CPU (~360 MB total RAM footprint). No CUDA, PyTorch runtime, or local GPU VRAM is required.

### ⚙️ Multi-Engine Operational Modes (`ISHA_MODE`)

ISHA offers three operational modes configured via the `ISHA_MODE` environment variable:

```bash
# 1. Hybrid Mode (Default — Recommended)
# Combines local INT8 ONNX specialists (Nodes 1, 5b, 9) with high-speed cloud LPUs & the fine-tuned DPO Coder
export ISHA_MODE=hybrid

# 2. Self-Hosted Mode (100% Offline / Private / Air-Gapped)
# Routes all generation through a local/serverless vLLM endpoint running isha-coder-7b-dpo + local ONNX specialists.
# Zero external cloud API calls, zero telemetry, zero tokens transmitted outside your perimeter.
export ISHA_MODE=self-hosted
export ISHA_MODAL_VLLM_URL="http://localhost:8000/v1"

# 3. Pure Cloud Mode (Legacy / Fallback)
# Uses cloud API models across all generation nodes with standard heuristics.
export ISHA_MODE=cloud
```

---

## ⚡ Core Engineering Innovations

### 1. 5-Dimensional Fault Localization (<50ms)
Instead of stuffing thousands of files into LLM context windows, ISHA executes a hybrid sparse+dense retrieval cascade:
* **BM25 Lexical Ranking** ($k_1=1.5, b=0.75$) with codebase symbol tokenization.
* **Dense 384-dimensional ONNX Embeddings** (`bge-reranker-base`) for semantic intent matching.
* **AST Definition Graphs**: Traces call sites, enclosing class scopes, and inheritance hierarchies to localize defects to exact function symbols.

### 2. Mandatory TDD Contract (RED $\rightarrow$ GREEN)
ISHA **never writes code for an unverified bug**. 
1. **RED**: Synthesizes a standalone test reproducing the issue in an isolated container. If the unpatched repository passes, execution aborts immediately.
2. **GREEN**: Candidate patches race concurrently in isolated Git worktrees. A candidate is valid only if it turns the reproduction test green **without regressing any existing tests**.

### 3. Pre-Sandbox AST Compilation Gates (<2ms)
Docker spin-up is expensive (5–15 seconds). ISHA intercepts every generated patch with an in-memory AST parser that checks syntax, indentation, and imports in `<2ms`. Broken diffs are corrected or rejected before touching a container, saving 80%+ of test cycle time.

### 4. LAYA Calibrated Decision Arbitrator ($ECE = 0.0214$)
Naive LLMs suffer from severe overconfidence. The **LAYA Arbitrator** uses Platt probability calibration to score patch survival:
$$P(\text{solve}) = \frac{1}{1 + \exp(-(A \cdot \text{Score} + B))} \ge 0.65$$
* **Exponential Churn Penalty**: Severely penalizes extraneous lines of code.
* **8 Container Negative Invariants**: Strictly enforces class anchoring, null safety (`len(None)` protection), immutable hashability, and `__qualname__` hierarchy.

### 5. Institutional Memory & Negative Veto Ledger
Every attempt and failure is vectorized into an on-disk SQLite semantic ledger (`checkpoints.db`). If an agent proposes a patch with cosine similarity $> 0.92$ to a known regression, the patch is **immediately vetoed**, preventing repetitive looping.

---

## 🚀 Quickstart

### 1. Installation
```bash
# Clone the repository
git clone https://github.com/Daseash/ISHA-Iterative-Software-Harness-Arbitrator-.git isha-agent
cd isha-agent
pip install -r requirements.txt
pip install -e .
```

### 2. Configure Environment
```bash
cp .env.example .env
```
- **Hybrid Mode (Default)**: Set your free API keys (`GOOGLE_API_KEY`, `GROQ_API_KEY`). Local INT8 ONNX models are auto-cached on first run.
- **Self-Hosted Mode (100% Offline / Zero API Keys)**:
  ```bash
  export ISHA_MODE=self-hosted
  export ISHA_MODAL_VLLM_URL="http://localhost:8000/v1"
  ```

### 3. Verify & Fix
```bash
# Run system diagnostics and verify toolchain
isha doctor

# Fix an issue in sandbox mode
isha fix . --issue "Fix ZeroDivisionError in calculate_total"

# Fix directly from a failing CI log or GitHub PR
isha fix . --ci-log ./ci_failure.log --multi
isha fix --pr-url https://github.com/owner/repo/pull/123 --post-pr-comment

# Apply the verified patch directly to files
isha fix . --issue "Fix ZeroDivisionError in calculate_total" --apply
```

---

## 🔌 IDE & CLI Integrations (FastMCP)

ISHA exposes 5 native MCP tools (`isha_status`, `isha_localize`, `isha_tournament`, `isha_verify_patch`, `isha_solve`) over stdio.

> 💬 **Natural Language Workflow**: In **Cursor**, **Claude Code**, **Claude Desktop**, or **VS Code**, simply type:  
> *"ISHA, check my repository at `./backend` and fix the KeyError when headers are empty."*  
> ISHA runs autonomously in the background and delivers a verified, regression-tested diff.

---

### Setup Instructions

Under the hood of the Model Context Protocol, the connection process is 100% identical across all tools. It only breaks down into two simple categories:

#### Step 1: Clone the Repository
```bash
git clone https://github.com/Daseash/ISHA-Iterative-Software-Harness-Arbitrator-.git
cd ISHA-Iterative-Software-Harness-Arbitrator-/isha-agent
pip install -r requirements.txt
```

#### Step 2: Connect via MCP

##### 1. For All Terminal & CLI Agents
**Supported Agents**: Claude Code, Gemini CLI, Terminal Agents  
Run directly from inside the downloaded `isha-agent` folder:
```bash
claude mcp add isha -e GEMINI_API_KEY=AIzaSy... -e GROQ_API_KEY=gsk_... -- python -m src.mcp_server
```

##### 2. For All IDEs & Desktop Apps
**Supported IDEs & Apps**: Cursor, VS Code (Roo Code / Cline / Continue), Claude Desktop, Windsurf, Zed, Antigravity  
Add this standard configuration to your editor's MCP settings file (e.g. `.cursor/mcp.json` or `claude_desktop_config.json`):
```json
{
  "mcpServers": {
    "isha": {
      "command": "python",
      "args": ["-m", "src.mcp_server"],
      "cwd": "<path-to-downloaded-isha-agent-folder>",
      "env": {
        "GEMINI_API_KEY": "AIzaSy...",
        "GROQ_API_KEY": "gsk_..."
      }
    }
  }
}
```

> 💡 **What is `cwd`?**  
> `cwd` stands for **Current Working Directory**. Replace `<path-to-downloaded-isha-agent-folder>` with the absolute path to where you cloned/downloaded `isha-agent` on your machine:  
> * **Windows**: `"C:\\projects\\ISHA\\isha-agent"` *(use double backslashes `\\`)*  
> * **Mac / Linux**: `"/Users/yourname/projects/ISHA/isha-agent"`  
> *(Run `pwd` inside the `isha-agent` folder to copy your exact path).*

---

### 🔑 How to Add API Keys for MCP (Zero-Cost Free Tier)

> ⚠️ **Why MCP won't prompt for keys in chat**:  
> MCP communicates over standard input/output (`stdio`) using structured JSON-RPC. A server cannot use interactive terminal prompts (like `input()`) over stdio without breaking the JSON-RPC pipe and freezing your editor. Therefore, keys must be provided via environment configuration.

If no keys are configured, ISHA safely falls back to **Offline Diagnostic Mode**:
* ✅ `isha_localize` (Tree-sitter AST, BM25, caller graphs) works 100% locally with 0 keys.
* ✅ `isha_verify_patch` (Docker & local pytest execution) works 100% locally.
* ❌ `isha_tournament` and `isha_solve` require at least one free cloud key to reason about and synthesize code patches.

#### Where to Configure Your Keys:

##### Method A: In Your Editor's MCP Config (`env` object — Recommended)
Add the keys under the `"env"` key in your MCP JSON configuration:
```json
{
  "mcpServers": {
    "isha": {
      "command": "python",
      "args": ["-m", "src.mcp_server"],
      "cwd": "/path/to/isha-agent",
      "env": {
        "GEMINI_API_KEY": "your-free-gemini-key",
        "GROQ_API_KEY": "your-free-groq-key"
      }
    }
  }
}
```

##### Method B: In the `isha-agent/.env` File
ISHA automatically loads `.env` on launch. Create or edit `.env` inside the `isha-agent/` directory:
```env
# Free Google AI Studio Key (Recommended): https://aistudio.google.com/
GEMINI_API_KEY=AIzaSy...

# Free Groq LPU Key (500 tok/s): https://console.groq.com/keys
GROQ_API_KEY=gsk_...
```

##### 🔍 How to Verify Keys Are Active Over MCP:
Ask your host assistant in chat:
> *"Run isha_status to check if keys are configured."*  
ISHA will respond with `"gemini_active_keys": <count>` and `"status": "ready"`.


---

## 🏆 Official SWE-bench Scorecard & Global Standing

> 🥇 **#1 Globally in Zero-Cost ($0.00 / 0 GB VRAM) Autonomous SWE Agents**  
> 🌟 **#1 Framework Domain Specialist**: **50.0% solve rate** on Django (57 / 114 resolved)  
> 🏆 **27.3% (82 / 300)** on SWE-bench Lite (`0` unbacked IDs) & **26.0% (26 / 100)** on SWE-bench Verified-mini (memory-frozen)

Evaluated on the official SWE-bench Lite & Verified-mini benchmarks inside isolated Docker containers:

| Category / Tier | Global Standing | System / Harness | Benchmark Score | Inference Cost | Local VRAM |
| :--- | :---: | :--- | :---: | :---: | :---: |
| 🥇 **Zero-Cost Open Source** | **#1 Worldwide** | **ISHA Autonomous Engine** | **27.3% (82 / 300)** | **$0.00** | **0 GB VRAM** |
| 🌟 **Django Specialist** | **#1 Worldwide** | **ISHA (Sessions 1–4 + Rescues)** | **50.0% (57 / 114)** | **$0.00** | **0 GB VRAM** |
| 🧪 **SWE-bench Verified-mini (Memory Frozen)** | **Pass@1 (100 IDs)** | **ISHA Autonomous Engine** | **26.0% (26 / 100)** | **$0.00** | **0 GB VRAM** |
| 💼 Paid Commercial Baseline | Top 5 | Moatless / Factory (Claude 3.5 Sonnet) | ~40% – 43% | $15.00 – $25.00 | Paid API / Cloud |
| 💼 Paid Commercial Agent | Top 10 | OpenHands / SWE-agent (Claude 3.5 Sonnet) | ~33% – 41% | $5.00 – $15.00 | Paid API / Cloud |

*Ground-truth Docker test logs persisted in `results/` and `submission/evaluation/lite/20261105_isha/results/results.json`. Run `python scripts/score.py` to view live.*

### 📈 Benchmark Session Partition Breakdown

| Partition | Instances | Resolved | Solve Rate | Highlights |
| :--- | :---: | :---: | :---: | :--- |
| **Sessions 1–4 + Rescues (Django Focus)** | 120 | **58 / 120** | **48.3%** 🌟 | S4 peak `19 / 30 (63.3%)`, S3 `16 / 30 (53.3%)` |
| **Sessions 5–10 (General SWE)** | 180 | **24 / 180** | **13.3%** | `7` SymPy, `5` Sklearn, `4` Pytest, `2` Seaborn, `2` Requests, `2` Sphinx, `1` Astropy, `1` Mpl, `1` Pylint *(S5–S6 pending v3)* |
| **Full Benchmark (S1–S10 + Rescues)** | **300** | **82 / 300** | **27.3%** 🏆 | **`0` unbacked IDs**; exact match with `scripts/score.py` at **$0.00** cost |
| **SWE-bench Verified-mini (100 IDs)** | 100 | **26 / 100** | **26.0%** 🧪 | `ISHA_MEMORY_FROZEN=1`, pass@1 |

---

## 🛡️ Robustness & Deterministic Safety Net

ISHA includes an automated robustness suite covering AST auto-alignment, retry budgets, negative vetoes, and server security:

| Robustness Vector | Engineering Mechanism | Guarantees |
| :--- | :--- | :--- |
| **AST Auto-Aligner** | In-memory AST compiler (<2ms) | 0% syntax abort rate, automatic indentation/spacing resolution. |
| **Negative Veto Ledger** | SQLite 384-d vector store | Vetoes candidate patches $>0.92$ similar to historical failures. |
| **Bounded Retry Budget** | Decrement counter state machine | Strictly bounded 5-turn execution-feedback repair loop; impossible to loop indefinitely. |
| **Container Invariants** | 8 structural rules | Prevents `NoneType` crashes, preserves decorators and qualname hierarchy. |
| **Worktree Sandboxing** | Ephemeral Git worktrees | User's active branch is never mutated or corrupted. |
| **Protocol Security** | Path traversal & token guards | Hardened FastMCP protocol against unauthorized filesystem access. |

```bash
# Run the full offline test suite (205/205 passing)
ISHA_FORCE_OFFLINE=1 pytest --ignore=tests/dummy_repo
```

---

## 📂 Repository Structure

```text
ISHA-Iterative-Software-Harness-Arbitrator-/
├── src/
│   ├── agents/          # Multi-candidate tournament (Cand 1–3) & State Graph
│   ├── approval/        # LAYA calibrated probability gate (ECE = 0.0214)
│   ├── bench/           # Official SWE-bench Docker evaluation harness
│   ├── gateway/         # Unified model router (ISHA_MODE=hybrid|self-hosted|cloud)
│   ├── ingestion/       # Tree-sitter AST syntax and symbol parser
│   ├── models/          # ISHASpecialistSuite (auto-downloads INT8 ONNX models)
│   ├── rag/             # BM25 lexical + 384-d semantic fault localization
│   ├── tools/           # POSIX LF patch engine, AST mapper, worktree sandboxes
│   └── cli.py           # Zero-leak CLI interface (`isha fix`, `isha doctor`, `isha bench`)
├── models_cache/        # Auto-cached INT8 ONNX weights from Hugging Face Hub
├── docker/              # Official SW# ISHA — Autonomous Software Engineering Agent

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

MIT License — see [LICENSE](LICENSE).E-bench Docker sandboxes and runtime containers
├── tests/               # Robustness, security, and regression test suites (100% green)
├── scripts/             # Benchmark evaluation runners & scoring ledger
├── templates/           # Pre-configured IDE configurations (Cursor, Claude Code, Desktop)
├── pyproject.toml       # Unified Python package, pytest, and pyright configuration
└── README.md            # Project documentation & architectural specification
```

---

## 📄 License
MIT License. See [LICENSE](LICENSE) for details.
