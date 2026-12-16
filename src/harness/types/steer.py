from dataclasses import dataclass


@dataclass(frozen=True)
class PendingSteer:
    steer_id: str
    content: str
