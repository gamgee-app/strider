# Which edition is playing, by ear

`strider listen` hears the film through a microphone and says which film is playing, where, and which edition, as soon as the sound proves it. From a random point in any film, film and position come after 2 seconds of the film's own sound, the first moment it answers, in 297 of 300 starts; a median of 3 seconds of listening in a TV room (90% within 7 seconds), and 6 seconds over a party as loud as the film.

The edition can only be told where the editions differ, since most of each film sounds the same in both, so its speed is measured from the first sound of each difference that the two editions do not share. On the film's own sound, untouched, sound only one edition has names it a median of 0 seconds after that sound starts (from the sound just before it), an added or removed scene 3 seconds after, a timing jump of a quarter second or more 2 seconds after, and a one-frame jump (42 ms) 4 seconds after; across all 407 differences the median is 2 seconds, p95 6 seconds and p99 12 seconds, and every one was named, the slowest after 51 seconds. Played into a TV room, the median is 4 seconds and 7 differences pass without naming it within a minute; over a party as loud as the film, the median is 6 seconds and 49 pass. Once it knows where it is, the listener checks every jump between the editions it hears: whether the sound either side runs on unbroken or shifts as the other edition's would.

It never guesses. When the sound is too faint, too noisy, or could come from more than one place, it says it is not sure yet and keeps listening. In shared scenes it gives the position in both editions until the editions part. Across every simulated recording below, 12,336 answers in all, 8,023 were sure and none was wrong.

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
5. **Which edition.** Each edition's sound is mapped in 2-second cells as shared with its counterpart, its own, or unknown (passages too quiet to judge). The counterpart is then scored wherever the map puts this sound in it and wherever the search found anything in it. The edition is named when the recording covers a whole cell of its own sound or a splice (shared cells that sit at different places in the counterpart) and the counterpart matches less than 0.8 times as sharply; or, without that map evidence, when the counterpart matches less than 0.3 times as sharply. If the counterpart matches too faintly to be placed precisely (sharpness under 5) but not weakly enough to rule it out, the answer is "not sure yet". The stretch that carries the evidence must also be heard in the edition being named: its own sound must match there on its own (sharpness 5 or more) and more sharply than at the counterpart's nearby places, and both sides of a splice must match. Without that check a sparse stretch in the other edition could make the whole recording match the wrong edition more sharply, which happened in 3 of about 12,000 windows heard in a simulated TV room before the check was added. On identical audio the counterpart never fell below 0.49 times the best in 200 noisy recordings (median 0.89), while sound the counterpart lacks scored 0.13 to 0.35. When the latest 20 seconds place the film but leave the edition open, the latest 4, 6 and 10 seconds are also placed on their own, shortest first, and one that names the edition at the same place settles it. Just after an edition's own sound starts, most of a 20-second recording is still sound both editions share, so the other edition goes on matching it strongly; where the map cannot judge the new sound, that held the answer back until the shared sound had scrolled out, up to 26 seconds on the film's own sound.
6. **Timing jumps.** Before the map rule, the edition is also checked by timing. When the reference is built, the waveforms of each edition pair are cross-correlated every half second to find their exact offset, and every place it changes and then holds for 4 seconds on each side is stored as a jump, if the matcher sees the same jump within 12 ms in the clean sound. A recording that has at least 3 seconds either side of a jump of 40 ms or more is located to a fraction of a frame on each side. If this edition is playing, the sound after the jump sits where it would without a break; if the counterpart is playing, it sits shifted by the jump. The measured shift must be within 30 ms of one prediction (35% of the jump, when that is less). The listener keeps the last 60 seconds for this check while it matches only the last 20, because the stretch where the editions part can be wider than 14 seconds, and then 20 seconds cannot hold 3 seconds on both sides of it. Both editions' sides of a jump under a quarter second must give the same verdict: at some one-frame jumps only part of the sound moves, and in a room a recording can read as unbroken from either side. The one exception is a side where the sound both before and after the jump matches at a sharpness of 15 or more, almost twice the bar for being sure of the place; that side settles the jump alone. The counterpart's side is read wherever the jumps and the map place the recording in it, and two readings that disagree leave it unproven. A jump of a quarter second or more moves all the sound by many frames and is settled from one side, with one more check: where the other edition adds a scene at the jump, its version of what follows never appears in this edition, so the sound must also match this edition's continuation more sharply than 1.25 times the other edition's continuation. Without it, the theatrical side of a 23-second Return of the King extended scene read the start of that scene as theatrical's own continuation, at a sharpness of 5 against 21 in the extended, and named the wrong edition once in 407 differences. The build also reads each side of each small jump on the clean sound, and a side whose clean reading moves by less than half the jump is not read at all; 6 of the 310 sides of the 155 usable jumps are dropped this way, among them a Two Towers jump that reads 10 ms where 41 ms is predicted.

