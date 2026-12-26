"""Make recordings of the places most likely to fool the matcher, for evaluate.py.

Random clips mostly land on ordinary sound. These land on purpose where a wrong
answer is likeliest:

  repeat_film   sound the reference map also found in another film (themes, reused effects)
  repeat_self   sound found again elsewhere in the same film (recurring motifs, reused shots)
  quiet         the quietest stretches of the film, well below its usual level
  splice        a cut between sound both editions share and sound only one has

Each clip goes through the same rooms, speakers and noise as simulate.py; its
cond is "<category>/<condition>".

Usage: python tests/audio/hard.py REFERENCE PCMS TALK PARTY SECONDS PER_KIND OUT.npz [CONDITIONS]
PCMS is a comma-separated list of the editions' sound as mono 16 kHz s16le, in the
reference's order, decoded as the reference was (see audio.decode)."""

import sys

import numpy as np

import simulate
from movie_edition_comparer import audio, listen

RATE = audio.SAMPLE_RATE


def places(reference, edition, sound, seconds, per_kind, rng):
    e = reference.editions[edition]
    end = len(sound) / RATE - seconds - 1
    pick = lambda starts: [float(s) for s in rng.permutation(np.unique(np.round(starts, 1)))[:per_kind]]
    other_film = np.array([reference.editions[int(x)].film != e.film for x in e.repeats[:, 1]], bool)
    found = {"repeat_film": pick(e.repeats[other_film, 0]), "repeat_self": pick(e.repeats[~other_film, 0])}
    # quiet: 2 s windows at the bottom of the film's loudness, but not silent (silence has nothing to tell)
    step = 2 * RATE
    level = 20 * np.log10(np.sqrt(np.mean(np.square(sound[: len(sound) // step * step].reshape(-1, step)
                                                     .astype(np.float64) / 32768), axis=1)) + 1e-9)
    starts = np.arange(len(level)) * 2.0
    heard = (level > -60) & (starts > 60) & (starts < end)
    found["quiet"] = pick(starts[heard & (level <= np.percentile(level[heard], 3))])
    # splice: half the clip before a change between shared and unique cells, half after
    edges = np.flatnonzero(np.diff(e.cells) != 0) + 1
    edges = edges[(e.cells[edges] >= 0) & (e.cells[edges - 1] >= 0)] * listen.UNIQUE_CELL - seconds / 2
    found["splice"] = pick(edges)
    return {kind: [s for s in starts if 0 <= s <= end] for kind, starts in found.items()}


def main():
    reference_path, pcms, talk, party, seconds, per_kind, out = sys.argv[1:8]
    conditions = sys.argv[8].split(",") if len(sys.argv) > 8 else ["tv_room", "tv_room_talk10", "tv_room_quiet"]
    seconds, per_kind = float(seconds), int(per_kind)
    reference = listen.Reference(reference_path)
    rng = np.random.default_rng(7)
    room_bank = simulate.rooms(40, seed=3)
    noises = {"talk": audio.decode(talk), "party": audio.decode(party)}
    data, cond, edition, start = [], [], [], []
    for i, path in enumerate(pcms.split(",")):
        sound = np.memmap(path, np.int16, "r")
        for kind, starts in places(reference, i, sound, seconds, per_kind, rng).items():
            for s in starts:
                a = int(s * RATE)
                clip = sound[a: a + int(seconds * RATE)].astype(np.float32) / 32768
                for name in conditions:
                    data.append(simulate.degrade(clip, simulate.CONDITIONS[name], rng, room_bank, noises))
                    cond.append(f"{kind}/{name}"); edition.append(i); start.append(s)
    np.savez(out, data=np.array(data), cond=np.array(cond), edition=np.array(edition), start=np.array(start))
    print(len(data), "cases")


if __name__ == "__main__":
    main()
