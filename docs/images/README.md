# Console screenshots

These are unretouched browser captures of the current console with synthetic data.
No private recording, transcript, credential or phone screen is included. Simulated
device states illustrate the interface; they are not physical acceptance evidence.

Run the static preview from the repository:

```sh
uv run --frozen python tools/preview_ui.py --port 18740
```

Open `http://127.0.0.1:18740/freebee/?demo=1`.

- **Sessions:** select the garden visit; keep Summary, Transcript and Tasks visible.
- **Live:** choose Record in this synthetic preview. It opens the draft captions;
  choose Mute before capturing other views.
- **Access:** in the saved session choose Select, select the second line and Grant.
  Enter the synthetic client name, keep 24h expiry and check Reviewed. Capture the
  preview, then Cancel; no credential export is needed.
- **Storage:** choose Notes 30d, Audio 7d, Save and expand Boundaries. These settings
  affect the synthetic preview only.
- **Narrow:** reload the preview at 390 × 844, select the session and capture it.
  Restore the default viewport afterward.

Desktop captures use the default 1280 × 720 viewport. The narrow image demonstrates
reflow; it does not claim a handset touch or screen-reader test. The five gallery images are
JPEGs captured directly through browser automation, with no compositing or retouching.

`watch-review-390.jpg` is a sixth unretouched JPEG from the isolated API fixture,
at 390 × 844. It shows the exact permitted quote and the full-recording disclosure.
The one-use fixture link stays in ignored private checks. Keyboard Open reached
the six-second source, and Cancel closed a second review without another confirm
request. This is the browser half, not a physical watch or phone acceptance test.
