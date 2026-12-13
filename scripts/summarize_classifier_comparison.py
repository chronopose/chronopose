from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "eval" / "classifier_comparison_data"
OUTPUT = ROOT / "eval" / "classifier_comparison.json"

MODEL_FILES = {
    "rules": "rules.csv",
    "random_forest": "random_forest.csv",
    "gru": "gru.csv",
}

EXPECTED_TOTAL = 160
EXPECTED_LABELS = {"Fall": 79, "ADL": 81}


def load_rows(filename: str) -> list[dict[str, str]]:
    path = DATA_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Missing evaluation file: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    if len(rows) != EXPECTED_TOTAL:
        raise ValueError(
            f"{filename}: expected {EXPECTED_TOTAL} rows, got {len(rows)}"
        )

    seen: set[str] = set()
    for number, row in enumerate(rows, start=2):
        if row.get("Error", "").strip():
            raise ValueError(f"{filename}:{number}: processing error: {row['Error']}")

        label = row.get("Label", "")
        if label not in EXPECTED_LABELS:
            raise ValueError(f"{filename}:{number}: unexpected label {label!r}")

        result = row.get("ConfirmedFall", "")
        if result not in {"0", "1"}:
            raise ValueError(
                f"{filename}:{number}: invalid ConfirmedFall value {result!r}"
            )

        video = row.get("Video", "").replace("\\", "/").strip()
        if video.startswith("./"):
            video = video[2:]

        if not re.fullmatch(r"Subject \d+/(ADL|Fall)/\d+\.mp4", video):
            raise ValueError(f"{filename}:{number}: invalid video path {video!r}")

        path_label = video.split("/")[-2]
        if path_label != label:
            raise ValueError(
                f"{filename}:{number}: label {label!r} does not match {video!r}"
            )

        if video in seen:
            raise ValueError(f"{filename}:{number}: duplicate video {video}")

        seen.add(video)
        row["Video"] = video

    labels = Counter(row["Label"] for row in rows)
    if dict(labels) != EXPECTED_LABELS:
        raise ValueError(
            f"{filename}: expected labels {EXPECTED_LABELS}, got {dict(labels)}"
        )

    return rows


def calculate_metrics(rows: list[dict[str, str]]) -> dict[str, Any]:
    tp = sum(
        row["Label"] == "Fall" and row["ConfirmedFall"] == "1"
        for row in rows
    )
    fn = sum(
        row["Label"] == "Fall" and row["ConfirmedFall"] == "0"
        for row in rows
    )
    fp = sum(
        row["Label"] == "ADL" and row["ConfirmedFall"] == "1"
        for row in rows
    )
    tn = sum(
        row["Label"] == "ADL" and row["ConfirmedFall"] == "0"
        for row in rows
    )

    recall = tp / (tp + fn) if tp + fn else 0.0
    precision = tp / (tp + fp) if tp + fp else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0.0
    )
    accuracy = (tp + tn) / len(rows)
    false_alarm_rate = fp / (fp + tn) if fp + tn else 0.0

    return {
        "videos_evaluated": len(rows),
        "processing_errors": 0,
        "TP": tp,
        "FN": fn,
        "FP": fp,
        "TN": tn,
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "F1": round(f1, 4),
        "accuracy": round(accuracy, 4),
        "false_alarm_rate": round(false_alarm_rate, 4),
    }


def main() -> int:
    datasets = {
        model: load_rows(filename)
        for model, filename in MODEL_FILES.items()
    }

    reference = {
        (row["Video"], row["Label"])
        for row in datasets["rules"]
    }

    for model, rows in datasets.items():
        current = {(row["Video"], row["Label"]) for row in rows}
        if current != reference:
            raise ValueError(f"{model}: video set or labels differ from Rules")

    results = {
        model: calculate_metrics(rows)
        for model, rows in datasets.items()
    }

    report = {
        "task": "SCRUM-62",
        "dataset": "GMDC-SA24",
        "evaluation_type": "video-level binary fall event detection",
        "total_videos": EXPECTED_TOTAL,
        "class_counts": EXPECTED_LABELS,
        "video_sets_identical": True,
        "models": results,
        "training_data": {
            "rules": "hand-crafted rules; no learned checkpoint",
            "random_forest": "synthetic training scenes",
            "gru": "synthetic training sequences",
        },
        "methodology": {
            "pose_estimator": "YOLO26n-pose",
            "target_sampling_fps": 15,
            "imu_used": False,
            "positive_video_definition": (
                "At least one confirmed fall alert in the video"
            ),
            "metrics_unit": "one decision per video",
        },
        "scope": {
            "evaluated": ["Rules", "Random Forest", "GRU"],
            "not_evaluated": ["ST-GCN"],
            "note": (
                "ST-GCN was excluded from the agreed experiment scope; "
                "no result is claimed for this model."
            ),
        },
        "limitations": [
            "RF and GRU were trained on synthetic data.",
            "GMDC-SA24 was used for external video-level evaluation.",
            "Video-level metrics do not represent frame-level accuracy.",
            "GRU evaluation reproduces the Pipeline temporal settings "
            "with a separate sequence inference path.",
        ],
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print("========== CLASSIFIER COMPARISON ==========")
    print("Dataset:", report["dataset"])
    print("Videos:", EXPECTED_TOTAL)
    print("Identical video sets: YES")
    for model, metrics in results.items():
        print(
            f"{model}: TP={metrics['TP']} FN={metrics['FN']} "
            f"FP={metrics['FP']} TN={metrics['TN']} "
            f"Recall={metrics['recall']} "
            f"Precision={metrics['precision']} "
            f"F1={metrics['F1']} "
            f"Accuracy={metrics['accuracy']}"
        )

    print("Report:", OUTPUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
