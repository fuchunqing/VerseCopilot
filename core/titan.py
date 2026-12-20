"""Titan V2: 24 kHz mono voice filter for cached Edge speech."""
import tempfile
import wave
from pathlib import Path

import av
import numpy as np


def render(x):
    r = 24000
    if len(x) < 1024 or x.std() < 1e-8:
        return x
    n = len(x)
    t = np.arange(n) / r
    w = 1024
    h = 128
    win = np.hanning(w)
    freq = np.fft.rfftfreq(w, 1 / r)
    rng = np.random.default_rng(35)
    phase = 2 * np.pi * np.cumsum(108 + 0.5 * np.sin(2 * np.pi * t * 0.65)) / r
    carrier = np.mod(phase / np.pi, 2) - 1 + 0.04 * rng.normal(size=n)
    v = np.zeros(n)
    k = np.hanning(13)
    k /= sum(k)
    for i in range(0, n - w, h):
        a = slice(i, i + w)
        z = np.fft.rfft(x[a] * win)
        q = np.fft.rfft(carrier[a] * win)
        env = lambda f: np.sqrt(np.convolve(abs(f) ** 2, k, 'same') + 1e-09)
        v[a] += np.fft.irfft(q * env(z) / env(q)) * win / 3
    f = np.fft.rfftfreq(n, 1 / r)
    v = np.fft.irfft(np.fft.rfft(v) * np.interp(f, [0, 95, 180, 1900, 3800, 12000], [0, 0, 1, 1, 0, 0]), n)
    v *= np.std(x) / max(np.std(v), 1e-10)

    def filt(s, points):
        a, b = zip(*points)
        return np.fft.irfft(np.fft.rfft(s) * np.interp(f, a, b), n)

    def norm(s):
        return s * np.std(x) / max(np.std(s), 1e-10)
    body = norm(filt(x, [(0, 0), (75, 0), (135, 1), (240, 1), (410, 0), (12000, 0)]))
    base = 0.73 * x + 0.3 * v + 0.16 * body
    base = filt(base, [(0, 0), (80, 1), (290, 1), (540, 0.88), (1200, 1), (2600, 1.2), (4200, 1.09), (6200, 0.98), (12000, 0)])

    # Speech-shaped metallic carrier.
    p = 2 * np.pi * 187 * t
    q0 = np.sin(9 * p + 1.4 * np.sin(4 * p)) + np.sin(15 * p + 0.83 * np.sin(6 * p)) + 0.7 * np.sin(21 * p) + 0.55 * np.sin(17 * p) + 0.35 * np.sin(24 * p)
    metal = np.zeros(n)
    for i in range(0, n - w, h):
        a = slice(i, i + w)
        z = np.fft.rfft(x[a] * win)
        q = np.fft.rfft(q0[a] * win)
        metal[a] += np.fft.irfft(q * env(z) / env(q)) * win / 3
    metal = norm(filt(metal, [(0, 0), (950, 0), (1500, 0.74), (3200, 1), (4400, 0.5), (5300, 0), (12000, 0)]))

    def smooth(a, k):
        s = np.r_[0, np.cumsum(np.pad(a, (k, k)))]
        return (s[2 * k + 1:] - s[:-(2 * k + 1)]) / (2 * k + 1)
    e = np.sqrt(np.maximum(smooth(x * x, 240), 0))
    j = np.arange(0, n, 24)
    a = e[j]
    g = np.ones(len(j))
    peak = 0

    # Shorten only the falling envelope by 3%.
    grid = np.arange(len(a))
    for i in range(1, len(a)):
        if a[i] >= a[i - 1]:
            peak = i
            continue
        q = peak + (i - peak) / 0.97
        g[i] = min(1, (np.interp(q, grid, a) + 0.0001) / (a[i] + 0.0001))
    gain = smooth(np.interp(np.arange(n), j, g), 90)
    m = filt(metal, [(0, 1), (2950, 1), (3180, 0.72), (3450, 0.7), (3770, 0), (12000, 0)])
    low = filt(m, [(0, 1), (2180, 1), (2780, 0), (12000, 0)])

    # Roll off the final consonant using the last active frame.
    active = np.flatnonzero(a > a.max() * 0.015)
    end = (active[-1] + 1) * 0.001 if active.size else n / r
    fade = min(0.2, end * 0.35)
    tail = np.clip((t - end + fade) / 0.065, 0, 1)
    m = m * (1 - tail) + low * tail
    fx = filt(0.3 * v, [(0, 0), (80, 1), (290, 1), (540, 0.88), (1200, 1), (2600, 1.2), (4200, 1.09), (6200, 0.98), (12000, 0)])
    y = base - fx + gain * (fx + 0.158 * m)
    y = np.tanh(0.146 * y / (base + 0.158 * metal).std())
    y *= 0.114 / y.std()
    return y / max(1.0, np.max(np.abs(y)) / .98)


def apply_titan(path: Path) -> Path:
    out = path.with_suffix(".titan_v2.wav")
    if out.exists() and out.stat().st_size > 44:
        return out
    with av.open(str(path)) as audio:
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=24000)
        chunks = [f.to_ndarray()[0] for frame in audio.decode(audio=0)
                  for f in resampler.resample(frame)]
        chunks.extend(f.to_ndarray()[0] for f in resampler.resample(None))
    if not chunks:
        raise ValueError("Empty speech")
    y = render(np.concatenate(chunks).astype(float))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with wave.open(str(temp), "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", ""))
            wav.writeframes((y * 32767).astype("<i2").tobytes())
        temp.replace(out)
    finally:
        temp.unlink(missing_ok=True)
    return out
