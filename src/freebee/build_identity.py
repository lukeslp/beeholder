"""Content identity captured once at receiver startup, without private inputs."""
from functools import lru_cache
import hashlib
from pathlib import Path


@lru_cache(maxsize=1)
def source_identity():
    root=Path(__file__).parent
    digest=hashlib.sha256()
    count=0
    for path in sorted(root.iterdir()):
        if path.is_file() and path.suffix in ('.py','.js','.css','.html'):
            digest.update(path.name.encode()+b'\0'+hashlib.sha256(path.read_bytes()).digest())
            count+=1
    return {'startup_source_sha256':digest.hexdigest(),'source_files':count}
