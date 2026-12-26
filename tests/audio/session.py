"""Play minutes of a film through a simulated room into the listen loop and judge every answer.

Usage: python tests/audio/session.py REFERENCE MANIFEST TALK PARTY MINUTES SESSIONS OUT.json [CONDITIONS]

Each session starts at a random point of a random edition, is degraded as one
continuous recording, and is fed to listen.listen a quarter second at a time
(faster than real time). An answer is wrong when it is sure and names the wrong
film or edition, or puts the film more than MAX_ERROR seconds from where it is."""

import io
import json
import subprocess
import sys

import numpy as np

import simulate
from movie_edition_comparer import audio, listen

MAX_ERROR = 0.1


def main():
    ref_path, manifest_path, talk, party, minutes, sessions, out = sys.argv[1:8]
    conditions = sys.argv[8].split(",") if len(sys.argv) > 8 else list(simulate.CONDITIONS)
    reference = listen.Reference(ref_path)
    manifest = json.load(open(manifest_path))
    seconds = float(minutes) * 60
    rng = np.random.default_rng(int(sessions) * 7 + len(conditions))
    rooms = simulate.rooms(20, seed=9)
    noises = {"talk": audio.decode(talk), "party": audio.decode(party)}
    report = []
    for k in range(int(sessions)):
        condition = conditions[k % len(conditions)]
        edition = int(rng.integers(len(manifest)))
        entry = manifest[edition]
        length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                       entry["path"]], capture_output=True, text=True).stdout)
        start = float(rng.uniform(0, length - seconds - 1))
        clean = audio.decode(entry["path"], entry.get("stream"), start=start, duration=seconds)
        heard = simulate.degrade(clean, simulate.CONDITIONS[condition], rng, rooms, noises)
        step = audio.SAMPLE_RATE // 4
        lines = io.StringIO()
        listen.listen(reference, (heard[i:i + step] for i in range(0, len(heard), step)), out=lines)
        truth = reference.editions[edition]
        first_sure = first_edition = None
        wrong = []
        answers = [json.loads(line) for line in lines.getvalue().splitlines()]
        # listen answers at 2 s, then every second
        for i, answer in enumerate(answers):
            at = 2.0 + i
            if not answer["sure"]:
                continue
            # positions are at the end of what was heard; the counterpart's place is right
            # wherever either edition's side of the shared-sound map puts this sound
            span = min(at, listen.HEARD_MAX)
            here = start + at

            def right(place):
                if place["edition"] == truth.label:
                    return abs(place["position"] - here) <= MAX_ERROR
                return any(abs(place["position"] - here - s) <= MAX_ERROR
                           for s in reference.shifts(edition, here - span, span)) or \
                    any(abs(here - place["position"] - s) <= MAX_ERROR
                        for s in reference.shifts(truth.counterpart, place["position"] - span, span))

            bad = answer["film"] != truth.film or answer["edition"] not in (None, truth.label) or \
                not all(right(p) for p in answer["places"])
            if bad:
                wrong.append({"at": at, "answer": answer})
                continue
            first_sure = at if first_sure is None else first_sure
            if answer["edition"] == truth.label and first_edition is None:
                first_edition = at
        times = [a["seconds_to_answer"] for a in answers]
        row = {"condition": condition, "edition": f"{truth.film} {truth.label}", "start": round(start, 1),
               "first_sure": first_sure, "first_edition": first_edition, "wrong": wrong,
               "sure_share": float(np.mean([a["sure"] for a in answers])),
               "seconds_to_answer": [float(np.median(times)), float(np.max(times))]}
        report.append(row)
        print(json.dumps({key: row[key] for key in row if key != "wrong"}), "wrong:", len(wrong), flush=True)
    json.dump(report, open(out, "w"), indent=1)


if __name__ == "__main__":
    main()
