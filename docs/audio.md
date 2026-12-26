# Which edition is playing, by ear

`strider listen` hears the film through a microphone and says which film is playing, where, and which edition, as soon as the sound proves it. From a random point in any film, film and position come after a median of 3 seconds of listening in a TV room (90% within 7 seconds), and 6 seconds over a party as loud as the film. The edition comes when the sound first proves it, a median of 2.4 minutes in a TV room (90% within 9.6 minutes), because most of each film sounds the same in both editions. The sound itself cannot prove it sooner than a median of 2.2 minutes. Besides added scenes and splices, the listener uses every timing jump between the editions, down to a single film frame (42 ms) trimmed or added: once it knows where it is, it checks whether the sound either side of each jump runs on unbroken or shifts as the other edition's would.

It never guesses. When the sound is too faint, too noisy, or could come from more than one place, it says it is not sure yet and keeps listening. In shared scenes it gives the position in both editions until the editions part. Across every simulated recording below, 12,336 answers in all, 8,102 were sure and none was wrong, rechecked with the timing jumps in use.

The rest covers how it works, how it was measured, how fast it is, and where it falls short.

## Shared scenes carry the same sound in both editions

Most of each theatrical edition is also in its extended edition, with the same sound. In The Fellowship of the Ring half of the shared stretches differ as mono waveforms (the channels are mixed down with different phase), but their spectrogram peaks are the same: a recording of one matches the other edition at a median 0.82 to 0.90 of its own sharpness, the same as where the waveforms are identical. No microphone can tell them apart, so a few seconds of a shared scene cannot name the edition. What can is sound one edition lacks, or a splice, where the theatrical edition carries on and the extended edition jumps to an added scene.

| Film | Theatrical shared with extended | Extended sound the theatrical lacks |
|---|---|---|
| The Fellowship of the Ring | 92% (6 min its own, 9 min too quiet to judge) | 45 min (20%), 21 min too quiet to judge |
| The Two Towers | 96% (2 min its own, 4 min too quiet) | 50 min (21%), 18 min too quiet |
| The Return of the King | 97% (3 min its own, 4 min too quiet) | 57 min (22%), 11 min too quiet |

So an extended edition shows itself whenever an added scene plays, about a fifth of its running time. A theatrical edition, which has almost no sound of its own, shows itself at the splices, where it plays straight on past a point at which the extended edition adds a scene. The listener keeps the last 20 seconds and checks whether the counterpart could have played them without a break.

## The same music in many places

The score reuses its themes across all three films, and some cues and effects are reused outright. When the reference is built, every 4-second window of each edition is searched against all six editions, and every other place where the same sound recurs is recorded: 415 to 849 windows per edition, of which 14 to 69 are heard in another film. A recording that lands on one of these is checked against every known copy, not only the places the search happened to rank highly, and stays "not sure yet" until it runs long enough to include sound that only one place has. Shared scenes between the two editions are held apart from true repeats by order: the longest chain of shared runs in film order is the edition pair's common timeline, and anything matched out of order is a repeat.

Themes that are only similar (the same melody in a new arrangement, key or tempo) are not the same peaks at the same times, so they score like unrelated sound, under the threshold.

## How a recording is placed

