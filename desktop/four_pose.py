"""Causal COCO joint, bone and displacement features shared by training and inference."""
import numpy as np

LAGS = np.array([0, .1, .2, .4, .7, 1., 1.5])
BONES = np.array([(5, 6), (11, 12), (5, 11), (6, 12), (11, 13), (12, 14),
                  (13, 15), (14, 16), (5, 7), (6, 8), (7, 9), (8, 10)])


def features(poses, ids, times, aspect, last_only=False):
    poses = np.asarray(poses, dtype=np.float32)
    times = np.asarray(times, dtype=np.float64)
    xy = poses[:, :, :2] * np.array([aspect, 1], np.float32)
    ok = poses[:, :, 2] >= .3
    visible = (ids >= 0) & ok[:, 5:7].any(1) & ok[:, 11:13].any(1)

    def center(pair):
        valid = ok[:, pair, None]
        return (xy[:, pair] * valid).sum(1) / valid.sum(1).clip(1)

    hip = center([11, 12])
    torso = center([5, 6]) - hip
    scale = np.linalg.norm(torso, axis=1).clip(.025)
    rel = ((xy - hip[:, None]) / scale[:, None, None]).clip(-5, 5) * ok[:, :, None]
    a, b = BONES.T
    bones = xy[:, a] - xy[:, b]
    length = np.linalg.norm(bones, axis=2)
    unit = bones / length[:, :, None].clip(.01) * (ok[:, a] & ok[:, b])[:, :, None]
    base = np.column_stack((rel.reshape(len(xy), -1), unit.reshape(len(xy), -1),
                            poses[:, :, 2], hip, scale, torso / scale[:, None]))
    rows = np.arange(len(times))
    reset = np.r_[True, (np.diff(ids) != 0) | (np.diff(times) > .25) | ~visible[:-1]]
    starts = np.maximum.accumulate(np.where(reset, rows, 0))
    if last_only:
        rows = rows[-1:]
    targets = times[rows, None] - LAGS
    right = np.searchsorted(times, targets).clip(0, len(times)-1)
    left = (right-1).clip(0)
    idx = np.where(targets-times[left] < times[right]-targets, left, right)
    idx = np.maximum(idx, starts[rows, None])
    elapsed = (times[rows, None] - times[idx]).clip(.1)
    velocity = (xy[rows, None] - xy[idx]) / (elapsed * scale[rows, None])[:, :, None, None]
    velocity *= (ok[rows, None] & ok[idx])[:, :, :, None]
    values = np.concatenate([base[idx[:, [0, 3, 5]]].reshape(len(rows), -1),
                             base[idx].mean(1), velocity[:, 1:].clip(-8, 8).reshape(len(rows), -1)], axis=1)
    return values.astype(np.float32), visible[rows]
