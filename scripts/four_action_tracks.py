"""Build timestamp-aligned features and four-state labels from source pose tracks."""
import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop.four_pose import features

BASE = ROOT / "data/research/pose-runs/yolo26l-pose-ad33da8a29ea"
ANN = ROOT / "data/kaggle/omnifall-annotations"
OUT = ROOT / "data/four-actions/temporal"
MAPPING = {8: 0, 4: 1, 0: 2, 2: 3, 6: 3}


def records():
    annotations = defaultdict(list)
    for dataset, name in (("GMDCSA24", "GMDCSA24"), ("MCFD", "mcfd"), ("Le2i", "le2i"), ("syn", "of-syn")):
        for r in csv.DictReader((ANN / f"labels/{name}.csv").open()):
            annotations[dataset, r["path"]].append((float(r["start"]), float(r["end"]), int(r["label"])))
    reviewed = {(r["dataset"],r["id"]):r["intervals"] for r in
                json.loads((ROOT/"config/desktop-relabels.json").read_text())["records"]}
    real = BASE / "real-adaptation"
    groups = {}
    for r in json.loads((real/"manifest.json").read_text())["records"]:
        key = r["dataset"], r["id"]
        assert groups.setdefault((r["dataset"],r["group"]),r["split"]) == r["split"]
        assert key not in reviewed or r["split"] == "train"
        yield (
            "real_"+r["split"], real/"poses"/r["cache"], reviewed.get(key, annotations[key]),
            r["dataset"], r["sha256"],
        )
    for split in ("train", "val", "test"):
        for r in csv.DictReader((ANN/f"splits/syn/random/{split}.csv").open()):
            key = r["path"]
            cache = hashlib.sha256(key.encode()).hexdigest()[:24]+".npz"
            yield "syn_"+split, BASE/"omnifall/poses"/cache, annotations["syn", key], "syn", key


def track(path, intervals, dataset, identity):
    with np.load(path) as d:
        assert str(d["pose_model_sha256"]).startswith("ad33da8a29ea")
        assert str(d["path"] if dataset == "syn" else d["video_sha256"]) == identity
        t, ids, p, aspect = d["t"], d["ids"], d["x"], float(d["aspect"])
        y = np.full(len(t), -1)
        if dataset == "URFD":
            y[d["y"] == 2] = 3
        for start, end, label in intervals:
            y[(t >= start) & (t < end)] = MAPPING.get(label, -1)
    return t, ids, p, aspect, y


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    chunks = defaultdict(list)
    for split, path, intervals, dataset, identity in records():
        t, ids, p, aspect, y = track(path, intervals, dataset, identity)
        if not len(t) or not np.any(y >= 0):
            continue
        x, visible = features(p, ids, t, aspect)
        keep = visible & (y >= 0)
        if keep.any():
            chunks[split].append((x[keep].astype(np.float16),y[keep]))
    for split, parts in chunks.items():
        x, y = map(np.concatenate, zip(*parts))
        np.savez(OUT/f"{split}.npz", x=x, y=y)


if __name__ == "__main__":
    main()
