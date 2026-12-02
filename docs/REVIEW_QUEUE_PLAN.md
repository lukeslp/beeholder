# Review across sessions

November 3, 2026. This is a proposed extension, informed by a synthetic walkthrough
of `2a4e16a`. No review-list interface has been added. This work adds a reusable
dataset to `tools/preview_ui.py` and fixes the displayed-source revision race found
while reviewing the proposal.

## What I checked

I seeded three isolated synthetic sessions with five draft tasks and one explicit
decision. The fixture uses the normal authenticated application API, an ephemeral
encrypted library, a separate browser cookie and a fake processing engine. It
opens no real library, uses no Keychain data and starts no model or device capture.
The task proposals are supplied by the fixture; this does not test extraction quality.

| Task | Source session | Suggested time |
|---|---|---|
| Bring the seed packets | Garden visit | 0:06 |
| Confirm the volunteer count | Garden visit | 0:12 |
| Print the route map | Delivery plan | 0:00 |
| Email the venue checklist | Delivery plan | 0:06 |
| Pack the blue signs | Arrival decision | 0:06 |

The decision is in Arrival decision at 0:00. Audio is deliberately unavailable.
No task was edited, approved or dismissed during this walkthrough.

| Exercise | Observed result | Navigation counted |
|---|---|---|
| Expose every draft, wide layout | All five appeared in their respective sessions; list and detail remained available together | Three session selections |
| Expose every draft, 390 × 844 | All five appeared; the list and detail were separate narrow views | Three selections and two returns to Sessions |
| Find the decision, starting in the list | `east entrance` returned one session; opening it focused the matching 0:00 transcript line, at both widths | Query entry, Find, result selection |
| Narrow layout | Measured viewport and document width were both 390 CSS pixels in the inspected task view; controls fit in the capture | Separate reflow observation |

These are semantic navigation counts from a guided automation walkthrough. They
exclude authentication, setup, typing gestures and scrolling. I knew the dataset;
there was no blinded participant, timing study or natural-language recall evaluation.
The wide screenshot was captured at a measured 1280 × 800. Neither viewport is
actual page zoom, handset touch, TalkBack, switch or voice evidence.

Baseline verification: 280 Python tests passed. An isolated API check confirmed three entries,
five unique unapproved tasks, all five expected source pointers and one decision
search hit. The release scan and `git diff --check` passed. The exercise listener
was stopped, its one-use session file removed and the viewport override reset.

![Five-task exercise, garden session at 390 pixels](images/review-exercise-390.jpg)

![Exact phrase search and its source in the wide layout](images/review-exercise-desktop.jpg)

## Recommendation and challenge

I would make **Needs review** a compact mode inside Sessions. Its value is a complete
list of unfinished review across recordings, with a stable return path. This small
example did not expose a broken search path: literal search already found the
decision. It also did not prove that a queue improves human accuracy or saves time.
If ordinary use involves only a few sessions, the current interface may be enough.

I would start with task discovery and source navigation. Keep the existing task
editor and Approve/Dismiss/Undo actions in the source session for the first slice.
That avoids duplicating controls before there is evidence that inline queue editing
helps. A later pass can share the renderer if repeated source trips remain costly.

The current-build speech/outage, physical watch, input/access and backup/restore
checks remain release priorities. This proposal does not close or replace them.

## Scope

- A Sessions / Needs review mode control and a count of outstanding tasks.
- One row per unapproved or source-changed task, showing task text, session title,
  recording date, due time when set, and changed-source state. Use recording date
  descending, then entry ID and task ID for deterministic ordering.
- Open source loads the owning session and focuses the suggested transcript time.
  It does not autoplay. The timestamp is a heuristic pointer, not a verified quote.
- Return to review preserves the mode, row identity, position and focus. Refresh
  the queue after approval/dismissal without pulling focus out of the source session.
  On return, if the original row is gone, focus a predictable neighbour or the empty
  heading. Existing dismissal Undo remains reachable in the source session.
- Explicit loading, empty, failure and missing-source states. A failed refresh must
  not look like an empty queue. Refresh must preserve active edits.

This slice adds no generated answers, new model/provider, schema migration, remote
transport or firmware change. It does not widen scoped-reader permissions.

## Sequence

1. Load the existing owner-only global task endpoint and light session metadata.
   Join by entry ID. Do not fetch every transcript just to render a queue. Treat
   missing metadata during deletion/refresh as unavailable until reconciled.
2. Add the compact mode within the current Sessions layout. Keep its request identity
   separate from `loadNote` and the per-session task request. Ignore late responses
   after leaving the mode or changing sources.
3. Factor the seek-and-focus operation used by source links so queue navigation
   shares its no-autoplay behavior. Preserve the review origin through source edits,
   approval, dismissal, Undo and return. Keep all draft/navigation guards.
4. Exercise source correction, deletion, save failure and delayed refresh against
   the synthetic API. Then repeat the five-task walkthrough at wide and narrow sizes.
   Record actual navigation/focus results alongside the existing baseline.
