"""Account for packet counters and observed Frontier AES-block counter strides."""
from dataclasses import dataclass, field


@dataclass
class Counter:
    previous: int | None = None
    previous_bytes: int = 0
    mode: str | None = None
    gap_events: int = 0
    missing: int = 0
    deltas: dict = field(default_factory=dict)

    def feed(self, seq, payload_bytes):
        if self.previous is not None:
            delta = (seq - self.previous) & 0xFFFFFFFF
            self.deltas[str(delta)] = self.deltas.get(str(delta), 0) + 1
            blocks = (self.previous_bytes + 15) // 16
            if self.mode is None:
                if delta == 1:
                    self.mode = "notification"
                elif delta == blocks and blocks > 1:
                    self.mode = "aes-block-stride"
            expected = 1 if self.mode == "notification" else blocks if self.mode == "aes-block-stride" else None
            if expected and delta != expected:
                self.gap_events += 1
                if delta > expected and delta < 100000 and delta % expected == 0:
                    self.missing += delta // expected - 1
        self.previous, self.previous_bytes = seq, payload_bytes
