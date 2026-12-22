"""Raw receiver files given to gps3 for conversion: how an upload is stored.

One folder per upload, uploads/<upload id>/, under the analysis worker's state
directory. The console and `bernese-analysis-worker convert` both write it here, so
the rules are in one place:

- whole or absent: files are written into a hidden folder that is renamed into place
  once every byte is on disk, so the worker never sees half an upload;
- read-only from then on (files 0444, folder 0555);
- NEVER deleted, converted or not (maintainer's decision, 2026-12-22). Only an upload
  that did not finish is removed, by the code that was writing it: it was never
  announced as received, and the person still has the originals.

WHERE THEY ARE KEPT
uploads/ may be a link. On gps3 it points to /srv/gnss-archive/raw-uploads, on the
archive disk, because raw files are kept for good and the system disk is small
(scripts/sudo/install_analysis_worker_gps3.sh makes it). The link is the only setting:
the console and the worker both follow it, so they can't disagree about the place.
That disk is nofail. When it isn't mounted the link points at nothing, and an upload
is refused: made as a folder instead, it would fill the system disk unseen.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path
from types import TracebackType
from typing import IO

from .run_queue import InvalidRequest, _fsync_dir, new_id

# No space, slash, leading dot or leading dash: the name goes on teqc's command line.
_FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}")


class UploadsUnavailable(OSError):
    """The folder raw files are kept in is not there (its disk is not mounted)."""


def uploads_dir(root: Path) -> Path:
    """The state directory's uploads/, made if there is none. Never replaces a dangling link."""
    d = root / "uploads"
    if d.is_symlink() and not d.is_dir():
        raise UploadsUnavailable(
            f"the raw files' folder ({os.readlink(d)}) is not there; is its disk mounted?"
        )
    d.mkdir(exist_ok=True)
    return d


def check_names(names: list[str]) -> None:
    """Refuse a list of files rinex-convert could not take. Raises InvalidRequest."""
    from pogf_geodetic_suite.conversion.raw_to_rinex import raw_kind

    if not names:
        raise InvalidRequest("no raw file was given")
    odd = [n for n in names if not _FILE_NAME.fullmatch(n)]
    if odd:
        raise InvalidRequest(
            "a raw file's name may hold only letters, digits, dot, dash and _: "
            + ", ".join(repr(n) for n in odd[:5])
        )
    # Case too: "A.T02" beside "a.T02" is one file twice on the PC it came from.
    if len({n.lower() for n in names}) != len(names):
        raise InvalidRequest("two files share a name; convert them in separate jobs")
    bad = [n for n in names if raw_kind(Path(n)) is None]
    if bad:
        raise InvalidRequest(f"not raw files rinex-convert reads: {', '.join(bad[:5])}")


class Incoming:
    """An upload being written. Leaving the block without finish() removes it.

    with Incoming(root) as up:
        with up.file("APAR055a.m00") as f: f.write(...)
        upload_id = up.finish()
    """

    def __init__(self, root: Path) -> None:
        self.uploads = uploads_dir(root)
        self.id = new_id()
        self.folder = self.uploads / f".{self.id}.tmp"
        self.sha256: dict[str, str] = {}
        self._finished = False

    def __enter__(self) -> Incoming:
        self.folder.mkdir()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if not self._finished:
            shutil.rmtree(self.folder, ignore_errors=True)

    def file(self, name: str, mtime: float | None = None) -> _IncomingFile:
        """A new file to write. ``mtime``: the original's time, kept on the copy."""
        return _IncomingFile(self, name, mtime)

    def finish(self) -> str:
        """Put every byte on disk, make the upload read-only and give it its name.

        The slow part, so the console runs it off its event loop. Returns the upload id.
        """
        for name in self.sha256:
            path = self.folder / name
            with path.open("rb") as f:
                os.fsync(f.fileno())
            path.chmod(0o444)
        _fsync_dir(self.folder)
        done = self.uploads / self.id
        os.rename(self.folder, done)
        self._finished = True
        done.chmod(0o555)
        _fsync_dir(self.uploads)
        return self.id


class _IncomingFile:
    """One file, hashed as it is written. finish() puts it on disk for good."""

    def __init__(self, upload: Incoming, name: str, mtime: float | None) -> None:
        self.upload, self.name, self.mtime = upload, name, mtime
        self.path = upload.folder / name
        self._h = hashlib.sha256()
        self._fh: IO[bytes] | None = None

    def __enter__(self) -> _IncomingFile:
        self._fh = self.path.open("xb")
        return self

    def write(self, data: bytes) -> None:
        assert self._fh is not None
        self._fh.write(data)
        self._h.update(data)

    def __exit__(
        self,
        kind: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        assert self._fh is not None
        self._fh.close()
        if kind is None:
            if self.mtime is not None:
                os.utime(self.path, (self.mtime, self.mtime))
            self.upload.sha256[self.name] = self._h.hexdigest()
