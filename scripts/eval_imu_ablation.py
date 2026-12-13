"""Reproducible synthetic ablation for SCRUM-63 (video + IMU failures).

Run from the repository root:
    .venv/Scripts/python.exe scripts/eval_imu_ablation.py

The report is written to eval/imu_ablation.json. This is a deterministic
synthetic integration experiment, not a physical-device validation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

# Make the repository root importable when this file is run by path.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.bus import InMemoryBus  # noqa: E402
from src.iot.receiver import ImuReceiver  # noqa: E402
from src.iot.simulator import samples  # noqa: E402
from src.pipeline import Pipeline  # noqa: E402
from src.storage import Store  # noqa: E402
from src.vision.synthetic import demo_scene  # noqa: E402

T0 = 1_800_000_000.0
FALL_AT = 6.0
DURATION_S = 14.0
FPS = 15


class FailOnceImu:
    """Raise on the first impact query, then delegate to a working receiver."""

    def __init__(self, receiver: ImuReceiver) -> None:
        self.receiver = receiver
        self.calls = 0

    def impact(self, device: str, t_start: float, t_end: float) -> Optional[bool]:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("simulated transient IMU failure")
        return self.receiver.impact(device, t_start, t_end)


class BrokenImu:
    """Always raise on impact queries to simulate a persistent source failure."""

    def __init__(self) -> None:
        self.calls = 0

    def impact(self, device: str, t_start: float, t_end: float) -> Optional[bool]:
        self.calls += 1
        raise RuntimeError("simulated persistent IMU failure")


def _base_result(name: str, description: str) -> dict[str, Any]:
    return {
        "scenario": name,
        "description": description,
        "alerts": 0,
        "detected": False,
        "imu_confirmed": None,
        "latency_s": None,
        "imu_errors": 0,
        "stored_events": 0,
    }


def run_video_scenario(mode: str) -> dict[str, Any]:
    descriptions = {
        "imu_available": "Работающий IMU передаёт синтетические показания.",
        "imu_no_data": "IMU-приёмник доступен, но телеметрия в окно не поступает.",
        "imu_transient_failure": "Первый запрос IMU завершается ошибкой, следующие успешны.",
        "imu_persistent_failure": "Каждый запрос IMU завершается ошибкой; видео должно продолжать работу.",
    }
    if mode not in descriptions:
        raise ValueError(f"Unknown scenario: {mode}")

    bus = InMemoryBus()
    receiver = ImuReceiver(bus, clock=lambda: T0 + 30.0)
    imu: Any = receiver

    if mode == "imu_available":
        for sample in samples("imu_001", t0=T0, duration=DURATION_S, fall_at=FALL_AT + 0.3):
            bus.publish("cps/imu/imu_001/telemetry", sample.model_dump())
    elif mode == "imu_transient_failure":
        for sample in samples("imu_001", t0=T0, duration=DURATION_S, fall_at=FALL_AT + 0.3):
            receiver.add(sample)
        imu = FailOnceImu(receiver)
    elif mode == "imu_persistent_failure":
        imu = BrokenImu()

    alerts: list[dict[str, Any]] = []
    bus.subscribe("cps/alerts", lambda _topic, payload: alerts.append(payload))
    store = Store("sqlite:///:memory:")
    pipeline = Pipeline(
        bus=bus,
        store=store,
        imu=imu,
        devices={"imu_001": "cam_01"},
    )

    for observation in demo_scene(t0=T0, fall_at=FALL_AT).frames(DURATION_S, fps=FPS):
        pipeline.on_observation(observation)

    status = pipeline.processing_status()
    stored = store.list()
    result = _base_result(mode, descriptions[mode])
    result.update(
        {
            "alerts": len(alerts),
            "detected": bool(alerts),
            "imu_confirmed": alerts[0].get("imu_confirmed") if alerts else None,
            "latency_s": round(float(alerts[0]["t"]) - (T0 + FALL_AT), 4) if alerts else None,
            "imu_errors": int(status["errors"].get("imu", 0)),
            "stored_events": len(stored),
        }
    )
    if isinstance(imu, (FailOnceImu, BrokenImu)):
        result["imu_queries"] = imu.calls
    result["passed"] = bool(
        result["detected"]
        and result["alerts"] == 1
        and result["stored_events"] == 1
        and (
            (mode == "imu_available" and result["imu_confirmed"] is True and result["imu_errors"] == 0)
            or (mode == "imu_no_data" and result["imu_confirmed"] is None and result["imu_errors"] == 0)
            or (mode == "imu_transient_failure" and result["imu_confirmed"] is True and result["imu_errors"] == 1)
            or (mode == "imu_persistent_failure" and result["imu_confirmed"] is None and result["imu_errors"] > 0)
        )
    )
    return result


def run_offline_recovery() -> dict[str, Any]:
    first = next(samples("imu_001", t0=T0, duration=DURATION_S, fall_at=FALL_AT))
    now = [first.t_server]
    receiver = ImuReceiver(clock=lambda: now[0])
    receiver.add(first)
    online_initial = receiver.online("imu_001")

    now[0] = first.t_server + 2.1
    online_after_timeout = receiver.online("imu_001")

    recovered = first.model_copy(
        update={
            "sequence": first.sequence + 1,
            "t_server": now[0] + 0.1,
            "t_phone": first.t_phone + 0.1,
        }
    )
    now[0] = recovered.t_server
    receiver.add(recovered)
    online_after_recovery = receiver.online("imu_001")

    passed = online_initial and not online_after_timeout and online_after_recovery
    return {
        "scenario": "telemetry_offline_and_recovery",
        "description": "После 2.1 с без телеметрии статус offline; после нового образца статус online.",
        "offline_after_s": 2.1,
        "online_initial": online_initial,
        "online_after_timeout": online_after_timeout,
        "online_after_recovery": online_after_recovery,
        "passed": bool(passed),
    }


def main() -> int:
    scenarios = [
        run_video_scenario("imu_available"),
        run_video_scenario("imu_no_data"),
        run_video_scenario("imu_transient_failure"),
        run_video_scenario("imu_persistent_failure"),
        run_offline_recovery(),
    ]
    output = {
        "task": "SCRUM-63",
        "experiment": "IMU contribution and source failure",
        "data_domain": "synthetic",
        "video": {
            "duration_s": DURATION_S,
            "fps": FPS,
            "fall_start_s": FALL_AT,
            "note": "Synthetic integration test; not a physical phone/ESP32 failure test.",
        },
        "scenarios": scenarios,
        "summary": {
            "scenarios_total": len(scenarios),
            "scenarios_passed": sum(bool(item["passed"]) for item in scenarios),
            "all_passed": all(bool(item["passed"]) for item in scenarios),
            "imu_enabled_latency_s": next(
                (item["latency_s"] for item in scenarios if item["scenario"] == "imu_available"), None
            ),
            "video_only_latency_s": next(
                (item["latency_s"] for item in scenarios if item["scenario"] == "imu_no_data"), None
            ),
        },
    }

    repo_root = Path(__file__).resolve().parents[1]
    output_path = repo_root / "eval" / "imu_ablation.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("========== SCRUM-63 IMU ABLATION ==========")
    for item in scenarios:
        label = item["scenario"]
        if "latency_s" in item:
            print(
                f"{label}: passed={item['passed']} alerts={item['alerts']} "
                f"imu_confirmed={item['imu_confirmed']} latency_s={item['latency_s']} "
                f"imu_errors={item['imu_errors']} stored_events={item['stored_events']}"
            )
        else:
            print(
                f"{label}: passed={item['passed']} online_initial={item['online_initial']} "
                f"offline={not item['online_after_timeout']} recovered={item['online_after_recovery']}"
            )
    print(
        f"SUMMARY: {output['summary']['scenarios_passed']}/"
        f"{output['summary']['scenarios_total']} scenarios passed"
    )
    print(f"Report: {output_path}")
    print("NOTE: Synthetic experiment only; physical sensor validation remains separate.")
    return 0 if output["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
