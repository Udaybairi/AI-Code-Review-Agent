"""Safe extraction of ZIP and tar archives (doc 08 §3.2).

Defenses: path normalization (zip-slip, absolute paths, drive letters), entry-count
limit, declared-size limit, per-entry compression ratio, *actual* bytes-written cap
(declared sizes can lie), no symlinks/hardlinks/devices, and no recursion into nested
archives (nested archives are simply not on the extension allow-list).
"""

from __future__ import annotations

import posixpath
import re
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO

from codeguardian.core.errors import InputTooLarge, UnsafeArchive

MAX_RATIO = 100
_DRIVE = re.compile(r"^[A-Za-z]:")
_COPY_CHUNK = 64 * 1024


@dataclass
class ExtractLimits:
    max_entries: int
    max_total_bytes: int
    max_ratio: int = MAX_RATIO


@dataclass
class ExtractResult:
    files: list[str] = field(default_factory=list)  # normalized relative posix paths
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (name, reason)


def normalize_member_name(name: str) -> str:
    """Return a safe relative POSIX path or raise UnsafeArchive."""
    if not name or "\x00" in name:
        raise UnsafeArchive("Archive contains an empty or NUL-containing file name.")
    unified = name.replace("\\", "/")
    if unified.startswith("/") or _DRIVE.match(unified):
        raise UnsafeArchive(f"Archive entry uses an absolute path: {name!r}")
    parts = PurePosixPath(unified).parts
    if any(p == ".." for p in parts):
        raise UnsafeArchive(f"Archive entry escapes the extraction directory: {name!r}")
    norm = posixpath.normpath(unified)
    if norm in (".", "") or norm.startswith("../"):
        raise UnsafeArchive(f"Archive entry has an invalid path: {name!r}")
    return norm


def _safe_target(dest: Path, rel: str) -> Path:
    target = (dest / rel).resolve()
    root = dest.resolve()
    if root != target and root not in target.parents:
        raise UnsafeArchive(f"Archive entry resolves outside the workspace: {rel!r}")
    return target


def _copy_capped(src: IO[bytes], dst: Path, budget: list[int]) -> int:
    written = 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("wb") as out:
        while True:
            chunk = src.read(_COPY_CHUNK)
            if not chunk:
                break
            written += len(chunk)
            budget[0] -= len(chunk)
            if budget[0] < 0:
                raise InputTooLarge("Archive expands beyond the uncompressed size limit.")
            out.write(chunk)
    return written


def extract_zip(
    archive: Path,
    dest: Path,
    limits: ExtractLimits,
    accept: callable,  # type: ignore[valid-type]
) -> ExtractResult:
    """Extract files for which `accept(relpath) -> str | None` returns None (else skip reason)."""
    result = ExtractResult()
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as e:
        raise UnsafeArchive("File is not a valid ZIP archive.") from e
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_entries * 4:
            raise InputTooLarge(f"Archive has {len(infos)} entries; too many to process.")
        declared = sum(i.file_size for i in infos)
        if declared > limits.max_total_bytes:
            raise InputTooLarge(
                f"Archive expands to {declared / 1_048_576:.1f} MB; the limit is "
                f"{limits.max_total_bytes / 1_048_576:.0f} MB."
            )
        budget = [limits.max_total_bytes]
        for info in infos:
            if info.is_dir():
                continue
            rel = normalize_member_name(info.filename)
            mode = (info.external_attr >> 16) & 0o170000
            if mode and mode != 0o100000:  # symlink (0o120000) or other special file
                raise UnsafeArchive(f"Archive contains a non-regular file: {rel!r}")
            if (
                info.compress_size
                and info.file_size / max(info.compress_size, 1) > limits.max_ratio
            ):
                raise UnsafeArchive(
                    f"Suspicious compression ratio for {rel!r} (possible ZIP bomb)."
                )
            reason = accept(rel)
            if reason:
                result.skipped.append((rel, reason))
                continue
            if len(result.files) >= limits.max_entries:
                result.skipped.append((rel, "file_limit"))
                continue
            target = _safe_target(dest, rel)
            with zf.open(info) as src:
                _copy_capped(src, target, budget)
            result.files.append(rel)
    return result


def extract_tar(
    archive: Path,
    dest: Path,
    limits: ExtractLimits,
    accept: callable,  # type: ignore[valid-type]
    strip_components: int = 0,
) -> ExtractResult:
    """Extract a (gzipped) tarball, e.g. a GitHub repo tarball (strip_components=1)."""
    result = ExtractResult()
    budget = [limits.max_total_bytes]
    try:
        tf = tarfile.open(archive, mode="r:*")
    except tarfile.TarError as e:
        raise UnsafeArchive("File is not a valid tar archive.") from e
    with tf:
        count = 0
        for member in tf:
            count += 1
            if count > limits.max_entries * 40:
                raise InputTooLarge("Archive has too many entries.")
            if member.isdir():
                continue
            if member.name in ("pax_global_header",):
                continue
            if not member.isreg():
                # Symlinks, hardlinks, devices, FIFOs are never extracted.
                result.skipped.append((member.name, "non_regular_file"))
                continue
            rel = normalize_member_name(member.name)
            parts = rel.split("/")
            if len(parts) <= strip_components:
                continue
            rel = "/".join(parts[strip_components:])
            reason = accept(rel)
            if reason:
                result.skipped.append((rel, reason))
                continue
            if len(result.files) >= limits.max_entries:
                result.skipped.append((rel, "file_limit"))
                continue
            # Python's "data" filter as a second line of defense.
            tarfile.data_filter(member, str(dest))
            target = _safe_target(dest, rel)
            src = tf.extractfile(member)
            if src is None:
                continue
            with src:
                _copy_capped(src, target, budget)
            result.files.append(rel)
    return result
