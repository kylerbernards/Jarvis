"""Double-clap detection from microphone loudness.

A clap is a sudden, short, loud spike above the room's background level.
Two claps between MIN_GAP and MAX_GAP seconds apart count as a double clap.
Pure logic, no audio library, so it can be tested anywhere.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


# Tuned with Kyler on 2026-11-30 so talking, typing and music don't start Ultron (only a real
# double clap). Kyler approved these; tests/test_approved.py stops them being changed by accident.
APPROVED_SENSITIVITY = 12.0
APPROVED_MIN_LEVEL = 0.06

@dataclass
class ClapDetector:
    sensitivity: float = APPROVED_SENSITIVITY  # spike must be this many times the background level
    min_level: float = APPROVED_MIN_LEVEL      # and at least this loud (0..1 full scale)
    max_clap_len: float = 0.2     # a clap is over within this many seconds
    quiet_before: float = 0.35    # the first clap must follow this much quiet (talking rarely does)
    max_mismatch: float = 8.0     # the two claps must be within this loudness ratio of each other
    quiet_after: float = 0.3      # and nothing else may follow straight after (that would be talking)
    min_gap: float = 0.15         # seconds between the two claps
    max_gap: float = 0.9
    cooldown: float = 3.0         # ignore everything this long after a trigger
    _background: deque = field(default_factory=lambda: deque(maxlen=100))
    _spike_start: float | None = None
    _spike_peak: float = 0.0
    _prev_spike_end: float = -1e9
    _last_clap: float | None = None
    _last_clap_peak: float = 0.0
    _cooldown_until: float = 0.0
    _pending_until: float | None = None
    last_note: str = ""            # why the latest sharp sound did or didn't count (for the log)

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
        loud = warmed_up and level >= self.min_level and level >= self.sensitivity * max(bg, 3e-4)
        self._background.append(level)  # every block counts; the median ignores short claps

        if self._pending_until is not None:
            if loud:
                self._pending_until = None  # more sound right after: not a clean double clap
                self.last_note = "more sound straight after the second clap"
            elif t >= self._pending_until:
                self._pending_until = None
                self._cooldown_until = t + self.cooldown
                return True

        if loud:
            if self._spike_start is None:
                self._spike_start = t
                self._spike_peak = 0.0
            self._spike_peak = max(self._spike_peak, level)
            return False

        triggered = False
        if self._spike_start is not None:
            start, length, peak = self._spike_start, t - self._spike_start, self._spike_peak
            quiet_gap = start - self._prev_spike_end
            self._spike_start = None
            self._prev_spike_end = t
            if length <= self.max_clap_len:  # sharp and short: a clap, not talking or music
                triggered = self._register_clap(t, peak, quiet_gap)
            else:
                self._last_clap = None
                self.last_note = f"too long ({length:.2f}s, peak {peak:.3f})"
        return triggered

    def _register_clap(self, t: float, peak: float, quiet_gap: float) -> bool:
        if (self._last_clap is not None and self.min_gap <= t - self._last_clap <= self.max_gap
                and max(peak, self._last_clap_peak) <= self.max_mismatch * min(peak, self._last_clap_peak)):
            self._last_clap = None
            self._pending_until = t + self.quiet_after
            self.last_note = f"second clap (peak {peak:.3f})"
            return False
        if quiet_gap >= self.quiet_before:
            self._last_clap, self._last_clap_peak = t, peak
            self.last_note = f"first clap (peak {peak:.3f})"
        else:
            self._last_clap = None
            self.last_note = f"not after quiet (peak {peak:.3f})"
        return False
