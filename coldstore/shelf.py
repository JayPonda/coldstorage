"""shelf: file-level storage for coldstorage.

Layout under <home>/coldstorage:
  <journal>/<key>/<original-filename>

One dump = one single file. Shelf only copies, hashes, reads back and removes
files. It knows nothing about journals' meaning, meals or relations: that is
manager.py's job.
"""
import hashlib
import os
import shutil
from pathlib import Path

CHUNK = 4 * 1024 * 1024


class ShelfError(Exception):
    pass


class SlotExists(ShelfError):
    """Another writer already owns this key's slot."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while data := f.read(CHUNK):
            h.update(data)
    return h.hexdigest()


class Shelf:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def slot(self, journal: str, key: str) -> Path:
        return self.root / journal / key

    def path_of(self, journal: str, key: str, filename: str) -> Path:
        return self.slot(journal, key) / filename

    def put(self, src: Path, journal: str, key: str) -> dict:
        """Copy src into the shelf, verify hash, return {filename,size,sha256}."""
        src = Path(src).expanduser().resolve()
        if src.is_dir():
            raise ShelfError(f"{src} is a directory; a dump must be a single file")
        if not src.is_file():
            raise ShelfError(f"not found: {src}")
        slot = self.slot(journal, key)
        slot.parent.mkdir(parents=True, exist_ok=True)
        try:
            slot.mkdir()  # atomic: only one process can create it
        except FileExistsError:
            raise SlotExists(f"slot already exists: {slot}")
        dest = slot / src.name
        tmp = slot / (src.name + ".part")
        try:
            shutil.copyfile(src, tmp)
            want, got = sha256_file(src), sha256_file(tmp)
            if want != got:
                raise ShelfError("copy verification failed (source changed during copy?)")
            os.chmod(tmp, 0o444)  # read-only: callers may use the file in place
            os.replace(tmp, dest)
        except BaseException:
            shutil.rmtree(slot, ignore_errors=True)
            raise
        return {"filename": src.name, "size": dest.stat().st_size, "sha256": got}

    def get(self, journal: str, key: str, filename: str, target, force: bool = False) -> Path:
        """Copy a stored file out. target: existing dir / trailing-slash path -> dir/filename, else file path."""
        stored = self.path_of(journal, key, filename)
        if not stored.is_file():
            raise ShelfError(f"stored file missing: {stored}")
        raw = str(target)
        t = Path(raw).expanduser()
        dest = t / filename if (t.is_dir() or raw.endswith(os.sep)) else t
        dest = dest.resolve()
        if dest.is_dir():
            raise ShelfError(f"{dest} is a directory")
        if dest.exists() and not force:
            raise ShelfError(f"{dest} exists; use force=true to overwrite")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".coldstore-part")
        try:
            shutil.copyfile(stored, tmp)
            os.replace(tmp, dest)
        finally:
            if tmp.exists():
                tmp.unlink()
        return dest

    def remove(self, journal: str, key: str) -> int:
        slot = self.slot(journal, key)
        freed = sum(p.stat().st_size for p in slot.glob("*") if p.is_file()) if slot.exists() else 0
        shutil.rmtree(slot, ignore_errors=True)
        jd = slot.parent
        if jd.exists() and not any(jd.iterdir()):
            jd.rmdir()
        return freed

    def verify(self, journal: str, key: str, filename: str, size: int, sha: str) -> list:
        p = self.path_of(journal, key, filename)
        if not p.is_file():
            return ["missing"]
        if p.stat().st_size != size:
            return ["size mismatch"]
        if sha256_file(p) != sha:
            return ["hash mismatch"]
        return []
