"""Explicit inference destinations; no discovery, redirects, retries or cloud fallback."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import io
import json
import math
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

import numpy as np

ROLES = ('speech', 'summary')
MAX_RESPONSE = 2 * 1024 * 1024
JSON_GENERATION_SETTINGS = {'version': 1, 'temperature': 0, 'context_tokens': 8192,
                            'maximum_output_tokens': 1200, 'timeout_seconds': 180}
# Model inference runs on the inference Mac. The default summary endpoint is the
# loopback port of the dedicated inference tunnel (org.freebee.inference-tunnel;
# see inference_tunnel.py), which forwards only to the inference Mac's Ollama.
# It never selects an Ollama on this Mac: with the tunnel down, summary requests
# fail and the transcript is kept, with no fallback.
TUNNEL_SUMMARY_URL = 'http://127.0.0.1:11435'
DEFAULTS = {'speech': ('mlx', 'mlx-community/whisper-base-mlx', ''),
            'summary': ('ollama', 'qwen3:8b', TUNNEL_SUMMARY_URL)}


class InferenceError(RuntimeError):
    """Safe to display: never carries provider bodies, URLs or credentials."""


class InferenceConfigError(ValueError):
    """Fixed, content-free configuration guidance that is safe for CLI output."""


class InvalidJSONResponse(InferenceError):
    """Selected endpoint replied, but its output cannot satisfy a JSON contract."""


def endpoint(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or re.search(r'[\s\\\x00-\x1f\x7f]', value):
        raise InferenceConfigError('Use a plain inference base URL without credentials or parameters')
    try:
        url = urllib.parse.urlsplit(value)
        port = url.port
        host = url.hostname
    except ValueError:
        raise InferenceConfigError('Invalid inference base URL') from None
    if (url.scheme not in ('http', 'https') or not host or url.username is not None or url.password is not None
            or url.query or url.fragment or '?' in value or '#' in value
            or not re.fullmatch(r'[A-Za-z0-9.:-]+', host)
            or not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)*/?', url.path)
            or (port is not None and not 1 <= port <= 65535)):
        raise InferenceConfigError('Invalid inference base URL')
    local = host.lower() in ('localhost', '127.0.0.1', '::1')
    if not local and url.scheme != 'https':
        raise InferenceConfigError('Non-loopback inference requires HTTPS')
    host = host.lower()
    authority = '[' + host + ']' if ':' in host else host
    if port is not None: authority += ':' + str(port)
    return urllib.parse.urlunsplit((url.scheme, authority, url.path.rstrip('/'), '', '')), local


@dataclass(frozen=True)
class Profile:
    role: str
    backend: str
    model: str
    base_url: str = ''
    key_env: str = ''
    allow_remote: bool = False
    live: bool = False
    remote_since: int = 0

    @property
    def remote(self):
        return bool(self.base_url and (not endpoint(self.base_url)[1] or 'cloud' in self.model.lower()))

    @property
    def fingerprint(self):
        fields = {k: v for k, v in asdict(self).items() if k not in ('key_env', 'allow_remote')}
        return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()

    def provenance(self):
        return {'backend': self.backend, 'requested_model': self.model, 'base_url': self.base_url}


def profile(config, role):
    if role not in ROLES: raise InferenceConfigError('Choose speech or summary')
    all_profiles = config.get('inference', {})
    if not isinstance(all_profiles, dict) or set(all_profiles) - set(ROLES):
        raise InferenceConfigError('Invalid inference profiles')
    settings = all_profiles.get(role, {})
    if not isinstance(settings, dict) or set(settings) - {'backend', 'model', 'base_url', 'key_env', 'allow_remote', 'live', 'remote_since'}:
        raise InferenceConfigError('Only public inference settings belong in configuration')
    backend, default_model, base = DEFAULTS[role]
    backend = settings.get('backend', backend)
    allowed = ('mlx', 'openai') if role == 'speech' else ('ollama', 'openai', 'none')
    if backend not in allowed: raise InferenceConfigError('Unsupported inference backend for this purpose')
    model = settings.get('model', config.get(role + '_model', default_model))
    if backend == 'none': model = ''
    if not isinstance(model, str) or len(model) > 256 or (backend != 'none' and (not model or re.search(r'[\s\x00-\x1f\x7f]', model))):
        raise InferenceConfigError('Choose an inference model identifier')
    if backend == 'openai' and not settings.get('base_url'):
        raise InferenceConfigError('OpenAI-compatible inference needs an explicit base URL')
    base_url = settings.get('base_url', base if backend == 'ollama' else '')
    if backend in ('mlx', 'none'):
        if base_url or settings.get('key_env'): raise InferenceConfigError('This backend has no endpoint or API key')
    else: base_url, _ = endpoint(base_url)
    key_env = settings.get('key_env', '')
    if not isinstance(key_env, str) or (key_env and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', key_env)):
        raise InferenceConfigError('Choose an environment variable name, not an API key')
    allow = settings.get('allow_remote', False)
    live = settings.get('live', role == 'speech' and backend == 'mlx')
    if type(allow) is not bool or type(live) is not bool or (role == 'summary' and live):
        raise InferenceConfigError('Invalid inference policy')
    since = settings.get('remote_since', 0)
    if type(since) is not int or not 0 <= since <= 4102444800000: raise InferenceConfigError('Invalid inference permission date')
    result = Profile(role, backend, model, base_url, key_env, allow, live, since)
    if result.remote and not allow:
        raise InferenceConfigError('Remote inference requires explicit permission for this destination and model')
    if result.remote and not since: raise InferenceConfigError('Configure remote inference with the owner CLI to establish its start date')
    return result


def valid_key(value):
    if not isinstance(value, str) or not re.fullmatch(r'[\x21-\x7e]{8,4096}', value):
        raise InferenceConfigError('API keys must contain 8 to 4096 printable characters without whitespace')
    return value


def api_key(config, selected):
    if selected.key_env:
        value = os.environ.get(selected.key_env)
        if not value: raise InferenceError('The configured inference key environment variable is empty')
        return valid_key(value)
    saved = config.get('_inference_keys', {}).get(selected.role, {})
    if saved and saved.get('base_url') == selected.base_url:
        return valid_key(saved.get('key'))
    if selected.base_url and not endpoint(selected.base_url)[1]:
        raise InferenceError('Set a key for the selected inference destination')
    return None


def describe(config):
    result = {}
    for role in ROLES:
        selected = profile(config, role)
        try: present = bool(api_key(config, selected)) if selected.base_url else False
        except (InferenceError, ValueError): present = False
        result[role] = dict(selected.provenance(), remote=selected.remote, allow_remote=selected.allow_remote,
                            live=selected.live, key_source='environment' if selected.key_env else ('vault' if present else 'none'),
                            key_present=present, remote_since=selected.remote_since, profile_digest=selected.fingerprint)
    return result


def recording_permissions(config, started_at):
    if type(started_at) not in (int, float) or not math.isfinite(started_at): return {}
    return {role: selected.fingerprint for role in ROLES if (selected := profile(config, role)).remote
            and selected.remote_since <= started_at <= int(time.time() * 1000) + 300000}


def require_recording_permission(selected, entry):
    if selected.remote and (not entry or entry.get('inference_permissions', {}).get(selected.role) != selected.fingerprint):
        raise InferenceError('This recording is not authorized for the selected remote inference profile')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise InferenceError('Inference endpoint redirects are refused')


def post(config, selected, path, body, content_type, timeout=120):
    if selected.remote and not selected.allow_remote: raise InferenceError('Remote inference is disabled')
    key = api_key(config, selected)
    headers = {'Content-Type': content_type, 'Accept': 'application/json'}
    if key: headers['Authorization'] = 'Bearer ' + key
    request = urllib.request.Request(selected.base_url + path, data=body, headers=headers, method='POST')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE: raise InferenceError('Inference response exceeded its size limit')
        result = json.loads(raw)
        if not isinstance(result, dict): raise InferenceConfigError()
        return result
    except InferenceError: raise
    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        raise InferenceError('Inference request rejected (HTTP ' + str(code) + ')') from None
    except Exception:
        raise InferenceError('Inference request failed; check the selected endpoint and model') from None


class ApiSpeech:
    def __init__(self, config):
        self.config = config
        self.profile = profile(config, 'speech')
        self.model = self.profile.model

    def warm(self):
        # Readiness is configuration validation, never a ping or paid inference.
        api_key(self.config, self.profile)

    def pcm(self, pcm, offset=0, authorize=None):
        samples = np.asarray(pcm, dtype=np.float32)
        if samples.ndim != 1 or len(samples) > 30 * 16000 or not np.isfinite(samples).all():
            raise InferenceError('Invalid speech window')
        if not len(samples): return []
        if not math.isfinite(offset) or offset < 0: raise InferenceError('Invalid speech offset')
        # Match the existing local quiet-window filter; it is not a VAD guarantee.
        if float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))) < 10 ** (-50 / 20): return []
        wav = io.BytesIO()
        with wave.open(wav, 'wb') as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
            out.writeframes(np.rint(np.clip(samples, -1, 32767 / 32768) * 32768).astype('<i2').tobytes())
        boundary = 'bee-' + secrets.token_hex(16)
        fields = {'model': self.model, 'response_format': 'verbose_json', 'timestamp_granularities[]': 'segment'}
        language = self.config.get('language', 'en')
        if language:
            if not isinstance(language, str) or not re.fullmatch('[a-z]{2,3}', language): raise InferenceError('Use a language code or leave it empty for detection')
            fields['language'] = language
        chunks = []
        for name, value in fields.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="window.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode(),
                       wav.getvalue(), f'\r\n--{boundary}--\r\n'.encode()])
        if authorize: authorize()
        result = post(self.config, self.profile, '/audio/transcriptions', b''.join(chunks), 'multipart/form-data; boundary=' + boundary)
        segments = result.get('segments')
        if not isinstance(segments, list) or len(segments) > 2048:
            raise InferenceError('Speech endpoint must return timestamped verbose_json segments')
        if not segments and result.get('text') not in (None, ''): raise InferenceError('Speech text has no source timestamps')
        duration = len(samples) / 16000
        output = []; previous = 0
        for segment in segments:
            if not isinstance(segment, dict): raise InferenceError('Invalid speech segments')
            start, end, text = (segment.get(k) for k in ('start', 'end', 'text'))
            if (type(start) not in (int, float) or type(end) not in (int, float) or not math.isfinite(start)
                    or not math.isfinite(end) or not 0 <= start <= end <= duration + .1 or start < previous
                    or not isinstance(text, str) or len(text) > 10000):
                raise InferenceError('Invalid speech segments')
            previous = start
            if text.strip(): output.append({'start': offset + min(start, duration), 'end': offset + min(end, duration), 'text': text.strip()})
        return output

    def windows(self, windows, authorize=None):
        from .audio import transcribe_windows
        return transcribe_windows(self, windows, authorize)

    def chunks(self, blocks, authorize=None):
        from .audio import PCMStream
        stream = PCMStream(blocks, authorize)
        output, elapsed = self.windows(stream, authorize)
        return output, elapsed, stream.info

    def bytes(self, raw, authorize=None):
        return self.chunks((raw,), authorize)

    def file(self, path, authorize=None):
        from .audio import file_blocks
        return self.chunks(file_blocks(path), authorize)


def make_speech(config):
    selected = profile(config, 'speech')
    if selected.backend == 'openai': return ApiSpeech(config)
    from .audio import Speech
    return Speech(selected.model, config.get('language', 'en'))


def prepare_speech(config):
    """Explicit model setup may download weights; ordinary inference never does."""
    selected = profile(config, 'speech')
    if selected.backend != 'mlx': raise InferenceConfigError('Model preparation applies only to the MLX speech backend')
    from pathlib import Path
    if not Path(selected.model).expanduser().is_dir():
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', selected.model):
            raise InferenceConfigError('Choose a local model directory or a Hugging Face repository identifier')
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id=selected.model)
    from .audio import cached_speech_model
    cached_speech_model(selected.model)


def generate_json(config, messages, schema, authorize=None):
    """Shared bounded transport; the caller applies its own output contract."""
    selected = profile(config, 'summary')
    if selected.backend == 'none': raise InferenceError('Generated summaries are disabled')
    if authorize: authorize()
    if selected.backend == 'ollama':
        body = {'model': selected.model, 'messages': messages, 'stream': False, 'think': False, 'format': schema,
                'options': {'temperature': JSON_GENERATION_SETTINGS['temperature'],
                            'num_ctx': JSON_GENERATION_SETTINGS['context_tokens'],
                            'num_predict': JSON_GENERATION_SETTINGS['maximum_output_tokens']}}
        response = post(config, selected, '/api/chat', json.dumps(body).encode(), 'application/json', JSON_GENERATION_SETTINGS['timeout_seconds'])
        message = response.get('message')
        if not isinstance(message, dict): raise InvalidJSONResponse('Invalid JSON model response')
        content = message.get('content')
    else:
        body = {'model': selected.model, 'messages': messages, 'stream': False, 'response_format': {'type': 'json_object'},
                'temperature': JSON_GENERATION_SETTINGS['temperature'], 'max_tokens': JSON_GENERATION_SETTINGS['maximum_output_tokens']}
        response = post(config, selected, '/chat/completions', json.dumps(body).encode(), 'application/json', JSON_GENERATION_SETTINGS['timeout_seconds'])
        try: content = response['choices'][0]['message']['content']
        except (KeyError, IndexError, TypeError): raise InvalidJSONResponse('Invalid JSON model response') from None
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('Duplicate JSON key')
            result[key] = value
        return result
    def reject_constant(value):
        raise ValueError('Non-finite JSON number')
    try:
        if not isinstance(content, str) or len(content) > 32000: raise InferenceConfigError()
        result = json.loads(content, object_pairs_hook=unique_object, parse_constant=reject_constant)
        if not isinstance(result, dict): raise InferenceConfigError()
    except (ValueError, TypeError): raise InvalidJSONResponse('Inference endpoint must return a valid JSON object') from None
    served = response.get('model')
    if served is not None and (not isinstance(served, str) or not 1 <= len(served) <= 256):
        raise InferenceError('Invalid returned model identity')
    return result, dict(selected.provenance(), served_model=served)


def summarize(config, messages, schema, authorize=None):
    note, provenance = generate_json(config, messages, schema, authorize)
    try:
        if (not isinstance(note.get('title'), str) or not isinstance(note.get('summary'), str)
                or len(note['title']) > 1000 or len(note['summary']) > 16000
                or not isinstance(note.get('action_items'), list) or len(note['action_items']) > 30
                or any(not isinstance(t, str) or len(t) > 2000 for t in note['action_items'])): raise InferenceConfigError()
    except (ValueError, TypeError): raise InferenceError('Summary endpoint must return a valid JSON note') from None
    # Preserve the established note API. Recall records returned model identity
    # separately and cannot bypass this note-specific validation.
    provenance.pop('served_model', None)
    return note, provenance
