"""Keep ADB USB-only while selecting one explicitly chosen physical phone."""
import json
import os
from pathlib import Path
import re
import subprocess

TARGET=Path(__file__).resolve().parents[2]/'private/phone-target.json'


def usb_phones():
    result=subprocess.run(['adb','devices','-l'],capture_output=True,text=True,check=True)
    phones=[]
    for line in result.stdout.splitlines()[1:]:
        fields=line.split()
        if len(fields)<2 or not any(field.startswith('usb:') for field in fields):continue
        phones.append({'serial':fields[0],'state':fields[1],
            'model':next((field[6:] for field in fields if field.startswith('model:')),'unknown')})
    return phones


def select_model(model,target=None):
    phones=[p for p in usb_phones() if p['model']==model and p['state']=='device']
    if len(phones)!=1:raise RuntimeError('Choose one uniquely identified, authorized USB model')
    path=Path(target) if target is not None else TARGET
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp');fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as out:
        json.dump({'serial':phones[0]['serial'],'model':model},out);out.flush();os.fsync(out.fileno())
    os.replace(temp,path);path.chmod(0o600)
    return model


def command(*args,target=None,require_target=False):
    path=Path(target) if target is not None else TARGET
    if not path.exists():
        if require_target:raise RuntimeError('Select the exact authorized USB phone first')
        return ['adb','-d',*args]
    selected=json.loads(path.read_text());serial=selected.get('serial');model=selected.get('model')
    if not isinstance(serial,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',serial):raise RuntimeError('Invalid private phone target')
    phones=[p for p in usb_phones() if p['serial']==serial and p['model']==model and p['state']=='device']
    if len(phones)!=1:raise RuntimeError('The selected USB phone is unavailable or needs authorization')
    # -s narrows the USB selection; retaining -d excludes emulator transports.
    return ['adb','-d','-s',serial,*args]
