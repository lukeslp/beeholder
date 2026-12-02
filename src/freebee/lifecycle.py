"""One process owns a library until its workers and transports have stopped."""
import fcntl
import os
from pathlib import Path


class ReceiverLease:
    def __init__(self,data):self.path=Path(data)/'receiver.lock';self.file=None
    def __enter__(self):
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        fd=os.open(self.path,os.O_CREAT|os.O_RDWR,0o600)
        self.file=os.fdopen(fd,'a+b')
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            self.file.close();self.file=None
            raise RuntimeError('A receiver still owns this library') from None
        return self
    def __exit__(self,*args):
        if self.file:self.file.close();self.file=None


def receiver_busy(data):
    try:
        with ReceiverLease(data):return False
    except RuntimeError:return True
