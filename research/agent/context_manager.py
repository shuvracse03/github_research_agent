"""
Context management helpers: token-budget truncation and message history pruning.
"""

MAX_CHARS_PER_TOOL_RESULT = 12000  # ~3000 tokens @ 4 chars/token


def truncate_tool_result(text: str, max_chars: int = MAX_CHARS_PER_TOOL_RESULT) -> str:
    """Truncate a tool result string to stay within the token budget."""
    if len(text) <= max_chars:
        return text
    cutoff = max_chars - 200
    return (
        text[:cutoff]
        + "\n\n[...output truncated. Use read_file with a specific line range to see more...]"
    )


def summarize_old_messages(messages: list, keep_last_n: int = 5) -> list:
    """
    When the message history grows long, compress old tool-result messages into
    a single summary message, keeping the system prompt and the last N rounds intact.
    """
    if not messages:
        return messages

    # Always keep: system prompt (index 0) + first user message (index 1)
    protected = messages[:2]
    rest = messages[2:]

    if len(rest) <= keep_last_n * 2:
        return messages  # nothing to prune yet

    old = rest[: -keep_last_n * 2]
    recent = rest[-keep_last_n * 2 :]

    # Build a brief summary of the old tool calls
    summaries = []
    for msg in old:
        if msg.get("role") == "tool":
            name = msg.get("name", "unknown_tool")
            content = str(msg.get("content", ""))[:200]
            summaries.append(f"- {name}: {content}")

    if summaries:
        summary_msg = {
            "role": "user",
            "content": (
                "[Earlier tool results have been compressed to save context]\n"
                + "\n".join(summaries)
            ),
        }
        return protected + [summary_msg] + recent

    return protected + recent
