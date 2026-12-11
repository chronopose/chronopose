"""Four-class online classifier for one tracked person's COCO keypoints."""
from pathlib import Path

import numpy as np
from four_pose import features

NAMES = ("стоит", "сидит", "идёт", "лежит")


class ActionHead:
    def __init__(self, path=None):
        with np.load(path or Path(__file__).with_name("four_actions.npz")) as data:
            self.decay = float(data["decay"]) if "decay" in data else 0.
            self.layers = [(data[f"w{i}"], data[f"b{i}"]) for i in range(3)]

    def predict(self, history, now, points, width, height):
        norm = np.asarray(points, dtype=np.float32).copy()
        norm[:, :2] /= [width, height]
        if norm[5:7, 2].max() < .3 or norm[11:13, 2].max() < .3:
            history.clear()
            return "не видно"
        if history and not 0 < now - history[-1][0] <= .25:
            history.clear()
        history.append((now, norm))
        while len(history) > 1 and history[0][0] < now - 1.75:
            history.pop(0)
        times = [entry[0] for entry in history]
        poses = [entry[1] for entry in history]
        x, _ = features(poses, np.zeros(len(times)), times, width/height, last_only=True)
        logits = self.logits(x)[0]
        if len(history) > 1:
            logits = self.smooth(history[-2][2], logits, now-times[-2], self.decay)
        history[-1] = (now, norm, logits)
        return NAMES[int(logits.argmax())]

    @staticmethod
    def smooth(previous, current, dt, decay):
        if decay <= 0:
            return current
        weight = np.exp(-dt/decay)
        return previous*weight + current*(1-weight)

    def logits(self, x):
        for w, b in self.layers[:-1]:
            x = np.maximum(x @ w + b, 0)
        w, b = self.layers[-1]
        return x @ w + b
