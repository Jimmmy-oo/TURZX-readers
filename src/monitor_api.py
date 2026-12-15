"""Optional read-only telemetry provider interface. No providers enabled."""
from typing import Protocol, Mapping


class MonitorProvider(Protocol):
    def sample(self, *, monotonic_time: float) -> Mapping[str, float | None]:
        """Return named measurements, or None for unavailable sensors."""
        ...

    def close(self) -> None: ...
