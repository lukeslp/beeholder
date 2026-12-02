#!/usr/bin/env python3
"""Replay an explicitly selected local AAC file through the real RTB receiver.

Reports timing/counts only. Audio, captions and notes remain in private/library.
"""
import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import struct
import time
import uuid

from freebee.audio import complete_bytes
from freebee.runtime import config, request

ROOT = Path(__file__).resolve().parents[1]


def frame(op, payload):
    mask = os.urandom(4)
    if len(payload) < 126:
        head = bytes([0x80 | op, 0x80 | len(payload)])
    else:
        head = bytes([0x80 | op, 0xFE]) + struct.pack(">H", len(payload))
    return head + mask + bytes(v ^ mask[i % 4] for i, v in enumerate(payload))


async def replay(path, realtime):
    cfg = config(); id = "replay-" + str(uuid.uuid4())
    data, metrics = complete_bytes(path.read_bytes())
    if not metrics['complete_frames']:
        raise ValueError('No complete AAC frames to replay')
    reader, writer = await asyncio.open_connection('127.0.0.1', cfg['port'])
    key = base64.b64encode(os.urandom(16)).decode()
    writer.write((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{cfg['port']}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Authorization: Bearer {cfg['token']}\r\nSec-WebSocket-Key: {key}\r\n\r\n").encode())
    await writer.drain()
    if not (await reader.readuntil(b'\r\n\r\n')).startswith(b'HTTP/1.1 101'):
        raise RuntimeError('Receiver refused replay')
    for msg in ({'type':'hello','device':'replay','app':'freebee-test','codec':'aac-adts'},
                {'type':'session_start','session':id,'device':'replay','started_at':int(time.time()*1000),'kind':'summary','trigger':'replay'}):
        writer.write(frame(1,json.dumps(msg).encode()))
    start=time.monotonic();first_caption=None;processing=[]
    for seq, offset in enumerate(range(0,len(data),491)):
        writer.write(frame(2,struct.pack('>IQ',seq,int(time.time()*1000))+data[offset:offset+491]))
        await writer.drain()
        if realtime:
            await asyncio.sleep(metrics['duration_seconds']*min(491,len(data)-offset)/len(data))
        events=request('/freebee/api/events')['events']
        for event in events:
            if event.get('id')==id and event['type']=='caption':
                first_caption=first_caption if first_caption is not None else round(time.monotonic()-start,3)
                processing.append(event['processing_seconds'])
    writer.write(frame(1,json.dumps({'type':'session_end','session':id,'reason':'replay complete'}).encode()))
    await writer.drain()
    entry=None
    for _ in range(120):
        events=request('/freebee/api/events')['events']
        if first_caption is None and any(x.get('id')==id and x['type']=='caption' for x in events):
            first_caption=round(time.monotonic()-start,3)
        entry=request('/api/entries/'+id)
        if entry['status'] in ('done','error'):break
        await asyncio.sleep(.5)
    writer.close();await writer.wait_closed()
    result={'id':id,'source_duration_seconds':metrics['duration_seconds'],'realtime':realtime,
            'first_caption_seconds':first_caption,'status':entry['status'],
            'final_segments':len((entry.get('transcript') or {}).get('segments',[])),
            'summary_characters':len(entry.get('summary') or ''),'capture':entry.get('capture'),
            'elapsed_seconds':round(time.monotonic()-start,3)}
    output=ROOT/'private/replay-result.json';output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2)+'\n');output.chmod(0o600)
    print(json.dumps({k:v for k,v in result.items() if k!='id'},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('audio',type=Path);parser.add_argument('--realtime',action='store_true')
    args=parser.parse_args();asyncio.run(replay(args.audio,args.realtime))
