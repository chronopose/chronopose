from pydantic import BaseModel


class SensorRegistration(BaseModel):
    device_id: str
    sensor_type: str  # "imu" или "camera"
    person_id: str


class SensorRegistry:
    def __init__(self) -> None:
        self.bindings: dict[str, str] = {}

    def register(self, reg: SensorRegistration) -> bool:
        self.bindings[reg.device_id] = reg.person_id
        return True

    def get_person(self, device_id: str) -> str | None:
        return self.bindings.get(device_id)
