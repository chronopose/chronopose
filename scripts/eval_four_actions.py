"""Replay the released online classifier and count missing tracks as missed answers."""
import json
import sys

import numpy as np
from four_action_tracks import ROOT, records, track

sys.path.insert(0, str(ROOT / "desktop"))
from action_head import NAMES, ActionHead


def evaluate():
    out = ROOT / "data/four-actions"
    head = ActionHead(out / "four_actions.npz")
    matrices = {}
    for split, path, intervals, dataset, identity in records():
        if split not in ("real_val", "real_diagnostic"):
            continue
        cm = matrices.setdefault(split, np.zeros((4, 5), dtype=int))
        t, ids, poses, aspect, labels = track(path, intervals, dataset, identity)
        history = []
        last = -1
        for now, tid, p, k in zip(t, ids, poses, labels):
            if tid != last or tid < 0:
                history.clear()
            last = tid
            pred = 4
            if tid >= 0:
                points = p.copy()
                points[:, :2] *= [720*aspect, 720]
                name = head.predict(history, now, points, 720*aspect, 720)
                if name in NAMES:
                    pred = NAMES.index(name)
            if k >= 0:
                cm[k, pred] += 1
    result = {}
    for split, cm in matrices.items():
        tp = cm[:, :4].diagonal()
        result[split] = dict(frames=int(cm.sum()), coverage=float(cm[:, :4].sum()/cm.sum()),
                             accuracy=float(tp.sum()/cm.sum()), recall=(tp/cm.sum(1)).tolist(),
                             fpr=((cm[:, :4].sum(0)-tp)/(cm.sum()-cm.sum(1))).tolist(),
                             confusion=cm.tolist())
    report = json.loads((out/"report.json").read_text())
    report["online_replay"] = result
    (out/"report.json").write_text(json.dumps(report, indent=2))
    print(result)


if __name__ == "__main__":
    evaluate()