Positions are on the timeline of the 2160p remuxes, the same timeline as Gamgee's chapter and difference data. Other releases play the same sound a few seconds earlier or later (the Amazon WEB-DL about 2 s, the older extended Blu-ray up to 5 s after a gap), which the seekcheck work already found; the listener reports where the sound is in the reference, so a player on another release would need its own offset applied, or a reference built from that release.

## Measured on simulated living rooms

Recordings were made by playing stretches of the films through a simulated speaker into a simulated room (`tests/audio/simulate.py`): TV, laptop and phone speakers with their band limits and distortion; rooms with 0.25 to 0.9 s of reverberation and the microphone 1.5 m or more away; noise from a person talking, four people talking, a fan, or HVAC hum, at the signal-to-noise ratio in the condition's name; a low playback level with the microphone's own noise floor; and an Opus voice codec. Speech came from LibriSpeech. 60 recordings per condition, 10 from each edition, at random places.

Share of recordings answered sure and right, after each length of listening. **No sure answer in these 5,280 was wrong.**

| Condition | 2 s | 3 s | 4 s | 6 s | 8 s | 10 s | 15 s |
|---|---|---|---|---|---|---|---|
| clean (straight from the file) | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| TV in a room | 50% | 78% | 85% | 97% | 97% | 97% | 98% |
| TV, one person talking 10 dB under | 40% | 58% | 68% | 82% | 93% | 90% | 95% |
| TV, one person talking as loud as the film | 25% | 55% | 60% | 80% | 87% | 92% | 92% |
| TV, a party as loud as the film | 17% | 28% | 37% | 48% | 68% | 77% | 90% |
| TV, a party 5 dB louder than the film | 3% | 12% | 17% | 42% | 55% | 67% | 78% |
| TV, party, through an Opus voice codec | 12% | 25% | 42% | 63% | 78% | 75% | 87% |
| TV, fan noise 5 dB under | 22% | 40% | 48% | 68% | 80% | 87% | 87% |
| TV at a whisper (−55 dBFS) | 27% | 52% | 63% | 83% | 87% | 87% | 92% |
| Laptop speaker, HVAC hum | 53% | 62% | 78% | 85% | 92% | 93% | 98% |
| Phone speaker, talking | 43% | 63% | 72% | 88% | 95% | 93% | 93% |

The rest of each row is "not sure yet". The edition was named in 26% of sure answers on extended editions after 15 seconds and 8% on theatrical ones; the rest gave both places.

### The places most likely to fool it

Random clips mostly land on ordinary sound, so `tests/audio/hard.py` picks the hard places on purpose, 36 per kind (6 per edition), each heard in a TV room, over talk 10 dB under, and at a whisper: sound the map found again **in another film** (the reused themes and cues), sound found again **elsewhere in the same film**, the **quietest** non-silent stretches, and **splices** between shared and edition-only sound.

| Kind | Sure and right after 4 s | after 8 s | after 15 s | Wrong |
|---|---|---|---|---|
| Heard in another film too | 69–92% | 94–97% | 94–97% | 0 |
| Heard elsewhere in the same film | 36–58% | 56–81% | 69–78% | 0 |
| Quietest stretches | 25–81% | 64–92% | 78–100% | 0 |
| Splices | 50–69% | 64–92% | 83–97% | 0 |

Reused music is not where it errs: a recording that lands on it waits until it hears something only one place has. Sound repeated within a film is the hardest, and a quarter to a third of those recordings were still "not sure" after 15 seconds because some passages repeat for longer than that.

One whispered, near-silent stretch of The Fellowship of the Ring theatrical, at 1:49:58, used to give a wrong answer. The answer named the right theatrical place, but put the extended edition 126 ms from where it plays that sound, because the extended match there scored only 2.8. Any random place scores up to 4.2 by chance (4,800 tries), so a match that faint neither shows the other edition lacks the sound nor where it has it. The answer now stays "not sure" until the other edition matches at 5 or more, or the edition is proven. The floor was first set at 4, just under chance; then a recording over a party put the extended edition 0.21 s off from a match of 4.5, so it was raised to 5, the sharpness the proving stretch must also reach. Each step held back under 1% of sure answers that left the edition open.

