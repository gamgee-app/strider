"""Recordings with no film in them, for counting false matches.

Speech, four-talker babble, fan noise, HVAC hum, near-silence and synthetic
chord music, each played through a speaker into a room like simulate.py.

Usage: python tests/audio/nofilm.py TALK PARTY SECONDS PER_KIND OUT.npz"""

import sys

import numpy as np

import simulate
from movie_edition_comparer import audio

RATE = audio.SAMPLE_RATE


def chords(n, rng):
    """Sustained harmonic chords with soft attacks, a stand-in for orchestral music."""
    out = np.zeros(n)
    t = 0
    while t < n:
        length = int(rng.uniform(0.4, 2.5) * RATE)
        seg = np.arange(min(length, n - t)) / RATE
        envelope = np.minimum(1, seg / 0.08) * np.exp(-seg * rng.uniform(0.3, 2))
        for root in rng.choice(np.arange(36, 84), 3, replace=False):
            f0 = 440 * 2 ** ((root - 69) / 12)
            for h in range(1, 8):
                out[t:t + len(seg)] += envelope * np.sin(2 * np.pi * f0 * h * seg + rng.uniform(0, 6.3)) / h
        t += length
    return out


def main():
    talk, party, seconds, per_kind, out = sys.argv[1:6]
    seconds, per_kind = float(seconds), int(per_kind)
    rng = np.random.default_rng(11)
    rooms = simulate.rooms(20, seed=5)
    sources = {"talk": audio.decode(talk), "party": audio.decode(party)}
    n = int(seconds * RATE)
    data, cond = [], []
    for kind in ("talk", "party", "pink", "hum", "silence", "chords"):
        for _ in range(per_kind):
            if kind in sources:
                s = rng.integers(0, len(sources[kind]) - n)
                x = sources[kind][s:s + n].astype(np.float64)
            elif kind == "pink":
                x = simulate.pink(n, rng)
            elif kind == "hum":
                x = np.cumsum(rng.standard_normal(n))
                x -= simulate.signal.savgol_filter(x, 4001, 1)
                t = np.arange(n) / RATE
                x = x / simulate.rms(x) + 0.5 * np.sin(2 * np.pi * 50 * t) + 0.3 * np.sin(2 * np.pi * 100 * t)
            elif kind == "silence":
                x = rng.standard_normal(n) * 1e-4
            else:
                x = chords(n, rng)
            device = ["tv", "laptop", "phone"][rng.integers(3)]
            data.append(simulate.degrade(x, (device, True, None, 0, -30, False), rng, rooms, sources))
            cond.append("nofilm_" + kind)
    np.savez(out, data=np.array(data), cond=np.array(cond), edition=np.full(len(cond), -1),
             start=np.zeros(len(cond)))


if __name__ == "__main__":
    main()
