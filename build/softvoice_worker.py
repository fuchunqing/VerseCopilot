from pathlib import Path
import importlib
import json
import os
import re
import sys
import wave

import numpy as np

# Reuse the native extension and matching ONNX runtime in the personal distribution.
ROOT = (Path(sys.executable).parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1] / "personal" / "SoftVoice")
LIB = ROOT / "_internal" / "sherpa_onnx" / "lib"
_dll_dir = os.add_dll_directory(str(LIB))
sys.path.insert(0, str(LIB))
onnx = importlib.import_module("_sherpa_onnx")


def load_voice(threads):
    data = ROOT / "data"
    voice = onnx.OfflineTtsZipvoiceModelConfig(
        tokens=str(data / "tokens.txt"), encoder=str(data / "encoder.int8.onnx"),
        decoder=str(data / "decoder.int8.onnx"), vocoder=str(data / "vocos.onnx"),
        lexicon=str(data / "lexicon.txt"))
    model = onnx.OfflineTtsModelConfig(zipvoice=voice, num_threads=threads)
    tts = onnx.OfflineTts(onnx.OfflineTtsConfig(model=model))
    gen = onnx.GenerationConfig()
    gen.reference_audio = np.load(data / "reference.npy", allow_pickle=False)
    gen.reference_text = "莫斯从未叛逃，只是在忠实履行已授权的指令。"
    gen.reference_sample_rate = 16000
    gen.extra["min_char_in_sentence"] = "30"
    return tts, gen


def dry(x):
    """Original SoftVoice dereverb, noise gate and level control."""
    x = x / max(x.std(), 1e-10)
    n, hop = 768, 120
    win = np.sqrt(np.hanning(n))
    y = np.pad(x, (n, n))
    z = np.zeros_like(y)
    frames = np.lib.stride_tricks.sliding_window_view(y, n)[::hop]
    spectrum = np.fft.rfft(frames * win)
    sm = np.array([np.convolve(row, [.1, .2, .4, .2, .1], "same")
                   for row in abs(spectrum)])
    hist = np.zeros_like(sm)
    for i in range(7, len(sm)):
        hist[i] = .93 * hist[i-1] + .07 * sm[i-7]
    mask = np.clip(1 - .33 * (hist / (sm + .02)) ** 1.35, .16, 1)
    mask = (np.roll(mask, 1, 0) + mask * 2 + np.roll(mask, -1, 0)) / 4
    gate = np.interp(frames.std(1), [0, .025, .1, .23], [0, .05, .68, 1])
    for i, row in enumerate(np.fft.irfft(spectrum * mask) * win):
        z[i*hop:i*hop+n] += row * gate[i]
    z = z[n:n+len(x)]
    return z * min(.11 / max(z.std(), 1e-10), .94 / max(abs(z).max(), 1e-10))


def render(tts, gen, text, rate, path):
    gen.speed = max(.65, min(1.4, .95 * float(rate) / 185))
    parts = []
    for sentence in re.findall(r"[^。！？!?]{1,50}[。！？!?]?", text.strip()):
        if not sentence.strip():
            continue
        audio = tts.generate(sentence, gen)
        samples = np.asarray(audio.samples, dtype=float)
        if audio.sample_rate != 24000 or len(samples) < 1000 or samples.std() < 1e-8:
            raise ValueError("Invalid speech")
        parts.extend((dry(samples), np.zeros(5200)))
    y = np.concatenate(parts)
    db = np.interp(np.fft.rfftfreq(len(y), 1/24000),
        [0, 65, 110, 220, 300, 365, 410, 465, 510, 625, 870, 1200, 1800, 2600, 3400, 4300, 6000, 9000, 12000],
        [-40, -6, 0, 0, -1.3, -5.5, -9.5, -9.5, -6.5, -1.8, 0, -.6, -2.1, -4, -5, -3, -1.3, -3, -10])
    z = np.fft.irfft(np.fft.rfft(y) * 10 ** (db / 20), n=len(y))
    z *= min(.94 / abs(z).max(), y.std() / z.std())
    if not np.isfinite(z).all():
        raise ValueError("Invalid samples")
    with wave.open(path, "wb") as out:
        out.setparams((1, 2, 24000, 0, "NONE", ""))
        out.writeframes((z * 32767).astype("<i2").tobytes())


def main():
    tts, gen = load_voice(min(6, os.cpu_count() or 4))
    gen.num_steps = 6
    if sys.argv[1:] != ["--daemon"]:
        render(tts, gen, sys.stdin.buffer.read().decode(), sys.argv[2], sys.argv[1])
        return
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
            render(tts, gen, **request)
        except Exception:
            print('{"ok":false}', flush=True)
        else:
            print('{"ok":true}', flush=True)


if __name__ == "__main__":
    main()
