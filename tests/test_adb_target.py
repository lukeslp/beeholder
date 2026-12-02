import json
from types import SimpleNamespace

import pytest

from freebee import adb_target as target


def test_selected_usb_phone_keeps_usb_selector_and_ignores_emulator(tmp_path,monkeypatch):
    fixture='List of devices attached\nfirst device usb:1 model:Pixel_9a\nsecond device usb:2 model:Pixel_10\nemulator-5554 device model:Pixel_10\n'
    monkeypatch.setattr(target.subprocess,'run',lambda *a,**k:SimpleNamespace(stdout=fixture))
    file=tmp_path/'target.json';target.select_model('Pixel_10',file)
    assert target.command('get-state',target=file)==['adb','-d','-s','second','get-state']
    assert file.stat().st_mode&0o777==0o600
    monkeypatch.setattr(target.subprocess,'run',lambda *a,**k:SimpleNamespace(stdout=fixture.replace('second device','second unauthorized')))
    with pytest.raises(RuntimeError):target.command('shell','anything',target=file)


def test_ambiguous_models_or_non_usb_targets_fail_without_selection(tmp_path,monkeypatch):
    file=tmp_path/'target.json'
    monkeypatch.setattr(target,'usb_phones',lambda:[{'serial':'a','model':'same','state':'device'},{'serial':'b','model':'same','state':'device'}])
    with pytest.raises(RuntimeError):target.select_model('same',file)
    assert not file.exists()
    assert target.command('get-state',target=file)==['adb','-d','get-state']
    file.write_text(json.dumps({'serial':'emulator-5554','model':'same'}))
    with pytest.raises(RuntimeError):target.command('get-state',target=file)


def test_mutating_commands_require_a_recorded_target(tmp_path,monkeypatch):
    file=tmp_path/'target.json'
    monkeypatch.setattr(target,'usb_phones',lambda:[{'serial':'a','model':'same','state':'device'}])
    with pytest.raises(RuntimeError):target.command('install','x',target=file,require_target=True)
    target.select_model('same',file)
    assert target.command('install','x',target=file,require_target=True)==['adb','-d','-s','a','install','x']
