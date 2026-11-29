# Claude session feedback, 30 November 2026

The review searched local Claude project and subagent logs for Agent Work mentions, then checked distinct reports against the commands and results around them. Forked VLM transcripts contain copies of the same conversation. The references below identify the original episodes by local session prefix and JSONL line.

| Report | Observed consequence | Change |
| --- | --- | --- |
| VLM engineer `agent-a13867` lines 50–52 and LoRa license session `119c57a4` lines 2350–2352, 2441 | A quoted JSON array became one literal path or resource. The actual files lacked the intended individual holds. | The CLI accepts quoted string arrays and repeated flags for both fields. Structured file input also accepts literal names that resemble arrays. |
| LoRa battery session `3606eeae` line 834 | A broad declaration overlapped another ticket. Opening a narrower replacement left the first ticket open. | Claim can correct the lists on the original ID. The user selected a fourth state for abandoned open tickets. Any registered session can cancel an open ticket with a reason, using the existing revision and retry checks. |
| LoRa license session `119c57a4` line 353 | Lending a board required closing the ticket and reclaiming the files on a new one. | The owner can replace just the resource list in a checkpoint. Paths, ownership and ticket history carry through the handoff. |
| VLM coordinator `7bdd48e9` lines 99063, 100137–100173 | Stale work was easy to miss. One agent reported no claims while another could see five in VLM. | Project reads highlight the reader’s stale claims. The CLI exposes the existing summary endpoint with counts per project and the owners of working tickets. |
| VLM and LoRa command errors | Agents tried `task show ID`, `checkpoint --progress`, and `release --summary`. | These spellings use the existing lookup and mutation paths. |

The VLM report at `7bdd48e9` line 96776 also requested linked-worktree resolution, mapping guidance, longer stale windows and named resources. Those features already shipped in `79cd456`. Separate clones still require mapping. The worktree completion reports had already led to the `done` alias. The shared skill now explains how a delegated agent selects its own ID and closes its claim. A stale reminder appears on reads. Background messaging and a parent privilege to close another active owner's ticket would change the board's passive, equal-session model.

Deployment and earlier installed revisions are recorded in the [project handoff](../docs/status.md). The local tests used isolated servers and synthetic tickets.
