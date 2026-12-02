"""S5: konfigurasi snapshot otomatis ``ds-auto-YYYYMMDD`` dari templat ``configs/ds-v0.4.0.toml``.

Aturan label, grup, split stasiun, fitur, dan evaluasi disalin apa adanya dari templat (teks templat tidak diubah
selain kunci di bawah). Yang berubah hanya ``version``, ``scope.first_window``/``end_window``/``readings_until``/
``exclude_windows`` dan ``blocks``. Hasil diparse ulang dan diperiksa sebelum dikembalikan.
"""
from __future__ import annotations

import datetime as dt
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .gaps import HISTORY_HOURS, Window, merge_windows

TEMPLATE = Path(__file__).resolve().parents[1] / "configs" / "ds-v0.4.0.toml"
DEFAULT_TEST_DAYS, DEFAULT_VAL_DAYS, DEFAULT_MIN_TRAIN_DAYS = 14, 7, 14
#: Garis akhir run: 3 hari di belakang hari run, memberi ruang keterlambatan GEOS-CF ``ana`` (sampai 72 jam).
END_MARGIN_DAYS = 3
MIN_BLOCK_LABEL_HOURS = 72
FMT = "%Y-%m-%dT%H:%M:%SZ"


class InsufficientData(Exception):
    """Rentang label belum cukup untuk tiga blok. Bukan kegagalan: run selesai dengan status insufficient_data."""

    def __init__(self, info: dict):
        super().__init__(info["reason"])
        self.info = info


@dataclass(frozen=True)
class Scope:
    first_window: pd.Timestamp
    end_window: pd.Timestamp  # eksklusif
    railway_base: bool
    template_excludes: list[Window] = field(default_factory=list)

    @property
    def readings_until(self) -> pd.Timestamp:
        return self.end_window + pd.Timedelta(hours=1)


