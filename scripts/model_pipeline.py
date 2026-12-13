"""Train an isolated RF candidate and audit the separate desktop model."""

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

from scripts import experiment_manifest as manifest
from scripts import train_classifier as train

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT / "config/model-policy.json").read_text("utf8"))
sys.path.insert(0, str(ROOT / "desktop"))
from action_head import ActionHead


def diagnostic(row, policy):
    cm = np.asarray(row["confusion"])
    if cm.shape != (4, 4) or cm.dtype.kind not in "iu" or (cm < 0).any() or (cm.sum(1) == 0).any():
        raise ValueError("Invalid confusion matrix")
    total = int(cm.sum())
    if total != row["frames"] or total < policy["min_frames"]:
        raise ValueError("Invalid sample count")
    acc = float(cm.trace() / total)
    fpr = (cm.sum(0) - cm.diagonal()) / (total - cm.sum(1))
    if not np.isclose(acc, row["accuracy"]) or not np.allclose(fpr, row["fpr"]):
        raise ValueError("Report disagrees with confusion matrix")
    if acc <= policy["accuracy_above"] or max(fpr) >= policy["max_class_fpr_below"]:
        raise ValueError("Desktop diagnostic regression")
    return {"frames": total, "accuracy": acc, "max_fpr": float(max(fpr))}


def desktop():
    policy = POLICY["desktop"]
    root = ROOT / "artifacts/four-actions"
    model = root / "four_actions.npz"
    raw = (root / "report.json").read_text("utf8")
    if manifest.sha256(model) != policy["weights_sha256"]:
        raise ValueError("Unregistered desktop model")
    if hashlib.sha256(raw.encode()).hexdigest() != policy["report_lf_sha256"]:
        raise ValueError("Unregistered report")
    report = json.loads(raw)
    if report["labels"] != policy["labels"]:
        raise ValueError("Class order changed")
    head = ActionHead(model)
    pose = np.ones((17, 3), dtype=np.float32)
    pose[:, 1] = np.arange(17) * 20
    history = []
    for t in (0.0, 0.1, 0.2):
        head.predict(history, t, pose, 640, 480)
    logits = history[-1][2]
    if logits.shape != (4,) or not np.isfinite(logits).all():
        raise ValueError("Invalid desktop inference")
    return diagnostic(report["metrics"]["real_diagnostic"], policy)


def validate_split(data):
    if np.intersect1d(data["train_ids"], data["val_ids"]).size:
        raise ValueError("Scene leakage")
    for group in ("train", "val"):
        x, y = data[group], data[group + "_labels"]
        if x.shape != (len(y), 8) or len(y) != len(data[group + "_ids"]) or not np.isfinite(x).all():
            raise ValueError("Invalid features")
        if set(y) != set(train.ACTIONS):
            raise ValueError("Missing or unexpected class")


def check_score(score, baseline, rules):
    policy = POLICY["forest"]
    floor = max(policy["min_macro_f1"], baseline - policy["max_baseline_drop"], rules)
    if not np.isfinite(score) or not floor <= score <= 1:
        raise ValueError(f"Macro-F1 {score} below {floor}")


def run(out):
    source = manifest.git_state()
    out.mkdir(parents=True, exist_ok=False)
    audit = desktop()
    model, data, report = (out / n for n in ("candidate.joblib", "scenes.npz", "metrics.json"))
    train.main(["--scenes", "300", "--out", str(model), "--metrics", str(report), "--dataset-out", str(data)])
    with np.load(data, allow_pickle=False) as split:
        validate_split(split)
    results = json.loads(report.read_text("utf8"))
    scores = results["macro_f1"]
    baseline = json.loads((ROOT / "eval/classifier_metrics.json").read_text("utf8"))["macro_f1"]["forest"]
    check_score(scores["forest"], baseline, scores["rules"])
    record = manifest.build_manifest(
        model,
        data,
        report,
        seed=0,
        origin="synthetic",
        model_kind="random-forest",
        config={"scenes": 300, "validation_offset": 10000, "baseline": baseline, "policy": POLICY},
        source=source,
    )
    record["desktop_archived_diagnostic"] = audit
    path = out / "manifest.json"
    path.write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf8")
    manifest.verify(json.loads(path.read_text("utf8")), model, data, report)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as stream:
            stream.write(
                f"### RF · synthetic validation\nMacro-F1 {scores['forest']} · baseline {baseline}\n\n"
                f"### Desktop · archived diagnostic, no new real-data evaluation\n"
                f"Accuracy {audit['accuracy']:.2%} · max FPR {audit['max_fpr']:.2%}\n"
            )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
