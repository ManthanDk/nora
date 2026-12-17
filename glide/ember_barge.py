"""Barge-in: is the user talking over Ember's own voice?

Ember knows exactly what she is playing. Each 100 ms of microphone sound is compared with her own audio: the best matching
delayed, scaled copy of it is removed (that is her echo coming back through the speakers). If a loud sound is left over, that
is you. Her voice alone leaves almost nothing; her voice plus yours leaves yours.

Limits (shortcut): one echo path (a delay and a gain), so a very echoey room leaves more residue; it learns the normal residue
in its first 0.3 s and triggers on 2.5x that. Headphones are the easy case (almost no echo)."""

from __future__ import annotations

import numpy as np

RATE = 16000
BLOCK = 1600  # 100 ms
MAX_LAG = int(0.7 * RATE)  # her sound can reach the mic up to 0.7 s late (output buffers + mic buffers)


def resample(x: np.ndarray, rate: int) -> np.ndarray:
    """Her WAV (any rate) at 16 kHz, float32."""
    if rate == RATE:
        return x.astype(np.float32)
    n = int(len(x) * RATE / rate)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


class Barge:
    """An adaptive echo canceller (partitioned frequency-domain NLMS, 36 partitions of 20 ms = 0.72 s of echo path).
    It learns how her voice reaches the microphone and subtracts it; what is left over is you."""

    B, P = 320, 36

    def __init__(self, ref: np.ndarray, floor: float = 150.0, need: int = 2, mu: float = 0.5) -> None:
        self.ref = ref.astype(np.float32)  # what she is playing, 16 kHz, int16 scale
        self.pos = 0
        self.W = np.zeros((self.P, self.B + 1), np.complex64)
        self.X = np.zeros((self.P, self.B + 1), np.complex64)
        self.xprev = np.zeros(self.B, np.float32)
        self.pw = np.full(self.B + 1, 1e5, np.float32)
        self.ratio, self.good = 1.0, False  # left-over / mic, smoothed; good = her echo is being cancelled
        self.mu, self.floor, self.need = mu, floor, need
        self.k, self.hits, self.dry, self.noise, self.hist = 0, 0, 0, 1e9, []
        self.log = []  # (time, mic rms, left-over rms) per 100 ms: how it decided

    def next_line(self, ref: np.ndarray) -> None:
        """A new sentence starts: keep what was learned about the room, start the new audio from its beginning."""
        self.ref, self.pos, self.k, self.hits, self.hist = ref.astype(np.float32), 0, 0, 0, []
        self.X[:] = 0
        self.xprev[:] = 0
        self.dry = 0

    def _step(self, d: np.ndarray) -> np.ndarray:
        B = self.B
        x = self.ref[self.pos:self.pos + B]
        self.pos += B
        if len(x) < B:
            x = np.pad(x, (0, B - len(x)))
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = np.fft.rfft(np.concatenate([self.xprev, x]))
        self.xprev = x
        y = np.fft.irfft((self.W * self.X).sum(0), 2 * B)[B:]
        e = d - y
        ee, dd = float(np.dot(e, e)) + 1.0, float(np.dot(d, d)) + 1.0
        loud = dd > 3e6  # about rms 100: loud enough to tell whether her echo is being cancelled
        # once her echo is cancelled well, a sudden jump of the left-over means you started talking: stop learning from it
        talking = self.good and loud and ee / dd > 0.5
        if loud and not talking:
            self.ratio = 0.9 * self.ratio + 0.1 * min(ee / dd, 1.0)
            self.good = self.ratio < 0.35
        if not talking:
            E = np.fft.rfft(np.concatenate([np.zeros(B, np.float32), e]))
            inst = (np.abs(self.X) ** 2).sum(0)
            self.pw = np.maximum(0.8 * self.pw, inst)  # reacts at once to a loud onset, decays slowly: the step can never overshoot
            self.W += (self.mu * np.conj(self.X) * (E / (self.pw + 1e3))[None, :]).astype(np.complex64)
            w = np.fft.irfft(self.W, 2 * B, axis=1)
            w[:, B:] = 0  # the echo path is causal: nothing arrives before it is played
            self.W = np.fft.rfft(w, axis=1).astype(np.complex64)
        return e

    def feed(self, block: np.ndarray) -> bool:
        """One 100 ms block of microphone sound (int16 scale). True once you have clearly started talking."""
        m = block.astype(np.float32).ravel()
        if len(m) < BLOCK:
            return False
        ref_rms = float(np.sqrt(np.mean(self.ref[self.pos:self.pos + BLOCK] ** 2))) if self.pos < len(self.ref) else 0.0
        e = np.concatenate([self._step(m[i:i + self.B]) for i in range(0, BLOCK, self.B)])
        mic = float(np.sqrt(np.mean(m ** 2)))
        res = float(np.sqrt(np.mean(e ** 2)))
        self.log.append((round(self.k * 0.1, 1), round(mic), round(res), self.good))
        self.k += 1
        self.noise = min(self.noise, mic) if ref_rms < 300 or self.k < 3 else self.noise
        self.hist.append((ref_rms, mic))
        if self.k == 9:  # headphones: her voice was loud for at least 0.3 s of the first 0.9 s and the mic never heard anything of it
            loud = [h for h in self.hist[1:9] if h[0] > 1000]
            self.dry = 2 if len(loud) >= 3 and max(h[1] for h in self.hist[1:9]) < 200 else 0
        if self.k < 4:
            return False
        if self.good:  # her echo is being cancelled: you are what is left over
            user = res > self.floor and mic > 400 and res / max(mic, 1.0) > 0.55  # quiet gaps between her sentences never count
        else:  # nothing proves her echo can be cancelled yet; with headphones the mic simply is not hearing her
            user = self.dry >= 2 and mic > max(300.0, 5 * self.noise)
        self.hits = self.hits + 1 if user else 0
        return self.hits >= self.need
