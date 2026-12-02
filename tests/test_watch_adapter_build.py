"""Synthetic source/manifest boundaries for the no-install Gadget builder."""
import hashlib
import importlib.util
from pathlib import Path
import zipfile

import pytest


ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location('watch_adapter_build', ROOT / 'tools/build_watch_adapter.py')
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


@pytest.fixture
def synthetic_kit(tmp_path, monkeypatch):
    original_application = next(line[1:] for line in builder.UPSTREAM_PATCH.read_text().splitlines()
                                if line.startswith('-    <application'))
    kit = tmp_path / 'fictional-source.zip'
    members = {'android/app/build.gradle.kts': '\n'*12 + '        versionCode = 13\n        versionName = "0.11.0-agent-dev"\n',
               'android/app/src/main/AndroidManifest.xml': '\n'*4 + original_application + '\n',
               'watch/src/c/main.c': '/* Synthetic unchanged watch source. */\n',
               'android/app/src/main/java/Current.kt': '// Synthetic unchanged application source.\n'}
    with zipfile.ZipFile(kit, 'w') as archive:
        for name, content in members.items(): archive.writestr(builder.PREFIX + name, content)
    monkeypatch.setattr(builder, 'KIT_SHA256', hashlib.sha256(kit.read_bytes()).hexdigest())
    monkeypatch.setattr(builder, 'SOURCE', tmp_path / 'private/source')
    adapter = tmp_path / 'adapter.patch'
    # The real version hunk, isolated from Kotlin features that this fixture omits.
    adapter.write_text(builder.PATCH.read_text().split('diff --git a/android/app/src/main/AndroidManifest.xml')[0])
    monkeypatch.setattr(builder, 'PATCH', adapter)
    return kit, members


def test_exact_upstream_overlay_preserves_category_and_frozen_runtime(synthetic_kit, tmp_path):
    kit, members = synthetic_kit
    assert builder.verify_kit(kit) == kit
    assert builder.prepare(kit) == 4
    assert 'versionCode = 17' in (builder.SOURCE / 'android/app/build.gradle.kts').read_text()
    assert 'versionName = "0.11.1-bee.2"' in (builder.SOURCE / 'android/app/build.gradle.kts').read_text()
    assert 'android:appCategory="productivity"' in (builder.SOURCE / 'android/app/src/main/AndroidManifest.xml').read_text()
    for name in ('watch/src/c/main.c', 'android/app/src/main/java/Current.kt'):
        assert (builder.SOURCE / name).read_text() == members[name]
    assert builder.prepare(kit) == 4


@pytest.mark.parametrize('change', ['extra', 'runtime', 'watch'])
def test_source_verifier_preserves_and_rejects_unreviewed_changes(synthetic_kit, change):
    kit, _ = synthetic_kit
    builder.prepare(kit)
    name = {'extra':'unreviewed.txt', 'runtime':'android/app/src/main/java/Current.kt', 'watch':'watch/src/c/main.c'}[change]
    selected = builder.SOURCE / name
    selected.write_text('Synthetic unreviewed change\n')
    with pytest.raises(ValueError, match='exact reviewed archive plus patch'): builder.prepare(kit)
    assert selected.read_text() == 'Synthetic unreviewed change\n'
    before = builder.PATCH.read_bytes()
    with pytest.raises(ValueError, match='Unrelated source changes'): builder.refresh_patch(kit)
    assert builder.PATCH.read_bytes() == before


def test_changed_current_upstream_overlay_is_rejected_before_extract(synthetic_kit, tmp_path, monkeypatch):
    kit, _ = synthetic_kit
    altered = tmp_path / 'altered.patch'; altered.write_bytes(builder.UPSTREAM_PATCH.read_bytes() + b'\n')
    monkeypatch.setattr(builder, 'UPSTREAM_PATCH', altered)
    destination = tmp_path / 'not-created'
    with pytest.raises(ValueError, match='reviewed identity'): builder.current_base(kit, destination)
    assert not destination.exists()


def manifest(**changes):
    values = dict(package=builder.PACKAGE, versionCode='17', versionName='0.11.1-bee.2', appCategory='7',
                  nativePackage=builder.NATIVE_REVIEW_PACKAGE)
    values.update(changes)
    return ('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}" '
            'android:versionCode="{versionCode}" android:versionName="{versionName}">'
            '<queries><package android:name="{nativePackage}"/><package android:name="com.google.android.aicore"/></queries>'
            '<application android:appCategory="{appCategory}"/></manifest>').format(**values)


def test_apk_identity_is_read_from_the_built_manifest():
    result = builder.apk_identity(manifest())
    assert result == {'package':builder.PACKAGE, 'android_version':'0.11.1-bee.2',
                      'version_code':17, 'application_category':'productivity'}
    assert builder.apk_identity(manifest(appCategory='productivity')) == result


@pytest.mark.parametrize('changed', [{'versionCode':'16'}, {'versionCode':'15'}, {'versionName':'0.11.0-bee.2'},
    {'package':'synthetic.other.app'}, {'appCategory':''}, {'appCategory':'0'}, {'nativePackage':'synthetic.other'}])
def test_apk_identity_refuses_old_version_or_lost_category(changed):
    with pytest.raises(ValueError, match='reviewed upgrade'): builder.apk_identity(manifest(**changed))


def test_apk_manifest_requires_only_the_narrow_owned_package_query():
    valid = manifest()
    broad = valid.replace('<application ', '<uses-permission android:name="android.permission.QUERY_ALL_PACKAGES"/><application ')
    missing = valid.replace(f'<package android:name="{builder.NATIVE_REVIEW_PACKAGE}"/>', '')
    extra = valid.replace('</queries>', '<package android:name="synthetic.extra"/></queries>')
    for invalid in (broad, missing, extra):
        with pytest.raises(ValueError, match='reviewed upgrade'): builder.apk_identity(invalid)


def test_offline_build_requires_the_retained_pinned_distribution(tmp_path):
    environment = {'GRADLE_USER_HOME': str(tmp_path)}
    with pytest.raises(ValueError, match='cached pinned Gradle'): builder.build_command(environment)
    distribution = tmp_path / 'wrapper/dists' / f'gradle-{builder.GRADLE_VERSION}-bin' / 'synthetic-cache'
    binary = distribution / f'gradle-{builder.GRADLE_VERSION}/bin/gradle'
    binary.parent.mkdir(parents=True); binary.write_text('# Synthetic retained Gradle\n')
    with pytest.raises(ValueError, match='cached pinned Gradle'): builder.build_command(environment)
    (distribution / f'gradle-{builder.GRADLE_VERSION}-bin.zip.ok').touch()
    command = builder.build_command(environment)
    assert command[0] == str(binary) and '--offline' in command
    assert 'testDebugUnitTest' in command and ':app:lintDebug' in command and ':app:assembleDebug' in command
    assert './gradlew' not in command  # No wrapper bootstrap/download path.