No particular sound effect, such as a Wilhelm scream, was singled out. A short effect is mixed with everything else in its scene, and the repeat map catches any reuse that lasts a few seconds.

### No film playing

150 recordings with no film in them (one person talking, a party, fan noise, HVAC hum, synthetic chord music, near-silence), each judged at all 8 lengths, gave 0 sure answers. The highest sharpness any reached was 5.3, against the threshold of 8.

### Other releases

300 recordings of five other releases of The Two Towers (an Amazon WEB-DL, a BHDStudio 720p encode with stereo sound, a HONE WEB-DL extended, and older theatrical and extended Blu-rays), in five of the room conditions, gave 1,761 sure answers and none wrong. Each was judged against where its clean sound matches the reference, so the release's own offset does not count against it. They are placed at the remux position for the same sound, which is 0 to 5 seconds away from the release's own clock.

## How long it takes to know

`tests/audio/timing.py` plays each film into a simulated room and answers once a second, as `listen` does. All times are seconds of listening. "Never" counts starts not answered in time; they count as slowest in the percentiles, and the mean leaves them out. No answer in these runs named a wrong film, place or edition.

### Film and place: a few seconds

960 starts, 20 per edition in each condition, spread evenly across each film, and 300 more (50 per edition) on the film's own sound, untouched by any room, speaker, noise or level change. The first answer comes after 2 seconds of sound, so 2 s is the fastest possible:

| Condition | median | p90 | p95 | p99 | min | mean | slowest answered | never sure within 40 s |
|---|---|---|---|---|---|---|---|---|
| The film's own sound, untouched (300 starts) | 2 s | 2 s | 2 s | 2 s | 2 s | 2.1 s | 21 s | 0 of 300 |
| Clean, straight from the file | 2 s | 2 s | 2 s | 4 s | 2 s | 2 s | 5 s | 0 of 120 |
| TV in a room | 3 s | 7 s | 10 s | 40 s | 2 s | 4 s | 40 s | 1 of 120 |
| TV, talk 10 dB under | 3 s | 8 s | 10 s | 16 s | 2 s | 4 s | 23 s | 0 of 120 |
| TV, talk as loud as the film | 4 s | 12 s | 17 s | >40 s | 2 s | 6 s | 33 s | 2 of 120 |
| TV, party as loud as the film | 6 s | 28 s | 37 s | >40 s | 2 s | 9 s | 37 s | 6 of 120 |
| TV at a whisper | 6 s | 20 s | 28 s | >40 s | 2 s | 8 s | 30 s | 3 of 120 |
| Laptop speaker, HVAC hum | 3 s | 6 s | 10 s | 28 s | 2 s | 4 s | 28 s | 1 of 120 |
| Phone speaker, talk | 3 s | 8 s | 11 s | 34 s | 2 s | 4 s | 34 s | 1 of 120 |
| All conditions | 3 s | 12 s | 20 s | >40 s | 2 s | 5 s | 40 s | 14 of 960 |

By edition, over all conditions, the six editions are alike: median 3 s, p90 10 to 13 s, p95 15 to 25 s, 1 to 3 of 160 starts never sure within 40 s, which puts p99 past 40 s for five of them (30 s for Two Towers extended).

### Edition: seconds after a difference plays

`tests/audio/timing.py difference` takes every difference between the editions, 407 across the six: 232 added or removed scenes, 78 timing jumps under 2 s, and 97 stretches of sound only one edition has where the timing does not jump. Time counts from the first sound of the difference that the two editions do not share, found in the clean sound of both editions: for a timing jump, the moment that best splits the sound peaks the other edition has at the offset before the jump from those it lacks or has at the offset after; for sound only one edition has, the edge of the 2-second map, refined to within a cell where the cell before is shared. Its median is 1.2 seconds after where the editions' timing stops lining up, and up to 18 seconds after, at cuts with a lead-in of re-edited but shared sound. For each difference, the simulated room plays up to 20 seconds of film before that sound (starting after the previous difference, so the listener has not heard that one), and the listener answers once a second, as `listen` does, until 60 seconds after. In 51 TV-room cases and 13 party cases the listener named the edition at or before that sound, from sound just before it that the other edition mixes differently; those count as 0 seconds. "Soonest" is when the timing check can first see a jump: 3 seconds after the timing holds again. "Never" is not named within 60 seconds. Differences never named count as slower than every named one, neither dropped nor capped at 60 s, so a percentile that falls among them reads ">60 s"; film and place are counted the same way at 40 s. With 8 to 40 differences in a row, p95 and p99 are its slowest one or two.

