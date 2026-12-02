"""The local synthetic preview must serve every shipped script/style dependency."""
import importlib.util
from pathlib import Path
import re


def test_synthetic_preview_serves_shipped_scripts_and_styles():
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('preview_ui',root/'tools/preview_ui.py')
    preview=importlib.util.module_from_spec(spec);spec.loader.exec_module(preview)
    html=(root/'src/freebee/web.html').read_text()
    scripts=re.findall(r'<script[^>]+src="([^"]+)"',html)
    styles=re.findall(r'<link[^>]+href="(/freebee/assets/[^\"]+\.css)"',html)
    assert scripts and styles
    for path in scripts+styles:
        assert path in preview.FILES, f'Synthetic preview cannot render without {path}'
        filename,mime=preview.FILES[path]
        assert (preview.ROOT/filename).is_file()
        assert mime in ('text/javascript; charset=utf-8','text/css; charset=utf-8')
