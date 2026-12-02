"""CLI pelatihan terjadwal NO2: ``python -m spatial_model.pipeline <run|config|gates>``. Lihat spatial_model/README.md."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config_gen, gates as gates_mod
from .run import Options, run_training_job


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m spatial_model.pipeline", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    r = commands.add_parser("run", help="satu run S0-S12 (sampai alias candidate; tidak pernah production)")
    r.add_argument("--run-id")
    r.add_argument("--dry-run", action="store_true", help="S0-S9 dan S11; tanpa unggah, registrasi, atau state.json")
    r.add_argument("--no-register", action="store_true", help="seperti --dry-run, tetapi state.json diperbarui")
    r.add_argument("--skip-backfill", action="store_true", help="pakai basis tanpa backfill (uji; butuh basis)")
    r.add_argument("--work-dir", help="folder sementara (mis. subfolder gcsfuse) untuk berkas besar")
    r.add_argument("--root", default="/bucket/training", help="akar training/ (bucket seed terpasang)")
    r.add_argument("--mlflow-root", default="/mlflow-bucket", help="bucket MLflow terpasang")
    r.add_argument("--test-days", type=int, default=config_gen.DEFAULT_TEST_DAYS)
    r.add_argument("--val-days", type=int, default=config_gen.DEFAULT_VAL_DAYS)
    r.add_argument("--min-train-days", type=int, default=config_gen.DEFAULT_MIN_TRAIN_DAYS)
    r.add_argument("--force-register-for-test", action="store_true",
                   help="lewati gerbang; hanya diterima bila MLFLOW_TRACKING_URI mengarah ke localhost")
    c = commands.add_parser("config", help="S5 saja: bangkitkan config.toml dari templat (uji)")
    c.add_argument("--template", default=str(config_gen.TEMPLATE))
    c.add_argument("--end", required=True, help="end_window eksklusif, mis. 2026-12-20T00:00Z")
    c.add_argument("--first", help="first_window; bawaan: first_window templat (dengan basis Railway)")
    c.add_argument("--out", required=True)
    c.add_argument("--run-id", default="manual")
    c.add_argument("--test-days", type=int, default=config_gen.DEFAULT_TEST_DAYS)
    c.add_argument("--val-days", type=int, default=config_gen.DEFAULT_VAL_DAYS)
    c.add_argument("--min-train-days", type=int, default=config_gen.DEFAULT_MIN_TRAIN_DAYS)
    g = commands.add_parser("gates", help="S9 saja: gerbang dari keluaran S7 (uji)")
    g.add_argument("--loso", required=True, help="folder loso/ berisi summary.json")
    g.add_argument("--idw", help="folder berisi {val,test}_predictions.parquet IDW (bawaan: dari summary.json)")
    g.add_argument("--leakage-passed", choices=("true", "false"), default="true")
    return parser


def _config(a) -> int:
    template, _ = config_gen.load_template(a.template)
    first = a.first or template["scope"]["first_window"]
    scope = config_gen.Scope(config_gen._utc(first), config_gen._utc(a.end), railway_base=True,
                             template_excludes=[(config_gen._utc(x), config_gen._utc(y))
                                                for x, y in template["scope"].get("exclude_windows", [])])
    try:
        text, info = config_gen.generate_config(a.template, run_id=a.run_id, scope=scope, gap_windows=[],
                                                test_days=a.test_days, val_days=a.val_days,
                                                min_train_days=a.min_train_days)
    except config_gen.InsufficientData as exc:
        print(json.dumps({"status": "insufficient_data", **exc.info}, indent=2))
        return 0
    Path(a.out).write_text(text, encoding="utf-8")
    print(json.dumps(info, indent=2))
    return 0


def _gates(a) -> int:
    summary = json.loads((Path(a.loso) / "summary.json").read_text(encoding="utf-8"))
    if a.idw:
        import pandas as pd

        from spatial_model.evaluation.metrics import compute_metrics

        summary["idw_p1_all"] = {s: compute_metrics(*(lambda t: (t.observed, t.predicted))(
            pd.read_parquet(Path(a.idw) / f"{s}_predictions.parquet"))) for s in ("val", "test")}
    values = gates_mod.evaluate_gates(leakage_passed=a.leakage_passed == "true", loso=summary)
    print(json.dumps({"gates": values, "decision": gates_mod.decide(values),
                      "warnings": gates_mod.test_warnings(summary)}, indent=2, default=str))
    return 0


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "config":
        return _config(args)
    if args.command == "gates":
        return _gates(args)
    from log_config import configure_logging

    configure_logging(service="model-training")
    opts = Options(root=args.root, run_id=args.run_id, dry_run=args.dry_run, no_register=args.no_register,
                   skip_backfill=args.skip_backfill, work_dir=args.work_dir, mlflow_root=args.mlflow_root,
                   test_days=args.test_days, val_days=args.val_days, min_train_days=args.min_train_days,
                   force_register_for_test=args.force_register_for_test)
    report, code = run_training_job(opts)
    print(json.dumps({"run_id": report["run_id"], "status": report["status"], "decision": report["decision"],
                      "failed_step": report["failed_step"]}))
    return code


if __name__ == "__main__":
    sys.exit(main())
