"""Read-only access to the RNA3DB GPU benchmark cache, plus live re-scoring.

The cache holds real predictions produced earlier on Kaggle GPUs by four RNA
structure predictors (two input conditions each) for template-sparse RNA3DB
targets, together with the experimentally solved reference structures. The
Experiment agent replays these artifacts; the Evaluation agent re-scores every
artifact against the reference with the project's own metric code and checks
the result against the number the GPU run reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re
import tempfile
from typing import Any

import numpy as np

from evaluation.metrics import EvaluationError, align_residue_indices, evaluate_structures
from evaluation.structure import parse_rna_backbone

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_PATH = PROJECT_ROOT / "data" / "cache" / "rna3db_demo.json"
SCORING_ATOM = "C3'"
RMSD_TOLERANCE = 0.15  # Å; recomputed vs reported RMSD
IDENTICAL_RMSD = 0.5  # Å; a "prediction" this close to the reference is not a prediction


@lru_cache(maxsize=1)
def load_bundle() -> dict[str, Any]:
    try:
        payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def targets() -> list[dict[str, Any]]:
    return list(load_bundle().get("targets") or [])


def models() -> list[str]:
    return list(load_bundle().get("models") or [])


def records(target_id: str, condition: str | None = None) -> list[dict[str, Any]]:
    order = {name: index for index, name in enumerate(models())}
    rows = [
        item for item in load_bundle().get("records") or []
        if item.get("target_id") == target_id
        and (condition is None or item.get("condition") == condition)
    ]
    return sorted(rows, key=lambda item: order.get(item.get("model"), 99))


def get_target(target_id: str) -> dict[str, Any] | None:
    for item in targets():
        if item.get("target_id", "").casefold() == target_id.casefold():
            return item
    return None


def find_target(text: str, sequence: str | None = None) -> dict[str, Any] | None:
    """Match a message to a cached target by sequence, PDB ID, or 'target N'."""
    all_targets = targets()
    if sequence:
        for item in all_targets:
            if item.get("sequence", "").upper() == sequence.upper():
                return item
    normalized = re.sub(r"[^a-z0-9]+", "", text.casefold())
    for item in all_targets:
        pdb = str(item.get("pdb_id", "")).casefold()
        if pdb and pdb in normalized:
            return item
    match = re.search(r"target(\d+)", normalized)
    if match:
        index = int(match.group(1)) - 1
        if 0 <= index < len(all_targets):
            return all_targets[index]
    return None


def _read(relative: str) -> str:
    path = (PROJECT_ROOT / relative).resolve()
    if PROJECT_ROOT not in path.parents or not path.is_file():
        raise FileNotFoundError(relative)
    return path.read_text(encoding="utf-8")


def native_text(target: dict[str, Any]) -> str:
    """Reference structure restricted to the evaluated RNA chain."""
    return filter_chain(_read(target["native_pdb"]), target["chain"])


def prediction_text(record: dict[str, Any]) -> str:
    return _read(record["predicted_pdb"])


def filter_chain(pdb_text: str, chain_id: str) -> str:
    kept: list[str] = []
    for line in pdb_text.splitlines():
        record = line[:6].strip()
        if record == "ENDMDL":
            break
        if record in {"ATOM", "HETATM"} and len(line) > 21 and line[21].strip() == chain_id:
            kept.append(line)
    kept.append("END")
    return "\n".join(kept) + "\n"


@dataclass
class LiveScore:
    rmsd: float
    gdt_ts: float
    lddt: float
    coverage: float
    matched: int
    tm_score: float | None
    tm_source: str


def score_prediction(
    record: dict[str, Any], target: dict[str, Any], usalign: Path | None = None
) -> LiveScore:
    """Superpose the prediction on the reference (C3') and compute metrics."""
    reference = parse_rna_backbone(native_text(target), chain=target["chain"], atom_name=SCORING_ATOM)
    predicted_pdb = prediction_text(record)
    predicted = parse_rna_backbone(predicted_pdb, atom_name=SCORING_ATOM)
    result = evaluate_structures(predicted, reference)
    tm_score: float | None = None
    tm_source = "reported by GPU run (US-align)"
    if usalign is not None:
        try:
            tm_score = _tm_score(usalign, predicted_pdb, native_text(target))
            tm_source = "recomputed live (US-align)"
        except EvaluationError:
            tm_score = None
    if tm_score is None:
        tm_score = record.get("tm_score")
    return LiveScore(
        rmsd=result.rmsd,
        gdt_ts=result.gdt_ts,
        lddt=result.p_lddt,
        coverage=result.coverage,
        matched=result.matched_atoms,
        tm_score=tm_score,
        tm_source=tm_source,
    )


def _tm_score(executable: Path, predicted_pdb: str, reference_pdb: str) -> float:
    from evaluation.tm_score import calculate_rna_tm_score

    with tempfile.TemporaryDirectory() as directory:
        predicted_path = Path(directory) / "predicted.pdb"
        reference_path = Path(directory) / "reference.pdb"
        predicted_path.write_text(predicted_pdb, encoding="utf-8")
        reference_path.write_text(reference_pdb, encoding="utf-8")
        return calculate_rna_tm_score(executable, predicted_path, reference_path, "C3'")


def usalign_executable(configured: Path) -> Path | None:
    """Return a runnable US-align binary, or None on platforms without one."""
    import os
    import subprocess

    path = configured if configured.is_absolute() else PROJECT_ROOT / configured
    if not path.is_file() or os.name == "nt":
        return None
    try:
        subprocess.run([str(path), "-h"], capture_output=True, timeout=10, check=False)
    except OSError:
        return None
    return path


def superposed_prediction(record: dict[str, Any], target: dict[str, Any]) -> str:
    """Full-atom prediction rigidly moved onto the reference frame for display."""
    reference = parse_rna_backbone(native_text(target), chain=target["chain"], atom_name=SCORING_ATOM)
    predicted_pdb = prediction_text(record)
    predicted = parse_rna_backbone(predicted_pdb, atom_name=SCORING_ATOM)
    pairs = align_residue_indices(predicted.sequence, reference.sequence)
    mobile = predicted.coordinates[[left for left, _ in pairs]]
    fixed = reference.coordinates[[right for _, right in pairs]]
    mobile_center = mobile.mean(axis=0)
    fixed_center = fixed.mean(axis=0)
    covariance = (mobile - mobile_center).T @ (fixed - fixed_center)
    left, _, right_t = np.linalg.svd(covariance)
    if np.linalg.det(right_t.T @ left.T) < 0:
        right_t[-1, :] *= -1
    rotation = right_t.T @ left.T
    lines: list[str] = []
    for line in predicted_pdb.splitlines():
        if line[:6].strip() in {"ATOM", "HETATM"} and len(line) >= 54:
            try:
                xyz = np.array([float(line[30:38]), float(line[38:46]), float(line[46:54])])
            except ValueError:
                continue
            moved = rotation @ (xyz - mobile_center) + fixed_center
            lines.append(f"{line[:30]}{moved[0]:8.3f}{moved[1]:8.3f}{moved[2]:8.3f}{line[54:]}")
        elif line[:6].strip() in {"TER", "END", "ENDMDL"}:
            continue
    lines.append("END")
    return "\n".join(lines) + "\n"


def find_record(target_id: str, model: str, condition: str) -> dict[str, Any] | None:
    for item in records(target_id, condition):
        if item.get("model", "").casefold() == model.casefold():
            return item
    return None
