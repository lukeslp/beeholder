# Context as another input

November 3, 2026. This is the design discussion. The first manual episode/label/input
preview slice is now [implemented](EPISODES.md), with a
[small local synthetic comparison](benchmarks/CONTEXT_RECALL.md). The remaining
collection and inference ideas below are proposals. The current collector
does not collect a location timeline. This discussion enabled no phone permissions,
location collection, imports or new inference destination.

## Ranked possibilities

1. **Opportunity — make episodes the useful unit (inferred).** The long capture
   produced 3:14:26.816 of audio and 11,440 transcript words. The current summary
   call has an 8,192-token context configuration. Virtual episodes such as travel,
   a stop and a conversation would let retrieval select relevant evidence and let
   summaries cover bounded sections. Audio can stay in its original encrypted
   recording; episodes reference source ranges instead of copying or rewriting it.
2. **Opportunity — preserve purpose and owner labels (observed).** A short description
   of an outing supplies intent and social context that audio or coordinates may
   never establish. Retrospective labels are the cheapest way to test whether context
   improves answers. Over time, passive context should carry routine work; manual
   labels remain useful corrections and recovery when sensors are missing or wrong.
3. **Opportunity — use sparse phone observations (inferred).** Optional measured
   location, activity transitions, place labels and deliberate bookmarks can propose
   episode boundaries. Each needs its time, source, accuracy/age and missing coverage.
   Selected calendar items, photos or receipts could add evidence later. Their value
   should be measured separately; a whole-phone import is unnecessary for an initial
   test. Audio-derived speech-density or ambient-change candidates need no new
   sensor permission, but cannot establish a place or speaker identity.
4. **Blind spot — extra context can create false certainty or exceed the budget
   (observed/inferred).** BLE arrival time, AAC sample time and location measurement
   time are different clocks. A location radius may cover several shops; in-vehicle
   activity does not identify the driver; a companion label does not identify a
   voice. Context should help select and interpret evidence while keeping those
   distinctions visible. The current source/revision and task-editor bugs also
   need repair before context participates in derived notes.

## A small structure to aim for

```mermaid
flowchart LR
    A[Encrypted audio and transcript] --> E[Virtual episode views]
    P[Opted-in phone observations] --> C[Encrypted context timeline]
    U[Owner labels and corrections] --> C
    C --> E
    E --> V[Selected evidence: time, precision, scope, budget]
    V --> M[Chosen local or BYOK model]
    M --> N[Notes and answers with source links]
```

Keep observed sensor data, owner assertions and model inferences as separate records.
An observation would carry a stable id, type, source, value, measured interval,
collection time, clock domain/epoch, accuracy or unknown state, and coverage.
An alignment record can map audio sample offsets to phone time, with a measured or
explicitly unknown error bound. A delayed callback is not a precise acquisition time.

An episode is a versioned view over audio ranges and selected context ids. Derived
notes record an input manifest: transcript version, selected context hashes, label
version, prompt/model profile and coverage. Outputs do not change their own input
identities. Attach context to stable recording/epoch identities; putting its own
hash into the key that governs its attachment would recreate an invalidation loop.

Deletion and correction must follow declared ownership. For a first slice, keep
labels/context snapshots owned by the recording and invalidate their dependent
views/notes/index entries when removed. A later reusable cross-recording sensor
timeline needs its own retention and reference rules.

### Useful context, and what it establishes

| Input | Useful role | Evidence limit |
|---|---|---|
| Owner purpose / companion label | Supplies intent and named social context | An assertion with a recalled time range; it does not assign speaker identities |
| Sparse location fixes / chosen place labels | Suggests stops and helps find an episode | Preserve accuracy, fix age and conflicting evidence; nearby does not establish entry or purchase |
| Walking/still/in-vehicle transitions | Suggests travel or stationary periods | Detector output, not proof of driving or a particular activity's purpose |
| Bookmarks and owner-selected artifacts | Anchors a moment or supports a specific claim | Keep source, time, coverage and an explicit selected subset |
| Audio-derived changes | Proposes boundaries without another sensor | A change in ambience or speech density does not name a place or person |
| Own connection/delivery state | Explains missing or delayed telemetry | A USB outage does not imply an audio gap; this long run captured while USB was absent |

## Collection, model input and sharing are different choices

Keep four independent controls: capture source, local retention/fidelity, model-input
destination/precision, and export/share scope. Existing transcript grants must not
gain context fields or context-derived material automatically. A new model/profile
selection also needs an explicit context policy; permission to send speech is not
permission to send a route. The owner can deliberately choose more detail for an
appropriate destination. This should be enforced in the selected evidence view,
including derived outputs, rather than relying on prompt wording.

