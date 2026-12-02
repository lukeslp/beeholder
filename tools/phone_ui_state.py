#!/usr/bin/env python3
"""Summarize the connected phone UI without emitting recovery or login secrets.

The XML exists only briefly on the phone and is removed before any output. Secret
screens are handed to the owner with all node content suppressed.
"""
from __future__ import annotations

import json
import re
import secrets
import subprocess
import xml.etree.ElementTree as ET
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from freebee.adb_target import command as adb_command

REMOTE_XML = "/data/local/tmp/bee-safe-ui.xml"
SENSITIVE = re.compile(
    r"passphrase|recovery\s+(?:phrase|key|code|words)|seed\s+(?:phrase|words)|"
    r"backup\s+words|secret\s+(?:recovery|words)|"
    r"\b12 words\b|verification\s+code|one.time\s+(?:code|password)|"
    r"\bpassword\b|\bPIN\b|credit\s+card|security\s+code|"
    r"api[ _-]?key|access[ _-]?token|refresh[ _-]?token|"
    r"client[ _-]?secret|private[ _-]?key|session[ _-]?key|mnemonic|"
    r"[?&#](?:ticket|token|key|access_token)=|"
    r"seal\s+token|\bctrKey\b|RTB\s+key",
    re.IGNORECASE,
)
PRIVATE_CONTENT = re.compile(
    r"recent\s+conversations|suggested\s+to.do|\btranscript\b|"
    r"\bsummar(?:y|ies)\b|\bnotes\b|\bto.do(?:s)?\b|tasks\s+to\s+review",
    re.IGNORECASE,
)
EDITABLE_FIELD = re.compile(r"edittext|textinput|autocomplete|password|credential", re.IGNORECASE)
OPAQUE_VALUE = re.compile(r"\b[A-Za-z0-9+/=_-]{32,}\b")
LONG_TEXT_WORDS = 8
BOUNDS = re.compile(r'\[\d{1,6},\d{1,6}\]\[\d{1,6},\d{1,6}\]')


def summarize(xml: str) -> dict:
    root = ET.fromstring(xml)
    nodes = list(root.iter("node"))
    text = " ".join((n.get("text", "") + " " + n.get("content-desc", "")) for n in nodes)
    # Fail closed: an editable value, a credential-style widget with any content, a long
    # word run (seed phrases and prose), or a known secret label suppresses the whole screen.
    editable_content = any(
        n.get("password") == "true"
        or (
            (n.get("editable") == "true" or EDITABLE_FIELD.search(
                f"{n.get('class') or ''} {n.get('resource-id') or ''}"))
            and bool(n.get("text") or n.get("content-desc"))
        )
        for n in nodes
    )
    long_text = any(len(n.get(field, '').split()) >= LONG_TEXT_WORDS
                    for n in nodes for field in ('text', 'content-desc'))
    # Recovery grids often put each word in a separate TextView. Treat an
    # unstructured run of short static words as owner-only too.
    word_grid = sum(1 for n in nodes if n.get('clickable') != 'true'
                    and any(re.fullmatch(r'(?:\d+[.)]?\s*)?[A-Za-z]{2,}', n.get(field, '').strip())
                            for field in ('text', 'content-desc'))) >= LONG_TEXT_WORDS
    secret_id = any(SENSITIVE.search(n.get('resource-id', '')) for n in nodes)
    if SENSITIVE.search(text) or editable_content or long_text or word_grid or secret_id:
        return {"sensitive_screen": True, "message": "Owner-only or unstructured text; all screen content omitted."}
    if PRIVATE_CONTENT.search(text):
        return {"sensitive_screen": True, "message": "Private content screen; all screen content omitted."}
    rows = []
    for node in nodes:
        value = node.get("text") or node.get("content-desc") or ""
        if not value or "@" in value or "http" in value.lower():
            continue
        value = re.sub(r"(?i)(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", "<device address>", value)
        value = re.sub(r"\b\d{6}\b", "<code>", value)
        value = re.sub(r"(?i)\b[0-9a-f]{16,}\b", "<hex value>", value)
        value = OPAQUE_VALUE.sub("<value>", value)
        bounds = node.get('bounds', '')
        rows.append({"text": value, "bounds": bounds if BOUNDS.fullmatch(bounds) else None,
                     "resource_id": None,
                     "clickable": node.get("clickable") if node.get("clickable") in ('true', 'false') else None})
    return {"sensitive_screen": False, "nodes": rows}


def read_xml() -> str:
    prefix=adb_command(require_target=True)
    remote=REMOTE_XML.removesuffix('.xml')+'-'+secrets.token_hex(8)+'.xml'
    try:
        subprocess.run([*prefix,"shell", "uiautomator", "dump", remote],
                       capture_output=True, check=True, timeout=20)
        return subprocess.run([*prefix,"shell", "cat", remote],
                              capture_output=True, text=True, check=True, timeout=15).stdout
    finally:
        subprocess.run([*prefix,"shell", "rm", "-f", remote],
                       capture_output=True, timeout=15)


def main() -> int:
    try:
        state = summarize(read_xml())
    except (subprocess.SubprocessError, ET.ParseError, RuntimeError,ValueError):
        print(json.dumps({"error": "UI state unavailable; no screen content emitted."}))
        return 1
    print(json.dumps(state, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
