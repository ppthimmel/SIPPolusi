"""S11: ``report.json`` (skema stabil) dan ``report.md`` (ringkasan bahasa Indonesia untuk tim)."""
from __future__ import annotations

import json
import math
from pathlib import Path

STATUSES = ("ok", "insufficient_data", "failed", "skipped_locked")
DECISIONS = ("register_candidate", "no_candidate", None)
REQUIRED_KEYS = ("run_id", "status", "failed_step", "railway_base", "block_days", "started_utc", "finished_utc",
                 "code_revision", "image", "dataset_version", "data_range", "snapshot", "backfill", "loso",
                 "pm25_idw", "gates", "decision", "registration", "warnings")
PROMOTE_COMMAND = ("gcloud run jobs execute model-register --region asia-southeast2 "
                   "--update-env-vars PROMOTE=no2:{version}")


def new_report(run_id: str, *, started_utc: str, block_days: dict, code_revision: str | None,
               image: str | None) -> dict:
    return {"run_id": run_id, "status": "failed", "failed_step": None, "railway_base": False,
            "block_days": block_days, "started_utc": started_utc, "finished_utc": None,
            "code_revision": code_revision, "image": image, "dataset_version": None, "data_range": None,
            "snapshot": None, "backfill": None, "loso": None, "pm25_idw": None, "gates": None, "decision": None,
            "registration": None, "warnings": [], "steps": [], "error": None, "insufficient_data": None}


def validate_report(report: dict) -> list[str]:
    """Daftar masalah skema (kosong = valid)."""
    problems = [f"kunci hilang: {k}" for k in REQUIRED_KEYS if k not in report]
    if report.get("status") not in STATUSES:
        problems.append(f"status tidak dikenal: {report.get('status')!r}")
    if report.get("decision") not in DECISIONS:
        problems.append(f"decision tidak dikenal: {report.get('decision')!r}")
    if report.get("status") == "failed" and not report.get("failed_step"):
        problems.append("status failed butuh failed_step")
    try:
        json.dumps(report, default=str)
    except (TypeError, ValueError) as exc:
        problems.append(f"tidak dapat diserialisasi: {exc}")
    return problems


def _num(x, nd: int = 2) -> str:
    return f"{x:.{nd}f}" if isinstance(x, (int, float)) and math.isfinite(x) else "-"


def _metric_row(label: str, metrics: dict | None) -> str:
    m = metrics or {}
    return (f"| {label} | {m.get('n', '-')} | {_num(m.get('rmse'))} | {_num(m.get('mae'))} | {_num(m.get('r2'), 3)} "
            f"| {_num(m.get('bias'))} |")


