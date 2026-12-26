# Which edition is playing, by ear

`strider listen` hears the film through a microphone and says which film is playing, where, and which edition, as soon as the sound proves it. Film and position usually come after 2 to 4 seconds of listening in a quiet room, and after 6 to 15 seconds over loud talk or a party. The edition comes at the same moment where the sound belongs to one edition alone, and otherwise at the next place the two editions part, typically within a few minutes: in 12 simulated three-minute sessions it was named after 22 to 179 seconds in 7, and not yet in the other 5.

It never guesses. When the sound is too faint, too noisy, or could come from more than one place, it says it is not sure yet and keeps listening. In shared scenes it gives the position in both editions until the editions part. Across every simulated recording below, 1 of 8,181 sure answers was wrong, and even that one listed the right place, beside a place in the other edition that does not match.

The rest covers how it works, how it was measured, how fast it is, and where it falls short.

## Shared scenes carry the same sound in both editions

Most of each theatrical edition is also in its extended edition, and the sound there is the same mix: once aligned, two-second windows of the two editions correlate at 0.95 to 0.99. No microphone can tell them apart, so a few seconds of a shared scene cannot name the edition. What can is sound one edition lacks, or a splice, where the theatrical edition carries on and the extended edition jumps to an added scene.

| Film | Theatrical shared with extended | Extended sound the theatrical lacks |
|---|---|---|
| The Fellowship of the Ring | 92% (6 min its own, 9 min too quiet to judge) | 45 min (20%), 21 min too quiet to judge |
| The Two Towers | 96% (2 min its own, 4 min too quiet) | 50 min (21%), 18 min too quiet |
| The Return of the King | 97% (3 min its own, 4 min too quiet) | 57 min (22%), 11 min too quiet |

So an extended edition shows itself whenever an added scene plays, about a fifth of its running time. A theatrical edition, which has almost no sound of its own, shows itself at the splices, where it plays straight on past a point at which the extended edition adds a scene. The listener keeps the last 20 seconds and checks whether the counterpart could have played them without a break. A few shared scenes also carry a different mix in each edition (the waveforms of the two correlate at only 0.3 to 0.8), and there the recording matches the edition playing much more sharply than the other.

## The same music in many places

The score reuses its themes across all three films, and some cues and effects are reused outright. When the reference is built, every 4-second window of each edition is searched against all six editions, and every other place where the same sound recurs is recorded: 415 to 849 windows per edition, of which 14 to 69 are heard in another film. A recording that lands on one of these is checked against every known copy, not only the places the search happened to rank highly, and stays "not sure yet" until it runs long enough to include sound that only one place has. Shared scenes between the two editions are held apart from true repeats by order: the longest chain of shared runs in film order is the edition pair's common timeline, and anything matched out of order is a repeat.

Themes that are only similar (the same melody in a new arrangement, key or tempo) are not the same peaks at the same times, so they score like unrelated sound, under the threshold.

## How a recording is placed

1. **Peaks.** The sound is reduced to the peaks of its spectrogram between 250 Hz and 3.8 kHz, every 16 ms: the loudest points in small patches of time and frequency. Peaks survive room echo, background noise, small speakers and voice codecs better than anything else in the sound. The band skips the bass that small speakers lose and the treble that rooms and phone microphones lose.
2. **Every place is tried.** The recording's peaks are slid along all six editions, about 21 hours of sound, and at every offset the matcher counts how many land on or beside an edition's peaks. This is a brute-force search over 4.8 million offsets, packed into 64-bit words so that one instruction compares 64 frequencies. Unlike Shazam-style hashing of peak pairs, which I tried first, it needs only single peaks to survive, and it cannot miss a place because a hash bucket overflowed.
3. **The best places are confirmed.** The 40 best offsets in each edition are rescored against the same place shifted by 0.13 to 0.64 seconds. A true alignment is a sharp spike; sustained music or noise that merely resembles the recording scores about as well at any shift. The spike's height over the shifted scores, in standard deviations, is the match's sharpness.
4. **Sure or not.** A place is reported only when its sharpness is at least 8 and at least 3 above any place that is not the same sound. Sound from no film at all never scored above 5.3. Reused cues and lookalike passages fall under the second rule: the answer is "not sure yet" until the recording runs long enough to tell them apart.
5. **Which edition.** Each edition's sound is mapped in 2-second cells as shared with its counterpart, its own, or unknown (passages too quiet to judge). The counterpart is then scored wherever the map puts this sound in it and wherever the search found anything in it. The edition is named when the recording covers a whole cell of its own sound or a splice (shared cells that sit at different places in the counterpart) and the counterpart matches less than 0.8 times as sharply; or, without that map evidence, when the counterpart matches less than 0.3 times as sharply. On identical audio the counterpart never fell below 0.49 times the best in 200 noisy recordings (median 0.89), while sound the counterpart lacks scored 0.13 to 0.35.

