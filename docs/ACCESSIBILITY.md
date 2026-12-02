# Access checks

I keep the console compact, with native controls, visible focus, timestamps and
state text. These checks describe observed paths; they are not a conformance claim.
The browser checks use synthetic data. Private speech, credentials and reply history
are excluded from screenshots and shared evidence.

**Current evidence override — November 5:** actual desktop Chrome page zoom at 200%
passed the named synthetic search/edit/grant/session tasks, with the original100%
zoom and dimensions restored. Tab-scoped reduced-motion preference and normal
edit/preview/navigation also passed. [The acceptance record](ACCESS_ACCEPTANCE.md)
retains the dimensions and limitations; the remaining-plan audit
separates these results from Android. Historical “actual zoom/reduced motion open”
statements below describe their earlier checkpoints. Android Chrome zoom, actual
handset/touch, TalkBack, Switch Access and Voice Access remain open. Native emulator
keyboard/large-font and captured color simulations do not close those gates.

November 4 wake-control addition: a synthetic browser check exposed six capture
buttons squeezed into one row at 320px, with overlapping labels. Buttons now wrap
at their intrinsic width: the four manual actions occupy one row and Listen/Disarm
another. At both 320px and 390px, the document width matched the viewport and no
capture button overflowed its box. An older collector showed both wake actions
disabled with a visible update requirement in the accessibility tree. These are
layout/status observations; actual zoom, touch and assistive-input acceptance remain
open, and the model quality gate independently keeps wake activation disabled.

November 3 addition: [episodes/context](EPISODES.md) uses labelled native fields,
fieldsets, explicit whole-session/range selection, checkboxes and collapsed exact
input/manifest details. In the isolated API fixture, Tab moved from trip label to
the first start field; Cancel restored saved data and focus to Edit ranges. Save
returned focus there; an invalid end-before-start range retained the editable draft
and showed a status error, then saved after correction. Preview focused its heading
and invalidated on changed inputs. Tests also cover late responses and CAS failures.
Desktop and 390px layouts did not overflow; exact input at 320px measured 320px
document width with wrapping. At 390px a newly requested preview heading was visible
at about y=798px below the ~134px header. Screenshots in EPISODES.md use only fiction.
No new color-only status was introduced. These are browser/source observations;
actual zoom, reduced-motion preference and assistive-input acceptance remain open.

## Findings and fixes

| Path | Observed failure | Change | Verification |
|---|---|---|---|
| Reverse-tab through a long transcript | Three focused timestamp buttons were entirely behind the sticky header. One button ended at 85px while the header ended at 90px. | Measure the header and apply its height as document scroll padding. Remove the fixed transcript offset. | 24 reverse-tab steps at desktop size and 24 at 390×844 had no obscured focus; minimum top clearance was about 8px. |
| Approve a task while editing it | Approval removed the form and discarded the unsaved text. | Disable task mutations until Save/Cancel. Freeze fields during a pending save and keep the form on error. | The synthetic draft remained editable, Approve/Dismiss were disabled, and Save produced the edited task and focused its group. |
| Revoke a grant | Replacing the row dropped focus to the document body. | Preserve row identity; focus its heading after removing Revoke. | Focus moved to the revoked grant's heading. |
| Navigate task actions by name | Repeated Edit/Dismiss and time labels lacked task-specific names. | Add the task text to accessible action names, retaining the visible label. | Names and group context were observed in the browser accessibility tree. Spoken/voice use remains unverified. |
| Refresh access in an open tab | A new fragment ticket was handled only on initial page load; a previously unauthorized tab could stay inactive. | Consume tickets on same-document navigation, remove them before login, refresh the list and maintain one status loop. | A normal-API synthetic tab recovered from unauthorized access; the URL contained no ticket afterward. Unit checks also cover failed and duplicate tickets. |
| Watch source review | Opening an untrusted intent must not silently create an owner operation or load the full session. | Show one permitted quote, then Open/Bookmark/Cancel. Validate scope again on confirmation. | Normal-API browser checks created one bookmark and an owner-client-reported opened handoff at 6 seconds. Revocation during review blocked confirmation and focused an inline scope error. |

