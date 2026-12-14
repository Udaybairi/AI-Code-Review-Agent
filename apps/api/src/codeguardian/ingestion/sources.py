"""Turn paste / upload / ZIP / GitHub input into an IngestionResult."""

from __future__ import annotations

import posixpath
import re
import tempfile
from pathlib import Path

import httpx

from codeguardian.core.config import Settings
from codeguardian.core.errors import InputTooLarge, InvalidInput, NotFound, UpstreamError
from codeguardian.ingestion.filters import accept_path, build_file, language_for
from codeguardian.ingestion.models import IngestedFile, IngestionResult
from codeguardian.security.archive import (
    ExtractLimits,
    ExtractResult,
    extract_tar,
    extract_zip,
    normalize_member_name,
)

GITHUB_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})/?$")
REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
ALLOWED_DOWNLOAD_HOSTS = {"api.github.com", "codeload.github.com", "github.com"}


def _safe_filename(filename: str) -> str:
    name = normalize_member_name(filename.strip() or "snippet.py")
    return posixpath.basename(name) if "/" in name else name


def _summarize(
    kind: str,
    label: str,
    files: list[IngestedFile],
    skipped: list[tuple[str, str]],
    ref: str | None = None,
) -> IngestionResult:
    limits = {
        "files_reviewed": sum(not f.skipped for f in files),
        "files_skipped": sum(f.skipped for f in files) + len(skipped),
        "skipped": [{"path": p, "reason": r} for p, r in skipped][:200],
    }
    return IngestionResult(kind, label, files, ref, limits)


def ingest_paste(
    filename: str, content: str, language: str | None, settings: Settings
) -> IngestionResult:
    name = _safe_filename(filename)
    if language and language_for(name) is None:
        name += {"python": ".py", "javascript": ".js", "typescript": ".ts"}.get(language, "")
    if language_for(name) is None:
        raise InvalidInput("Only Python (.py) and JavaScript/TypeScript files are supported.")
    raw = content.encode("utf-8")
    if len(raw) > settings.max_upload_bytes:
        raise InputTooLarge(f"Pasted code is larger than {settings.max_upload_mb} MB.")
    f = build_file(name, raw, settings)
    if f.skipped:
        raise InvalidInput(f"Pasted code can't be reviewed: {f.skip_reason}.")
    return _summarize("paste", name, [f], [])


def _files_from_dir(root: Path, extracted: ExtractResult, settings: Settings) -> list[IngestedFile]:
    files = []
    for rel in extracted.files:
        raw = (root / rel).read_bytes()
        files.append(build_file(rel, raw, settings))
    return files


def ingest_upload(filename: str, data: bytes, settings: Settings) -> IngestionResult:
    if len(data) > settings.max_upload_bytes:
        raise InputTooLarge(
            f"Upload is {len(data) / 1_048_576:.1f} MB; the limit is {settings.max_upload_mb} MB."
        )
    name = _safe_filename(filename)
    if name.lower().endswith(".zip") or data[:4] == b"PK\x03\x04":
        limits = ExtractLimits(settings.max_files_per_review, settings.max_uncompressed_bytes)
        with tempfile.TemporaryDirectory(prefix="cg-zip-") as tmp:
            tmp_path = Path(tmp)
            archive = tmp_path / "upload.zip"
            archive.write_bytes(data)
            out = tmp_path / "x"
            out.mkdir()
            extracted = extract_zip(archive, out, limits, accept_path)
            files = _files_from_dir(out, extracted, settings)
        if not any(not f.skipped for f in files):
            raise InvalidInput("The ZIP contains no reviewable Python/JS/TS files.")
        return _summarize("zip", name, files, extracted.skipped)
    if language_for(name) is None:
        raise InvalidInput("Upload a .py/.js/.jsx/.ts/.tsx file or a .zip archive.")
    f = build_file(name, data, settings)
    if f.skipped:
        raise InvalidInput(f"File can't be reviewed: {f.skip_reason}.")
    return _summarize("file", name, [f], [])


def parse_github_url(url: str) -> tuple[str, str]:
    m = GITHUB_URL_RE.match(url.strip())
    if not m:
        raise InvalidInput("Only https://github.com/<owner>/<repo> URLs are accepted.")
    owner, repo = m.group(1), m.group(2)
    if repo.endswith(".git"):
        repo = repo[:-4]
    return owner, repo


async def ingest_github(
    url: str, ref: str | None, settings: Settings, client: httpx.AsyncClient | None = None
) -> IngestionResult:
    """Download a *public* repo tarball via the REST API (no git clone: doc 07 §1)."""
    owner, repo = parse_github_url(url)
    if ref is not None and (not REF_RE.match(ref) or ".." in ref):
        raise InvalidInput("Invalid git ref.")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "codeguardian"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    own_client = client is None
    client = client or httpx.AsyncClient(timeout=30, follow_redirects=False)
    try:
        meta = await client.get(f"{settings.github_api_url}/repos/{owner}/{repo}", headers=headers)
        if meta.status_code == 404:
            raise NotFound("Repository not found (or it is private).")
        if meta.status_code != 200:
            raise UpstreamError(f"GitHub API returned {meta.status_code}.")
        info = meta.json()
        if info.get("private"):
            raise InvalidInput("Private repositories are not supported in Phase 1.")
        if int(info.get("size", 0)) > settings.max_repo_size_kb:
            raise InputTooLarge(
                f"Repository is {info['size']} KB; the limit is {settings.max_repo_size_kb} KB."
            )
        use_ref = ref or info.get("default_branch") or "main"
        tar_url = f"{settings.github_api_url}/repos/{owner}/{repo}/tarball/{use_ref}"
        limits = ExtractLimits(settings.max_files_per_review, settings.max_uncompressed_bytes)
        with tempfile.TemporaryDirectory(prefix="cg-gh-") as tmp:
            tmp_path = Path(tmp)
            archive = tmp_path / "repo.tar.gz"
            await _download_capped(client, tar_url, headers, archive, settings.max_upload_bytes * 4)
            out = tmp_path / "x"
            out.mkdir()
            extracted = extract_tar(archive, out, limits, accept_path, strip_components=1)
            files = _files_from_dir(out, extracted, settings)
    finally:
        if own_client:
            await client.aclose()
    if not any(not f.skipped for f in files):
        raise InvalidInput("The repository contains no reviewable Python/JS/TS files.")
    return _summarize("github_repo", f"{owner}/{repo}", files, extracted.skipped, use_ref)


async def _download_capped(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], dest: Path, max_bytes: int
) -> None:
    for _ in range(3):  # follow at most two redirects, only to GitHub hosts (no SSRF)
        async with client.stream("GET", url, headers=headers) as resp:
            if resp.status_code in (301, 302, 303, 307, 308):
                url = resp.headers.get("location", "")
                host = httpx.URL(url).host
                if host not in ALLOWED_DOWNLOAD_HOSTS or not url.startswith("https://"):
                    raise UpstreamError("GitHub redirected to an unexpected host.")
                headers = {k: v for k, v in headers.items() if k != "Authorization"}
                continue
            if resp.status_code == 404:
                raise NotFound("Ref not found in repository.")
            if resp.status_code != 200:
                raise UpstreamError(f"Tarball download failed with {resp.status_code}.")
            total = 0
            with dest.open("wb") as fh:
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise InputTooLarge("Repository tarball exceeds the download limit.")
                    fh.write(chunk)
            return
    raise UpstreamError("Too many redirects from GitHub.")
