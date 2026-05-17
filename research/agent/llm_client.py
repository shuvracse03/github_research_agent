"""
LLM Provider Abstraction Layer.

Supports:
  - gemini  → google.genai (new SDK, same pattern as duct_annotator.py)
  - ollama  → Ollama's OpenAI-compatible endpoint (http://localhost:11434/v1)

Unified interface: LLMClient.chat(messages, tools) → LLMResponse

GeminiClient is intentionally STATEFUL: it keeps the native Gemini Content
objects in its own history list.  This is required for thinking models
(gemini-2.5-*, gemini-3-*) which attach a thought_signature to tool-call
parts.  If we reconstruct those parts from our ToolCall dataclass we lose the
signature and Gemini raises 400 INVALID_ARGUMENT.  By storing and replaying
the raw Content objects the signature is preserved automatically.

Set LLM_PROVIDER in .env to switch providers with zero code changes.
"""

import json
import uuid
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Unified response types
# ---------------------------------------------------------------------------

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON string (OpenAI format)


@dataclass
class LLMResponse:
    content: Optional[str]
    tool_calls: Optional[list]  # list[ToolCall] or None
    input_tokens: int = 0
    output_tokens: int = 0


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------

class LLMClient:
    def chat(self, messages: list, tools: list) -> LLMResponse:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Ollama provider  (OpenAI-compatible API — stateless)
# ---------------------------------------------------------------------------

class OllamaClient(LLMClient):
    """
    Uses Ollama's OpenAI-compatible endpoint.
    Works with any Ollama model that supports tool calling
    (llama3.1, mistral-nemo, qwen2.5, etc.)
    """

    def __init__(self, model: str, base_url: str):
        from openai import OpenAI
        self.client = OpenAI(api_key="ollama", base_url=base_url)
        self.model = model

    def chat(self, messages: list, tools: list) -> LLMResponse:
        kwargs = {"model": self.model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        response = self.client.chat.completions.create(**kwargs)
        choice = response.choices[0]

        tool_calls = None
        if choice.message.tool_calls:
            tool_calls = [
                ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=tc.function.arguments,
                )
                for tc in choice.message.tool_calls
            ]

        usage = response.usage
        return LLMResponse(
            content=choice.message.content,
            tool_calls=tool_calls,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )


# ---------------------------------------------------------------------------
# Gemini provider  (google.genai — STATEFUL to preserve thought_signature)
# ---------------------------------------------------------------------------

