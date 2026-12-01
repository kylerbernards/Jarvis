"""Double-clap detection from microphone loudness.

A clap is a sudden, short, loud spike above the room's background level.
Two claps between MIN_GAP and MAX_GAP seconds apart count as a double clap.
Pure logic, no audio library, so it can be tested anywhere.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class ClapDetector:
    sensitivity: float = 6.0      # spike must be this many times the background level
    min_level: float = 0.0035     # and at least this loud (0..1 full scale); laptop mic arrays are quiet
    max_clap_len: float = 0.15    # a clap is over within this many seconds
    min_gap: float = 0.15         # seconds between the two claps
    max_gap: float = 0.9
    cooldown: float = 3.0         # ignore everything this long after a trigger
    _background: deque = field(default_factory=lambda: deque(maxlen=100))
    _spike_start: float | None = None
    _last_clap: float | None = None
    _cooldown_until: float = 0.0

    def background(self) -> float:
        if not self._background:
            return 0.0
        ordered = sorted(self._background)
        return ordered[len(ordered) // 2]  # median: ignores the claps themselves

    def feed(self, level: float, t: float) -> bool:
        """Give one audio block's loudness (RMS, 0..1) at time t. True on a double clap."""
        if t < self._cooldown_until:
            return False
        bg = self.background()
        warmed_up = len(self._background) >= 25  # learn the room for half a second first
        loud = warmed_up and level >= self.min_level and level >= self.sensitivity * max(bg, 5e-4)
        self._background.append(level)  # every block counts; the median ignores short claps

        if loud:
            if self._spike_start is None:
                self._spike_start = t
            return False

        triggered = False
        if self._spike_start is not None:
            length = t - self._spike_start
            self._spike_start = None
            if length <= self.max_clap_len:  # sharp and short: a clap, not talking or music
                triggered = self._register_clap(t)
        return triggered

    def _register_clap(self, t: float) -> bool:
        if self._last_clap is not None and self.min_gap <= t - self._last_clap <= self.max_gap:
            self._last_clap = None
            self._cooldown_until = t + self.cooldown
            return True
        self._last_clap = t
        return False