def _utc(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def fmt(ts) -> str:
    return _utc(ts).strftime(FMT)


def load_template(path: Path | str = TEMPLATE) -> tuple[dict, str]:
    raw = Path(path).read_text(encoding="utf-8")
    return tomllib.loads(raw), raw


def plan_scope(template: dict, *, run_time, first_obs, last_obs, railway_base: bool) -> Scope:
    """``first_window`` dan ``end_window`` dari ground truth yang ada (dipakai juga untuk rentang backfill).

    Tanpa basis Railway, label pertama butuh riwayat L = 24 jam: ``ceil_hour(observasi paling awal) + 24 jam``
    (data GCP mulai 15 Nov 06:30, sehingga 16 Nov 07:00). ``end_window`` = ``floor_day(run_time) - 3 hari``, tidak
    melebihi jam terakhir ground truth.
    """
    scope = template["scope"]
    if railway_base:
        first = _utc(scope["first_window"])
    else:
        first = _utc(first_obs).ceil("h") + pd.Timedelta(hours=HISTORY_HOURS)
    end = min(_utc(run_time).floor("D") - pd.Timedelta(days=END_MARGIN_DAYS), _utc(last_obs).floor("h"))
    windows = [(_utc(a), _utc(b)) for a, b in scope.get("exclude_windows", [])]
    kept = [(a, b) for a, b in windows if a < end and b > first] if railway_base else []
    return Scope(first, end, railway_base, kept)


def blocks_for(scope: Scope, test_days: int, val_days: int, min_train_days: int) -> dict[str, Window]:
    gap = pd.Timedelta(hours=HISTORY_HOURS)
    test = (scope.end_window - pd.Timedelta(days=test_days), scope.end_window)
    val = (test[0] - gap - pd.Timedelta(days=val_days), test[0] - gap)
    train = (scope.first_window, val[0] - gap)
    return {"train": train, "val": val, "test": test}


def _free_hours(block: Window, excludes: list[Window]) -> float:
    hours = (block[1] - block[0]) / pd.Timedelta(hours=1)
    for a, b in merge_windows(excludes):
        lo, hi = max(a, block[0]), min(b, block[1])
        if hi > lo:
            hours -= (hi - lo) / pd.Timedelta(hours=1)
    return hours


def next_monthly_run(after: pd.Timestamp) -> pd.Timestamp:
    """Run terjadwal berikutnya (tanggal 2 pukul 19:40 UTC tanggal 1; cron ``40 19 1 * *``) pada atau setelah ``after``."""
    year, month = after.year, after.month
    while True:
        candidate = pd.Timestamp(year=year, month=month, day=1, hour=19, minute=40, tz="UTC")
        if candidate >= after:
            return candidate
        month += 1
        if month == 13:
            year, month = year + 1, 1


def check_sufficient(scope: Scope, excludes: list[Window], test_days: int, val_days: int, min_train_days: int,
                     run_time=None) -> dict[str, Window]:
    """Blok yang valid, atau ``InsufficientData`` dengan rentang tersedia/dibutuhkan dan perkiraan tanggal cukup."""
    need_days = test_days + val_days + min_train_days + 2  # dua jeda 24 jam
    have = scope.end_window - scope.first_window
    ready_end = scope.first_window + pd.Timedelta(days=need_days)
    info = {"available_from": fmt(scope.first_window), "available_to": fmt(scope.end_window),
            "available_days": round(have / pd.Timedelta(days=1), 2), "required_days": need_days,
            "estimated_enough_from": fmt(ready_end + pd.Timedelta(days=END_MARGIN_DAYS)),
            "next_scheduled_run": fmt(next_monthly_run(ready_end + pd.Timedelta(days=END_MARGIN_DAYS)))}
    if have < pd.Timedelta(days=need_days):
        raise InsufficientData(info | {"reason": f"rentang label {info['available_days']} hari, dibutuhkan "
                                                 f"{need_days} hari"})
    blocks = blocks_for(scope, test_days, val_days, min_train_days)
    for name, block in blocks.items():
        nominal = (block[1] - block[0]) / pd.Timedelta(hours=1)
        need = min(MIN_BLOCK_LABEL_HOURS, nominal)
        free = _free_hours(block, excludes)
        if free < need:
            raise InsufficientData(info | {"reason": f"blok {name} hanya punya {free:.0f} jam label di luar jendela "
                                                     f"eksklusi (minimal {need:.0f})", "block": name})
    return blocks


def _toml_windows(windows: list[Window]) -> str:
    return "[" + ", ".join(f'["{fmt(a)}", "{fmt(b)}"]' for a, b in windows) + "]"


def _sub(text: str, pattern: str, replacement: str) -> str:
    out, n = re.subn(pattern, lambda _m: replacement, text, count=1, flags=re.MULTILINE)
    if n != 1:
        raise ValueError(f"Templat tidak memuat baris {pattern!r} dalam bentuk satu baris")
    return out


def render_config(template_raw: str, *, run_id: str, scope: Scope, excludes: list[Window],
                  blocks: dict[str, Window]) -> str:
    version = f"ds-auto-{scope.end_window:%Y%m%d}"
    text = template_raw
    text = _sub(text, r'^version = .*$', f'version = "{version}"')
    text = _sub(text, r'^first_window = .*$', f'first_window = "{fmt(scope.first_window)}"')
    text = _sub(text, r'^end_window = .*$', f'end_window = "{fmt(scope.end_window)}"        # exclusive')
    text = _sub(text, r'^readings_until = .*$', f'readings_until = "{fmt(scope.readings_until)}"')
    text = _sub(text, r'^exclude_windows = .*$', f'exclude_windows = {_toml_windows(excludes)}')
    for name, (a, b) in blocks.items():
        text = _sub(text, rf'^{name} = \[.*$', f'{name} = ["{fmt(a)}", "{fmt(b)}"]')
    header = (f"# Dibangkitkan otomatis oleh spatial_model.pipeline dari ds-v0.4.0.toml pada {run_id}; jangan diedit.\n"
              "# Snapshot ds-auto-* bukan pengganti snapshot resmi ds-vX untuk laporan penelitian.\n"
              "# Komentar di bawah berasal dari templat ds-v0.4.0 dan menjelaskan aturannya, bukan data run ini.\n")
    return header + text


def generate_config(template_path: Path | str, *, run_id: str, scope: Scope, gap_windows: list[Window],
                    test_days: int = DEFAULT_TEST_DAYS, val_days: int = DEFAULT_VAL_DAYS,
                    min_train_days: int = DEFAULT_MIN_TRAIN_DAYS) -> tuple[str, dict]:
    """(teks TOML, info) atau ``InsufficientData``. Teks diparse ulang dan dibandingkan dengan templat."""
    template, raw = load_template(template_path)
    excludes = merge_windows([*scope.template_excludes, *gap_windows])
    blocks = check_sufficient(scope, excludes, test_days, val_days, min_train_days)
    text = render_config(raw, run_id=run_id, scope=scope, excludes=excludes, blocks=blocks)
    parsed = tomllib.loads(text)
    _verify(template, parsed, scope, excludes, blocks)
    info = {"dataset_version": parsed["version"], "first_window": fmt(scope.first_window),
            "end_window": fmt(scope.end_window), "exclude_windows": [[fmt(a), fmt(b)] for a, b in excludes],
            "blocks": {k: [fmt(a), fmt(b)] for k, (a, b) in blocks.items()},
            "block_days": {"test": test_days, "val": val_days, "min_train": min_train_days}}
    return text, info


def _verify(template: dict, parsed: dict, scope: Scope, excludes: list[Window], blocks: dict[str, Window]) -> None:
    """Hanya kunci yang disengaja yang boleh berbeda dari templat."""
    changed = {"version", "scope", "blocks"}
    for key in set(template) | set(parsed):
        if key not in changed and template.get(key) != parsed.get(key):
            raise ValueError(f"Konfigurasi bangkitan menyimpang dari templat pada [{key}]")
    for key in set(template["scope"]) | set(parsed["scope"]):
        if key in ("first_window", "end_window", "readings_until", "exclude_windows"):
            continue
        if template["scope"].get(key) != parsed["scope"].get(key):
            raise ValueError(f"Konfigurasi bangkitan menyimpang dari templat pada scope.{key}")
    if template["blocks"].get("min_gap_hours") != parsed["blocks"].get("min_gap_hours"):
        raise ValueError("min_gap_hours berubah")
    if _utc(parsed["scope"]["end_window"]) != scope.end_window or parsed["blocks"]["test"][1] != fmt(scope.end_window):
        raise ValueError("end_window tidak konsisten")


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)
