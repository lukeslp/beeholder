"""Private runtime credentials; command output never includes their values."""
import json
import os
from pathlib import Path
import secrets
import urllib.error
import urllib.request

from .upstream import ROOT

CONFIG = ROOT / "private/app-config.json"
DATA = ROOT / "private/library"
PUBLIC_FIELDS = {'port', 'speech_model', 'language', 'summary_model', 'caption_chunk_seconds', 'inference', 'private_origin', 'ingress_port', 'recovery_mode'}


def _write_settings(path, values):
    from .vault import fsync_dir
    temporary = path.with_suffix(path.suffix + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(values, out, indent=2); out.write('\n'); out.flush(); os.fsync(out.fileno())
    os.replace(temporary, path); fsync_dir(path.parent)


def config(path=None, key=None):
    """Runtime authentication is sealed with a Keychain-backed key, never a disk key."""
    from .vault import Vault, VaultLocked
    from .inference import profile, valid_key
    os.umask(0o077)
    path = Path(path) if path is not None else CONFIG
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    saved = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(saved, dict) or set(saved) - PUBLIC_FIELDS - {'token', 'browser_cookie', 'collector_token', 'auth_storage'}:
        raise ValueError('Unexpected configuration fields; provider keys belong in the encrypted key store')
    values = {"port":8740,"speech_model":"mlx-community/whisper-base-mlx","language":"en",
              "summary_model":"qwen3:8b","caption_chunk_seconds":4}
    values.update({k:v for k,v in saved.items() if k in PUBLIC_FIELDS})
    for role in ('speech', 'summary'): profile(values, role)
    from .transport import ListenerPolicy
    ListenerPolicy.from_config(values)
    if type(values.get('recovery_mode', False)) is not bool:raise ValueError('Invalid recovery mode')
    vault = Vault(path.parent / "config-vault", key)
    credentials = vault.read_json("runtime-auth")
    if "token" in saved or "browser_cookie" in saved:
        if not all(isinstance(saved.get(k),str) and saved[k] for k in ("token","browser_cookie")):
            raise VaultLocked("Incomplete legacy authentication; no credentials were replaced")
        credentials = {k:saved[k] for k in ("token","browser_cookie")}
        vault.write_json("runtime-auth", credentials)
        if vault.read_json("runtime-auth") != credentials: raise VaultLocked("Authentication migration failed")
    if credentials is None:
        if saved.get("auth_storage"): raise VaultLocked("Saved authentication is unavailable")
        credentials = {"token":secrets.token_hex(32),"browser_cookie":secrets.token_hex(32)}
        vault.write_json("runtime-auth",credentials)
    if "collector_token" not in credentials:
        credentials["collector_token"]=secrets.token_hex(32)
        vault.write_json("runtime-auth",credentials)
    public = dict(values,auth_storage="os-keychain-vault")
    if saved != public:
        _write_settings(path, public)
    provider_keys = vault.read_json('inference-keys', {})
    if not isinstance(provider_keys, dict) or set(provider_keys) - {'speech', 'summary'}:
        raise VaultLocked('Invalid inference key store')
    for item in provider_keys.values():
        if not isinstance(item, dict) or set(item) != {'base_url', 'key'} or not isinstance(item['base_url'], str):
            raise VaultLocked('Invalid inference key store')
        valid_key(item['key'])
    if key is None:
        from .secret_fingerprints import enroll
        enrolled = list(credentials.values()) + [item['key'] for item in provider_keys.values()]
        for role in ('speech', 'summary'):
            name = profile(values, role).key_env
            if name and os.environ.get(name): enrolled.append(valid_key(os.environ[name]))
        enroll(ROOT, enrolled)
    return dict(values, **credentials, _inference_keys=provider_keys)


def configure_inference(role, settings, path=None, key=None):
    """Persist public profile fields only; receiver settings take effect on restart."""
    from dataclasses import asdict
    from .inference import profile
    path = Path(path) if path is not None else CONFIG
    current = config(path, key)
    settings = dict(settings)
    if settings.get('allow_remote'):
        import time
        settings['remote_since'] = int(time.time() * 1000)
    profiles = dict(current.get('inference', {})); profiles[role] = settings
    selected = profile(dict(current, inference=profiles), role)
    profiles[role] = {k: v for k, v in asdict(selected).items() if k != 'role'}
    public = {k: v for k, v in current.items() if k in PUBLIC_FIELDS}
    public.update(inference=profiles, auth_storage='os-keychain-vault')
    _write_settings(path, public)
    return selected


def inference_key(role, value=None, remove=False, path=None, key=None):
    from .vault import Vault
    from .inference import profile, valid_key
    path = Path(path) if path is not None else CONFIG
    current = config(path, key)
    selected = profile(current, role)
    keys = dict(current['_inference_keys'])
    if remove: keys.pop(role, None)
    else:
        if selected.backend not in ('openai', 'ollama'): raise ValueError('This backend does not use an API key')
        if selected.key_env: raise ValueError('Clear the named environment key source before saving a vault key')
        value = valid_key(value)
        if key is None:
            from .secret_fingerprints import enroll
            enroll(ROOT, [value])
        keys[role] = {'base_url': selected.base_url, 'key': value}
    Vault(path.parent / 'config-vault', key).write_json('inference-keys', keys)


def request(path, method="GET", body=None, cfg=None):
    cfg = cfg or config()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{cfg['port']}" + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + cfg["token"], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read())


def configure_transport(origin, ingress_port, path=None, key=None):
    from .transport import ListenerPolicy
    path = Path(path) if path is not None else CONFIG
    current = config(path, key)
    public = {k:v for k,v in current.items() if k in PUBLIC_FIELDS}
    if origin:
        public.update(private_origin=origin, ingress_port=ingress_port)
    else:
        public.pop('private_origin', None); public.pop('ingress_port', None)
    ListenerPolicy.from_config(public)
    _write_settings(path, dict(public, auth_storage='os-keychain-vault'))