The film's own sound, untouched, no edition named wrongly in 407:

| Difference | count | median | p90 | p95 | p99 | slowest named | never named within 60 s | soonest possible |
|---|---|---|---|---|---|---|---|---|
| Sound only one edition has | 97 | 0 s | 2 s | 2 s | 4 s | 4 s | 0 |  |
| Added or removed scene (2 s or more) | 232 | 3 s | 5 s | 6 s | 8 s | 10 s | 0 |  |
| Jump of 0.25 to 2 s | 30 | 2 s | 3 s | 5 s | 6 s | 6 s | 0 | 5 s |
| Jump of 0.1 to 0.25 s | 8 | 0 s | 3 s | 3 s | 3 s | 3 s | 0 | 6 s |
| One-frame jump (under 0.1 s) | 40 | 4 s | 12 s | 14 s | 51 s | 51 s | 0 | 5 s |
| All differences | 407 | 2 s | 5 s | 6 s | 12 s | 51 s | 0 |  |

On the untouched sound, 129 of the 407 were named at or before the first differing sound the reference finds, from sound just before it that the other edition mixes differently or from the latest few seconds placed on their own. The two slow one-frame jumps, Two Towers theatrical 4:55 (50 s) and extended 6:53 (51 s), follow another jump 7 seconds earlier, which moves the sound one frame the other way, so the test starts listening only 2 seconds before them, too little for the 3 seconds the timing check needs before a jump. Played from earlier, the film names its edition at the jump before, within 8 seconds of it.

TV in a room, no edition named wrongly in 407:

| Difference | count | median | p90 | p95 | p99 | slowest named | never named within 60 s | soonest possible |
|---|---|---|---|---|---|---|---|---|
| Sound only one edition has | 97 | 2 s | 6 s | 17 s | 52 s | 52 s | 0 |  |
| Added or removed scene (2 s or more) | 232 | 4 s | 7 s | 10 s | 26 s | 46 s | 1 |  |
| Jump of 0.25 to 2 s | 30 | 3 s | 6 s | 6 s | 6 s | 6 s | 0 | 5 s |
| Jump of 0.1 to 0.25 s | 8 | 12 s | 32 s | 32 s | 32 s | 32 s | 0 | 6 s |
| One-frame jump (under 0.1 s) | 40 | 7 s | >60 s | >60 s | >60 s | 57 s | 6 | 5 s |
| All differences | 407 | 4 s | 10 s | 18 s | >60 s | 57 s | 7 |  |

TV with a party as loud as the film, no edition named wrongly in 407:

| Difference | count | median | p90 | p95 | p99 | slowest named | never named within 60 s | soonest possible |
|---|---|---|---|---|---|---|---|---|
| Sound only one edition has | 97 | 13 s | >60 s | >60 s | >60 s | 60 s | 22 |  |
| Added or removed scene (2 s or more) | 232 | 6 s | 30 s | >60 s | >60 s | 47 s | 12 |  |
| Jump of 0.25 to 2 s | 30 | 5 s | 19 s | >60 s | >60 s | 23 s | 2 | 5 s |
| Jump of 0.1 to 0.25 s | 8 | 22 s | >60 s | >60 s | >60 s | 32 s | 3 | 6 s |
| One-frame jump (under 0.1 s) | 40 | 18 s | >60 s | >60 s | >60 s | 57 s | 10 | 5 s |
| All differences | 407 | 6 s | >60 s | >60 s | >60 s | 60 s | 49 |  |

