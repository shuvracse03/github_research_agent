"""
Agent Orchestrator — the main loop that drives the LLM through a research session.
"""

import json
import logging
from datetime import datetime, timezone

from django.conf import settings

from research.models import Repository, ResearchSession
from .context_manager import summarize_old_messages, truncate_tool_result
from .llm_client import LLMResponse, get_llm_client
from .tool_registry import execute_tool, get_tool_schemas

logger = logging.getLogger(__name__)

# Coloured prefixes for readability in the terminal
_DIVIDER = "─" * 60


class ResearchAgent:
    def __init__(self, session: ResearchSession):
        self.session = session
        self.repository: Repository = session.repository
        self.repo_url: str = self.repository.url
        self.llm = get_llm_client()
        self.max_iterations = settings.AGENT_MAX_ITERATIONS
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._last_tool_signature: list = []

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def run(self) -> dict:
        logger.info(_DIVIDER)
        logger.info("🚀 Starting session %s", self.session.id)
        logger.info("   Repo    : %s", self.repo_url)
        logger.info("   Question: %s", self.session.question)
        provider = settings.LLM_PROVIDER
        if provider == "gemini":
            active_model = getattr(settings, "GEMINI_MODEL", "?")
        else:
            active_model = getattr(settings, "OLLAMA_MODEL", "?")
        logger.info("   Provider: %s | Model: %s", provider, active_model)
        logger.info(_DIVIDER)

        self.session.status = ResearchSession.Status.RUNNING
        self.session.save(update_fields=["status"])

        try:
            result = self._run_loop()
            self._finalize(result["answer"])
            return result
        except Exception as exc:
            logger.exception("❌ Agent loop failed for session %s", self.session.id)
            self.session.status = ResearchSession.Status.FAILED
            self.session.error_message = str(exc)
            self.session.save(update_fields=["status", "error_message"])
            raise

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _run_loop(self) -> dict:
        prior_context = self._load_prior_context()
        system_prompt = self._build_system_prompt(prior_context)

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": self.session.question},
        ]

        tools = get_tool_schemas()
        iteration = 0

        while iteration < self.max_iterations:
            iteration += 1
            logger.info("⟳  Iteration %d/%d — calling LLM...", iteration, self.max_iterations)

            response: LLMResponse = self.llm.chat(messages, tools)

            self._total_input_tokens += response.input_tokens
            self._total_output_tokens += response.output_tokens
            logger.debug(
                "   LLM tokens this call: +%d in / +%d out  (total: %d in / %d out)",
                response.input_tokens, response.output_tokens,
                self._total_input_tokens, self._total_output_tokens,
            )

            messages.append(self._assistant_message(response))

            # Natural stop
            if not response.tool_calls:
                logger.info("✅ LLM finished naturally after %d iteration(s)", iteration)
                logger.info("   Answer preview: %s", (response.content or "")[:200])
                return {"answer": response.content or "", "iterations": iteration}

            # Log tool calls the LLM wants to make
            logger.info(
                "   LLM requested %d tool call(s): %s",
                len(response.tool_calls),
                [tc.name for tc in response.tool_calls],
            )

            # Duplicate-call guard
            current_sig = [(tc.name, tc.arguments) for tc in response.tool_calls]
            if current_sig == self._last_tool_signature:
                logger.warning("⚠️  Duplicate tool call detected — injecting warning")
                messages.append({
                    "role": "user",
                    "content": (
                        "You just called the same tool(s) with the same arguments again. "
                        "This is a loop. Please use a different approach or provide your "
                        "final answer now."
                    ),
                })
            self._last_tool_signature = current_sig

            tool_result_messages = self._handle_tool_calls(response.tool_calls, iteration)
            messages.extend(tool_result_messages)

            if iteration >= 10:
                logger.debug("   Pruning old messages (iteration >= 10)")
                messages = summarize_old_messages(messages, keep_last_n=5)

        logger.warning("⚠️  Hit max_iterations=%d — forcing final answer", self.max_iterations)
        return self._force_finish(messages, iteration)

    def _handle_tool_calls(self, tool_calls: list, iteration: int) -> list:
        result_messages = []
        for tc in tool_calls:
            try:
                args = json.loads(tc.arguments)
            except (json.JSONDecodeError, TypeError):
                args = {}

            logger.info("   🔧 Executing tool: %s  args=%s", tc.name, json.dumps(args)[:120])

            raw_result = execute_tool(
                tool_name=tc.name,
                arguments=args,
                session=self.session,
                repository=self.repository,
                repo_url=self.repo_url,
                iteration=iteration,
            )

            truncated = truncate_tool_result(raw_result)
            result_preview = truncated[:150].replace("\n", " ")
            logger.info("   ✓ Tool %s result: %s%s",
                        tc.name, result_preview, "..." if len(truncated) > 150 else "")

            result_messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "name": tc.name,
                "content": truncated,
            })

        self.session.total_tool_calls += len(tool_calls)
        self.session.save(update_fields=["total_tool_calls"])
        return result_messages

    def _force_finish(self, messages: list, iteration: int) -> dict:
        messages.append({
            "role": "user",
            "content": (
                f"You have reached the maximum number of steps ({self.max_iterations}). "
                "Stop exploring. Summarise everything you have found so far and give "
                "a complete final answer to the original question now. "
                "Do NOT call any more tools."
            ),
        })
        response: LLMResponse = self.llm.chat(messages, tools=[])
        self._total_input_tokens += response.input_tokens
        self._total_output_tokens += response.output_tokens
        answer = response.content or "(no answer produced)"
        logger.info("   Force-finish answer preview: %s", answer[:200])
        return {"answer": answer, "iterations": iteration}

    @staticmethod
    def _assistant_message(response: LLMResponse) -> dict:
        msg: dict = {"role": "assistant", "content": response.content}
        if response.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments},
                }
                for tc in response.tool_calls
            ]
        return msg

    def _load_prior_context(self) -> str:
        from .tools.db_tools import list_past_sessions
        result = list_past_sessions(self.repository)
        sessions = result.get("result") or []
        if not sessions:
            logger.info("   No prior sessions found for this repo.")
            return "No prior research sessions found for this repository."
        logger.info("   Found %d prior completed session(s) for this repo.", len(sessions))
        lines = ["Prior research sessions for this repository:"]
        for s in sessions[:5]:
            lines.append(
                f"- Question: {s['question']}\n"
                f"  Answer preview: {s['final_answer_preview']}"
            )
        return "\n".join(lines)

    def _build_system_prompt(self, prior_context: str) -> str:
        return f"""You are an expert codebase research assistant. Your job is to answer \
technical questions about a GitHub repository by systematically exploring its code.

Repository: {self.repo_url}
Question: {self.session.question}

{prior_context}

## Your workflow
1. Start by calling list_past_sessions() and get_previous_findings() to check existing knowledge.
2. Use list_files() to understand the repo structure before diving into files.
3. Prefer get_file_summary() over read_file() on large files — it is much cheaper on context.
4. Use search_code() to find where a concept or function is defined.
5. Call save_finding() whenever you identify something genuinely relevant — include file path, \
line numbers when you know them, and a concise note.
6. Once you have enough information, STOP calling tools and write your final answer.

## Rules
- Do NOT call the same tool with the same arguments twice.
- Do NOT keep exploring after you have enough to answer confidently.
- Your final answer must include specific file paths and line numbers that support your conclusions.
- Write the final answer in clear prose, not bullet-only lists.
"""

    def _finalize(self, answer: str) -> None:
        now = datetime.now(tz=timezone.utc)
        self.session.status = ResearchSession.Status.COMPLETED
        self.session.final_answer = answer
        self.session.input_tokens = self._total_input_tokens
        self.session.output_tokens = self._total_output_tokens
        self.session.completed_at = now
        self.session.save(update_fields=[
            "status", "final_answer", "input_tokens", "output_tokens", "completed_at",
        ])
        self.repository.last_analyzed_at = now
        self.repository.save(update_fields=["last_analyzed_at"])

        logger.info(_DIVIDER)
        logger.info("🏁 Session %s COMPLETED", self.session.id)
        logger.info("   Total tool calls : %d", self.session.total_tool_calls)
        logger.info("   Total tokens     : %d in / %d out",
                    self._total_input_tokens, self._total_output_tokens)
        logger.info(_DIVIDER)
