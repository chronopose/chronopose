"""Choose causal logit smoothing using validation clips and score the fixed setting."""
import json
import sys

import numpy as np
from four_action_tracks import ROOT, features, records, track

sys.path.insert(0, str(ROOT / "desktop"))
from action_head import ActionHead


def collect(splits, head):
    clips = {s: [] for s in splits}
    for split, path, intervals, dataset, identity in records():
        if split not in clips:
            continue
        t, ids, p, aspect, labels = track(path, intervals, dataset, identity)
        if not len(t) or not np.any(labels >= 0):
            continue
        x, visible = features(p, ids, t, aspect)
        logits = head.logits(x)
        reset = np.r_[True, (np.diff(ids) != 0) | (np.diff(t) > .25) | ~visible[:-1]]
        clips[split].append((logits, reset, t, labels, visible))
    return clips


def score(clips, decay):
    cm = np.zeros((4,4), int)
    for logits, reset, t, labels, visible in clips:
        smoothed = logits.copy()
        for i in np.flatnonzero(~reset):
            smoothed[i] = ActionHead.smooth(smoothed[i-1], logits[i], t[i]-t[i-1], decay)
        keep = visible & (labels >= 0)
        cm += np.bincount(4*labels[keep] + smoothed[keep].argmax(1), minlength=16).reshape(4,4)
    tp = cm.diagonal()
    return dict(frames=int(cm.sum()), accuracy=float(tp.sum()/cm.sum()), recall=(tp/cm.sum(1)).tolist(),
                fpr=((cm.sum(0)-tp)/(cm.sum()-cm.sum(1))).tolist(), confusion=cm.tolist())


def main():
    out = ROOT/"data/four-actions"
    model = out/"four_actions.npz"
    head = ActionHead(model)
    validation = collect(["real_val", "syn_val"], head)
    best = -float("inf")
    for decay in [0., .1, .2, .35, .5, .75, 1.]:
        real, syn = [score(v, decay) for v in validation.values()]
        quality = sum(w*(m["accuracy"]-max(0.,max(m["fpr"])-.045))
                      for w,m in zip((1.,.25),(real,syn)))
        if quality > best:
            best, chosen = quality, decay
            result = dict(real_val=real, syn_val=syn)
    with np.load(model) as f:
        layers = {k:f[k] for k in f.files}
    layers["decay"] = chosen
    np.savez(model, **layers)
    for split, clips in collect(["real_diagnostic", "syn_test"], head).items():
        result[split] = score(clips, chosen)
    report = json.loads((out/"report.json").read_text())
    report.pop("online_replay", None)
    report.update(decay_seconds=chosen, metrics=result)
    (out/"report.json").write_text(json.dumps(report, indent=2))
    print(chosen, result, flush=True)


if __name__ == "__main__":
    main()
