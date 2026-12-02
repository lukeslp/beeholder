# Access acceptance matrix

These are named checks, not completed results. Use synthetic data and a muted Bee
unless the step explicitly calls for the separate owner-spoken capture test.
[Observed evidence](ACCESSIBILITY.md) and [device procedures](TESTING.md) remain
separate from this plan. Record build/commit, browser/app and Android versions,
input/service configuration, result, evidence location and original settings restored.
Keep credentials, private speech and raw phone UI out of shared evidence.

## Surfaces and evidence

The web console is a browser page. `freebee phone dashboard` launches an Android
VIEW intent explicitly targeting `com.android.chrome`; a read-only role query also
identifies Chrome as the selected phone's default. These prove routing intent, not
successful page presentation.
Verify the browser identity and a rendered synthetic console before testing it.
An in-app-browser capture is separate evidence. Gadget and the RTB collector are
native Android interfaces and require their own checks; web ARIA tests cannot cover them.

| ID / surface | Named steps and expected result | Basis / current evidence |
|---|---|---|
| C1 / Android Chrome | Open the synthetic console on the intended phone. Verify Chrome identity, Synthetic data label, session selection and view switching. | Prerequisite; default browser confirmed, actual handset path unverified |
| K1 / console keyboard | Tab and reverse-Tab through search, timestamps, task edit and grant review; Save/Cancel, revoke a synthetic grant and return to its row. Keep focus visible and drafts intact. Disable single-key shortcuts, reload and verify they stay off. | WCAG 2.1.1, 2.1.4, 2.4.3, 2.4.7, 2.4.11; earlier synthetic desktop observations, handset path pending |
| I1 / composition | With a real IME active, compose text while shortcut keys are emitted; no capture/navigation action occurs. Repeat ordinary shortcuts outside editing. | Supplemental input regression; shipped-handler unit check passes, real IME unverified; not voice-input evidence |
| Z1 / Chrome page zoom | Record current site/default zoom and Android font/display settings. On the synthetic site use Chrome menu → Zoom at 200%; enable its menu entry in Settings → Accessibility if needed. Search, edit/save/cancel, review/cancel a grant and reach every action. Record clipping, overlap, lost content/functionality and horizontal navigation; restore the original settings. | WCAG 1.4.4 resize text; actual 200% path unverified |
| R1 / reflow | Separately check a 320 CSS-pixel layout, including dialogs and long content. Record measured layout width when available and actual overflow. Do not infer this from a handset's pixel count or zoom label. | WCAG 1.4.10; prior 320/390 viewport observations are limited to those states |
| M1 / reduced motion | Record the original OS animation preference; enable reduced motion, reload and exercise navigation, Live/Latest and dialogs. Verify no unnecessary motion or loss of feedback, then restore the setting. | Preference support is supplemental here; source rule passes, runtime preference unverified |
| T1 / Chrome + TalkBack | With synthetic data, navigate Sessions, search, timestamps, edit/save/cancel, grant review and revoke. Check spoken names, order, focus restoration and concise status. Verify captions stay quiet by default and Announce is deliberate. | WCAG 4.1.2, 4.1.3 plus task success; unverified |
| S1 / Chrome + Switch Access | Use the tester's configured switch/keyboard. Reach search, edit/save/cancel, selected grant preview/cancel and view navigation without touch. Verify no traps, skipped actions or unexpected capture shortcuts. | Web keyboard/focus criteria plus supplemental task success; unverified |
| V1 / Chrome + Voice Access | With synthetic data, target named controls, dictate/edit a note, cancel and select a source. Verify dictation cannot unexpectedly trigger capture shortcuts. Keep ordinary single-key shortcuts off if the input method requires it. | Supplemental input-mode task success; unverified |
| P1 / handset touch | In portrait and landscape, reach capture controls without activating them, select a session, edit/cancel and review/cancel a grant. Check scrolling, labels, targets and dialog reachability with the keyboard open. | WCAG 1.3.4, 2.5.8 where applicable; unverified |
| G1 / native Gadget | Test touch, TalkBack, switch and voice separately: choose a ready watch reply, import a current synthetic file privately, search/select its source and reach Review Bee source. Then complete browser Open/Bookmark and cancellation. | Android platform task-path testing; code/build and browser-half evidence only |
| B1 / native collector | While muted, test native navigation and readable connection/storage errors with the chosen input method. Credential import is owner-only. Recording, outage and physical button tests remain separate deliberate steps. | Android platform guidance; no native AT acceptance claimed |

