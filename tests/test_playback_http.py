import asyncio
import base64
from dataclasses import replace

from test_composition import make_app, headers
from test_aac_decode_resilience import _encode_adts


def test_owner_wav_stream_head_range_and_collector_denial(tmp_path):
    async def run():
        app=make_app(tmp_path)
        raw=_encode_adts()
        app.store.create({'id':'tone','kind':'summary','status':'done','started_at':1})
        app.vault.journal('tone').append(0,[{'seq':0,'captured_at_ms':1,'data':base64.b64encode(raw).decode()}],True)
        server=await asyncio.start_server(app.connection,'127.0.0.1',0)
        port=server.sockets[0].getsockname()[1];app.transport=replace(app.transport,local_port=port)
        async def fetch(method='GET',range_value=None,owner=True):
            reader,writer=await asyncio.open_connection('127.0.0.1',port)
            h=headers(auth=owner,host=f'127.0.0.1:{port}')
            if range_value:h['range']=range_value
            request=method+' /api/entries/tone/playback.wav HTTP/1.1\r\n'+'\r\n'.join(k+': '+v for k,v in h.items())+'\r\n\r\n'
            writer.write(request.encode());await writer.drain()
            response=await reader.read();writer.close();await writer.wait_closed()
            head,body=response.split(b'\r\n\r\n',1)
            return head,body
        head,full=await fetch()
        assert head.startswith(b'HTTP/1.1 200') and b'Content-Type: audio/wav' in head
        assert full[:4]==b'RIFF' and len(full)>44
        for range_value,slice_value in [('bytes=9-78',slice(9,79)),('bytes=-31',slice(-31,None)),('bytes=53-',slice(53,None))]:
            head,body=await fetch(range_value=range_value)
            assert head.startswith(b'HTTP/1.1 206') and body==full[slice_value]
        head,body=await fetch('HEAD')
        assert not body and f'Content-Length: {len(full)}'.encode() in head
        head,body=await fetch(range_value='bytes=999999999-')
        assert head.startswith(b'HTTP/1.1 416') and not body
        head,_=await fetch(owner=False);assert head.startswith(b'HTTP/1.1 401')
        app.store.delete('tone')
        head,_=await fetch();assert head.startswith(b'HTTP/1.1 404')
        server.close();await server.wait_closed()
        await asyncio.sleep(0)
    asyncio.run(run())