class GeminiClient(LLMClient):
    """
    Uses the google-genai SDK.

    WHY STATEFUL:
    Thinking-capable Gemini models (gemini-2.5-*, gemini-3-*) embed a
    thought_signature inside tool-call Content parts.  If the caller
    reconstructs those parts from scratch (losing the signature), Gemini
    returns 400 INVALID_ARGUMENT.

    Solution: store the raw Content objects returned by the API and replay
    them unchanged on subsequent turns.  The orchestrator's OpenAI-format
    messages list is used only to detect NEW messages added since the last
    call (tool results, warning nudges).
    """

    def __init__(self, model: str, api_key: str):
        from google import genai
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self._history = []          # list of raw Gemini Content objects
        self._system_instruction: Optional[str] = None
        self._processed_msg_count = 0   # how many messages from orchestrator we've consumed

    def chat(self, messages: list, tools: list) -> LLMResponse:
        from google.genai import types

        if not self._history:
            # First call — bootstrap history from the full messages list
            self._bootstrap(messages)
        else:
            # Subsequent calls — only append messages added since last call
            new_messages = messages[self._processed_msg_count:]
            for msg in new_messages:
                content = self._convert_single_message(msg)
                if content:
                    self._history.append(content)

        self._processed_msg_count = len(messages)

        # Build config
        config_kwargs: dict = {}
        if self._system_instruction:
            config_kwargs["system_instruction"] = self._system_instruction
        if tools:
            config_kwargs["tools"] = self._convert_tools(tools)

        response = self.client.models.generate_content(
            model=self.model,
            contents=self._history,
            config=types.GenerateContentConfig(**config_kwargs) if config_kwargs else None,
        )

        # Store raw response Content — preserves thought_signature
        candidate = response.candidates[0]
        self._history.append(candidate.content)

        # Parse into LLMResponse
        content_text: Optional[str] = None
        tool_calls: list[ToolCall] = []

        for part in candidate.content.parts:
            if hasattr(part, "text") and part.text:
                content_text = part.text
            if hasattr(part, "function_call") and part.function_call:
                fc = part.function_call
                tool_calls.append(
                    ToolCall(
                        id=str(uuid.uuid4())[:12],
                        name=fc.name,
                        arguments=json.dumps(dict(fc.args)),
                    )
                )

        usage = response.usage_metadata
        return LLMResponse(
            content=content_text,
            tool_calls=tool_calls if tool_calls else None,
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _bootstrap(self, messages: list) -> None:
        """Convert the initial messages list (system + first user turn) into history."""
        for msg in messages:
            if msg["role"] == "system":
                self._system_instruction = msg.get("content", "")
            else:
                content = self._convert_single_message(msg)
                if content:
                    self._history.append(content)

    def _convert_single_message(self, msg: dict):
        """Convert one OpenAI-format message dict to a Gemini Content object."""
        from google.genai import types

        role = msg.get("role")

        if role == "user":
            return types.Content(
                role="user",
                parts=[types.Part.from_text(text=msg.get("content") or "")],
            )

        elif role == "assistant":
            # We should never hit this path after the first call because we
            # store raw Content from the API response.  Guard just in case.
            parts = []
            if msg.get("content"):
                parts.append(types.Part.from_text(text=msg["content"]))
            # Reconstruct function_call parts (no thought_signature — first turn only)
            for tc in msg.get("tool_calls") or []:
                if isinstance(tc, dict):
                    name = tc["function"]["name"]
                    args_str = tc["function"]["arguments"]
                else:
                    name = tc.function.name
                    args_str = tc.function.arguments
                args = json.loads(args_str) if isinstance(args_str, str) else args_str
                parts.append(types.Part.from_function_call(name=name, args=args))
            return types.Content(role="model", parts=parts) if parts else None

        elif role == "tool":
            raw = msg.get("content", "{}")
            func_name = msg.get("name", "unknown")
            try:
                result_data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                result_data = {"result": raw}
            return types.Content(
                role="user",
                parts=[
                    types.Part.from_function_response(
                        name=func_name, response=result_data
                    )
                ],
            )

        return None

    def _convert_tools(self, tools: list) -> list:
        """Convert OpenAI tool schemas → Gemini FunctionDeclaration list."""
        from google.genai import types

        declarations = []
        for tool in tools:
            func = tool["function"]
            params = func.get("parameters", {})
            properties = {}
            for name, schema in params.get("properties", {}).items():
                properties[name] = types.Schema(
                    type=self._map_type(schema.get("type", "string")),
                    description=schema.get("description", ""),
                )
            declarations.append(
                types.FunctionDeclaration(
                    name=func["name"],
                    description=func.get("description", ""),
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties=properties,
                        required=params.get("required", []),
                    ),
                )
            )
        return [types.Tool(function_declarations=declarations)]

    @staticmethod
    def _map_type(openai_type: str):
        from google.genai import types
        return {
            "string": types.Type.STRING,
            "integer": types.Type.INTEGER,
            "number": types.Type.NUMBER,
            "boolean": types.Type.BOOLEAN,
            "array": types.Type.ARRAY,
            "object": types.Type.OBJECT,
        }.get(openai_type, types.Type.STRING)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_llm_client() -> LLMClient:
    """
    Read LLM_PROVIDER from Django settings and return the appropriate client.
    Called once per ResearchAgent instance.
    """
    from django.conf import settings

    provider = getattr(settings, "LLM_PROVIDER", "gemini").lower()

    if provider == "gemini":
        return GeminiClient(
            model=settings.GEMINI_MODEL,
            api_key=settings.GEMINI_API_KEY,
        )
    elif provider == "ollama":
        return OllamaClient(
            model=settings.OLLAMA_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
        )
    else:
        raise ValueError(
            f"Unknown LLM_PROVIDER: '{provider}'. "
            "Supported values: 'gemini', 'ollama'."
        )
