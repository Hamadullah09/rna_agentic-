"""Web-app API: streaming chat with live agent events, conversations, structures."""

from __future__ import annotations

import asyncio
from functools import lru_cache
import json
import logging
import re
from time import monotonic
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from agents.llm import GroqReasoner
from app.config import get_settings
from app.dependencies import _get_pdb_agent_cached, get_workflow
from app.schemas import UserQuery
from database import conversations as store
from evaluation import benchmark_cache as cache
from graph.events import AGENTS, AgentBus, current_bus
from graph.pipeline import ResearchPipeline, slug
from graph.routing import classify_intent
from graph.workflow import ResearchWorkflow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["web"])

CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
RUN_WORDS = re.compile(
    r"\b(run|start|launch|execute|analy[sz]e|benchmark|predict|evaluate|fold|test|check|"
    r"chala\w*|karo|kar\s+do|dekho)\b",
    re.I,
)
PIPELINE_WORDS = re.compile(r"\b(pipeline|agents?|workflow|benchmark|end[- ]to[- ]end|full)\b", re.I)
FOLLOWUP_WORDS = re.compile(
    r"\b(why|how|explain|what about|msa|best|worst|rejected|reject|tm[- ]?score|rmsd|result|results|"
    r"this|that|it|kyun|kyu|kya|kaise|batao|samjhao)\b",
    re.I,
)
_pipeline_slots = asyncio.Semaphore(4)
_background: set[asyncio.Task] = set()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8_000)
    conversation_id: str | None = Field(default=None, max_length=36)


def client_id(x_client_id: str | None = Header(default=None)) -> str:
    if not x_client_id or not CLIENT_ID.match(x_client_id):
        raise HTTPException(status_code=400, detail="A valid X-Client-Id header is required.")
    return x_client_id


@lru_cache(maxsize=1)
def _pipeline() -> ResearchPipeline:
    settings = get_settings()
    return ResearchPipeline(settings, GroqReasoner(settings), _get_pdb_agent_cached())


def extract_sequence(text: str) -> str | None:
    """Find an RNA sequence in a message (FASTA or inline, A/C/G/U, >= 10 nt)."""
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(">")]
    body = "".join(lines).upper().replace(" ", "")
    if body and re.fullmatch(r"[ACGU]+", body) and len(body) >= 10:
        return body
    candidates = re.findall(r"(?<![A-Z])[ACGU]{10,2000}(?![A-Z])", text.upper())
    return max(candidates, key=len) if candidates else None


def plan_route(message: str, previous_result: dict[str, Any] | None) -> dict[str, Any]:
    sequence = extract_sequence(message)
    target = cache.find_target(message, sequence)
    if sequence:
        return {"route": "pipeline", "sequence": target["sequence"] if target else sequence, "target": target}
    if target and RUN_WORDS.search(message):
        return {"route": "pipeline", "sequence": target["sequence"], "target": target}
    if RUN_WORDS.search(message) and PIPELINE_WORDS.search(message) and not target:
        default = cache.targets()[0] if cache.targets() else None
        if default:
            return {"route": "pipeline", "sequence": default["sequence"], "target": default}
    if previous_result and FOLLOWUP_WORDS.search(message) and classify_intent(message) in {
        "evaluation_summary", "general_rna_question"
    }:
        return {"route": "followup"}
    return {"route": "qa"}


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


def _last_pipeline_result(conversation_id: str | None) -> dict[str, Any] | None:
    if not conversation_id:
        return None
    for item in reversed(store.messages(conversation_id)):
        if item["role"] == "assistant" and item["payload"].get("route") == "pipeline":
            return item["payload"].get("result")
    return None