def render_md(report: dict) -> str:
    r = report
    lines = [f"# Laporan pelatihan terjadwal NO₂ — {r['run_id']}", "",
             f"- Status: **{r['status']}**" + (f" (langkah {r['failed_step']})" if r.get("failed_step") else ""),
             f"- Mulai: {r['started_utc']} · Selesai: {r.get('finished_utc') or '-'}",
             f"- Kode: `{r.get('code_revision') or '-'}` · Image: `{r.get('image') or '-'}`",
             f"- Dataset: `{r.get('dataset_version') or '-'}` · Basis Railway: "
             f"{'ya' if r.get('railway_base') else 'tidak (hanya data GCP)'}",
             f"- Blok (hari): uji {r['block_days']['test']}, validasi {r['block_days']['val']}, "
             f"latih minimal {r['block_days']['min_train']}"]
    if r.get("error"):
        lines += ["", "## Galat", "", f"`{r['error']}`"]
    ins = r.get("insufficient_data")
    if ins:
        lines += ["", "## Data belum cukup", "",
                  f"Rentang label tersedia: {ins['available_from']} s/d {ins['available_to']} "
                  f"({ins['available_days']} hari). Dibutuhkan {ins['required_days']} hari "
                  f"({ins.get('reason', '')}).",
                  f"Perkiraan cukup mulai {ins['estimated_enough_from']}; run terjadwal pertama sesudahnya: "
                  f"{ins['next_scheduled_run']}. Run ini bukan kegagalan; fitur hasil backfill disimpan untuk run "
                  "berikutnya."]
    if r.get("data_range"):
        d = r["data_range"]
        lines += ["", "## Rentang data", "", f"- first_window: {d.get('first_window')}",
                  f"- end_window (eksklusif): {d.get('end_window')}",
                  f"- Jendela eksklusi: {d.get('exclude_windows') or 'tidak ada'}"]
    if r.get("backfill"):
        b = r["backfill"]
        lines += ["", "## Backfill", "", f"- Durasi total: {b.get('seconds')} detik",
                  f"- Durasi per sumber: {b.get('seconds_by_source') or '-'}",
                  f"- Overlap identik: {b.get('overlap_identical') or 'tanpa merge (run tanpa basis)'}"]
    if r.get("snapshot"):
        s = r["snapshot"]
        lines += ["", "## Snapshot", "", f"- Leakage lolos: {s.get('leakage_passed')}",
                  f"- SHA-256 CHECKSUMS: `{s.get('checksums_sha256')}`", f"- Jumlah: {s.get('counts')}"]
    if r.get("loso"):
        lo = r["loso"]
        lines += ["", "## LOSO NO₂ (pooled, baris yang sama)", "",
                  "| Model | n | RMSE | MAE | R² | Bias |", "|---|---|---|---|---|---|",
                  _metric_row("Kandidat XGBoost+IDW, validasi", (lo.get("candidate") or {}).get("val")),
                  _metric_row("IDW p=1 seluruh stasiun, validasi", (lo.get("idw_p1_all") or {}).get("val")),
                  _metric_row("Kandidat XGBoost+IDW, uji", (lo.get("candidate") or {}).get("test")),
                  _metric_row("IDW p=1 seluruh stasiun, uji", (lo.get("idw_p1_all") or {}).get("test")),
                  "", f"Fold dengan label: {lo.get('folds_with_labels')}."]
    if r.get("gates"):
        lines += ["", "## Gerbang kualitas", "", "| Gerbang | Lolos | Nilai | Ambang |", "|---|---|---|---|"]
        for name, g in r["gates"].items():
            lines.append(f"| {name} | {g.get('pass')} | {g.get('value')} | {g.get('threshold')} |")
        lines += ["", f"Keputusan: **{r.get('decision')}**."]
    if r.get("pm25_idw"):
        pm = r["pm25_idw"]
        lines += ["", "## IDW PM2.5 (pemantauan; produksi memakai IDW p=1 seluruh stasiun)", "",
                  "| Model | n | RMSE | MAE | R² | Bias |", "|---|---|---|---|---|---|"]
        for model in ("idw_p1_all", "idw_p2_k8"):
            for split in ("val", "test"):
                lines.append(_metric_row(f"{model}, {split}", (pm.get(model) or {}).get(split)))
        if pm.get("note"):
            lines += ["", f"Catatan: {pm['note']}"]
    reg = r.get("registration")
    if reg:
        lines += ["", "## Registrasi", "", f"- {reg.get('name')} versi {reg.get('version')} dengan alias "
                  f"{reg.get('aliases')} (model_version `{reg.get('model_version')}`)", "",
                  "Promosi adalah keputusan tim; bandingkan dulu dengan versi production saat ini. "
                  "Perintah promosi (jalankan hanya bila tim sepakat):", "",
                  "```", PROMOTE_COMMAND.format(version=reg.get("version")), "```"]
    if r.get("warnings"):
        lines += ["", "## Peringatan", ""] + [f"- {w}" for w in r["warnings"]]
    return "\n".join(lines) + "\n"


def write_report(run_dir: Path, report: dict) -> None:
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    (run_dir / "report.md").write_text(render_md(report), encoding="utf-8")