1. **Peaks.** The sound is reduced to the peaks of its spectrogram between 250 Hz and 3.8 kHz, every 16 ms: the loudest points in small patches of time and frequency. Peaks survive room echo, background noise, small speakers and voice codecs better than anything else in the sound. The band skips the bass that small speakers lose and the treble that rooms and phone microphones lose.
2. **Every place is tried.** The recording's peaks are slid along all six editions, about 21 hours of sound, and at every offset the matcher counts how many land on or beside an edition's peaks. This is a brute-force search over 4.8 million offsets, packed into 64-bit words so that one instruction compares 64 frequencies. Unlike Shazam-style hashing of peak pairs, which I tried first, it needs only single peaks to survive, and it cannot miss a place because a hash bucket overflowed.
3. **The best places are confirmed.** The 40 best offsets in each edition are rescored against the same place shifted by 0.13 to 0.64 seconds. A true alignment is a sharp spike; sustained music or noise that merely resembles the recording scores about as well at any shift. The spike's height over the shifted scores, in standard deviations, is the match's sharpness.
4. **Sure or not.** A place is reported only when its sharpness is at least 8 and at least 3 above any place that is not the same sound. Sound from no film at all never scored above 5.3. Reused cues and lookalike passages fall under the second rule: the answer is "not sure yet" until the recording runs long enough to tell them apart.
5. **Which edition.** Each edition's sound is mapped in 2-second cells as shared with its counterpart, its own, or unknown (passages too quiet to judge). The counterpart is then scored wherever the map puts this sound in it and wherever the search found anything in it. The edition is named when the recording covers a whole cell of its own sound or a splice (shared cells that sit at different places in the counterpart) and the counterpart matches less than 0.8 times as sharply; or, without that map evidence, when the counterpart matches less than 0.3 times as sharply. If the counterpart matches more weakly than chance allows (sharpness under 4) but not weakly enough to rule it out, the answer is "not sure yet". The stretch that carries the evidence must also be heard in the edition being named: its own sound must match there on its own (sharpness 5 or more) and more sharply than at the counterpart's nearby places, and both sides of a splice must match. Without that check a sparse stretch in the other edition could make the whole recording match the wrong edition more sharply, which happened in 3 of about 12,000 windows heard in a simulated TV room before the check was added. On identical audio the counterpart never fell below 0.49 times the best in 200 noisy recordings (median 0.89), while sound the counterpart lacks scored 0.13 to 0.35.
6. **Timing jumps.** Before the map rule, the edition is also checked by timing. When the reference is built, the waveforms of each edition pair are cross-correlated every half second to find their exact offset, and every place it changes and then holds for 4 seconds on each side is stored as a jump, if the matcher sees the same jump within 12 ms in the clean sound. A recording that has at least 3 seconds either side of a jump of 40 ms or more is located to a fraction of a frame on each side. If this edition is playing, the sound after the jump sits where it would without a break; if the counterpart is playing, it sits shifted by the jump. The measured shift must be within 30 ms of one prediction (35% of the jump, when that is less), and the sound must match there at least 2 sharper than at the other. Both editions' sides of the jump must give the same verdict, because at some one-frame jumps only part of the sound moves and a noisy recording then looks unbroken from both sides; a jump of a quarter second or more, which moves all the sound by many frames, is settled from one side. Without the two-sided rule 9 of about 2,900 verdicts were wrong in a stress test; with it none was.

Positions are on the timeline of the 2160p remuxes, the same timeline as Gamgee's chapter and difference data. Other releases play the same sound a few seconds earlier or later (the Amazon WEB-DL about 2 s, the older extended Blu-ray up to 5 s after a gap), which the seekcheck work already found; the listener reports where the sound is in the reference, so a player on another release would need its own offset applied, or a reference built from that release.

## Measured on simulated living rooms

Recordings were made by playing stretches of the films through a simulated speaker into a simulated room (`tests/audio/simulate.py`): TV, laptop and phone speakers with their band limits and distortion; rooms with 0.25 to 0.9 s of reverberation and the microphone 1.5 m or more away; noise from a person talking, four people talking, a fan, or HVAC hum, at the signal-to-noise ratio in the condition's name; a low playback level with the microphone's own noise floor; and an Opus voice codec. Speech came from LibriSpeech. 60 recordings per condition, 10 from each edition, at random places.

Share of recordings answered sure and right, after each length of listening. **No sure answer in these 5,280 was wrong.**

| Condition | 2 s | 3 s | 4 s | 6 s | 8 s | 10 s | 15 s |
|---|---|---|---|---|---|---|---|
| clean (straight from the file) | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| TV in a room | 50% | 80% | 85% | 97% | 97% | 97% | 98% |
| TV, one person talking 10 dB under | 42% | 58% | 68% | 82% | 93% | 92% | 95% |
| TV, one person talking as loud as the film | 27% | 57% | 65% | 82% | 87% | 92% | 92% |
| TV, a party as loud as the film | 17% | 28% | 38% | 48% | 68% | 78% | 90% |
| TV, a party 5 dB louder than the film | 3% | 13% | 18% | 42% | 55% | 67% | 78% |
| TV, party, through an Opus voice codec | 12% | 25% | 42% | 63% | 78% | 77% | 87% |
| TV, fan noise 5 dB under | 22% | 42% | 48% | 68% | 82% | 87% | 88% |
| TV at a whisper (−55 dBFS) | 27% | 52% | 63% | 83% | 87% | 87% | 92% |
| Laptop speaker, HVAC hum | 53% | 62% | 78% | 85% | 92% | 93% | 98% |
| Phone speaker, talking | 43% | 63% | 75% | 90% | 95% | 93% | 93% |