def _pipeline_sources(result: dict[str, Any]) -> list[dict[str, Any]]:
    sources = [
        {"title": paper["title"], "year": paper.get("year"), "url": paper.get("url") or (
            f"https://doi.org/{paper['doi']}" if paper.get("doi") else None), "provider": "PubMed"}
        for paper in result.get("papers", [])
    ]
    target = result.get("target")
    if target:
        sources.append({
            "title": f"{target['pdb_id']}: reference structure (chain {target['chain']})",
            "url": f"https://www.rcsb.org/structure/{target['pdb_id']}",
            "provider": "RCSB PDB",
        })
    template = result.get("template") or {}
    if template.get("best_pdb"):
        sources.append({
            "title": f"{template['best_pdb']}: closest usable template",
            "url": f"https://www.rcsb.org/structure/{template['best_pdb']}",
            "provider": "RCSB PDB",
        })
    return sources


async def _answer_followup(message: str, result: dict[str, Any], turns: list[dict[str, str]], live: AgentBus) -> str | None:
    settings = get_settings()
    if not settings.llm_configured:
        return None
    live.status("coordinator", "working", "Reading the previous run")
    scored = sum(1 for row in result.get("comparison", []) for c in ("baseline", "msa") if row.get(c))
    live.tool("coordinator", "run_record.lookup", f"Previous run on {result.get('target', {}).get('target_id', 'the sequence')}: {scored} scored results")
    facts = {k: v for k, v in result.items() if k not in {"papers"}}
    if isinstance(facts.get("target"), dict):
        facts["target"] = {k: v for k, v in facts["target"].items() if k != "sequence"}
    history = "\n".join(f"{turn['role']}: {turn['content'][:1200]}" for turn in turns)
    prompt = (
        "You are the Coordinator of RNA-Agent. Answer the user's follow-up question using ONLY the "
        "stored run facts and the conversation. If the facts do not contain the answer, say what is "
        "missing and suggest what to run. Keep it under 160 words. Mirror the user's language.\n\n"
        f"Run facts:\n{json.dumps(facts, default=str)[:12000]}\n\nConversation:\n{history}\n\n"
        f"Question: {message}"
    )
    answer = await GroqReasoner(settings).complete(prompt, max_tokens=600, temperature=0.2)
    live.status("coordinator", "done", "Answer ready")
    return answer


async def _run_turn(
    request: ChatRequest, conversation_id: str, route: dict[str, Any], live: AgentBus,
    workflow: ResearchWorkflow,
) -> None:
    started = monotonic()
    token = current_bus.set(live)
    payload: dict[str, Any] = {"route": route["route"]}
    answer = ""
    try:
        if route["route"] == "pipeline":
            async with _pipeline_slots:
                state = await _pipeline().run(request.message, route["sequence"], route.get("target"))
            answer = state["answer"]
            payload.update({
                "result": state["result"],
                "sources": _pipeline_sources(state["result"]),
                "warnings": state.get("warnings", []),
            })
        else:
            followup = None
            if route["route"] == "followup":
                previous = _last_pipeline_result(conversation_id) or {}
                followup = await _answer_followup(
                    request.message, previous, store.recent_turns(conversation_id), live
                )
            if followup:
                answer = followup
                payload.update({"sources": [], "warnings": []})
            else:
                payload["route"] = "qa"
                response = await workflow.run(UserQuery(message=request.message, session_id=conversation_id))
                answer = response.answer
                payload.update({
                    "sources": [source.model_dump() for source in response.sources],
                    "warnings": response.warnings,
                    "intent": response.intent,
                })
        live.status("coordinator", "done", "Answer ready")
        payload["duration_ms"] = int((monotonic() - started) * 1000)
        payload["message_count"] = live.message_count
        live.emit("final", answer=answer, **{k: v for k, v in payload.items() if k != "route"}, route=payload["route"])
    except Exception as exc:  # report, persist, and close the stream cleanly
        logger.exception("chat turn failed")
        answer = "Something went wrong while the agents were working. Please try again."
        payload["error"] = f"{type(exc).__name__}: {exc}"[:400]
        live.emit("error", message=answer)
    finally:
        current_bus.reset(token)
        payload["events"] = [event for event in live.events if event["type"] != "final"]
        try:
            store.add_message(conversation_id, "assistant", answer, payload)
        except Exception:
            logger.exception("failed to persist assistant message")
        live.close()