5. Run the applicable offline checks and release scan. Add the browser path to the
   manual acceptance matrix; actual Chrome zoom and assistive-input checks stay open
   until observed on their own surfaces.

## Acceptance criteria

| Case | Required observation |
|---|---|
| Three sessions / five drafts | Five unique rows in one review list, correct owners/times, no full-transcript fan-out |
| Open and return | Correct session and source line, no autoplay; return restores the same queue context and visible focus |
| Review actions | Existing edit, explicit approval, dismissal and Undo stay durable; counts reconcile without losing Undo or a draft |
| Changed source | Approval submits the displayed source revision, which must match the task snapshot; test a change between note and task responses and another before commit. Preserve drafts on refusal |
| Deleted source | Its tasks disappear after reconciliation; an already-open stale row cannot mutate another source |
| Failure and race | Failed loads remain distinct from empty; late responses, polling, save errors and an old Undo cannot replace the selected source or discard another task's edits |
| Access boundary | Queue remains owner-only; scoped readers retain their existing route restrictions |
| Narrow/keyboard | Every row/action is reachable; leaving and returning preserves focus; empty/error states are usable at 390 and 320 CSS pixels |

## Code evidence and risks

- `src/freebee/server.py` already serves global tasks when `entry` is omitted from
  `GET /freebee/api/tasks`. The same route is owner-only. `Index.tasks(None)` excludes
  dismissed tasks and demotes changed-source approvals in its returned view.
- `src/freebee/library.py` stores entry identity, suggested time and revision on a
  task. It does not return a verified quotation, title or recording date with that
  task. Join the existing light entry list for metadata; do not label a task as a quote.
- Task time selection uses word overlap. After source correction, an old time can
  remain while `source_changed` is true. Open the current source and show that state;
  do not silently claim the old pointer proves the revised task.
- `src/freebee/web.js` currently loads tasks within `loadNote`, and its row actions
  assume `state.entry` is the owner. Its timestamp action starts playback. The
  `openSourceLink` path instead focuses/seeks without playback; reuse that behavior.
- The backend rejects review requests carrying an old revision. The client now
  checks that the displayed entry owns the task and matches its current revision,
  then submits that displayed revision. Neither check proves someone read the source.
- Entries' `since` filter is modification time, not recording time. A later dated
  recall feature needs deliberate recording-date/timezone semantics and retrieval
  evaluation. Current FTS is lexical prefix-AND search, not semantic question answering.

## Revision race found during review

The existing `loadNote` / `loadTasks` sequence could display transcript r1 alongside
a task snapshot for r2. `saveTask` previously submitted the latter revision, allowing
approval against a source that was not yet displayed. A shipped-function regression
failed before the fix. Non-dismiss task saves now require the owning displayed entry
and task snapshot to agree, and submit the displayed revision. A mismatch shows the
existing conflict controls and retains edits. Dismiss/Undo stay independent of review.

A separate temporary synthetic harness advanced the source and index after the
note response while holding its change event. Browser Save then showed the conflict
and retained the edited text. After explicit Cancel and Reload, the revised transcript
appeared; approval succeeded and focused the task group. This controlled race is
separate from the navigation baseline above. It used no private material or model.
An API regression also verifies refusal if the source changes again before review.
That source-review checkpoint passed 282 Python tests. The independent source/test review found
no blocker in this fix. Both synthetic listeners were stopped after their exercises.

At that checkpoint, one existing follow-up remained: after a successful awaited PATCH, `saveTask` cleared
the task editor without checking whether another editor has since become active.
An old dismissal Undo used during another task's edit can take that path. Cover and
fix that boundary before claiming draft-safe queue navigation; the revision fix
alone did not address every success-response/navigation race. The November 3 wrap
now guards mutation/editor generations before and after reload, including Undo and
reopened same-ID editors. All 416 application tests pass; the global review queue
remains a proposal.

![Source conflict retains the synthetic task draft](images/task-source-conflict.jpg)

## Reproduce and roll back

```sh
uv run --frozen python tools/preview_ui.py --api --scenario review --port 18743 \
  --session-file private/checks/review-session.json
```

Use a new ignored session-file path. Open its `auth_url` privately; do not print or
commit the ticket. Browse the three sessions and search for `east entrance`. The
default `--scenario watch` keeps the existing watch fixture. Stop the fixture with
Ctrl-C when finished; its temporary library and session file are removed. Existing
exported test grant files, if requested separately, stay under ignored `private/`.

For this exercise, rollback is simply reverting the preview-tool and documentation
changes. A future queue should be removable without data migration; existing
per-session tasks and exports remain the durable interface.

Done: baseline exercise, unretouched captures, reusable fixture, source-revision fix
and proposed plan.
Evidence: normal-API synthetic browser observations plus the code paths above.
Open: owner selection of this extension, implementation and its acceptance checks;
the separate physical/access/recovery gates remain open.
Next: build the bounded review-list slice from this plan.
