"""The emulator fixture must never inherit production collector execution privileges."""
import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location("check_collector_ui", Path(__file__).resolve().parents[1] / "tools/check_collector_ui.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def manifest(extra="", app_extra="", app_attributes="", package=fixture.PACKAGE):
    return f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">{extra}
    <application {app_attributes}><activity android:name="dev.lukesteuber.freebee.fixture.CollectorFixtureActivity"/>{app_extra}</application></manifest>'''


def test_fixture_accepts_only_the_display_activity():
    fixture.fixture_manifest(manifest())


@pytest.mark.parametrize("element", ["service", "receiver", "provider"])
def test_background_component_is_rejected(element):
    with pytest.raises(ValueError):
        fixture.fixture_manifest(manifest(app_extra=f'<{element} android:name="Synthetic"/>'))


@pytest.mark.parametrize("extra", [
    '<uses-permission android:name="android.permission.INTERNET"/>',
    '<uses-permission-sdk-23 android:name="android.permission.BLUETOOTH_SCAN"/>',
])
def test_permission_is_rejected(extra):
    with pytest.raises(ValueError):
        fixture.fixture_manifest(manifest(extra=extra))


def test_production_application_is_rejected():
    with pytest.raises(ValueError):
        fixture.fixture_manifest(manifest(app_attributes='android:name=".App"'))


def test_production_identity_is_rejected():
    with pytest.raises(ValueError):
        fixture.fixture_manifest(manifest(package="io.github.pablocollantes.releasethebee"))
