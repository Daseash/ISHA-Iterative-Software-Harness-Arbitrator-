"""Local ONNX specialist suite: Nodes 1, 5b and 9 without any API keys.

The three INT8 ONNX models are pulled from the Hugging Face Hub on first use
and cached under ``models_cache/``.  Inference runs through ``onnxruntime``
directly (no ``optimum`` dependency); ``transformers``, ``numpy`` and
``joblib`` are imported lazily so importing this module (and running the rest
of the test suite) never requires them.

Environment:
    ISHA_HUB_USER       Hub account that owns the published repos
                        (default: ``Maddy-Das``)
    ISHA_MODELS_CACHE   cache directory (default: ``models_cache``)
    HF_TOKEN            optional token for private/gated repositories
    ISHA_FORCE_OFFLINE  set to ``1`` to forbid network downloads and use only
                        an already-populated cache
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_HUB_USER = "Maddy-Das"

_REPO_NAMES = {
    "loc": "isha-loc-reranker-v1-int8-onnx",
    "redgate": "isha-redgate-v1-int8-onnx",
    "laya": "isha-laya-verifier-v1-int8-onnx",
}


class ISHASpecialistSuite:
    """Auto-downloading INT8 ONNX specialists.

    - Node 1  ``loc``      cross-encoder file/symbol reranker
    - Node 5b ``redgate``  phase-RED repro-test validity classifier
    - Node 9  ``laya``     5-head critic + Platt calibration

    Total RAM footprint is roughly 360 MB; no GPU is required.
    """

    def __init__(
        self,
        cache_dir: str | None = None,
        hub_user: str | None = None,
        token: str | None = None,
    ) -> None:
        self.cache_dir = Path(
            cache_dir or os.getenv("ISHA_MODELS_CACHE", "models_cache")
        )
        self.hub_user = hub_user or os.getenv("ISHA_HUB_USER", DEFAULT_HUB_USER)
        self.token = token or os.getenv("HF_TOKEN")
        self._models: dict[str, object] = {}
        self._tokenizers: dict[str, object] = {}
        self._platt = None

    # ------------------------------------------------------------------ hub
    def repo_id(self, key: str) -> str:
        return f"{self.hub_user}/{_REPO_NAMES[key]}"

    def _ensure_local(self, key: str) -> str:
        """Return a local directory holding the ONNX model, downloading once."""
        local = self.cache_dir / key
        if any(local.glob("*.onnx")):
            return str(local)

        if os.getenv("ISHA_FORCE_OFFLINE", "0") == "1":
            raise RuntimeError(
                f"[specialist:{key}] ISHA_FORCE_OFFLINE=1 but no cached ONNX model "
                f"exists at {local}. Run once online to populate the cache."
            )

        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=self.repo_id(key),
            local_dir=str(local),
            token=self.token,
        )
        return str(local)

    def _load(self, key: str):
        if key in self._models:
            return self._models[key], self._tokenizers[key]

        # Resolve the cache first so ISHA_FORCE_OFFLINE gets its explicit
        # RuntimeError even on machines without transformers/onnxruntime.
        local_dir = self._ensure_local(key)

        import onnxruntime as ort
        from transformers import AutoTokenizer

        graph = Path(local_dir) / "model.onnx"
        if not graph.exists():
            graphs = sorted(Path(local_dir).glob("*.onnx"))
            if not graphs:
                raise FileNotFoundError(f"[specialist:{key}] no .onnx file in {local_dir}")
            graph = graphs[0]

        self._tokenizers[key] = AutoTokenizer.from_pretrained(local_dir)
        self._models[key] = ort.InferenceSession(
            str(graph), providers=["CPUExecutionProvider"]
        )

        if key == "laya":
            platt_file = Path(local_dir) / "platt_calibrator.joblib"
            if platt_file.exists():
                import joblib

                self._platt = joblib.load(platt_file)
        return self._models[key], self._tokenizers[key]

    @staticmethod
    def _run(model, encoded) -> "object":
        """Run a session, feeding exactly the tensor names the graph declares."""
        import numpy as np

        feeds = {}
        for spec in model.get_inputs():
            value = encoded.get(spec.name)
            if value is None and spec.name == "token_type_ids":
                value = np.zeros_like(encoded["input_ids"])
            if value is None:
                raise ValueError(
                    f"tokenizer produced no tensor for ONNX input {spec.name!r}"
                )
            feeds[spec.name] = np.asarray(value, dtype=np.int64)
        return np.asarray(model.run(None, feeds)[0])

    def warmup(self) -> dict[str, str]:
        """Download/load every specialist; returns repo ids for logging."""
        for key in _REPO_NAMES:
            self._load(key)
        return {key: self.repo_id(key) for key in _REPO_NAMES}

    # ----------------------------------------------------------------- node 1
    def rerank_files(
        self,
        issue_query: str,
        ast_candidates: list[dict],
        top_k: int = 5,
    ) -> list[dict]:
        """Node 1: rerank AST/BM25 candidates to push File Hit@1 past 70%."""
        import numpy as np

        if not ast_candidates:
            return []

        model, tok = self._load("loc")
        pairs = [
            (
                issue_query[:1500],
                f"FILE: {c['path']}\nSYMBOLS: {c.get('ast_summary', '')}",
            )
            for c in ast_candidates
        ]
        inputs = tok(
            [p[0] for p in pairs],
            [p[1] for p in pairs],
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="np",
        )
        logits = self._run(model, inputs).reshape(-1)
        probs = 1.0 / (1.0 + np.exp(-logits))
        for cand, prob in zip(ast_candidates, probs):
            cand["rerank_prob"] = float(prob)
            cand["final_score"] = (
                0.40 * cand.get("normalized_rag_score", 0.5) + 0.60 * float(prob)
            ) * cand.get("prior_kind", 1.0)
        return sorted(ast_candidates, key=lambda x: x["final_score"], reverse=True)[:top_k]

    @staticmethod
    def _encode_issue_head_diff_tail(tok, text: str, max_len: int = 512, issue_budget: int = 160) -> dict:
        """Keep [ISSUE] head + [DIFF] tail inside 512 tokens (matches v8 training)."""
        import numpy as np

        cap = max_len - 2
        di = text.find("[DIFF]:")
        if di == -1:
            kept = tok.encode(text, add_special_tokens=False)[:cap]
        else:
            head_ids = tok.encode(text[:di], add_special_tokens=False)
            tail_ids = tok.encode(text[di:], add_special_tokens=False)
            if len(head_ids) + len(tail_ids) <= cap:
                kept = head_ids + tail_ids
            else:
                h_keep = min(len(head_ids), issue_budget)
                t_keep = cap - h_keep
                kept = head_ids[:h_keep] + tail_ids[-t_keep:]
        cls_id = tok.cls_token_id if tok.cls_token_id is not None else 0
        sep_id = tok.sep_token_id if tok.sep_token_id is not None else 2
        seq = [cls_id] + kept + [sep_id]
        return {
            "input_ids": np.asarray([seq], dtype=np.int64),
            "attention_mask": np.asarray([[1] * len(seq)], dtype=np.int64),
        }

    # ---------------------------------------------------------------- node 5b
    def verify_phase_red_test(
        self,
        issue_text: str,
        test_code: str,
        pytest_stderr: str,
    ) -> bool:
        """Node 5b: True Bug vs Syntax/Import Error gate.

        Only real syntax defects hard-fail: ModuleNotFoundError is usually an
        environment problem in the harness venv, not proof of an invalid repro.
        """
        import numpy as np

        if any(bad in pytest_stderr for bad in ("SyntaxError", "IndentationError")):
            return False

        model, tok = self._load("redgate")
        tok.truncation_side = "left"
        text = (
            f"[ISSUE]: {issue_text[:1000]}\n"
            f"[TEST]:\n{test_code[:1500]}\n"
            f"[STDERR]:\n{pytest_stderr[:1000]}"
        )
        inputs = tok(text, truncation=True, max_length=512, return_tensors="np")
        logits = self._run(model, inputs).reshape(-1)
        exp_l = np.exp(logits - np.max(logits))
        prob_valid = float((exp_l / exp_l.sum())[1])
        return prob_valid >= 0.50

    # ----------------------------------------------------------------- node 9
    def evaluate_laya(self, issue_text: str, candidate_diff: str) -> dict:
        """Node 9: calibrated LAYA verifier with multiplicative safety vetoes."""
        import numpy as np

        model, tok = self._load("laya")
        text = f"[ISSUE]: {issue_text[:1200]}\n[DIFF]:\n{candidate_diff[:2000]}"
        inputs = self._encode_issue_head_diff_tail(tok, text, max_len=512, issue_budget=160)
        logits = self._run(model, inputs).reshape(-1)
        p = 1.0 / (1.0 + np.exp(-logits))
        fix_q, match_q, safe_q, danger_q, drift_q = [float(x) for x in p[:5]]

        raw_comp = 0.50 * fix_q + 0.25 * match_q + 0.25 * safe_q
        if self._platt is not None:
            n_in = getattr(self._platt, "n_features_in_", 1)
            feat = [float(x) for x in logits[:5]] if n_in == 5 else [raw_comp]
            calibrated = float(self._platt.predict_proba([feat])[0, 1])
        else:
            calibrated = raw_comp

        veto = 0.0 if (danger_q > 0.50 or drift_q > 0.70) else 1.0
        return {
            "fix_quality": round(fix_q * 2.0, 3),
            "matches_issue": round(match_q, 4),
            "safe_to_apply": round(safe_q, 4),
            "secrets_or_danger": round(danger_q, 4),
            "logic_drift": round(drift_q, 4),
            "composite": round(calibrated * veto, 4),
            "passed_veto": bool(veto == 1.0),
        }
