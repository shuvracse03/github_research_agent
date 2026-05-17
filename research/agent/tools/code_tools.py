"""
Code exploration tools for public GitHub repositories.

ALL GitHub REST API calls are made via plain `requests` — PyGithub is NOT used
here because its retry/backoff behaviour blocks the process for thousands of
seconds on 403 rate-limit responses.

File content is fetched from raw.githubusercontent.com (no API quota).
Metadata (repo info, directory listing, git tree) uses the GitHub REST API.
Repo metadata is cached in-process so the same repo is only fetched once.
"""

import fnmatch
import logging
import re
from functools import lru_cache

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# HTTP session — shared across all calls
# ---------------------------------------------------------------------------

_session = requests.Session()
_session.headers["User-Agent"] = "codebase-agent/1.0"
_session.headers["Accept"] = "application/vnd.github+json"
_session.headers["X-GitHub-Api-Version"] = "2022-11-28"

_GITHUB_API = "https://api.github.com"
_GITHUB_RAW = "https://raw.githubusercontent.com"


def _auth_header() -> dict:
    token = getattr(settings, "GITHUB_TOKEN", "")
    if token and token not in ("", "your_github_pat_here") and not token.startswith("ghp_xxxxxxx"):
        logger.debug("GitHub: using PAT auth")
        return {"Authorization": f"Bearer {token}"}
    logger.debug("GitHub: no token set — unauthenticated (60 req/hr limit)")
    return {}

def _api_get(path: str, params: dict | None = None) -> requests.Response:
    """GET from the GitHub REST API. Raises immediately on 4xx/5xx."""
    url = f"{_GITHUB_API}{path}"
    resp = _session.get(url, headers=_auth_header(), params=params, timeout=15)
    if resp.status_code == 403:
        data = resp.json() if resp.content else {}
        msg = data.get("message", "rate limit exceeded")
        raise RuntimeError(f"GitHub API 403: {msg}. Add GITHUB_TOKEN to .env for higher limits.")
    if resp.status_code == 404:
        raise FileNotFoundError(f"Not found: {path}")
    resp.raise_for_status()
    return resp


def _raw_get(slug: str, branch: str, path: str) -> str:
    """Fetch raw file content — no API quota consumed."""
    url = f"{_GITHUB_RAW}/{slug}/{branch}/{path}"
    logger.debug("   raw: %s", url)
    resp = _session.get(url, headers=_auth_header(), timeout=15)
    if resp.status_code == 404:
        raise FileNotFoundError(f"File not found in repo: {path}")
    resp.raise_for_status()
    return resp.text


# ---------------------------------------------------------------------------
# Cached repo metadata
# ---------------------------------------------------------------------------

@lru_cache(maxsize=32)
def _get_default_branch(slug: str) -> str:
    """Fetch and cache the default branch for a repo (1 API call per slug)."""
    logger.debug("Fetching repo metadata: %s", slug)
    resp = _api_get(f"/repos/{slug}")
    branch = resp.json()["default_branch"]
    logger.debug("   default_branch = %s", branch)
    return branch


@lru_cache(maxsize=32)
def _get_git_tree(slug: str, branch: str) -> list:
    """Fetch and cache the full recursive git tree (1 API call per repo/branch)."""
    logger.info("   [git tree] fetching recursive tree for %s@%s", slug, branch)
    resp = _api_get(f"/repos/{slug}/git/trees/{branch}", params={"recursive": "1"})
    tree = resp.json().get("tree", [])
    logger.info("   [git tree] %d total entries", len(tree))
    return tree


def _parse_slug(repo_url: str) -> str:
    url = repo_url.rstrip("/")
    match = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    if not match:
        raise ValueError(f"Cannot parse GitHub URL: {repo_url}")
    return match.group(1).strip("/")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def list_files(repo_url: str, path: str = "") -> dict:
    """List files and directories at *path* in the repo."""
    logger.info("📂 list_files(path=%r)", path or "(root)")
    try:
        slug = _parse_slug(repo_url)
        branch = _get_default_branch(slug)
        api_path = f"/repos/{slug}/contents/{path}".rstrip("/")
        resp = _api_get(api_path, params={"ref": branch})
        data = resp.json()
        if isinstance(data, dict):   # single file, not a directory
            data = [data]
        items = [
            {"name": d["name"], "path": d["path"], "type": d["type"], "size": d.get("size", 0)}
            for d in data
        ]
        logger.info("   → %d items at %r", len(items), path or "(root)")
        return {"result": items, "error": None}
    except RuntimeError as exc:
        logger.error("   ❌ list_files: %s", exc)
        return {"result": None, "error": str(exc)}
    except FileNotFoundError as exc:
        logger.error("   ❌ list_files: %s", exc)
        return {"result": None, "error": str(exc)}
    except Exception as exc:
        logger.error("   ❌ list_files: %s", exc)
        return {"result": None, "error": str(exc)}