The rest of each row is "not sure yet". The edition was named in 26% of sure answers on extended editions after 15 seconds and 7% on theatrical ones; the rest gave both places.

### The places most likely to fool it

Random clips mostly land on ordinary sound, so `tests/audio/hard.py` picks the hard places on purpose, 36 per kind (6 per edition), each heard in a TV room, over talk 10 dB under, and at a whisper: sound the map found again **in another film** (the reused themes and cues), sound found again **elsewhere in the same film**, the **quietest** non-silent stretches, and **splices** between shared and edition-only sound.

| Kind | Sure and right after 4 s | after 8 s | after 15 s | Wrong |
|---|---|---|---|---|
| Heard in another film too | 69–92% | 94–97% | 94–97% | 0 |
| Heard elsewhere in the same film | 39–61% | 58–81% | 72–81% | 0 |
| Quietest stretches | 25–81% | 64–92% | 78–100% | 0 |
| Splices | 53–75% | 69–92% | 94–97% | 0 |

Reused music is not where it errs: a recording that lands on it waits until it hears something only one place has. Sound repeated within a film is the hardest, and a quarter of those recordings were still "not sure" after 15 seconds because some passages repeat for longer than that.

One whispered, near-silent stretch of The Fellowship of the Ring theatrical, at 1:49:58, used to give a wrong answer. The answer named the right theatrical place, but put the extended edition 126 ms from where it plays that sound, because the extended match there scored only 2.8. Any random place scores up to 4.2 by chance (4,800 tries), so a match that faint neither shows the other edition lacks the sound nor where it has it. The answer now stays "not sure" until the other edition matches at 4 or more, or the edition is proven. That held back 60 of the earlier sure answers as well (0.7%); every one of those recordings was sure and right again a median of 1 second later.

No particular sound effect, such as a Wilhelm scream, was singled out. A short effect is mixed with everything else in its scene, and the repeat map catches any reuse that lasts a few seconds.

### No film playing

150 recordings with no film in them (one person talking, a party, fan noise, HVAC hum, synthetic chord music, near-silence), each judged at all 8 lengths, gave 0 sure answers. The highest sharpness any reached was 5.3, against the threshold of 8.

### Other releases

300 recordings of five other releases of The Two Towers (an Amazon WEB-DL, a BHDStudio 720p encode with stereo sound, a HONE WEB-DL extended, and older theatrical and extended Blu-rays), in five of the room conditions, gave 1,774 sure answers and none wrong. Each was judged against where its clean sound matches the reference, so the release's own offset does not count against it. They are placed at the remux position for the same sound, which is 0 to 5 seconds away from the release's own clock.

## How long it takes to know

`tests/audio/timing.py` plays each film into a simulated room from many starting points and answers once a second, as `listen` does. All times are seconds or minutes of listening. "Never" counts starts not answered (within 40 s for film and place, before the film ends for the edition); they count as slowest in the percentiles, and the mean leaves them out. No answer in these runs was wrong.

### Film and place: a few seconds

960 starts, 20 per edition in each condition, spread evenly across each film:

| Condition | min | median | mean | p90 | p95 | max | never |
|---|---|---|---|---|---|---|---|
| Clean, straight from the file | 2 s | 2 s | 2 s | 2 s | 2 s | 4 s | 0 of 120 |
| TV in a room | 2 s | 3 s | 4 s | 7 s | 10 s | 40 s | 1 |
| TV, talk 10 dB under | 2 s | 3 s | 4 s | 7 s | 10 s | 22 s | 0 |
| TV, talk as loud as the film | 2 s | 4 s | 6 s | 11 s | 17 s | 33 s | 2 |
| TV, party as loud as the film | 2 s | 6 s | 9 s | 28 s | 37 s | 37 s | 6 |
| TV at a whisper | 2 s | 5 s | 8 s | 19 s | 28 s | 30 s | 3 |
| Laptop speaker, HVAC hum | 2 s | 3 s | 4 s | 6 s | 10 s | 28 s | 1 |
| Phone speaker, talk | 2 s | 3 s | 4 s | 7 s | 11 s | 34 s | 1 |

By edition, over all conditions, the six editions are alike: median 3 s, p90 10 to 13 s, p95 15 to 25 s, 1 to 3 of 160 starts never sure within 40 s.

### Edition: minutes, close to what the sound allows

A start every 12 s across each whole film in a TV room (6,402 starts), and every 24 s with a party as loud as the film (3,203 starts). Only these two rooms were run for the edition, as each takes about an hour on the orb's 4 cores; for film and place the other conditions fall between them or close to the TV room. Next to them is the earliest point the sound allows: the moment the sound heard first includes sound only this edition has, passes a splice, or passes a timing jump of 40 ms or more with sound heard before it, plus 1 second to hear it.

| Edition | TV room median | p90 | p95 | max | never | Party median | p90 | never | Earliest median | p90 | p95 | max |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Fellowship theatrical | 3.3 min | 9.9 | 11.6 | 15.0 | 12 of 888 | 4.5 | 18.0 | 6 of 444 | 3.1 | 9.7 | 11.5 | 14.9 |
| Fellowship extended | 2.1 | 8.7 | 10.5 | 14.9 | 0 | 2.3 | 9.9 | 0 | 1.9 | 8.6 | 10.3 | 14.8 |
| Two Towers theatrical | 2.7 | 9.1 | 11.3 | 14.7 | 14 of 893 | 3.3 | 12.5 | 28 of 447 | 2.5 | 9.0 | 11.0 | 14.6 |
| Two Towers extended | 1.6 | 7.9 | 9.9 | 14.9 | 2 | 2.0 | 8.3 | 1 | 1.4 | 7.8 | 9.8 | 14.9 |
| Return of the King theatrical | 3.1 | 21.0 | 31.0 | 40.4 | 3 | 4.0 | 22.7 | 2 | 2.9 | 20.7 | 30.7 | 40.3 |
| Return of the King extended | 1.9 | 15.0 | 28.2 | 41.2 | 0 | 2.0 | 15.1 | 0 | 1.8 | 14.9 | 28.1 | 41.1 |
| All | 2.4 | 9.6 | 14.0 | 41.2 | 31 of 6,402 | 2.8 | 12.9 | 37 of 3,203 | 2.2 | 9.5 | 13.8 | 41.1 |

The shortest time was the shortest window measured, 8 seconds, from starts inside an added scene. The mean was 4.2 minutes in a TV room and 5.0 with a party. The sound never proves the edition after the last difference of a theatrical edition (12 Fellowship starts, 13 Two Towers starts and 2 Return of the King starts in the TV room run), which is why "never" is not zero even for the earliest point. Return of the King has the longest waits because it has the longest unbroken shared stretches, up to 41 minutes with no added scene, splice or jump. In a TV room the tool is within 0.2 minutes of the earliest point at the median and p90, and nearly all of its "never" starts are ones the sound itself cannot settle.

### Timing jumps bring the edition sooner in the tail

The 2-second map sees added scenes and splices, but not every place where one edition trims or adds a few frames. The timing jumps do. Between the theatrical and extended remuxes there are 52 jumps in The Fellowship of the Ring, 65 in The Two Towers and 56 in The Return of the King. 155 of them are 40 ms or more and are used; 20 of those are under 0.1 s, down to a single frame, and 32 are at places the map shows no difference. The 18 under 40 ms are left alone, as a noisy recording cannot measure them reliably. Many Two Towers jumps come in pairs a few seconds apart that move the sound one frame forward and back.

