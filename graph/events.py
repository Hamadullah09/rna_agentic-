"""Live agent-to-agent message bus.

Every agent in RNA-Agent reports what it is doing and what it hands to the next
agent through an ``AgentBus``. The bus keeps an ordered log (persisted with the
conversation) and an asyncio queue that the API streams to the browser as
Server-Sent Events, which is what the "Agent activity" panel renders.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from time import monotonic
from typing import Any

AGENTS: dict[str, dict[str, str]] = {
    "coordinator": {
        "label": "Coordinator",
        "role": "Plans the run, delegates work, and writes the final answer.",
    },
    "literature": {
        "label": "Literature",
        "role": "Searches PubMed for evidence on candidate RNA structure predictors.",
    },
    "features": {
        "label": "Features",
        "role": "Profiles the sequence, searches RCSB PDB for templates, and prepares MSA inputs.",
    },
    "experiment": {
        "label": "Experiment",
        "role": "Runs or retrieves predictions for each model and input condition.",
    },
    "evaluation": {
        "label": "Evaluation",
        "role": "Scores predictions against the reference, verifies reported numbers, and requests reruns.",
    },
}


class AgentBus:
    """Ordered event log plus a queue for streaming."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.events: list[dict[str, Any]] = []
        self._started = monotonic()
        self._message_count = 0

    def elapsed_ms(self) -> int:
        return int((monotonic() - self._started) * 1000)

    def emit(self, event_type: str, **data: Any) -> dict[str, Any]:
        event = {"seq": len(self.events) + 1, "t": self.elapsed_ms(), "type": event_type, **data}
        self.events.append(event)
        self.queue.put_nowait(event)
        return event

    def status(self, agent: str, state: str, note: str = "") -> None:
        self.emit("agent", agent=agent, state=state, note=note)

    def message(
        self,
        sender: str,
        recipient: str,
        kind: str,
        title: str,
        body: str = "",
        data: dict[str, Any] | None = None,
    ) -> None:
        self._message_count += 1
        self.emit(
            "message",
            id=self._message_count,
            sender=sender,
            recipient=recipient,
            kind=kind,
            title=title,
            body=body,
            data=data or {},
        )

    def tool(self, agent: str, tool: str, detail: str, ok: bool = True, ms: int | None = None) -> None:
        self.emit("tool", agent=agent, tool=tool, detail=detail, ok=ok, ms=ms)

    def close(self) -> None:
        self.queue.put_nowait(None)

    @property
    def message_count(self) -> int:
        return self._message_count


current_bus: ContextVar[AgentBus | None] = ContextVar("rna_agent_bus", default=None)


def bus() -> AgentBus | None:
    return current_bus.get()