An owner-reviewed coarse summary can be shared without granting its raw route.
Authorize that exact derived view and its chosen precision; an input manifest is
provenance, not a capability to read the underlying data. Coarsen the selected model
input when appropriate, and keep an exact preview for deliberate exports.

The interface can stay small: a context row or range label, a few source switches
in configuration, and an exact preview of what the chosen model/client receives.
No new onboarding is needed. Preserve original evidence when labels conflict with
measurements; let the owner correct presentation without silently rewriting history.
Context collection must preserve deliberate Record/Mute intent. Location-triggered
recording would be a separate explicitly chosen feature.

## Reuse already available

- `selected_signal_context` and the [integration contract](contracts/integrations.md)
  already retain selected source/time/accuracy/coverage evidence in encrypted storage.
  They currently allow specific radio/presence/weather/device/environment/home/signal
  namespaces, exclude health sources, and do not allow a location namespace.
- Attached context currently appears as metadata; `Engine.summarize` receives only
  the transcript. Adding a richer context view to inference is new work.
- Gadget's inspected MIT source has an `OutsideBrief` pattern: selected public
  context is bound to provider/model/endpoint, checked for age/coverage and bounded
  before entering the prompt. It is public information for a chosen place, not a
  measurement of the phone's location. Reuse that pattern and its provenance boundaries.
- Existing read-only quote retrieval and source-time links are a foundation for
  answers with citations. Context citations need the same permission checks.

## Android assumptions to test

The collector currently declares a `connectedDevice` foreground service. Location
requires its own service-type/permission and lifecycle design. Screen-off BLE
acceptance does not establish location acceptance. Android documents the
[location foreground-service prerequisites](https://developer.android.com/develop/background-work/services/fgs/service-types#location)
and while-in-use restrictions.

Preserve the fix's monotonic measurement time and reported accuracy from the
[Location API](https://developer.android.com/reference/android/location/Location),
alongside collection time and reboot/clock boundaries. Keep stale and missing fixes
explicit. [Activity transitions](https://developer.android.com/develop/sensors-and-location/location/transitions)
are a candidate for change-based observations; their Google Play services dependency
is a choice to assess, not an already installed capability.

Accuracy, frequency and latency affect
[background location battery cost](https://developer.android.com/develop/sensors-and-location/location/battery).
Compare sparse/batched fixes with a no-location mode and test alongside actual BLE
capture. Platform GNSS, managed providers and geocoding have different offline/network
requirements; do not silently select a provider or geocode precise coordinates remotely.

## An outside take and my qualifications

I requested one bounded consultation from a language model, with tools disabled.
Only architecture facts and a fictional outing were supplied, with no recording,
transcript, actual places, names or location history.

The review puts prompt coverage, clock alignment and revision separation ahead of GPS.
It proposes virtual episodes, input manifests and a labels-first experiment, and
argues that cited retrieval should be the main recall surface. I agree with those
priorities. I would test low-rate passive context after the prototype: requiring
manual labeling every time can defeat a memory tool's purpose.

Several parts of its take need qualification:

- Its fictional link gap is not evidence that audio is absent. Track delivery,
  BLE evidence and actual audio coverage separately.
- Clock error bounds need measurement; the earliest BLE arrival does not establish
  a universal acquisition-time bound. Likewise, a user label should remain an
  assertion even when used as the preferred display label.
- An attachment key must not include its own context-set hash. Derivative manifests
  can combine independently versioned inputs without making outputs part of inputs.
- Current grants already freeze exact material. The proposed context restriction
  is an invariant to preserve when adding new views, not a demonstrated current leak.
- The benchmark must score beginning, middle and end; it cannot assume which part
  a provider might truncate. Compare identical chunking/retrieval budgets when
  measuring the additional value of context.

## One next experiment

Use one entirely synthetic multi-hour trace with six episodes, ambiguous nearby
places, stale/missing observations, a delivery outage with continuous audio, and
answerable plus deliberately unanswerable questions. Compare the same bounded
retrieval/chunking pipeline with transcript alone, selected owner labels, and labels
plus noisy location/activity evidence. The old single-call path can be a separate
coverage baseline.

Score evidence-backed answers, useful retrieval, correct abstention, citations and
scope/deletion behavior on this fixture. A context field earns collection complexity
only when it improves the bounded baseline. No real-world trace or new phone
permission is required for this experiment.

Follow-up: the owner authorized the manual first slice and synthetic comparison.
There is still no location collection, context-aware production inference or affect/
mental-health analysis. That future reflection layer has its own planning boundary
in [EPISODES.md](EPISODES.md#affect-and-mental-health-work-to-plan).
