# Result: eleven public clips the pipeline had never seen

Run 70305d39 on 2027-01-01, code of commit cdf1e65, through the whole local site (`e2e/run.sh`, real footage, cold start).
Cost $0.23 of a $0.50 cap. Labels were locked before (commit 41c2f77). **Two of four criteria failed.**

| Criterion | Result |
| --- | --- |
| Every step of the site test passes | Passed: sign-up, upload, pipeline, review, 3 deliveries, the visitor's view. |
| All 6 rides in a reel, at least 80% | Failed: 5 of 6, each complete. 08 is missing. |
| No reel from a clip without a ride | Failed against the labels: 10 has a (withheld) reel. The label is wrong, see below. |
| Every published reel is right | Passed: 3 of 3 (05, 06, 07). |

- **01:** complete and correct, waits for the operator ("Confirm and approve") because the two looks were not both sure.
- **03:** withheld. Two people pass each other and the tracker continues on the other one. Blocking it is right.
- **08:** the analyzer found the ride, but it was tied to a person who was waiting in the water, so the close-up check saw no
  ride and left it out. The real surfer is about 30 pixels high and is lost by the tracker for 3 of 6 seconds. Not solved.
  Since this run the operator is told about every ride left out like this, with the video and the seconds.
- **10:** my label says "nobody rides". That is a labelling error: at the left edge somebody stands on a board in front of the
  wave. The pipeline saw it and withheld the reel. The locked label is left as it was.
- 02, 04, 09 and 11 (swimmers, a run into the sea, waiting surfers, paddling) gave no reel.

These clips are 6 s long and no longer unseen. They say little about long recordings with many rides per surfer.
