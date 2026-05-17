"""
Tool registry: declares OpenAI/Grok-compatible tool schemas and routes
execute_tool() calls to the correct implementation.

session_id and repo_url are injected by the orchestrator — NOT passed by the
LLM — to prevent prompt-injection / hallucination of foreign session IDs.
"""

import json
import logging
import time

from research.models import ResearchSession, Repository, ToolCallLog

logger = logging.getLogger("research.agent.tool_registry")
from .tools.code_tools import get_file_summary, list_files, read_file, search_code
from .tools.db_tools import get_previous_findings, list_past_sessions, save_finding

# ---------------------------------------------------------------------------
# Tool schemas (OpenAI function-calling format)
# ---------------------------------------------------------------------------

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List files and directories at a given path in the repository. "
                "Use path='' to list the root. Returns names, paths, types and sizes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path inside the repo (empty string = root).",
                        "default": "",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read the content of a file. Capped at max_lines lines (default 200). "
                "Prefer get_file_summary first on large files to avoid wasting context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path of the file to read.",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": "Maximum number of lines to return (default 200, max 500).",
                        "default": 200,
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": (
                "Search for a string or keyword across repository files. "
                "Returns file paths and URLs where the query appears."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search term or short phrase to look for.",
                    },
                    "file_pattern": {
                        "type": "string",
                        "description": "Glob pattern to filter files (e.g. '*.py', '*.js').",
                        "default": "*.py",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_file_summary",
            "description": (
                "Return the top-level structure of a file (classes, functions, imports) "
                "WITHOUT reading its full content. Very cheap on context — always call this "
                "before read_file on files larger than ~100 lines."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path of the file to summarise.",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_finding",
            "description": (
                "Save a meaningful conclusion about a specific file or code location "
                "to the database. Call this when you identify something genuinely relevant "
                "to the question — not on every file read."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Relative file path the finding relates to.",
                    },
                    "note": {
                        "type": "string",
                        "description": "Your conclusion or observation about this file/location.",
                    },
                    "line_start": {
                        "type": "integer",
                        "description": "Starting line number (optional).",
                    },
                    "line_end": {
                        "type": "integer",
                        "description": "Ending line number (optional).",
                    },
                    "relevance_score": {
                        "type": "number",
                        "description": "Self-rated relevance 0.0–1.0 (optional).",
                    },
                },
                "required": ["file_path", "note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_previous_findings",
            "description": (
                "Retrieve findings saved in previous sessions for this repository. "
                "Optionally filter by file path. Use this to avoid re-exploring "
                "files already researched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Optional file path filter (partial match).",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_past_sessions",
            "description": (
                "List prior completed research sessions for this repository. "
                "Shows previous questions and answer previews. Use this at the start "
                "to see if a similar question was already answered."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
]


def get_tool_schemas() -> list:
    return TOOL_SCHEMAS


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------

def execute_tool(
    tool_name: str,
    arguments: dict,
    session: ResearchSession,
    repository: Repository,
    repo_url: str,
    iteration: int,
) -> str:
    """
    Route a tool call to the correct function, log it to ToolCallLog,
    and return the result as a JSON string.
    """
    logger.info("🔧 tool=%s  args=%s", tool_name, json.dumps(arguments, default=str))
    start = time.monotonic()
    result_dict = _dispatch(tool_name, arguments, session, repository, repo_url)
    duration_ms = int((time.monotonic() - start) * 1000)

    result_str = json.dumps(result_dict, default=str)
    summary = result_str[:500]

    has_error = bool(result_dict.get("error"))
    if has_error:
        logger.warning("   ❌ %s failed in %dms — %s", tool_name, duration_ms, result_dict["error"])
    else:
        logger.info("   ✅ %s completed in %dms — %s", tool_name, duration_ms, summary[:200])

    ToolCallLog.objects.create(
        session=session,
        tool_name=tool_name,
        arguments=arguments,
        result_summary=summary,
        duration_ms=duration_ms,
        iteration=iteration,
    )

    return result_str


def _dispatch(
    tool_name: str,
    arguments: dict,
    session: ResearchSession,
    repository: Repository,
    repo_url: str,
) -> dict:
    if tool_name == "list_files":
        return list_files(repo_url, path=arguments.get("path", ""))

    elif tool_name == "read_file":
        max_lines = min(int(arguments.get("max_lines", 200)), 500)
        return read_file(repo_url, path=arguments["path"], max_lines=max_lines)

    elif tool_name == "search_code":
        return search_code(
            repo_url,
            query=arguments["query"],
            file_pattern=arguments.get("file_pattern", "*.py"),
        )

    elif tool_name == "get_file_summary":
        return get_file_summary(repo_url, path=arguments["path"])

    elif tool_name == "save_finding":
        return save_finding(
            session=session,
            file_path=arguments["file_path"],
            note=arguments["note"],
            line_start=arguments.get("line_start"),
            line_end=arguments.get("line_end"),
            relevance_score=arguments.get("relevance_score"),
        )

    elif tool_name == "get_previous_findings":
        return get_previous_findings(
            repository=repository,
            file_path=arguments.get("file_path"),
        )

    elif tool_name == "list_past_sessions":
        return list_past_sessions(repository=repository)

    else:
        return {"result": None, "error": f"Unknown tool: {tool_name}"}
