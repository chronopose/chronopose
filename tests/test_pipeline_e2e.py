"""Сквозной прогон MVP без железа: синтетическая камера + синтетический телефон-IMU → оповещение."""
from src.bus import InMemoryBus
from src.iot.receiver import ImuReceiver
from src.iot.simulator import samples
from src.pipeline import Pipeline
from src.storage import Store
from src.vision.synthetic import demo_scene

T0 = 1_800_000_000.0
FALL_AT = 6.0


def run(with_imu: bool):
    bus = InMemoryBus()
    imu = ImuReceiver(bus, clock=lambda: T0 + 30)
    got = []
    bus.subscribe("cps/alerts", lambda topic, p: got.append(p))
    store = Store("sqlite:///:memory:")
    pipe = Pipeline(bus=bus, store=store, imu=imu, devices={"imu_001": "cam_01"})
    if with_imu:
        for s in samples("imu_001", t0=T0, duration=14, fall_at=FALL_AT + 0.3):
            bus.publish("cps/imu/imu_001/telemetry", s.model_dump())
    for obs in demo_scene(t0=T0, fall_at=FALL_AT).frames(14, fps=15):
        pipe.on_observation(obs)
    return got, store, pipe


def test_fall_with_imu_alerts_once_within_kpi():
    got, store, pipe = run(with_imu=True)
    assert len(got) == 1, got                       # одно оповещение, второй человек не тревожит
    a = got[0]
    assert a["person"] == "P-001" and a["imu_confirmed"] is True
    assert a["t"] - (T0 + FALL_AT) <= 4.0           # KPI: не дольше 4 с от начала падения
    assert "подтвердил удар" in a["text"]
    assert store.list()[0]["id"] == a["event_id"]
    assert {p["person"]: p["action"] for p in pipe.people()}["P-001"] == "lie"


def test_without_imu_video_alone_alerts():
    got, _, _ = run(with_imu=False)
    assert len(got) == 1 and got[0]["imu_confirmed"] is None
    assert "подтверждения датчика нет" in got[0]["text"]


def test_imu_confirms_faster_than_video_alone():
    with_imu, _, _ = run(True)
    without, _, _ = run(False)
    assert with_imu[0]["t"] < without[0]["t"]


def test_imu_failure_falls_back_to_video_and_recovers():
    class FailOnceImu:
        def __init__(self, receiver):
            self.receiver = receiver
            self.calls = 0

        def impact(self, device, t_start, t_end):
            self.calls += 1

            if self.calls == 1:
                raise RuntimeError("simulated IMU failure")

            return self.receiver.impact(device, t_start, t_end)

    bus = InMemoryBus()
    receiver = ImuReceiver(clock=lambda: T0 + 30)

    for sample in samples(
        "imu_001",
        t0=T0,
        duration=14,
        fall_at=FALL_AT + 0.3,
    ):
        receiver.add(sample)

    flaky_imu = FailOnceImu(receiver)

    got = []
    bus.subscribe("cps/alerts", lambda topic, payload: got.append(payload))

    store = Store("sqlite:///:memory:")

    pipe = Pipeline(
        bus=bus,
        store=store,
        imu=flaky_imu,
        devices={"imu_001": "cam_01"},
    )

    for obs in demo_scene(t0=T0, fall_at=FALL_AT).frames(14, fps=15):
        pipe.on_observation(obs)

    assert pipe.processing_status()["errors"]["imu"] == 1
    assert flaky_imu.calls > 1

    assert len(got) == 1
    assert got[0]["imu_confirmed"] is True
    assert store.list()[0]["id"] == got[0]["event_id"]


def test_persistent_imu_failure_falls_back_to_video():
    class BrokenImu:
        def __init__(self):
            self.calls = 0

        def impact(self, device, t_start, t_end):
            self.calls += 1
            raise RuntimeError("simulated persistent IMU failure")

    bus = InMemoryBus()
    broken_imu = BrokenImu()

    got = []
    bus.subscribe("cps/alerts", lambda topic, payload: got.append(payload))

    store = Store("sqlite:///:memory:")

    pipe = Pipeline(
        bus=bus,
        store=store,
        imu=broken_imu,
        devices={"imu_001": "cam_01"},
    )

    for obs in demo_scene(t0=T0, fall_at=FALL_AT).frames(14, fps=15):
        pipe.on_observation(obs)

    assert broken_imu.calls > 0
    assert pipe.processing_status()["errors"]["imu"] > 0

    # Падение всё равно обнаружено по видео
    assert len(got) == 1
    assert got[0]["imu_confirmed"] is None

    # Событие сохранено
    assert store.list()[0]["id"] == got[0]["event_id"]


def test_imu_receiver_detects_offline_and_recovery():
    first = next(
        samples("imu_001", t0=T0, duration=14, fall_at=FALL_AT)
    )

    now = [first.t_server]
    receiver = ImuReceiver(clock=lambda: now[0])

    receiver.add(first)

    assert receiver.online("imu_001") is True

    # Имитируем отсутствие телеметрии более 2 секунд.
    now[0] = first.t_server + 2.1

    assert receiver.online("imu_001") is False
    assert receiver.status()["imu_001"]["online"] is False

    # Имитируем восстановление передачи данных.
    recovered = first.model_copy(
        update={
            "sequence": first.sequence + 1,
            "t_server": now[0] + 0.1,
            "t_phone": first.t_phone + 0.1,
        }
    )

    now[0] = recovered.t_server
    receiver.add(recovered)

    assert receiver.online("imu_001") is True
    assert receiver.status()["imu_001"]["online"] is True