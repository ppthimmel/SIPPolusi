"""S9: gerbang kualitas kandidat NO2 (G1-G4).

Test RMSE sengaja bukan gerbang: test tidak dipakai untuk memilih (protokol model-comparison). Test hanya dilaporkan,
dengan peringatan bila kandidat tidak mengalahkan IDW p=1 seluruh stasiun pada test.
"""
from __future__ import annotations

import math

G2_RMSE_RATIO = 0.90        # EAI-01: RMSE >= 10 % lebih rendah dari baseline, pada validasi
G3_MIN_FOLDS = 12
G3_MIN_TEST_ROWS = 1000


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def evaluate_gates(*, leakage_passed: bool, loso: dict, package_valid: bool | None = None) -> dict:
    """``loso`` = isi ``summary.json``. ``package_valid`` None = G4 belum dievaluasi (belum ada paket)."""
    cand_val = loso["candidate"]["val"].get("rmse")
    idw_val = loso["idw_p1_all"]["val"].get("rmse")
    ratio = cand_val / idw_val if _finite(cand_val) and _finite(idw_val) and idw_val > 0 else None
    folds = loso["folds"].get("with_labels", 0)
    test_n = loso["candidate"]["test"].get("n", 0) or 0
    gates = {
        "G1": {"pass": bool(leakage_passed), "value": bool(leakage_passed), "threshold": True},
        "G2": {"pass": ratio is not None and ratio <= G2_RMSE_RATIO, "value": ratio, "threshold": G2_RMSE_RATIO,
               "candidate_val_rmse": cand_val, "idw_p1_all_val_rmse": idw_val},
        "G3": {"pass": folds >= G3_MIN_FOLDS and test_n >= G3_MIN_TEST_ROWS,
               "value": {"folds_with_labels": folds, "test_rows": test_n},
               "threshold": {"folds_with_labels": G3_MIN_FOLDS, "test_rows": G3_MIN_TEST_ROWS}},
        "G4": {"pass": package_valid, "value": package_valid, "threshold": True},
    }
    return gates


def decide(gates: dict) -> str:
    """``register_candidate`` bila G1-G3 lolos dan G4 tidak gagal; selain itu ``no_candidate`` (bukan kegagalan)."""
    ok = all(gates[g]["pass"] for g in ("G1", "G2", "G3")) and gates["G4"]["pass"] is not False
    return "register_candidate" if ok else "no_candidate"


def test_warnings(loso: dict) -> list[str]:
    cand, idw = loso["candidate"]["test"].get("rmse"), loso["idw_p1_all"]["test"].get("rmse")
    if _finite(cand) and _finite(idw) and cand >= idw:
        return [f"PERINGATAN: RMSE test kandidat ({cand:.2f}) tidak lebih baik dari IDW p=1 seluruh stasiun "
                f"({idw:.2f}). Test bukan gerbang, tetapi jangan promosikan tanpa menyelidikinya."]
    return []