@router.post("/chat")
async def chat(
    request: ChatRequest,
    client: str = Depends(client_id),
    workflow: ResearchWorkflow = Depends(get_workflow),
) -> StreamingResponse:
    conversation = None
    if request.conversation_id:
        conversation = store.get_conversation(request.conversation_id, client)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    if conversation is None:
        title = " ".join(request.message.split())
        conversation = store.create_conversation(client, title[:60] + ("…" if len(title) > 60 else ""))
    previous = _last_pipeline_result(conversation.id)
    store.add_message(conversation.id, "user", request.message)
    route = plan_route(request.message, previous)
    live = AgentBus()
    task = asyncio.create_task(_run_turn(request, conversation.id, route, live, workflow))
    _background.add(task)
    task.add_done_callback(_background.discard)

    async def stream() -> AsyncIterator[str]:
        yield _sse({"type": "conversation", "id": conversation.id, "title": conversation.title})
        yield _sse({
            "type": "route", "route": route["route"],
            "target": (route.get("target") or {}).get("target_id"),
            "sequence_length": len(route["sequence"]) if route.get("sequence") else None,
        })
        while True:
            event = await live.queue.get()
            if event is None:
                break
            yield _sse(event)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations")
async def conversations(client: str = Depends(client_id)) -> list[dict[str, Any]]:
    return store.list_conversations(client)


@router.get("/conversations/{conversation_id}")
async def conversation(conversation_id: str, client: str = Depends(client_id)) -> dict[str, Any]:
    row = store.get_conversation(conversation_id, client)
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"id": row.id, "title": row.title, "messages": store.messages(row.id)}


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: str, client: str = Depends(client_id)) -> None:
    if not store.delete_conversation(conversation_id, client):
        raise HTTPException(status_code=404, detail="Conversation not found.")


@router.get("/status")
async def status() -> dict[str, Any]:
    settings = get_settings()
    database = settings.database_url.split(":", 1)[0].split("+", 1)[0]
    try:
        counts = store.stats()
    except Exception:
        counts = {}
    return {
        "llm": settings.llm_label,
        "llm_ready": settings.llm_configured,
        "provider": settings.active_llm_provider,
        "database": "PostgreSQL" if database.startswith("postgres") else "SQLite",
        "usage": counts,
        "agents": AGENTS,
        "models": cache.models(),
        "targets": [
            {
                "target_id": item["target_id"], "pdb_id": item["pdb_id"], "chain": item["chain"],
                "length": len(item["sequence"]), "release_date": item["release_date"],
                "method": item["experimental_method"],
            }
            for item in cache.targets()
        ],
    }


@lru_cache(maxsize=64)
def _structure_text(target_id: str, model_slug: str, condition: str) -> str:
    target = cache.get_target(target_id)
    if target is None:
        raise LookupError("Unknown target.")
    if model_slug == "native":
        return cache.native_text(target)
    record = next(
        (item for item in cache.records(target["target_id"], condition) if slug(item["model"]) == model_slug),
        None,
    )
    if record is None:
        raise LookupError("Unknown prediction.")
    return cache.superposed_prediction(record, target)


@router.get("/structures/{target_id}/native", response_class=PlainTextResponse)
async def native_structure(target_id: str) -> PlainTextResponse:
    try:
        return PlainTextResponse(_structure_text(target_id, "native", ""), media_type="chemical/x-pdb")
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/structures/{target_id}/{model_slug}/{condition}", response_class=PlainTextResponse)
async def predicted_structure(target_id: str, model_slug: str, condition: str) -> PlainTextResponse:
    if condition not in {"baseline", "msa"} or not re.fullmatch(r"[a-z0-9]{2,40}", model_slug):
        raise HTTPException(status_code=404, detail="Unknown prediction.")
    try:
        return PlainTextResponse(_structure_text(target_id, model_slug, condition), media_type="chemical/x-pdb")
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