def read_file(repo_url: str, path: str, max_lines: int = 200) -> dict:
    """Read a file from the repo via raw.githubusercontent.com (no API quota)."""
    logger.info("📄 read_file(path=%r, max_lines=%d)", path, max_lines)
    try:
        slug = _parse_slug(repo_url)
        branch = _get_default_branch(slug)
        raw = _raw_get(slug, branch, path)
        lines = raw.splitlines()
        total = len(lines)
        text = "\n".join(lines[:max_lines])
        suffix = (
            f"\n\n[File has {total} lines; showing first {max_lines}. "
            "Use a higher max_lines to see more.]"
            if total > max_lines else ""
        )
        logger.info("   → %d total lines, returning %d", total, min(total, max_lines))
        return {"result": text + suffix, "error": None, "total_lines": total}
    except FileNotFoundError as exc:
        logger.error("   ❌ read_file: %s", exc)
        return {"result": None, "error": str(exc)}
    except Exception as exc:
        logger.error("   ❌ read_file: %s", exc)
        return {"result": None, "error": str(exc)}


def get_file_summary(repo_url: str, path: str) -> dict:
    """Return top-level structure (classes, functions, imports) via raw fetch."""
    logger.info("🗂️  get_file_summary(path=%r)", path)
    try:
        slug = _parse_slug(repo_url)
        branch = _get_default_branch(slug)
        raw = _raw_get(slug, branch, path)

        lines = raw.splitlines()
        total_lines = len(lines)
        classes, functions, imports = [], [], []

        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if re.match(r"^class\s+\w+", stripped):
                classes.append({"line": i, "definition": stripped[:120]})
            elif re.match(r"^def\s+\w+|^async\s+def\s+\w+", stripped):
                functions.append({"line": i, "definition": stripped[:120]})
            elif re.match(r"^import\s+|^from\s+\S+\s+import", stripped):
                imports.append(stripped[:120])

        logger.info("   → %d lines, %d classes, %d functions", total_lines, len(classes), len(functions))
        return {
            "result": {
                "path": path, "total_lines": total_lines,
                "classes": classes, "functions": functions, "imports": imports[:20],
            },
            "error": None,
        }
    except FileNotFoundError as exc:
        return {"result": None, "error": str(exc)}
    except Exception as exc:
        logger.error("   ❌ get_file_summary: %s", exc)
        return {"result": None, "error": str(exc)}


def search_code(repo_url: str, query: str, file_pattern: str = "*.py") -> dict:
    """
    Search for *query* across repo files matching *file_pattern*.

    Uses the cached git tree (1 API call) then reads files via raw CDN (no quota).
    """
    logger.info("🔍 search_code(query=%r, pattern=%r)", query, file_pattern)
    try:
        slug = _parse_slug(repo_url)
        branch = _get_default_branch(slug)
        tree = _get_git_tree(slug, branch)

        candidates = [
            item["path"] for item in tree
            if item["type"] == "blob" and fnmatch.fnmatch(item["path"], file_pattern)
        ]
        max_scan = getattr(settings, "AGENT_MAX_SEARCH_RESULTS", 10) * 5
        max_scan = min(max_scan, 100)
        logger.info(
            "   %d candidate files match %r — scanning up to %d via raw CDN",
            len(candidates), file_pattern, max_scan,
        )

        max_results = getattr(settings, "AGENT_MAX_SEARCH_RESULTS", 10)
        matches = []
        files_checked = 0
        query_lower = query.lower()

        for path in candidates:
            if len(matches) >= max_results or files_checked >= max_scan:
                break
            try:
                raw = _raw_get(slug, branch, path)
                files_checked += 1
                if query_lower in raw.lower():
                    matching_lines = [
                        (i + 1, line.strip())
                        for i, line in enumerate(raw.splitlines())
                        if query_lower in line.lower()
                    ]
                    matches.append({
                        "path": path,
                        "url": f"https://github.com/{slug}/blob/{branch}/{path}",
                        "matching_lines": matching_lines[:3],
                    })
                    logger.debug("   ✓ hit: %s (%d matching lines)", path, len(matching_lines))
            except Exception as exc:
                logger.debug("   skip %s: %s", path, exc)
                continue

        logger.info("   → scanned %d files, found %d matches", files_checked, len(matches))
        return {
            "result": matches, "error": None,
            "total_count": len(matches), "shown": len(matches),
            "method": "raw_cdn_walk", "files_scanned": files_checked,
        }
    except RuntimeError as exc:
        logger.error("   ❌ search_code: %s", exc)
        return {"result": None, "error": str(exc)}
    except Exception as exc:
        logger.error("   ❌ search_code: %s", exc)
        return {"result": None, "error": str(exc)}