The focus issue relates to [WCAG 2.2 Focus Not Obscured](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html).
The remedy follows the [CSS scroll-padding model](https://www.w3.org/TR/css-scroll-snap-1/#scroll-padding).
Draft preservation and recovery also have task-specific value beyond a criterion.
Accessible names alone do not establish successful screen-reader or voice operation.

## Reproduce

For the static synthetic console, including a 100-line transcript:

```sh
uv run --frozen python tools/preview_ui.py --port 18740
```

Open `http://127.0.0.1:18740/freebee/?demo=1&fixture=long#recording=garden-note&at=540`.
Reverse-tab through timestamps and verify that focus stays below the header. Check
desktop, 390px and 320px widths. At a 500px-high window the header becomes nonsticky
and its measured inset becomes zero.

The normal API can also run against an isolated temporary synthetic library:

```sh
uv run --frozen python tools/preview_ui.py --api --port 18741 \
  --session-file private/checks/watch-session.json \
  --grant-file private/checks/watch-client.json
```

It starts no model, opens no real library and uses no Keychain data. The private
session file contains a one-use access link; never paste it or the grant into logs.
The fixture uses a separate cookie name because
[cookies are not scoped by port](https://datatracker.ietf.org/doc/html/rfc6265#section-8.5).
Its content-free audit records endpoint/status counts, not queries or credentials.
The helper refuses to replace existing session/grant files. Test grants expire and
become unusable when the fixture closes; the grant covers only this temporary synthetic library.

The [cross-session review exercise](REVIEW_QUEUE_PLAN.md) adds `--scenario review`
to this same isolated API helper. At 390 × 844, its inspected task view had a measured
document width of 390 CSS pixels and retained the two task rows/actions. Search and
session-return focus were observed through browser automation. These are additional
synthetic reflow/navigation observations, not page zoom or assistive-input acceptance.
In a separate controlled source-revision race, failed task Save retained its draft
and exposed the existing conflict controls. Explicit Cancel/Reload and approval
then succeeded, with focus returning to the approved task group. The shipped-function
regression and API stale-revision test cover the corresponding request boundaries.

## Verified scope and remaining checks

Observed console paths include keyboard search/edit, source selection, grant
creation/revocation, bookmark save/removal, task editing and dialog cancellation.
Single-key shortcuts have a persistent off switch in `?` help. Inputs, audio and
dialogs suppress these shortcuts. Status age changes do not repeatedly announce
captions; caption announcements are opt-in.

The layout had no horizontal overflow at 390px and 320px in the checked states.
Deuteranopia, protanopia, tritanopia and grayscale simulations retained state text
and shapes. This does not replace testing with people who use those display modes.

The current in-app browser supports viewport overrides, but provides no working
browser-zoom control. The Chrome browser connector was unavailable. Selecting native
Chrome and Safari through desktop automation also timed out before a test could run;
neither attempt supplies zoom evidence.
Actual 200% zoom remains unverified; narrow reflow is separate evidence. Reduced
motion has a CSS rule, with actual preference behavior still unverified.

Handset touch, TalkBack/other spoken screen readers, switch and voice input still
need full task-path checks. The native Gadget adapter has unit/build evidence;
that does not prove its file picker, Keystore runtime or physical watch handoff.
Follow [TESTING.md](TESTING.md) and keep each result tied to its actual build,
browser/input mode and recording. No all-day or electrical-microphone claim follows
from these checks.

## Regression checks and acceptance plan

The shipped key handler now ignores `event.isComposing` before any shortcut action.
A Node-backed regression exercises composing capture/navigation keys and ordinary
Record/Mute, plus typing/dialog/modifier guards. It failed before the fix and passes
with it. Static checks protect dialog naming references, unique IDs, polite status
markup and the focus/reduced-motion source hooks. These checks do not establish
actual IME use, voice input, focus movement, spoken output or preference behavior.

The [acceptance matrix](ACCESS_ACCEPTANCE.md) names separate Chrome, native Gadget
and native collector paths. Android Page Zoom is a documented alternative to the
unavailable desktop surface; it has not yet been tested here. The dashboard launcher
explicitly targets Chrome and the current phone reports Chrome as default, which
does not prove page presentation. Optional rule scanners need no frontend build,
but still cannot replace the manual paths. No scanner/service was installed or enabled.

## November 2: Pixel 10 Chrome zoom attempt

At source `bd7c380`, the selected USB Pixel 10 reported Android 17 and installed
Chrome 156.0.8078.79 (version code 807807904). Android font scale was 1.0; `wm`
reported physical size 1080 × 2424 and density 420, with no override reported.
Those are device settings, not a measured CSS viewport.

The isolated static synthetic preview returned HTTP 200 on loopback port 18740.
Its USB reverse route was established, Chrome accepted the explicit VIEW intent,
and a subsequent Android activity query identified Chrome as the resumed app.
These establish transport and foreground application, not rendered page content.

The guarded UI inspector did not return a usable hierarchy. A separate content-free
diagnostic identified Android UIAutomator's “could not get idle state” error; other
attempts also encountered transient ADB enumeration failures. No raw UI, credential
screen or phone screenshot was emitted. The cause of the idle error is unestablished.
The owner was asked to confirm the Synthetic data label and leave Chrome's menu open.

No Chrome zoom, Android font or display setting was changed by this attempt. Actual
page presentation, the original site/default zoom and 200% task behavior remain
unverified. C1 and Z1 stay open. Once the menu can be inspected, record the original
zoom, select an actual 200% Page Zoom, exercise the named Z1 paths and restore the
original zoom. Do not substitute the existing narrow-layout screenshots.

### Continuation: page confirmation and Chrome controls

The owner confirmed the synthetic page was visible on the Pixel 10 and left Chrome's
menu open. The menu was subsequently inspected with the guarded helper. Its initial
upper and lower portions had no Zoom entry. Chrome Settings → Accessibility exposed
**Default zoom: 100%** and **Show zoom option in main menu**. The switch's original
checked state was not captured; menu-entry absence alone is not a recorded switch value.
Default zoom is also not proof of the site's effective zoom.

ADB remained unstable. The default foreground server exited with code 134 and a
macOS USB source location; a session-only `ADB_LIBUSB=1` foreground attempt also
exited 134. The attempted alternate backend did not establish stable operation.
[ADB documents the backend selector](https://developer.android.com/tools/adb#usb-backends),
but this attempt does not establish a root cause or a fix. No permanent host
configuration was changed. USB reverse routes for the normal receiver (8740) and
synthetic preview (18740) were re-established after the server interruptions.

The owner was asked to enable the menu Zoom option, set the synthetic site's actual
Page Zoom to 200% and leave that control visible. That response and the Z1 task-path
observations are pending. No zoom setting was changed through automation. Restoration
must include the site's original zoom and any menu-option change; the original switch
value needs owner confirmation rather than inference.


## November 3: source-review disclosure check

The watch source dialog now labels its action **Open full recording**, with a
programmatic description explaining that the owner browser may load lines outside
the permitted excerpt. The underlying quote-only preview and owner confirmation
boundaries are unchanged. An isolated synthetic API fixture showed the disclosure,
quote and all three actions at 390 × 844 without visible clipping. Keyboard Tab
reached Open, Enter opened the full synthetic recording at six seconds, and a
second review's Cancel was reached by Tab and closed with Enter, returning focus
to the source segment. The fixture audit had two preview requests and one confirm
request. Cancel added no confirmation. The explicit viewport override was reset.

The new image is an unretouched browser JPEG; it shows synthetic data only. This
check introduced no color change or new color-only state. No new color simulation,
spoken screen-reader, actual handset or 200% Page Zoom result is claimed. The
separate Pixel 10 zoom attempt above still awaits its actual control/task evidence.