Positions are on the timeline of the 2160p remuxes, the same timeline as Gamgee's chapter and difference data. Other releases play the same sound a few seconds earlier or later (the Amazon WEB-DL about 2 s, the older extended Blu-ray up to 5 s after a gap), which the seekcheck work already found; the listener reports where the sound is in the reference, so a player on another release would need its own offset applied, or a reference built from that release.

## Measured on simulated living rooms

Recordings were made by playing stretches of the films through a simulated speaker into a simulated room (`tests/audio/simulate.py`): TV, laptop and phone speakers with their band limits and distortion; rooms with 0.25 to 0.9 s of reverberation and the microphone 1.5 m or more away; noise from a person talking, four people talking, a fan, or HVAC hum, at the signal-to-noise ratio in the condition's name; a low playback level with the microphone's own noise floor; and an Opus voice codec. Speech came from LibriSpeech. 60 recordings per condition, 10 from each edition, at random places.

Share of recordings answered sure and right, after each length of listening. **No sure answer in these 5,280 was wrong.**

| Condition | 2 s | 3 s | 4 s | 6 s | 8 s | 10 s | 15 s |
|---|---|---|---|---|---|---|---|
| clean (straight from the file) | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| TV in a room | 57% | 82% | 88% | 97% | 97% | 97% | 98% |
| TV, one person talking 10 dB under | 43% | 58% | 68% | 82% | 93% | 92% | 95% |
| TV, one person talking as loud as the film | 27% | 57% | 65% | 82% | 87% | 92% | 92% |
| TV, a party as loud as the film | 17% | 28% | 38% | 50% | 68% | 80% | 92% |
| TV, a party 5 dB louder than the film | 3% | 13% | 18% | 42% | 55% | 67% | 78% |
| TV, party, through an Opus voice codec | 12% | 25% | 42% | 65% | 78% | 77% | 88% |
| TV, fan noise 5 dB under | 22% | 42% | 48% | 70% | 82% | 87% | 88% |
| TV at a whisper (−55 dBFS) | 28% | 52% | 63% | 83% | 87% | 87% | 92% |
| Laptop speaker, HVAC hum | 55% | 62% | 80% | 87% | 92% | 95% | 98% |
| Phone speaker, talking | 43% | 65% | 75% | 90% | 95% | 93% | 93% |

The rest of each row is "not sure yet". The edition was named in 26% of sure answers on extended editions after 15 seconds and 8% on theatrical ones; the rest gave both places.

### The places most likely to fool it

Random clips mostly land on ordinary sound, so `tests/audio/hard.py` picks the hard places on purpose, 36 per kind (6 per edition), each heard in a TV room, over talk 10 dB under, and at a whisper: sound the map found again **in another film** (the reused themes and cues), sound found again **elsewhere in the same film**, the **quietest** non-silent stretches, and **splices** between shared and edition-only sound.

| Kind | Sure and right after 4 s | after 8 s | after 15 s | Wrong |
|---|---|---|---|---|
| Heard in another film too | 69–92% | 94–97% | 94–97% | 0 |
| Heard elsewhere in the same film | 39–64% | 61–83% | 72–81% | 1 of 864 answers |
| Quietest stretches | 25–81% | 64–92% | 78–100% | 0 |
| Splices | 56–78% | 75–92% | 97% | 0 |

