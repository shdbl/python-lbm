"""Normalized integration time settings shared by the Python and native paths."""
from dataclasses import dataclass
import math

from .config import TimeStep
from .vector import RADIUS


@dataclass(frozen=True)
class TimeControl:
    nominal: float
    interval: float
    boundary: float
    minimum: float
    safer: float
    inistp: int
    radius: float = RADIUS

    @classmethod
    def from_options(cls, options: TimeStep, radius=RADIUS):
        return cls(options.seconds(options.delt), options.seconds(options.intcal),
                   options.seconds(options.dtlcm), options.seconds(options.dtmin),
                   options.safer, options.inistp, float(radius))

    def step_size(self, speed):
        limit = self.safer * self.radius / 42 / max(speed, 1.)
        if limit > self.nominal or self.interval <= 0:
            return self.nominal
        divisor = int(self.boundary / limit) + 1
        while self.boundary / divisor >= self.minimum:
            candidate = self.boundary / divisor
            if abs(round(candidate / self.minimum) * self.minimum - candidate) < .5:
                return max(self.minimum, candidate)
            divisor += 1
        return self.minimum

    def check_index(self, clock, offset):
        return math.floor((clock + offset) / self.interval) if self.interval > 0 else -1

    def native_settings(self):
        return dict(inistp=self.inistp, safer=float(self.safer),
                    nominal=float(self.nominal), interval_sec=float(self.interval),
                    boundary=float(self.boundary), minimum=float(self.minimum))
