"""LLM wrapper (Gemini on Google Cloud, or Groq) with an explicit unconfigured state."""

import asyncio
import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from app.config import Settings
from agents.prompts import (
    LITERATURE_QUERY_REFINEMENT_PROMPT,
    LITERATURE_SYNTHESIS_PROMPT,
    MIXED_SYNTHESIS_PROMPT,
    EVALUATION_QA_PROMPT,
    PDB_SYNTHESIS_PROMPT,
    SUPERVISOR_SYSTEM_PROMPT,
)
from tools.models import PaperResult
from tools.pdb_models import PDBMatch

logger = logging.getLogger(__name__)
# First Gemini model id that answered successfully (GEMINI_MODEL may list fallbacks).
_RESOLVED_GEMINI: dict[str, str] = {}


def resolved_gemini_model() -> str | None:
    return _RESOLVED_GEMINI.get("model")


_THINKING_HEADROOM = 3_000


def _thinking_config(types, model: str):
    """Light thinking for answer-writing. False when the model id is unknown to us."""
    name = model.lower()
    if name.startswith("gemini-3"):
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    if name.startswith("gemini-2.5-flash"):
        return types.ThinkingConfig(thinking_budget=0)
    return False


def _is_missing_model(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "404" in text or "not_found" in text or "not found" in text or "is not supported" in text


class GroqReasoner:
    """Provider-agnostic reasoner. The historical name is kept for compatibility.

    Gemini (Google AI Studio key or Vertex AI on Google Cloud) is preferred when
    configured; Groq remains a fallback. Every caller must handle ``None`` when
    no provider is configured.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._gemini_client = None

    @property
    def provider(self) -> str | None:
        return self.settings.active_llm_provider

    def _gemini_models(self) -> list[str]:
        resolved = _RESOLVED_GEMINI.get("model")
        configured = [m.strip() for m in self.settings.gemini_model.split(",") if m.strip()]
        return ([resolved] if resolved else []) + [m for m in configured if m != resolved]

    def _gemini(self):
        if self._gemini_client is None:
            from google import genai

            if self.settings.google_genai_use_vertexai:
                self._gemini_client = genai.Client(
                    vertexai=True,
                    project=self.settings.google_cloud_project,
                    location=self.settings.google_cloud_location,
                )
            else:
                self._gemini_client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._gemini_client

    async def complete(
        self,
        prompt: str,
        *,
        system: str = SUPERVISOR_SYSTEM_PROMPT,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        json_output: bool = False,
    ) -> str | None:
        """Return one completion, or ``None`` when no LLM provider is configured."""
        provider = self.provider
        limit = max_tokens or self.settings.llm_max_output_tokens
        if provider == "gemini":
            from google.genai import types

            last_error: Exception | None = None
            for model in self._gemini_models():
                # Thinking tokens count against max_output_tokens. Keep thinking light and
                # give it headroom so the visible answer is never cut off mid-sentence.
                thinking = _thinking_config(types, model)
                config = types.GenerateContentConfig(
                    system_instruction=system,
                    temperature=temperature,
                    max_output_tokens=limit + _THINKING_HEADROOM,
                    response_mime_type="application/json" if json_output else None,
                    thinking_config=thinking or None,
                )
                try:
                    response = await self._generate(model, prompt, config)
                except Exception as exc:
                    if thinking and "thinking" in str(exc).lower():
                        # This model rejects the thinking setting: retry with its default.
                        config.thinking_config = None
                        try:
                            response = await self._generate(model, prompt, config)
                        except Exception as retry_exc:
                            if not _is_missing_model(retry_exc):
                                raise
                            last_error = retry_exc
                            continue
                    elif _is_missing_model(exc):  # unknown/retired model id: try the next one
                        logger.warning("gemini model %s unavailable; trying next", model)
                        last_error = exc
                        continue
                    else:
                        raise
                _RESOLVED_GEMINI["model"] = model
                finish = getattr((response.candidates or [None])[0], "finish_reason", None)
                if finish is not None and getattr(finish, "name", str(finish)) == "MAX_TOKENS":
                    logger.warning("gemini answer hit the token limit (model %s)", model)
                text = (response.text or "").strip()
                return text or None
            if last_error is not None:
                raise last_error
            return None
        if provider == "groq":
            llm = ChatGroq(
                api_key=self.settings.groq_api_key,
                model=self.settings.groq_model,
                temperature=temperature,
                max_tokens=limit,
            )
            response = await llm.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=prompt)]
            )
            return str(response.content)
        return None

    async def _generate(self, model: str, prompt: str, config):
        return await asyncio.wait_for(
            self._gemini().aio.models.generate_content(model=model, contents=prompt, config=config),
            timeout=90,
        )

    async def refine_literature_queries(
        self,
        query: str,
        seed_queries: tuple[str, ...],
        protected_terms: tuple[str, ...] = (),
    ) -> list[str] | None:
        """Create a small, validated search plan before external literature calls."""
        if not self.settings.llm_configured:
            return None

        content = await self.complete(
            LITERATURE_QUERY_REFINEMENT_PROMPT.format(
                user_query=query,
                seed_query="; ".join(seed_queries),
                protected_terms=", ".join(protected_terms) or "none",
            ),
            max_tokens=min(self.settings.llm_max_output_tokens, 500),
            json_output=self.provider == "gemini",
        )
        refined = parse_refined_literature_queries(content or "")
        if not refined:
            return None
        if protected_terms and not all(
            any(re.search(re.escape(term), candidate, flags=re.IGNORECASE) for candidate in refined)
            for term in protected_terms
        ):
            return None
        return refined

    async def refine_literature_query(
        self,
        query: str,
        seed_query: str,
        protected_terms: tuple[str, ...] = (),
    ) -> str | None:
        """Turn a conversational request into a safe, evidence-search query.

        Query refinement is deliberately best-effort.  If Groq is unavailable or
        returns malformed output, the Literature Agent keeps using its deterministic
        seed query rather than losing the search entirely.
        """
        refined = await self.refine_literature_queries(
            query, (seed_query,), protected_terms
        )
        return refined[0] if refined else None

    async def synthesize(self, query: str, papers: list[PaperResult]) -> str | None:
        if not self.settings.llm_configured:
            return None
        evidence_parts: list[str] = []
        evidence_length = 0
        for index, paper in enumerate(papers, start=1):
            abstract = (paper.abstract or "not supplied")[:2_500]
            part = (
                f"[{index}] {paper.title} ({paper.year or 'year unknown'}), {paper.provider}. "
                f"DOI: {paper.doi or 'not supplied'}. PMID/record: {paper.external_id}. "
                f"URL: {paper.url or 'not supplied'}. Abstract: {abstract}"
            )
            if evidence_length + len(part) > self.settings.llm_max_evidence_chars:
                break
            evidence_parts.append(part)
            evidence_length += len(part)
        evidence = "\n\n".join(evidence_parts)
        return await self.complete(
            LITERATURE_SYNTHESIS_PROMPT.format(query=query, evidence=evidence)
        )

    async def synthesize_pdb(
        self,
        query: str,
        matches: list[PDBMatch],
        availability: str,
        summary: str,
    ) -> str | None:
        if not self.settings.llm_configured:
            return None
        evidence = _pdb_evidence(matches, self.settings.llm_max_evidence_chars)
        return await self._invoke(
            PDB_SYNTHESIS_PROMPT.format(
                query=query,
                availability=availability,
                summary=summary,
                evidence=evidence or "No matches returned.",
            )
        )

    async def synthesize_mixed(
        self,
        query: str,
        papers: list[PaperResult],
        matches: list[PDBMatch],
        availability: str,
        summary: str,
    ) -> str | None:
        if not self.settings.llm_configured:
            return None
        paper_evidence = "\n\n".join(
            f"[Paper {index}] {paper.title} ({paper.year or 'year unknown'}). "
            f"Abstract: {(paper.abstract or 'not supplied')[:2000]}"
            for index, paper in enumerate(papers, 1)
        )
        return await self._invoke(
            MIXED_SYNTHESIS_PROMPT.format(
                query=query,
                papers=paper_evidence[: self.settings.llm_max_evidence_chars // 2]
                or "No literature evidence returned.",
                availability=availability,
                summary=summary,
                pdb_evidence=_pdb_evidence(
                    matches, self.settings.llm_max_evidence_chars // 2
                )
                or "No PDB matches returned.",
            )
        )

    async def _invoke(self, prompt: str) -> str | None:
        return await self.complete(prompt)

    async def synthesize_benchmark_report(self, evidence: str) -> str | None:
        """Interpret persisted benchmark facts without inventing biological claims."""
        if not self.settings.llm_configured:
            return None
        bounded = evidence[: self.settings.llm_max_evidence_chars]
        return await self._invoke(
            "You are the RNA-Agent reporting specialist. Summarize the benchmark facts "
            "below for a researcher. State successful/failed jobs, compare models only "
            "when metrics are present, mention template-sparsity and leakage controls, "
            "and clearly identify limitations. Never invent a metric, model result, or "
            f"biological conclusion.\n\nPersisted benchmark evidence:\n{bounded}"
        )

    async def synthesize_evaluation(self, query: str, evidence: str) -> str | None:
        """Answer a question from persisted benchmark/evaluation facts only."""
        if not self.settings.llm_configured:
            return None
        return await self._invoke(
            EVALUATION_QA_PROMPT.format(
                query=query,
                evidence=evidence[: self.settings.llm_max_evidence_chars],
            )
        )


def _pdb_evidence(matches: list[PDBMatch], max_chars: int) -> str:
    parts = []
    length = 0
    for match in matches:
        part = (
            f"[{match.pdb_id}] entity {match.entity_id}; identity={match.identity}; score={match.score}; "
            f"title={match.title}; organism={match.organism}; method={match.method}; "
            f"resolution={match.resolution}; chains={match.chains}; release_date={match.release_date}"
        )
        if length + len(part) > max_chars:
            break
        parts.append(part)
        length += len(part)
    return "\n".join(parts)


def parse_refined_literature_query(content: str) -> str | None:
    """Parse the first query from the backwards-compatible singular contract."""
    queries = parse_refined_literature_queries(content)
    return queries[0] if queries else None


def parse_refined_literature_queries(content: str) -> list[str] | None:
    """Parse and validate the small JSON contract returned by the query planner."""
    candidate = content.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE)
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    raw_queries = payload.get("queries")
    if raw_queries is None and isinstance(payload.get("query"), str):
        raw_queries = [payload["query"]]
    if not isinstance(raw_queries, list):
        return None
    queries: list[str] = []
    for item in raw_queries[:4]:
        if not isinstance(item, str):
            continue
        query = " ".join(item.split()).strip(" ?!.\t\n")
        if 3 <= len(query) <= 240 and query.casefold() not in {q.casefold() for q in queries}:
            queries.append(query)
    return queries or None
