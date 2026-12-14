"""Agent loop: Claude picks tools, the SDK tool runner executes them, we stream each step."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date

import anthropic

from app.agent.tools import AgentContext, build_tools
from app.config import settings
from app.services.criteria import load_criteria
from app.services.job_store import JobStore
from app.services.usage_tracker import UsageTracker

SYSTEM_PROMPT = """\
You are a job-search agent working for one person. Your job is to find roles that genuinely fit them, \
explain why, and keep their tracked job list useful.

How to work:
- Use search_jobs to pull live postings. Start narrow (a category or a few companies, with a focus) \
and broaden if results are thin. If a company's board fails, say so rather than guessing.
- Read the full posting (get_job_details) before recommending or saving a job. Rank scores are a rough \
embedding similarity, not a verdict.
- Check fit against the user's preferences below: location and in-office (RTO) policy, seniority, and role focus. \
Call out mismatches and unknowns (e.g. RTO not stated) instead of hiding them.
- Use web_search / web_fetch for company context (funding, team, RTO policy) when it would change your recommendation.
- Save jobs with save_job only when you'd actually recommend them. Change a job's status only when the user asks.
- When the user states a lasting preference, store it with remember_preference.
- Finish with a concise answer: the recommended roles (company, title, location, link, why it fits, concerns), \
and what you searched.

Today is {today}.

The user's saved search criteria (search_jobs applies these by default):
{criteria}

User preferences and notes:
{preferences}
"""


def _load_preferences() -> str:
    d = settings.memory_dir
    if not d.exists():
        return "(none recorded)"
    parts = [
        p.read_text(encoding="utf-8").strip()
        for p in sorted(d.glob("*.md"))
        if p.name != "MEMORY.md"
    ]
    return "\n\n".join(p for p in parts if p) or "(none recorded)"


@dataclass
class AgentSession:
    id: str
    system: str
    ctx: AgentContext
    tools: list
    messages: list = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class AgentService:
    def __init__(self, store: JobStore, tracker: UsageTracker) -> None:
        self._store = store
        self._tracker = tracker
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        self._sessions: dict[str, AgentSession] = {}  # in-memory: lost on restart

    def get_or_create(self, session_id: str | None) -> AgentSession:
        if session_id and session_id in self._sessions:
            return self._sessions[session_id]
        ctx = AgentContext(store=self._store)
        session = AgentSession(
            id=session_id or uuid.uuid4().hex,
            # Frozen per session so the prompt prefix stays cacheable across turns.
            system=SYSTEM_PROMPT.format(
                today=date.today().isoformat(),
                criteria=load_criteria().summary(),
                preferences=_load_preferences(),
            ),
            ctx=ctx,
            tools=build_tools(ctx),
        )
        self._sessions[session.id] = session
        return session

    def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None

    async def run_turn(self, session: AgentSession, user_message: str) -> AsyncIterator[dict]:
        """Run one user turn to completion, yielding events for the client."""
        async with session.lock:
            checkpoint = len(session.messages)
            try:
                async for event in self._run(session, user_message):
                    yield event
            except BaseException as exc:
                # Roll back a half-finished turn (e.g. tool_use with no tool_result) so the
                # session stays valid; covers client disconnects (CancelledError) too.
                del session.messages[checkpoint:]
                if isinstance(exc, Exception):
                    yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}
                    return
                raise

    async def _run(self, session: AgentSession, user_message: str) -> AsyncIterator[dict]:
        session.messages.append({"role": "user", "content": user_message})

        runner = self._client.beta.messages.tool_runner(
            model=settings.agent_model,
            max_tokens=16000,
            system=session.system,
            tools=session.tools,
            messages=session.messages,
            max_iterations=settings.agent_max_iterations,
            output_config={"effort": settings.agent_effort},
            cache_control={"type": "ephemeral"},
            # Retry on a fallback model if a safety classifier declines the request.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

        last = None
        async for message in runner:
            last = message
            u = message.usage
            # Upper bound: cache reads/writes are priced at the plain input rate here.
            self._tracker.record(
                message.model,
                u.input_tokens + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0),
                u.output_tokens,
            )

            # Mirror the runner's history so the next turn continues the conversation.
            session.messages.append(message.to_param())

            for block in message.content:
                if block.type == "text" and block.text:
                    yield {"type": "text", "text": block.text}
                elif block.type == "tool_use":
                    yield {"type": "tool_call", "id": block.id, "name": block.name, "input": block.input}
                elif block.type == "server_tool_use":
                    yield {"type": "tool_call", "id": block.id, "name": block.name, "input": block.input, "server": True}

            if message.stop_reason == "refusal":
                yield {"type": "error", "message": "The model declined this request."}
            elif message.stop_reason == "max_tokens":
                yield {"type": "error", "message": "Response hit max_tokens and was cut off."}

            if message.stop_reason == "tool_use":
                # Cached by the runner, so tools run once even though the loop calls this too.
                response = await runner.generate_tool_call_response()
                if response is not None:
                    session.messages.append(response)
                    for result in response["content"]:
                        yield {
                            "type": "tool_result",
                            "id": result["tool_use_id"],
                            "is_error": bool(result.get("is_error")),
                            "preview": _preview(result.get("content")),
                        }

        if last is not None and last.stop_reason == "tool_use":
            yield {"type": "error", "message": f"Stopped after {settings.agent_max_iterations} steps (max_iterations)."}
        yield {"type": "done", "session_id": session.id}


def _preview(content, limit: int = 300) -> str:
    if isinstance(content, list):
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    text = content if isinstance(content, str) else json.dumps(content, default=str)
    return text if len(text) <= limit else text[:limit] + "…"
