# AGENTS.md — Video-editing-with-drone (SportReel / SportReel Studio)

See [INFRASTRUCTURE.md](INFRASTRUCTURE.md).

## Mandatory Infrastructure Rules (All AI Agents)

1. **Read `INFRASTRUCTURE.md` and `docs/infrastructure/manifest.json` first** before planning or implementing any task.
2. **Determine the target environment** (local, CI, staging, or production) before running commands.
3. **Verify infrastructure facts** against live cloud/repo configuration when documentation appears outdated or contradictory.
4. **Use only verified infrastructure** appropriate to this project and environment (see `INFRASTRUCTURE.md`).
5. **NEVER initialize a retired provider** (anything that is not listed as active in `INFRASTRUCTURE.md`) based on historical documentation.
6. **Never assume infrastructure used in another project** applies to this project.
7. **Use the correct verification and deployment commands** documented in `INFRASTRUCTURE.md`.
8. **Respect the Zero Local Projects policy:** prefer GitHub APIs, remote CI, and GCP over downloading/running heavyweight stacks locally.
9. **Update `INFRASTRUCTURE.md` and `docs/infrastructure/manifest.json`** whenever infrastructure changes.
10. **Escalate genuine unresolved infrastructure contradictions** rather than guessing.

## Cloud cost rules
- The owner's limit is 45 USD a month for all cloud projects together.
- Quick tests run in the worktree. Full tests run in GitHub Actions, which is free for this public repo.
- Cloud Build uses the default machine only. Never set `machineType`, and never pass `--machine-type`.
- Run a full build once, when the change is ready, not after every small edit.
- No new always-on service or database server without the owner's approval.
- Never drop a test, a schedule or a feature to save money.
