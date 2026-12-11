import socket
import struct
import time

NTP_SERVER = "pool.ntp.org"


def get_ntp_time() -> float:
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.settimeout(2.0)
    data = b"\x1b" + 47 * b"\0"
    client.sendto(data, (NTP_SERVER, 123))
    data, _ = client.recvfrom(1024)
    unpacked = struct.unpack("!12I", data[0:48])
    return unpacked[10] + float(unpacked[11]) / 2**32 - 2208988800


def estimate_drift() -> None:
    local_start = time.time()
    ntp_time = get_ntp_time()
    drift = local_start - ntp_time
    print(f"Локальное время: {local_start}")
    print(f"Время NTP: {ntp_time}")
    print(f"Дрейф (сек): {drift:.4f}")


if __name__ == "__main__":
    estimate_drift()
