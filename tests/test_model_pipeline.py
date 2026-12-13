import json

import numpy as np
import pytest

from scripts import model_pipeline as pipeline


def test_desktop_contract():
    metrics = pipeline.desktop()
    assert metrics["accuracy"] > 0.95
    assert metrics["max_fpr"] < 0.05


def test_inconsistent_desktop_report():
    report = json.loads((pipeline.ROOT / "artifacts/four-actions/report.json").read_text("utf8"))
    row = report["metrics"]["real_diagnostic"]
    row["confusion"][0][0] -= 1
    row["confusion"][0][1] += 1
    with pytest.raises(ValueError, match="disagrees"):
        pipeline.diagnostic(row, pipeline.POLICY["desktop"])


def test_leakage_and_nonfinite_data():
    data = {}
    for i, group in enumerate(("train", "val")):
        data[group] = np.ones((4, 8))
        data[group + "_ids"] = np.arange(4) + 10 * i
        data[group + "_labels"] = pipeline.train.ACTIONS
    pipeline.validate_split(data)
    data["val"][0, 0] = np.nan
    with pytest.raises(ValueError, match="features"):
        pipeline.validate_split(data)
    data["val_ids"][0] = 0
    with pytest.raises(ValueError, match="leakage"):
        pipeline.validate_split(data)


@pytest.mark.parametrize("score", [np.nan, 0.90, 0.952, 1.01])
def test_regression(score):
    with pytest.raises(ValueError):
        pipeline.check_score(score, 0.958, 0.894)
