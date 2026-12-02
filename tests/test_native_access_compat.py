"""The shipped optional-access mount must not disable the predecessor console."""
import json
from pathlib import Path
import subprocess

SOURCE = (Path(__file__).parents[1] / 'src/freebee/web.js').read_text()
FUNCTION = SOURCE[SOURCE.index('function mountNativeAccess('):SOURCE.index('const nativeReaders =')]


def run(script):
    result = subprocess.run(['node', '-e', FUNCTION + '\n' + script], text=True,
                            capture_output=True, check=True)
    return json.loads(result.stdout)


def test_missing_native_module_preserves_normal_console_startup_without_requests():
    assert run('''
const window={};const root={textContent:''};const messages=[];
const access=mountNativeAccess({root,notice:v=>messages.push(v),api:()=>{throw Error('unexpected request')}});
(async()=>{await access.refresh();access.sourcesChanged(['synthetic']);
console.log(JSON.stringify({open:access.open(),status:root.textContent,messages}));})();
''') == {'open': False, 'status': 'Native phone access setup is unavailable. Reload to try again.',
          'messages': ['Native phone access setup is unavailable. Reload to try again.']}


def test_present_module_keeps_exact_reader_and_reviewer_profiles():
    assert run('''
const calls=[];const window={BeeholderNativeReaders:{mount:o=>{calls.push(o.mode||'reader');return o}}};
const reader={root:{},idPrefix:'reader'},reviewer={root:{},mode:'reviewer',idPrefix:'reviewer'};
console.log(JSON.stringify({sameReader:mountNativeAccess(reader)===reader,
 sameReviewer:mountNativeAccess(reviewer)===reviewer,calls}));
''') == {'sameReader': True, 'sameReviewer': True, 'calls': ['reader', 'reviewer']}


def test_incomplete_optional_module_does_not_crash_capture_controls():
    assert run('''
const window={BeeholderNativeReaders:{}};
const access=mountNativeAccess({});console.log(JSON.stringify({open:access.open()}));
''') == {'open': False}