Reused music is not where it errs: a recording that lands on it waits until it hears something only one place has. Sound repeated within a film is the hardest, and a quarter of those recordings were still "not sure" after 15 seconds because some passages repeat for longer than that. The one wrong answer came from a whispered, near-silent stretch of The Fellowship of the Ring theatrical at 1:49:58. It gave the right theatrical place, plus an extended place where the sound does not match (sharpness 2.8 against 8.3): the map could not judge the passage, and 2.8 is 0.34 of 8.3, just above the 0.3 cut-off. A wrong place for the right sound is the only kind of error seen.

No particular sound effect, such as a Wilhelm scream, was singled out. A short effect is mixed with everything else in its scene, and the repeat map catches any reuse that lasts a few seconds.

### No film playing

150 recordings with no film in them (one person talking, a party, fan noise, HVAC hum, synthetic chord music, near-silence), each judged at all 8 lengths, gave 0 sure answers. The highest sharpness any reached was 5.3, against the threshold of 8.

### Other releases

300 recordings of five other releases of The Two Towers (an Amazon WEB-DL, a BHDStudio 720p encode with stereo sound, a HONE WEB-DL extended, and older theatrical and extended Blu-rays), in five of the room conditions, gave 1,788 sure answers and none wrong. Each was judged against where its clean sound matches the reference, so the release's own offset does not count against it. They are placed at the remux position for the same sound, which is 0 to 5 seconds away from the release's own clock.

## Speed

One answer takes a median of 0.2 to 0.4 seconds of CPU time for 2 to 15 seconds of sound, and under 1 second at the 95th percentile. That was measured while five evaluations shared a busy 28-thread machine; alone it is about 0.13 to 0.28 seconds. The search is brute force over every offset of every edition, so the time grows with the length of the films, not with how many answers came before. The GPU is not used. `listen` answers once a second from the latest 20 seconds, so a microphone listener knows the film and place within a few seconds of starting, and keeps up as the film plays. The reference is 65 MB and loads in about 2.5 seconds.

## Where it falls short

- **The edition can take minutes.** Shared scenes cannot name it, by design. An extended edition shows itself during its added scenes (a fifth of its running time) and a theatrical one only at splices and in the few places its mix differs. In simulated sessions the edition came 22 to 179 seconds in, or not within three minutes. An app that needs the edition sooner should ask the user, or carry over the edition from the last time it was heard.
- **Noise makes it wait, not guess.** Over a party 5 dB louder than the film, a fifth of recordings were still not sure after 15 seconds.
- **Sound repeated within a film** can stay ambiguous for longer than 15 seconds; the answer then stays "not sure".
- **Other releases** are placed on the remux timeline, 0 to 5 seconds from their own clock. Matching a viewer's own release to the second needs that release's offset, or a reference built from it.
- **Simulated, not real, microphones.** Rooms, speakers, noise and codecs were simulated; no recording from a real living room was tested.
- **The one wrong answer** shows that a whispered, near-silent passage the map cannot judge can still list an impossible place in the other edition beside the right one.

## Running it

```sh
uv run strider audio-reference docs/json/audio_manifest.json lotr.npz   # once: about 15 min to decode and 30 to 45 min to map on 28 threads
uv run strider identify --reference lotr.npz recording.m4a              # one recording, JSON out
uv run strider listen --reference lotr.npz                              # microphone (pulse); --format avfoundation --device :0 on a Mac
uv run strider listen --reference lotr.npz --file recording.m4a         # replay a recording in real time
```

The reference is 65 MB. To measure again: `tests/audio/simulate.py`, `tests/audio/hard.py` and `tests/audio/nofilm.py` make recordings, `tests/audio/evaluate.py` scores `identify` on them, and `tests/audio/session.py` plays minutes of film into the listen loop.