| | Before timing jumps | With timing jumps |
|---|---|---|
| TV room, median | 2.5 min | 2.4 min |
| TV room, p90 / p95 | 10.4 / 18.0 min | 9.6 / 14.0 min |
| TV room, never named | 84 of 6,402 | 31 of 6,402 |
| Fellowship theatrical, TV room p90 / never | 12.2 min / 65 | 9.9 min / 12 |
| Party, median / p90 | 2.9 / 13.9 min | 2.8 / 12.9 min |
| Party, never named | 63 of 3,203 | 37 of 3,203 |
| Earliest the sound allows, median / p90 | 2.3 / 9.6 min | 2.2 / 9.5 min |

The median barely moves, because most jumps sit next to a splice the map already had. The gain is in the tail, almost all of it theatrical editions in noise. A splice proves a theatrical edition only while the latest 20 seconds still hold both sides of it, and noise could spoil those few answers; then the listener waited for the next splice, sometimes many minutes later (52 TV-room starts missed the splice at 2:55:12 in Fellowship theatrical). A jump gives another chance at each such place, and more places to be proven.

The timing rule was stress-tested on its own: 8 recordings across each usable jump from each edition, in five rooms (TV room, a party as loud as the film and 5 dB louder, pink noise, and a whisper), each judged from both editions' places. Of 13,360 verdicts, 7,509 named the right edition, the rest said nothing, and **none was wrong**, including 561 right on jumps under 0.1 s. In the TV room 75% of verdicts were decided; with a party 5 dB louder, 41%.

Two other differences in the sound do not help. Half the shared stretches of Fellowship differ between editions as mono waveforms, but their spectrogram peaks are the same: a recording matches the other edition at a median 0.82 to 0.87 of its own sharpness, just as where the waveforms are identical. A level difference alone does not move spectrogram peaks, which are the loudest points of each small patch. So in the shared stretches with no jump, up to 41 minutes at a time, nothing a microphone hears separates the editions.

## Speed

One answer takes a median of 0.2 to 0.4 seconds of CPU time for 2 to 15 seconds of sound, and under 1 second at the 95th percentile. That was measured with several evaluations sharing the orb's 4 CPU cores; alone it is about 0.13 to 0.28 seconds. The search is brute force over every offset of every edition, so the time grows with the length of the films, not with how many answers came before. The GPU is not used. `listen` answers once a second from the latest 20 seconds, so a microphone listener knows the film and place within a few seconds of starting, and keeps up as the film plays. The reference is 65 MB and loads in about 2.5 seconds.

## Where it falls short

- **The edition takes minutes.** Shared scenes with no jump in them cannot name it, and from the microphone alone nothing else can. In a TV room it came a median of 2.4 minutes in, 90% within 9.6 minutes, close to the 2.2 and 9.5 the sound allows. From starts after the last difference of a theatrical edition, in the last 3 minutes of Fellowship and Two Towers and the last minute of Return of the King, it never comes. Over a party, Two Towers theatrical was still not named from 28 of 447 starts, against 13 the sound cannot settle.
- **Noise makes it wait, not guess.** Over a party 5 dB louder than the film, a fifth of recordings were still not sure after 15 seconds.
- **Sound repeated within a film** can stay ambiguous for longer than 15 seconds; the answer then stays "not sure".
- **Other releases** are placed on the remux timeline, 0 to 5 seconds from their own clock. Matching a viewer's own release to the second needs that release's offset, or a reference built from it.
- **Simulated, not real, microphones.** Rooms, speakers, noise and codecs were simulated; no recording from a real living room was tested.

## Running it

```sh
uv run strider audio-reference docs/json/audio_manifest.json lotr.npz   # once: about 15 min to decode and 30 to 45 min to map on 28 threads
uv run strider identify --reference lotr.npz recording.m4a              # one recording, JSON out
uv run strider listen --reference lotr.npz                              # microphone (pulse); --format avfoundation --device :0 on a Mac
uv run strider listen --reference lotr.npz --file recording.m4a         # replay a recording in real time
```

The reference is 65 MB. To measure again: `tests/audio/simulate.py`, `tests/audio/hard.py` and `tests/audio/nofilm.py` make recordings, `tests/audio/evaluate.py` scores `identify` on them, and `tests/audio/session.py` plays minutes of film into the listen loop.