Sound only one edition has is the quickest in a TV room, because a few seconds of it are enough for the matcher; a party as loud as the film masks it most (median 13 seconds, 22 of 97 not within a minute), while cuts and larger jumps, which only need the sound either side to be placed, slow down least. Jumps of a quarter second or more are named a median of 2 to 5 seconds after their first differing sound in every condition. The slowest added or removed scenes in a TV room are a cut in Fellowship theatrical at 2:23:09, not named within a minute, Return of the King extended's end credits, whose music also plays in the theatrical credits at another point (46 seconds), and a cut in Fellowship theatrical at 1:49:52 that falls in a passage too quiet for the map to judge (26 seconds). Smaller jumps lag in a room, because both editions' sides must agree unless one reads very sharply, and at many of them one side cannot be read: the other edition's sound only partly moves, matches its own copy weakly, or moves by less than half the jump even in the clean sound. In Fellowship theatrical at 6:03, the extended copy of the same sound matches at a sharpness of 2, against 42 in the theatrical. At Two Towers theatrical 12:48, the theatrical side's clean reading moves by only 43% of the jump, so it used to wait for the next difference and was named after 37 seconds; the extended side reads at a sharpness of 19 to 28, which now settles it alone, after 5 seconds on the film's own sound. Letting any side decide alone, at the ordinary sharpness of 8, named the wrong edition 4 times in stress tests: at Fellowship theatrical 2:22:42 the theatrical side read a 0.13 s jump as unbroken while the extended played, although its clean reading shows 92% of that jump. On the saved stress recordings, a bar of 5 or 6 still let wrong verdicts through and a bar of 10 did not; 15 leaves a margin.

Between the theatrical and extended remuxes there are 52 timing jumps in The Fellowship of the Ring, 65 in The Two Towers and 56 in The Return of the King. 155 are 40 ms or more and are used, 20 of them under 0.1 s, and 32 sit where the 2-second map shows no difference. The 18 under 40 ms are left alone, as a noisy recording cannot measure them reliably. Many Two Towers jumps come in pairs a few seconds apart that move the sound one frame forward and back. The timing check was stress-tested in six rooms, on clean sound and on the film's own untouched sound, with recordings of up to 60 seconds across every usable jump, read from each edition's place: 8 recordings per jump in each condition, 24 for jumps under a quarter second. Of 44,672 verdicts, 30,980 were right, the rest undecided, none wrong.

Random starts gave no wrong edition either: a start every 12 seconds through each whole film in a TV room and every 24 seconds with a party, 9,605 in all, each listened to until the edition was named (`timing.py edition`). After the last change to the timing rules, every one of those recordings that spans a timing jump was answered again, and none named a wrong edition.

Two other differences in the sound do not help. Half the shared stretches of Fellowship differ between editions as mono waveforms, but their spectrogram peaks are the same: a recording matches the other edition at a median 0.82 to 0.87 of its own sharpness, just as where the waveforms are identical. A level difference alone does not move spectrogram peaks, which are the loudest points of each small patch. So in the shared stretches with no jump, up to 41 minutes at a time, nothing a microphone hears separates the editions.

## Speed

One answer takes a median of 0.2 to 0.4 seconds of CPU time for 2 to 15 seconds of sound, and under 1 second at the 95th percentile. That was measured with several evaluations sharing the orb's 4 CPU cores; alone it is about 0.13 to 0.28 seconds. The search is brute force over every offset of every edition, so the time grows with the length of the films, not with how many answers came before. The GPU is not used. `listen` answers once a second from the latest 20 seconds, so a microphone listener knows the film and place within a few seconds of starting, and keeps up as the film plays. The reference is 65 MB and loads in about 2.5 seconds.

## Where it falls short

- **The edition needs a difference.** Shared stretches with no jump cannot name it, and from the microphone alone nothing else can; Return of the King has shared stretches of up to 41 minutes. After the last difference of a theatrical edition, in its last few minutes, it never comes.
- **Jumps under a quarter second are slow in a room and sometimes missed.** On the film's own sound every one is named, one-frame jumps a median of 4 seconds after, p90 12 seconds. In a TV room, one-frame jumps took a median of 7 seconds and 6 of 40 were not named within a minute, and jumps of 0.1 to 0.25 s a median of 12 seconds. Over a party as loud as the film, the medians were 18 and 22 seconds, with 10 of 40 and 3 of 8 not named within a minute. Both editions' sides must agree unless one reads at a sharpness of 15 or more, because one side alone at the ordinary bar named the wrong edition in stress tests. The listener then waits for the next difference. At Two Towers theatrical 12:40 the sound peaks show only 16% and 47% of the jump even in the clean sound, so it cannot be proven on its own and is named with the next jump, 9 seconds later; proving it would need a measure of the waveform rather than its peaks.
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

The reference is 65 MB. To measure again: `tests/audio/simulate.py`, `tests/audio/hard.py` and `tests/audio/nofilm.py` make recordings, `tests/audio/evaluate.py` scores `identify` on them, `tests/audio/timing.py` measures how long the listener takes (to the film and place from a start, and to the edition from each difference), and `tests/audio/session.py` plays minutes of film into the listen loop.
