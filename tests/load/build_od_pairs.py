#!/usr/bin/env python3
"""Origin-destination pairs for the load and stress tests (issue #111): the EAI-04 test set with coordinates.

    python3 tests/load/build_od_pairs.py

EDO-02 measures route latency "menggunakan pasangan asal-tujuan pada set pengujian EAI-04". That set is the 250 test
pairs of the route-model comparison (docs/experiments/TI-AI-11/morl-comparison/scenario_od_pairs.json: 200
"trained-range" pairs of 0.5-3 km and 50 "longer-trips"), stored as node ids of graph jakarta-20261005. This writes
tests/load/od_pairs_eai04.json with each node's lon/lat from src/data_worker/dataset_processed/OSM/road_node.csv.gz.
"""
import csv
import gzip
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
PAIRS = ROOT / "docs/experiments/TI-AI-11/morl-comparison/scenario_od_pairs.json"
NODES = ROOT / "src/data_worker/dataset_processed/OSM/road_node.csv.gz"
OUT = pathlib.Path(__file__).with_name("od_pairs_eai04.json")


def main() -> None:
    scenarios = json.loads(PAIRS.read_text())
    need = {p[k] for pairs in scenarios.values() for p in pairs for k in ("start", "end")}
    coords = {}
    with gzip.open(NODES, "rt", newline="") as f:
        for row in csv.DictReader(f):
            if row["graph_version"] == "jakarta-20261005" and int(row["node_id"]) in need:
                coords[int(row["node_id"])] = (round(float(row["lon"]), 7), round(float(row["lat"]), 7))
    missing = need - set(coords)
    if missing:
        raise SystemExit(f"{len(missing)} nodes not in {NODES.name}")
    out = [{"od_id": p["od_id"], "scenario": scenario,
            "origin": {"lon": coords[p["start"]][0], "lat": coords[p["start"]][1]},
            "destination": {"lon": coords[p["end"]][0], "lat": coords[p["end"]][1]}}
           for scenario, pairs in scenarios.items() for p in pairs]
    OUT.write_text(json.dumps({"source": str(PAIRS.relative_to(ROOT)), "graph_version": "jakarta-20261005",
                               "pairs": out}, indent=1) + "\n")
    print(f"written {OUT.relative_to(ROOT)}: {len(out)} pairs")


if __name__ == "__main__":
    main()
