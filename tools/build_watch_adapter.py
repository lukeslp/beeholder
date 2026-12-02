#!/usr/bin/env python3
"""Verify/build the isolated Dick Tracy owner-review adaptation; never install it.

The reviewed source kit stays private and unchanged. A build requires the original
SDK/toolchain versions, not a substituted platform or phone-extracted framework.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build_env import build_environment, git_environment  # noqa: E402
KIT_SHA256 = '42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71'
UPSTREAM_REVISION = '9b936daf9214cd2470bdb84b85102aacf6203397'
UPSTREAM_SHA256 = '24a8f0f1ef7d658311645019003ad9492b0886587f514218aa242b28c3888cc6'
UPSTREAM_PATCH = ROOT / 'patches/dick-tracy-watch/current-upstream.patch'
ANDROID_VERSION = '0.11.1-bee.2'
VERSION_CODE = 17
GRADLE_VERSION = '9.6.1'
PACKAGE = 'com.lukesteuber.gadgetwatch'
NATIVE_REVIEW_PACKAGE = 'io.github.pablocollantes.releasethebee'
RETAINED_DEPENDENCY_QUERIES = {'com.google.android.aicore'}
PREFIX = 'dick-tracy-watch/'
SOURCE = ROOT / 'private/watch-adapter/source'
PATCH = ROOT / 'patches/dick-tracy-watch/bee-owner-review.patch'
BASE = 'android/app/src/main/java/com/lukesteuber/gadgetwatch/'
PATCH_FILES = (
    'android/app/build.gradle.kts', 'android/app/src/main/AndroidManifest.xml',
    BASE+'Models.kt', BASE+'Station.kt', BASE+'MainActivity.kt',
    BASE+'BeeBinding.kt', BASE+'BeeBridge.kt', BASE+'BeeBridgeScreens.kt',
    BASE+'BeeReviewLaunch.kt', BASE+'AndroidBeeReviewLaunch.kt',
    'android/app/src/main/res/xml/network_security_config.xml',
    'android/app/src/main/assets/bee-bridge-LICENSE.txt',
    'android/app/src/test/java/com/lukesteuber/gadgetwatch/BeeBindingTest.kt',
    'android/app/src/test/java/com/lukesteuber/gadgetwatch/BeeBridgeTest.kt',
    'android/app/src/test/java/com/lukesteuber/gadgetwatch/BeeReviewLaunchTest.kt',
)


def verify_kit(path):
    path = Path(path)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != KIT_SHA256:
        raise ValueError('Choose the exact reviewed 06d5502 source archive')
    return path


def extract(kit, destination):
    destination = Path(destination)
    with zipfile.ZipFile(kit) as archive:
        for item in archive.infolist():
            parts = PurePosixPath(item.filename)
            if not item.filename.startswith(PREFIX) or parts.is_absolute() or '..' in parts.parts or stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError('Unexpected source archive path')
            relative = Path(*parts.parts[1:])
            if str(relative) == '.': continue
            target = destination / relative
            if item.is_dir(): target.mkdir(mode=0o700, parents=True, exist_ok=True); continue
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.write_bytes(archive.read(item))
            target.chmod(0o700 if item.external_attr >> 16 & 0o111 else 0o600)


def source_files(root):
    generated = ('android/.gradle/', 'android/.kotlin/', 'android/build/',
                 'android/app/build/', 'android/localmodels/build/', 'android/publicdata/build/')
    return {str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()
            and not str(p.relative_to(root)).startswith(generated)}


def current_base(kit, destination):
    """Pinned kit plus the exact current upstream version/category delta.

    Runtime Kotlin, watch code and encrypted storage are identical at both source
    revisions. The provenance note records excluded documentation/batch-file edits.
    """
    if not UPSTREAM_PATCH.is_file() or hashlib.sha256(UPSTREAM_PATCH.read_bytes()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError('Current upstream overlay differs from its reviewed identity')
    extract(kit, destination)
    subprocess.run(['git','apply','--unidiff-zero','--check',str(UPSTREAM_PATCH)],cwd=destination,
                   check=True,capture_output=True,env=git_environment())
    subprocess.run(['git','apply','--unidiff-zero',str(UPSTREAM_PATCH)],cwd=destination,
                   check=True,capture_output=True,env=git_environment())


def refresh_patch(kit):
    """Explicit maintainer operation; only the declared adapter files may change."""
    if not SOURCE.is_dir(): raise ValueError('Prepare the private adaptation source first')
    with tempfile.TemporaryDirectory(prefix='bee-watch-pristine-') as directory:
        original = Path(directory); current_base(kit, original)
        before, after = source_files(original), source_files(SOURCE)
        changed = {name for name in before | after if (name not in before or name not in after or
                   (original/name).read_bytes() != (SOURCE/name).read_bytes())}
        if changed - set(PATCH_FILES): raise ValueError('Unrelated source changes preserved; patch was not replaced')
        output = []
        for name in PATCH_FILES:
            if name not in changed: continue
            old = (original/name).read_text().splitlines(keepends=True) if name in before else []
            new = (SOURCE/name).read_text().splitlines(keepends=True) if name in after else []
            output.append(f'diff --git a/{name} b/{name}\n')
            if name not in before: output.append('new file mode 100644\n')
            elif name not in after: output.append('deleted file mode 100644\n')
            output.extend(difflib.unified_diff(old, new, fromfile='a/'+name if name in before else '/dev/null',
                tofile='b/'+name if name in after else '/dev/null', n=0))
        PATCH.parent.mkdir(parents=True, exist_ok=True)
        PATCH.write_text(''.join(output))
    return len(changed)


def prepare(kit):
    if not PATCH.is_file(): raise ValueError('The reviewed adapter patch is unavailable')
    with tempfile.TemporaryDirectory(prefix='bee-watch-expected-') as directory:
        expected = Path(directory); current_base(kit, expected)
        subprocess.run(['git','apply','--unidiff-zero','--check',str(PATCH)],cwd=expected,check=True,capture_output=True,env=git_environment())
        subprocess.run(['git','apply','--unidiff-zero',str(PATCH)],cwd=expected,check=True,capture_output=True,env=git_environment())
        if not SOURCE.exists():
            SOURCE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copytree(expected,SOURCE)
        expected_paths = source_files(expected)
        if source_files(SOURCE) != expected_paths or any((SOURCE/name).read_bytes() != (expected/name).read_bytes() for name in expected_paths):
            raise ValueError('Private source differs from the exact reviewed archive plus patch; preserved for review')
        return len(expected_paths)


def apk_identity(manifest):
    """Check the assembled APK rather than echoing the intended source version."""
    root = ET.fromstring(manifest)
    android = '{http://schemas.android.com/apk/res/android}'
    application = root.find('application')
    if (root.get('package') != PACKAGE or root.get(android+'versionCode') != str(VERSION_CODE)
            or root.get(android+'versionName') != ANDROID_VERSION or application is None
            or application.get(android+'appCategory') not in ('7','productivity')
            or {item.get(android+'name') for item in root.findall('queries/package')} != {NATIVE_REVIEW_PACKAGE} | RETAINED_DEPENDENCY_QUERIES
            or any(item.get(android+'name') == 'android.permission.QUERY_ALL_PACKAGES' for item in root.findall('uses-permission'))):
        raise ValueError('APK identity or current application category did not match the reviewed upgrade')
    return {'package':PACKAGE,'android_version':root.get(android+'versionName'),
            'version_code':int(root.get(android+'versionCode')),'application_category':'productivity'}


def offline_gradle(environment):
    """Use an already retained pinned distribution; never bootstrap a download."""
    cache = Path(environment.get('GRADLE_USER_HOME', str(Path.home()/'.gradle')))/'wrapper/dists'/f'gradle-{GRADLE_VERSION}-bin'
    found = [path for path in cache.glob(f'*/gradle-{GRADLE_VERSION}/bin/gradle')
             if path.is_file() and (path.parents[2]/f'gradle-{GRADLE_VERSION}-bin.zip.ok').is_file()]
    if len(found) != 1:
        raise ValueError('Retain exactly one cached pinned Gradle distribution before building offline')
    return str(found[0])


def build_command(environment):
    return [offline_gradle(environment), '--offline', '--no-daemon', 'testDebugUnitTest',
            ':app:lintDebug', ':app:assembleDebug', '--console=plain']


def build():
    environment = build_environment(CONSENSUS_DISABLED='1')
    environment.setdefault('JAVA_HOME','/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home')
    environment.setdefault('ANDROID_HOME',str(Path.home()/'Library/Android/sdk'))
    platforms = Path(environment['ANDROID_HOME'])/'platforms'
    if not any((folder/'android.jar').is_file() and any(value in
               (folder/'source.properties').read_text().replace(' ','').splitlines()
               for value in ('AndroidVersion.ApiLevel=37','AndroidVersion.ApiLevel=37.0')) for folder in platforms.glob('android-37*')
               if (folder/'source.properties').is_file()):
        raise ValueError('Official Android SDK API 37 is required; compileSdk is not changed')
    if not Path(environment['JAVA_HOME'],'bin/java').is_file(): raise ValueError('Set JAVA_HOME to JDK 21')
    logs = ROOT/'private/watch-adapter/build.log'; logs.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with logs.open('wb') as output:
        result=subprocess.run(build_command(environment),
            cwd=SOURCE/'android',env=environment,stdout=output,stderr=subprocess.STDOUT)
    logs.chmod(0o600)
    if result.returncode: raise RuntimeError('Pinned Android build failed; diagnostics remain private')
    total=failures=errors=skipped=0
    for file in (SOURCE/'android').glob('*/build/test-results/testDebugUnitTest/TEST-*.xml'):
        node=ET.parse(file).getroot()
        total+=int(node.get('tests',0)); failures+=int(node.get('failures',0)); errors+=int(node.get('errors',0)); skipped+=int(node.get('skipped',0))
    if not total or failures or errors or skipped: raise RuntimeError('Android test evidence is incomplete')
    lint=ET.parse(SOURCE/'android/app/build/reports/lint-results-debug.xml').getroot()
    lint_errors=sum(issue.get('severity') in {'Error','Fatal'} for issue in lint.findall('issue'))
    warnings=sum(issue.get('severity')=='Warning' for issue in lint.findall('issue'))
    apk=SOURCE/'android/app/build/outputs/apk/debug/app-debug.apk'
    if lint_errors or not apk.is_file(): raise RuntimeError('Android build/lint evidence is incomplete')
    analyzer=Path(environment['ANDROID_HOME'])/'cmdline-tools/latest/bin/apkanalyzer'
    if not analyzer.is_file(): raise RuntimeError('SDK apkanalyzer is required for APK identity verification')
    manifest=subprocess.run([str(analyzer),'manifest','print',str(apk)],
        env=environment,capture_output=True,text=True,check=True)
    identity=apk_identity(manifest.stdout)
    signers=sorted((Path(environment['ANDROID_HOME'])/'build-tools').glob('*/apksigner'))
    if not signers: raise RuntimeError('SDK apksigner is required for public signer verification')
    verified=subprocess.run([str(signers[-1]),'verify','--verbose','--print-certs',str(apk)],
        env=environment,capture_output=True,text=True,check=True)
    certificates=re.findall(r'Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})',verified.stdout)
    if not certificates: raise RuntimeError('APK signer metadata is incomplete')
    return {**identity,'unit_tests':total,'skipped':skipped,
        'lint_errors':lint_errors,'lint_warnings':warnings,'apk_sha256':hashlib.sha256(apk.read_bytes()).hexdigest(),
        'apk_bytes':apk.stat().st_size,'apk_signature_verified':True,
        'signer_certificate_sha256':[value.lower() for value in certificates],
        'installed':False,'watch_binary_modified':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-kit',type=Path,required=True)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--verify-source',action='store_true')
    mode.add_argument('--refresh-patch',action='store_true',help='Explicit maintainer operation from the declared private adapter source')
    args=parser.parse_args()
    try:
        kit=verify_kit(args.source_kit)
        if args.refresh_patch:
            print(json.dumps({'patch_files':refresh_patch(kit),'source_archive_verified':True}));return
        count=prepare(kit)
        result={'source_archive_sha256':KIT_SHA256,'current_upstream_revision':UPSTREAM_REVISION,
                'current_upstream_patch_sha256':UPSTREAM_SHA256,'patch_sha256':hashlib.sha256(PATCH.read_bytes()).hexdigest(),
                'verified_source_files':count,'installed':False,'watch_binary_modified':False}
        if not args.verify_source:
            result.update(build())
            if prepare(kit) != count: raise ValueError('Source changed during the build')
        evidence=ROOT/('private/watch-adapter/source-evidence.json' if args.verify_source else 'private/watch-adapter/evidence.json')
        evidence.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        evidence.write_text(json.dumps(result,indent=2)+'\n');evidence.chmod(0o600)
        print(json.dumps(result,indent=2))
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,zipfile.BadZipFile,KeyError,ET.ParseError) as error:
        raise SystemExit('Watch adaptation check failed ('+type(error).__name__+'); source and private diagnostics were preserved')


if __name__=='__main__':main()
