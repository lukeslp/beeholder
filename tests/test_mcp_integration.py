import asyncio
import json

import pytest

from freebee import mcp_server


def test_mcp_tools_are_read_only_and_search_uses_existing_api(monkeypatch):
    calls = []
    monkeypatch.setattr(mcp_server, "share_request", lambda path, grant_file=None: calls.append(path) or {"results": []})
    server = mcp_server.build_server()
    async def run():
        tools = await server.list_tools()
        assert {t.name for t in tools} == {"search_notes", "get_recording"}
        assert all(t.annotations.readOnlyHint and not t.annotations.destructiveHint for t in tools)
        await server.call_tool("search_notes", {"query": "garden seeds"})
    asyncio.run(run())
    assert calls == ["/freebee/share/search?q=garden%20seeds"]


@pytest.mark.parametrize("base", [
    "http://127.0.0.1:8740/evil",
    "http://127.0.0.1:8740/?x=1",
    "http://127.0.0.1:8740/#x",
])
def test_scoped_grant_requires_an_origin_only_base(tmp_path, base):
    file = tmp_path / "client.json"
    file.write_text(json.dumps({"id": "share", "token": "synthetic", "base_url": base}))
    file.chmod(0o600)
    with pytest.raises(PermissionError):
        mcp_server.share_request("/freebee/share/search?q=x", file)


@pytest.mark.parametrize('token', ['synthetic-secret\r\nHeader: value', 'synthetic secret', 'synthetic-\u2764'])
def test_invalid_scoped_header_value_is_refused_without_echo_or_request(tmp_path, monkeypatch, token):
    file=tmp_path/'client.json'
    file.write_text(json.dumps({'id':'synthetic','token':token,'base_url':'http://127.0.0.1:1'}))
    file.chmod(0o600)
    monkeypatch.setattr(mcp_server.urllib.request,'build_opener',lambda *a:pytest.fail('Invalid credential reached HTTP setup'))
    with pytest.raises(PermissionError) as error:
        mcp_server.share_request('/freebee/share/search?q=x',file)
    assert token not in str(error.value)