Each row needs its own result. A touch pass is not a TalkBack or switch pass, and
source assertions do not prove focus movement, announcements or motion behavior.

## November 5 desktop synthetic follow-through

Observed in desktop Chrome against the isolated static demo, with no real library,
model request or phone access: a tab-scoped `prefers-reduced-motion: reduce`
emulation matched at runtime. All rendered elements reported no animation,
zero-duration transitions and no smooth scroll; editing/cancel, grant preview/cancel
and Sessions/Access/Storage navigation remained usable. Cancel restored focus to
Edit and Grant respectively. At the unchanged 1579-CSS-pixel viewport there was
no horizontal document overflow. The tab emulation was cleared and the prior
preference restored. No OS accessibility setting was changed.

This supports desktop browser preference behavior only. The original page already
had no timed motion in its normal state; this is not evidence of an animation
being removed, nor Android/TalkBack acceptance. The initial native zoom attempt
was inconclusive. The follow-through below establishes a separate desktop result.

## November 5 actual desktop page zoom

**Observed:** after focusing the native Chrome window, its normal page-zoom
controls showed **200%**. Baseline width2004 CSS pixels/device-pixel ratio2 changed
to 1002 CSS pixels/device-pixel ratio4, with visual-viewport scale1. This used real
browser zoom, not a viewport override, pinch or CSS scaling. The zoomed viewport
was 1002 ×675 CSS pixels; document width stayed1002 throughout the checked paths.

Against the isolated static synthetic console, search and source selection,
transcript editing/Save, a later edit/Cancel, grant preview/Cancel, and
Sessions/Access/Storage navigation worked. Cancel preserved the saved synthetic
text and restored focus to the Grant button. The grant dialog and its actions fit
the viewport. Eight sequential Tab targets had solid focus outlines and visible
rectangles inside the viewport. No capture action, grant export, model request or
real-library access occurred.

Native zoom then showed **100%**, with the original width2004 and ratio2 restored.
The temporary tab and synthetic listener were closed. This is desktop Chrome
evidence at these dimensions; Android Chrome Z1, actual touch, TalkBack,
Switch Access and Voice Access remain open. The prior320/390 CSS-pixel observations
remain separate reflow evidence.

## Tooling boundaries

Google documents [Android Chrome Page Zoom](https://support.google.com/chrome/answer/96810?co=GENIE.Platform%3DAndroid&hl=en),
including a per-site setting. Use the actual control; changing an in-app browser
viewport is not zoom. Pinch magnification, page zoom, text scaling and OS display
size are different operations. Their effect on layout/visual viewport varies, so
do not turn a 390-pixel screenshot into a claimed 195-CSS-pixel zoom test.

The [Android testing guide](https://developer.android.com/guide/topics/ui/accessibility/testing)
combines manual services, analysis tools, automated checks and user testing.
Accessibility Scanner can supply limited findings if available and deliberately
enabled; record its installed version and granted scope. Do not install it, grant
an accessibility service or upload captures merely because a model suggested it.
Check whether a reported issue belongs to web content, browser chrome or native UI.

axe-core, Pa11y or browser-rule tools can run externally without adding a frontend
build. They remain optional screening; neither absence nor a clean scan proves
assistive-input success. No new browser-test dependency is added here.

The normative web references are [WCAG 2.2](https://www.w3.org/TR/WCAG22/).
Mappings identify what to evaluate; this matrix is not a conformance claim.
