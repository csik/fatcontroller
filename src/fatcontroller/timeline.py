"""The shared sense of time. Devices each follow it in their own process."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Timeline:
    """A point where the time and position are known, and the speed from there.
    Nothing has to be sent to anyone unless one of these changes."""
    bpm: float
    at_time: float = 0
    at_beat: float = 0  # Counted from 0
    beats_per_bar: int = 4

    def beat(self, time: float) -> float:
        return self.at_beat + (time - self.at_time) * self.bpm / 60

    def bar(self, time: float) -> float:
        """Counted from 1, as musicians do: 1.5 is halfway through bar 1."""
        return self.beat(time) / self.beats_per_bar + 1

    def time_of_bar(self, bar: float) -> float:
        beat = (bar - 1) * self.beats_per_bar
        return self.at_time + (beat - self.at_beat) * 60 / self.bpm

    def with_bpm(self, bpm: float, time: float) -> 'Timeline':
        """Change speed without losing our place."""
        return Timeline(bpm, time, self.beat(time), self.beats_per_bar)
