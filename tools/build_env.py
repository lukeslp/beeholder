"""Minimal child environments for builds and offline verification.

Build tools inherit only the variables they need. Cloud tokens, API keys, JVM
injection variables and Git repository redirection are dropped; Git also runs
with replace refs disabled so a pinned commit cannot be substituted.
"""
from __future__ import annotations

import os

ALLOWED = frozenset({
    'PATH', 'HOME', 'TMPDIR', 'TEMP', 'TMP', 'LANG', 'LC_ALL', 'LC_CTYPE',
    'TERM', 'SHELL', 'USER', 'LOGNAME',
    'JAVA_HOME', 'ANDROID_HOME', 'ANDROID_SDK_ROOT', 'ANDROID_USER_HOME',
    'GRADLE_USER_HOME', 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME',
    'SYSTEMROOT', 'COMSPEC', 'PATHEXT',
})


def build_environment(**overrides) -> dict:
    """Return only allowlisted variables plus explicit overrides."""
    environment = {name: value for name, value in os.environ.items() if name in ALLOWED}
    environment.update({name: value for name, value in overrides.items() if value is not None})
    return environment


def git_environment(**overrides) -> dict:
    """Build environment that ignores replace refs and other Git redirection."""
    environment = build_environment(**overrides)
    environment['GIT_NO_REPLACE_OBJECTS'] = '1'
    environment['GIT_CONFIG_NOSYSTEM'] = '1'
    environment['GIT_CONFIG_GLOBAL'] = os.devnull
    return environment
