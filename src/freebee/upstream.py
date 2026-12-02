"""Load the exact, MIT-licensed receiver snapshot without modifying it."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "upstream/release-the-bee/receiver"))
import rtb_receiver as receiver  # noqa: E402
import rtb_entries as entries  # noqa: E402
import rtb_process as processing  # noqa: E402
