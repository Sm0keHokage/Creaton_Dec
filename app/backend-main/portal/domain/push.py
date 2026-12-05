from dataclasses import dataclass


@dataclass
class PushTarget:
    endpoint: str
    p256dh: str
    auth: str
