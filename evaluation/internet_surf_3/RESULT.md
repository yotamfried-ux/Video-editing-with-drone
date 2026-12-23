# Result: internet-surf-3 (river waves, filmed by hand from the bank)

Labels and pass criteria were locked in `labels.json` before the first run. Code: `e0255d9c`. Cost: $0.23 for four clips.

| Criterion | Result |
|---|---|
| Ends without an error, every clip has an outcome | met (exit 0) |
| No wrong reel is published | met: 1 published and correct, 0 mixed |
| At least 3 of 4 rides found | met: 4 of 4 |

**PASSED.** This is the first set from another place, camera and kind of wave than the ones the pipeline was built on.
It is small: 3 clips and 4 rides. It is not proof for every surf video.

- Two rides are complete. 0240 loses its last 4.1 s: the camera leaves the surfer for another one and comes back.
- 0239 and 0240 were withheld for the operator (small surfer in poor light; cut before the end of the ride).
- During the run Gemini dropped a connection. The call was retried and the run went on. Before `e0255d9c` such a drop was
  not retried.

## Another sport (0242, wakeboarding)

No profile exists for it. The analyzer recognised it as wakeboarding and the riders stayed in the frame. The run did not
fail. The reel that mixed riders was withheld, and so were the other two.

It showed one fault: a clip of another sport in the same upload was rendered, checked and stored as the most common sport
of the upload. Each reel now carries the sport of its own recordings.

A second run on the same clip (2026-12-23) returned no reel: the analyzer reported jumps of 2-4 s, and every action
under 5 s is dropped (`MIN_EVENT_SEC`, also in the prompt). That rule fits a wave and does not fit a jump. It needs
labelled footage of short-action sports before it is changed. Until then other sports are **not** production ready.
That run confirmed that surf clips in the same upload are not affected.

## End check and start check on two rides that failed before

Same run, clips 0203 and 0207 of internet-surf-1 (seen before, so this shows the fix and is not independent proof):

| Clip | Before | After |
|---|---|---|
| 0203 | started 2.3 s late, ended 1.9 s early, withheld | exact at both ends, published, correct |
| 0207 | started 1.5 s late | exact at both ends, published, correct |
