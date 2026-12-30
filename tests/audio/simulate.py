"""Make recordings of the films as a microphone in a living room would hear them.

Each condition chains a playback device (TV, laptop or phone speaker, with its
band limits and distortion), a room (a simulated room impulse response with
0.25 to 0.9 s of reverberation, microphone 1.5 m or more from the speaker),
background noise at a signal-to-noise ratio (a person talking, four people
talking, a fan's pink noise, or HVAC rumble with mains hum), a playback level
with the microphone's own noise floor, and optionally a voice codec.

Usage: python tests/audio/simulate.py MANIFEST TALK PARTY SECONDS PER_EDITION OUT.npz [CONDITIONS]
TALK and PARTY are recordings of speech (we used LibriSpeech dev-clean: one
talker, and four talkers mixed)."""

import subprocess
import sys

import numpy as np
import pyroomacoustics as pra
from scipy import signal

from movie_edition_comparer import audio

RATE = audio.SAMPLE_RATE

CONDITIONS = {
    # name: (speaker, room, noise, snr_db, level_dbfs, codec)
    "file": None,  # the film's own sound, untouched
    "clean": (None, False, None, 0, -20, False),
    "tv_room": ("tv", True, None, 0, -25, False),
    "tv_room_talk10": ("tv", True, "talk", 10, -25, False),
    "tv_room_talk0": ("tv", True, "talk", 0, -25, False),
    "tv_room_party0": ("tv", True, "party", 0, -25, False),
    "tv_room_pink5": ("tv", True, "pink", 5, -25, False),
    "laptop_room_hum5": ("laptop", True, "hum", 5, -30, False),
    "phone_room_talk5": ("phone", True, "talk", 5, -30, False),
    "tv_room_quiet": ("tv", True, "pink", 10, -55, False),
    "tv_room_party5_opus": ("tv", True, "party", 5, -25, True),
    "tv_room_party_m5": ("tv", True, "party", -5, -25, False),
}


def rooms(n, seed):
    rng = np.random.default_rng(seed)
    bank = []
    while len(bank) < n:
        dims = rng.uniform([3, 3, 2.4], [8, 7, 3.2])
        try:
            absorption, order = pra.inverse_sabine(rng.uniform(0.25, 0.9), dims)
        except ValueError:
            continue
        room = pra.ShoeBox(dims, fs=RATE, materials=pra.Material(absorption), max_order=min(order, 25))
        source = rng.uniform([0.5, 0.5, 0.8], dims - 0.5)
        mic = rng.uniform([0.5, 0.5, 0.8], dims - 0.5)
        while np.linalg.norm(source - mic) < 1.5:
            mic = rng.uniform([0.5, 0.5, 0.8], dims - 0.5)
        room.add_source(source)
        room.add_microphone(mic)
        room.compute_rir()
        h = np.asarray(room.rir[0][0], dtype=np.float64)
        bank.append(h / np.abs(h).max())
    return bank


def speaker(x, kind):
    if kind == "tv":
        b, a = signal.butter(2, [120, 7500], "bandpass", fs=RATE)
        return signal.lfilter(b, a, x)
    if kind == "laptop":
        b, a = signal.butter(3, [350, 6500], "bandpass", fs=RATE)
        x = signal.lfilter(b, a, x)
        b, a = signal.iirpeak(1800, 2, fs=RATE)  # small-driver resonance
        return np.tanh(2.5 * (x + 0.6 * signal.lfilter(b, a, x))) / 2.5
    if kind == "phone":
        b, a = signal.butter(4, [600, 7000], "bandpass", fs=RATE)
        return np.tanh(4 * signal.lfilter(b, a, x)) / 4
    return x


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)) + 1e-12))


def pink(n, rng):
    spectrum = np.fft.rfft(rng.standard_normal(n))
    return np.fft.irfft(spectrum / np.sqrt(np.arange(1, len(spectrum) + 1)), n)


def opus(x, kbps=16):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    encoded = subprocess.run(["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-",
                              "-c:a", "libopus", "-b:a", f"{kbps}k", "-f", "ogg", "-"],
                             input=pcm, capture_output=True, check=True).stdout
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-"],
                             input=encoded, capture_output=True, check=True).stdout
    y = np.frombuffer(decoded, np.int16).astype(np.float64) / 32768
    return np.pad(y, (0, max(0, len(x) - len(y))))[: len(x)]


def degrade(x, condition, rng, room_bank, noises):
    if condition is None:
        return np.asarray(x, np.float32)
    kind, room, noise, snr, level, codec = condition
    x = x.astype(np.float64)
    x = speaker(x / (rms(x) + 1e-9) * 0.1, kind)
    if room:
        x = signal.fftconvolve(x, room_bank[rng.integers(len(room_bank))])[: len(x)]
    x = x / (rms(x) + 1e-9) * 0.1
    if noise:
        n = len(x)
        if noise == "pink":
            nz = pink(n, rng)
        elif noise == "hum":
            nz = np.cumsum(rng.standard_normal(n))
            nz -= signal.savgol_filter(nz, 4001, 1)
            t = np.arange(n) / RATE
            nz = nz / rms(nz) + 0.5 * np.sin(2 * np.pi * 50 * t) + 0.3 * np.sin(2 * np.pi * 100 * t)
        else:
            nz = np.zeros(n)
            while rms(nz) < 1e-3:  # never let a pause between sentences stand in for noise
                s = rng.integers(0, len(noises[noise]) - n)
                nz = noises[noise][s:s + n].astype(np.float64)
        x = x + nz / rms(nz) * rms(x) / 10 ** (snr / 20)
    x = x / rms(x) * 10 ** (level / 20)
    x = x + rng.standard_normal(len(x)) * 10 ** (-70 / 20)  # microphone self-noise
    x = np.round(np.clip(x, -1, 1) * 32767) / 32767
    if codec:
        x = opus(x)
    return x.astype(np.float32)


def main():
    import json
    manifest_path, talk, party, seconds, per_edition, out = sys.argv[1:7]
    conditions = sys.argv[7].split(",") if len(sys.argv) > 7 else list(CONDITIONS)
    manifest = json.load(open(manifest_path))
    seconds, per_edition = float(seconds), int(per_edition)
    rng = np.random.default_rng(int(seconds * 1000) + per_edition)
    room_bank = rooms(40, seed=3)
    noises = {"talk": audio.decode(talk), "party": audio.decode(party)}
    durations = [float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                       "csv=p=0", e["path"]], capture_output=True, text=True).stdout) for e in manifest]
    data, cond, edition, start = [], [], [], []
    for name in conditions:
        for i, entry in enumerate(manifest):
            for _ in range(per_edition):
                s = float(rng.uniform(0, durations[i] - seconds - 1))
                clip = audio.decode(entry["path"], entry.get("stream"), start=s, duration=seconds)
                clip = np.pad(clip, (0, int(seconds * RATE) - len(clip)))[: int(seconds * RATE)]
                data.append(degrade(clip, CONDITIONS[name], rng, room_bank, noises))
                cond.append(name); edition.append(i); start.append(s)
    np.savez(out, data=np.array(data), cond=np.array(cond), edition=np.array(edition), start=np.array(start))


if __name__ == "__main__":
    main()
