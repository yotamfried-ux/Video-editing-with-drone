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
