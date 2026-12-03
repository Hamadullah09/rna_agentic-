"""Four-agent RNA structure research pipeline (LangGraph).

    Coordinator ─┬─> Literature ─┐
                 └─> Features ───┴─> Experiment ─> Evaluation ─┬─> Coordinator (report)
                                          ^                    │
                                          └──── rerun request ─┘

* Literature and Features run in parallel; Experiment waits for both.
* Features seals the reference structure; Evaluation opens it only after every
  prediction has finished (leakage barrier).
* Evaluation re-scores every artifact itself and compares the result with the
  number the Experiment run reported. It rejects artifacts that fail the check
  and can send work back to Experiment (e.g. "rerun with the MSA").

Every handoff is published on the AgentBus so the UI can show it live.
"""

from __future__ import annotations

import asyncio
import json
import logging
import operator
import re
from time import monotonic
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from agents.llm import GroqReasoner
from agents.pdb_agent import PDBAgent
from app.config import Settings
from evaluation import benchmark_cache as cache
from graph.events import bus
from tools.pubmed import PubMedClient

logger = logging.getLogger(__name__)

SAME_FOLD_TM = 0.45  # RNA TM-score above which two structures share a fold (Gong et al., 2019)
PUBMED_QUERY_NAMES = {
    "RhoFold+": "RhoFold",
    "NuFold": "NuFold",
    "trRosettaRNA2": "trRosettaRNA",
    "Protenix": "Protenix",
}
CONDITION_LABEL = {"baseline": "sequence only", "msa": "with MSA"}

# NCBI allows about 3 requests/second per IP without an API key. Concurrent runs share one
# gate, space their calls, and reuse recent results, so simultaneous users don't get 429s.
PUBMED_CACHE_SECONDS = 6 * 3600
PUBMED_SPACING_SECONDS = 0.4
_PUBMED_CACHE: dict[str, tuple[float, list]] = {}
_PUBMED_GATES: dict[int, asyncio.Semaphore] = {}


def _pubmed_gate() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _PUBMED_GATES:
        _PUBMED_GATES[loop_id] = asyncio.Semaphore(1)
    return _PUBMED_GATES[loop_id]


class PipelineState(TypedDict, total=False):
    request: str
    sequence: str
    target: dict[str, Any] | None
    mode: str
    candidates: list[str]
    literature: dict[str, Any]
    features: dict[str, Any]
    condition: str
    revision: int
    runs: Annotated[list[dict[str, Any]], operator.add]
    scores: Annotated[list[dict[str, Any]], operator.add]
    next_step: str
    answer: str
    result: dict[str, Any]
    warnings: Annotated[list[str], operator.add]


def _noop(*_: Any, **__: Any) -> None:
    return None


class _Bus:
    """Null-safe facade so nodes work without a live bus (tests, scripts)."""

    def __getattr__(self, name: str):
        live = bus()
        return getattr(live, name) if live is not None else _noop


B = _Bus()


def slug(model: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", model.casefold())


class ResearchPipeline:
    def __init__(
        self,
        settings: Settings,
        reasoner: GroqReasoner,
        pdb_agent: PDBAgent,
        pubmed: PubMedClient | None = None,
    ):
        self.settings = settings
        self.reasoner = reasoner
        self.pdb_agent = pdb_agent
        self.pubmed = pubmed or PubMedClient(settings)
        builder = StateGraph(PipelineState)
        builder.add_node("plan", self.plan)
        builder.add_node("literature", self.literature)
        builder.add_node("features", self.features)
        builder.add_node("experiment", self.experiment)
        builder.add_node("evaluation", self.evaluation)
        builder.add_node("report", self.report)
        builder.add_edge(START, "plan")
        builder.add_edge("plan", "literature")
        builder.add_edge("plan", "features")
        builder.add_edge(["literature", "features"], "experiment")
        builder.add_edge("experiment", "evaluation")
        builder.add_conditional_edges(
            "evaluation",
            lambda state: state.get("next_step", "report"),
            {"experiment": "experiment", "report": "report"},
        )
        builder.add_edge("report", END)
        self.graph = builder.compile()

    async def run(self, request: str, sequence: str, target: dict[str, Any] | None) -> PipelineState:
        initial: PipelineState = {
            "request": request,
            "sequence": sequence,
            "target": target,
            "mode": "benchmark" if target else "explore",
            "candidates": cache.models() or list(PUBMED_QUERY_NAMES),
            "condition": "baseline",
            "revision": 0,
            "runs": [],
            "scores": [],
            "warnings": [],
        }
        return await self.graph.ainvoke(initial, config={"recursion_limit": 25})

    # ------------------------------------------------------------------ plan
    async def plan(self, state: PipelineState) -> dict:
        B.status("coordinator", "working", "Reading the request")
        target = state.get("target")
        sequence = state["sequence"]
        candidates = state["candidates"]
        if target:
            subject = (
                f"{target['target_id']}: {len(sequence)}-nt RNA, "
                f"{target['experimental_method'].lower()} at {target['resolution_angstrom']} Å, "
                f"released {target['release_date']}"
            )
            steps = [
                "Literature: collect published evidence for each candidate predictor",
                "Features: profile the sequence, search PDB for templates released before the target, load the MSA",
                "Experiment: run every predictor, sequence-only first",
                "Evaluation: score against the sealed reference and verify every reported number",
            ]
        else:
            subject = f"user sequence, {len(sequence)} nt (no reference structure on file)"
            steps = [
                "Literature: collect published evidence for each candidate predictor",
                "Features: profile the sequence and search PDB for templates",
                "Experiment: prepare a run plan with cost estimates from past GPU runs",
                "Evaluation: decide what can be measured and give benchmark-based expectations",
            ]
        B.tool("coordinator", "plan", f"{len(steps)} steps for {subject}")
        B.message(
            "coordinator", "literature", "task",
            "Find evidence on candidate predictors",
            f"Search PubMed for {', '.join(candidates)}. Report what each method needs as input "
            "and how it performs on RNA without close templates.",
            {"candidates": candidates},
        )
        B.message(
            "coordinator", "features", "task",
            "Profile the target and check for templates",
            f"Target: {subject}. Find usable templates in RCSB PDB"
            + (f" released before {target['release_date']}" if target else "")
            + ", and prepare model inputs.",
            {"sequence_length": len(sequence), "template_cutoff": target["release_date"] if target else None},
        )
        B.status("coordinator", "waiting", "Delegated to Literature and Features")
        return {"mode": "benchmark" if target else "explore"}

    # ------------------------------------------------------------ literature
    async def literature(self, state: PipelineState) -> dict:
        B.status("literature", "working", "Searching PubMed")
        candidates = state["candidates"]
        evidence: list[dict[str, Any]] = []
        warnings: list[str] = []

        async def fetch(query: str) -> list:
            async with _pubmed_gate():
                try:
                    return await asyncio.wait_for(self.pubmed.search(query, limit=3), timeout=25)
                finally:
                    await asyncio.sleep(PUBMED_SPACING_SECONDS)

        async def search(model: str) -> dict[str, Any]:
            query = f"{PUBMED_QUERY_NAMES.get(model, model)} RNA structure prediction"
            started = monotonic()
            cached = _PUBMED_CACHE.get(query)
            source = ""
            if cached and monotonic() - cached[0] < PUBMED_CACHE_SECONDS:
                papers, ok, source = cached[1], True, " (cached)"
            else:
                papers, ok = [], False
                for attempt in range(2):  # one retry, e.g. after a 429
                    try:
                        papers, ok = await fetch(query), True
                        break
                    except Exception as exc:  # network/rate limit: keep going
                        logger.warning("pipeline literature query=%s attempt=%d failed: %s", query, attempt + 1, exc)
                        await asyncio.sleep(1.5)
                if ok and papers:
                    _PUBMED_CACHE[query] = (monotonic(), papers)
            ms = int((monotonic() - started) * 1000)
            B.tool(
                "literature", "pubmed.search",
                f'"{query}" → {len(papers)} paper(s){source}' if ok else f'"{query}" → service unavailable',
                ok=ok, ms=ms,
            )
            return {"model": model, "query": query, "papers": papers, "ok": ok}

        evidence = await asyncio.gather(*(search(model) for model in candidates))
        if not any(item["ok"] for item in evidence):
            warnings.append("PubMed was unreachable, so the literature step has no citations.")

        papers_flat = []
        seen: set[str] = set()
        for item in evidence:
            for paper in item["papers"]:
                key = paper.doi or paper.title.casefold()
                if key in seen:
                    continue
                seen.add(key)
                papers_flat.append({"model": item["model"], **paper.model_dump(include={"title", "year", "doi", "url", "venue"})})

        notes = await self._literature_notes(evidence)
        candidates_out = [
            {
                "model": item["model"],
                "papers": len(item["papers"]),
                "note": notes.get(item["model"]) or (
                    f"Top record: {item['papers'][0].title} ({item['papers'][0].year or 'n.d.'})"
                    if item["papers"] else "No PubMed record retrieved for this method."
                ),
            }
            for item in evidence
        ]
        takeaway = notes.get("_takeaway") or (
            f"Retrieved {len(papers_flat)} unique PubMed record(s) across {len(candidates)} methods."
        )
        B.message(
            "literature", "experiment", "handoff",
            f"{len(candidates)} candidate predictors, {len(papers_flat)} papers",
            "Run all candidates; " + "; ".join(f"{c['model']}: {c['papers']} paper(s)" for c in candidates_out),
            {"candidates": candidates_out},
        )
        B.message("literature", "coordinator", "result", "Evidence summary", takeaway, {"papers": papers_flat[:12]})
        B.status("literature", "done", f"{len(papers_flat)} papers")
        return {
            "literature": {"candidates": candidates_out, "papers": papers_flat, "takeaway": takeaway},
            "warnings": warnings,
        }

    async def _literature_notes(self, evidence: list[dict[str, Any]]) -> dict[str, str]:
        if not self.settings.llm_configured:
            return {}
        blocks = []
        for item in evidence:
            for paper in item["papers"][:3]:
                abstract = " ".join((paper.abstract or "no abstract").split())[:1200]
                blocks.append(f"[{item['model']}] {paper.title} ({paper.year}). {abstract}")
        if not blocks:
            return {}
        prompt = (
            "You are the Literature agent. Using ONLY the PubMed abstracts below, write one line "
            "(max 28 words) per method about its required inputs (MSA, templates, secondary "
            "structure) and any reported performance. If the abstracts do not cover a method, "
            "write 'No abstract evidence retrieved.' Then write one 'takeaway' sentence for the "
            "coordinator. Return JSON: {\"notes\": {\"<method>\": \"...\"}, \"takeaway\": \"...\"}.\n\n"
            f"Methods: {', '.join(item['model'] for item in evidence)}\n\nAbstracts:\n" + "\n\n".join(blocks)
        )
        try:
            raw = await self.reasoner.complete(prompt, max_tokens=700, json_output=True)
            payload = _parse_json(raw or "")
        except Exception as exc:
            logger.warning("pipeline literature notes failed: %s", exc)
            return {}
        notes = {str(k): str(v) for k, v in (payload.get("notes") or {}).items()}
        if payload.get("takeaway"):
            notes["_takeaway"] = str(payload["takeaway"])
        if notes:
            B.tool("literature", "gemini.summarize" if self.reasoner.provider == "gemini" else "llm.summarize",
                   f"Condensed {len(blocks)} abstracts into method notes")
        return notes

    # -------------------------------------------------------------- features
    async def features(self, state: PipelineState) -> dict:
        B.status("features", "working", "Profiling the sequence")
        sequence = state["sequence"]
        target = state.get("target")
        counts = {base: sequence.count(base) for base in "ACGU"}
        gc = (counts["G"] + counts["C"]) / max(len(sequence), 1)
        B.tool("features", "sequence.profile", f"{len(sequence)} nt · GC {gc:.0%} · " + " ".join(f"{b}{n}" for b, n in counts.items()))

        warnings: list[str] = []
        template: dict[str, Any] = {}
        started = monotonic()
        try:
            result = await asyncio.wait_for(
                self.pdb_agent.search(sequence, identity_cutoff=0.3, limit=25), timeout=40
            )
            hits = result.matches
            cutoff = target["release_date"] if target else None
            self_id = target["pdb_id"].upper() if target else None
            eligible = [
                hit for hit in hits
                if hit.pdb_id.upper() != self_id
                and (cutoff is None or (hit.release_date and hit.release_date[:10] < cutoff))
            ]
            best = max(eligible, key=lambda hit: hit.identity or 0, default=None)
            best_identity = (best.identity or 0) if best else 0.0
            if best is None:
                template_class = "no template"
            elif best_identity >= 0.9:
                template_class = "template available"
            else:
                template_class = "template-sparse"
            excluded = len(hits) - len(eligible)
            B.tool(
                "features", "rcsb.sequence_search",
                f"{len(hits)} PDB entities ≥30% identity"
                + (f"; {excluded} excluded (the target itself or released after {cutoff})" if target else "")
                + (f"; best usable {best.pdb_id} at {best_identity:.0%}" if best else "; none usable"),
                ms=int((monotonic() - started) * 1000),
            )
            template = {
                "class": template_class,
                "hits": len(hits),
                "usable": len(eligible),
                "best_pdb": best.pdb_id if best else None,
                "best_identity": best_identity if best else None,
                "best_title": best.title if best else None,
                "source": "live RCSB search",
            }
        except Exception as exc:
            logger.warning("pipeline features rcsb failed: %s", exc)
            B.tool("features", "rcsb.sequence_search", "RCSB unavailable; using the archived template audit", ok=False,
                   ms=int((monotonic() - started) * 1000))
            if target:
                audit = target["template_scarcity"]
                template = {"class": audit["classification"], "source": "archived audit", "detail": audit["audit_result"]}
            else:
                template = {"class": "unknown", "source": "unavailable"}
                warnings.append("RCSB PDB was unreachable, so template availability is unknown.")

        msa = target.get("msa") if target else None
        if msa:
            B.tool("features", "msa.lookup", f"MSA on file: {msa['supplied_rows']} sequences supplied of {msa['full_rows']} found · Neff80 {msa['neff80']}")
        else:
            B.tool("features", "msa.lookup", "No MSA on file for this sequence; models will run sequence-only")

        conditions = ["baseline"] + (["msa"] if msa else [])
        B.message(
            "features", "experiment", "handoff",
            f"Inputs ready · {template.get('class', 'unknown')}",
            (
                f"Template status: {template.get('class')}"
                + (f" (best usable hit {template['best_pdb']} at {template['best_identity']:.0%} identity)" if template.get("best_pdb") else "")
                + ". Start sequence-only."
                + (f" An MSA with {msa['supplied_rows']} sequences is available if needed." if msa else "")
            ),
            {"template": template, "msa": msa, "gc": round(gc, 3), "conditions": conditions},
        )
        if target:
            B.message(
                "features", "evaluation", "handoff",
                "Reference structure sealed",
                f"{target['pdb_id']} chain {target['chain']} is held back. Open it only after every prediction has finished, "
                "so no model input can see it.",
                {"pdb_id": target["pdb_id"], "chain": target["chain"]},
            )
        B.status("features", "done", template.get("class", "profiled"))
        return {
            "features": {
                "length": len(sequence), "gc": gc, "counts": counts,
                "template": template, "msa": msa, "conditions": conditions,
            },
            "warnings": warnings,
        }

    # ------------------------------------------------------------ experiment
    async def experiment(self, state: PipelineState) -> dict:
        condition = state.get("condition", "baseline")
        target = state.get("target")
        candidates = [item["model"] for item in state.get("literature", {}).get("candidates", [])] or state["candidates"]
        label = CONDITION_LABEL[condition]
        B.status("experiment", "working", f"{len(candidates)} models · {label}")
        if not target:
            return await self._experiment_plan(state, candidates)

        rows = [row for row in cache.records(target["target_id"], condition) if row["model"] in candidates]
        runs = []
        for row in rows:
            B.tool(
                "experiment", f"run {row['model']}",
                f"{label} · {row['runtime_seconds']:.0f} s on GPU · peak {row['peak_vram_mib']:,} MiB · artifact loaded",
            )
            runs.append({
                "model": row["model"], "condition": condition, "round": state.get("revision", 0),
                "runtime_seconds": row["runtime_seconds"], "peak_vram_mib": row["peak_vram_mib"],
                "reported_rmsd": row["rmsd_angstrom"], "reported_tm": row["tm_score"],
                "msa_depth": row["input_msa_depth"],
                "structure_url": f"/api/structures/{target['target_id']}/{slug(row['model'])}/{condition}",
            })
            await asyncio.sleep(0)
        B.message(
            "experiment", "evaluation", "handoff",
            f"{len(runs)} predictions ready · {label}",
            "Structures come from the project's Kaggle GPU runs (replayed; no GPU is attached to this server). "
            "Each comes with the RMSD and TM-score that run reported, for you to verify.",
            {"predictions": [{k: v for k, v in run.items() if k != "structure_url"} for run in runs]},
        )
        B.status("experiment", "done", f"{len(runs)} predictions · {label}")
        return {"runs": runs}

    async def _experiment_plan(self, state: PipelineState, candidates: list[str]) -> dict:
        length = state["features"]["length"]
        priors = []
        for model in candidates:
            past = [row for row in cache.load_bundle().get("records", []) if row["model"] == model and row["condition"] == "baseline"]
            if not past:
                continue
            per_nt = sum(row["runtime_seconds"] / row["length"] for row in past) / len(past)
            vram = max(row["peak_vram_mib"] for row in past)
            priors.append({"model": model, "est_runtime_seconds": round(per_nt * length), "peak_vram_mib_seen": vram})
            B.tool("experiment", f"estimate {model}", f"~{per_nt * length:.0f} s GPU time, up to {vram:,} MiB VRAM (from past runs)")
        B.message(
            "experiment", "evaluation", "handoff",
            f"Run plan for {len(priors)} models",
            "No GPU is attached to this server, so no new structure is produced here. "
            "The plan and estimates come from earlier GPU runs of the same models.",
            {"plan": priors},
        )
        B.status("experiment", "done", "Run plan ready")
        return {"runs": [{"plan": priors}]}

    # ------------------------------------------------------------ evaluation
    async def evaluation(self, state: PipelineState) -> dict:
        target = state.get("target")
        condition = state.get("condition", "baseline")
        B.status("evaluation", "working", "Scoring predictions")
        if not target:
            return await self._evaluation_explore(state)

        runs = [run for run in state.get("runs", []) if run.get("condition") == condition]
        if state.get("revision", 0) == 0:
            B.tool("evaluation", "reference.unseal", f"All {len(runs)} predictions finished; opening {target['pdb_id']} chain {target['chain']}")
        usalign = cache.usalign_executable(self.settings.usalign_path)
        scores = []
        for run in runs:
            record = cache.find_record(target["target_id"], run["model"], condition)
            try:
                live = await asyncio.to_thread(cache.score_prediction, record, target, usalign)
            except Exception as exc:
                B.tool("evaluation", f"score {run['model']}", f"could not score: {exc}", ok=False)
                scores.append({**run, "status": "error", "reason": str(exc)})
                continue
            delta = abs(live.rmsd - run["reported_rmsd"])
            if live.rmsd < cache.IDENTICAL_RMSD:
                status = "rejected"
                reason = (
                    f"The structure file is identical to the reference (RMSD {live.rmsd:.2f} Å after superposition), "
                    f"but the run reported {run['reported_rmsd']:.2f} Å. Possible leakage or a corrupted artifact."
                )
            elif delta <= cache.RMSD_TOLERANCE:
                status, reason = "verified", f"Recomputed RMSD matches the reported value (Δ {delta:.2f} Å)."
            else:
                status = "mismatch"
                reason = f"Recomputed RMSD {live.rmsd:.2f} Å differs from reported {run['reported_rmsd']:.2f} Å."
            B.tool(
                "evaluation", f"score {run['model']}",
                f"RMSD {live.rmsd:.2f} Å (reported {run['reported_rmsd']:.2f}) · TM {live.tm_score:.3f} · {status}",
                ok=status == "verified",
            )
            scores.append({
                **run, "status": status, "reason": reason,
                "rmsd": round(live.rmsd, 3), "tm_score": live.tm_score, "tm_source": live.tm_source,
                "gdt_ts": round(live.gdt_ts, 3), "lddt": round(live.lddt, 3),
                "coverage": round(live.coverage, 3), "matched": live.matched,
            })

        for item in scores:
            if item["status"] in {"rejected", "mismatch"}:
                B.message(
                    "evaluation", "experiment", "feedback",
                    f"{item['model']} ({CONDITION_LABEL[condition]}) rejected",
                    item["reason"] + " Excluded from the ranking.",
                    {"model": item["model"], "condition": condition, "recomputed_rmsd": item.get("rmsd"),
                     "reported_rmsd": item["reported_rmsd"]},
                )

        verified = [item for item in scores if item["status"] == "verified"]
        best = max(verified, key=lambda item: item["tm_score"] or 0, default=None)
        msa = state.get("features", {}).get("msa")
        if (
            condition == "baseline" and state.get("revision", 0) == 0 and msa
            and (best is None or (best["tm_score"] or 0) < SAME_FOLD_TM)
        ):
            best_text = f"{best['tm_score']:.3f} ({best['model']})" if best else "unavailable"
            B.message(
                "evaluation", "experiment", "feedback",
                "Rerun all models with the MSA",
                f"Best sequence-only TM-score is {best_text}, below the {SAME_FOLD_TM} same-fold threshold. "
                f"Features reported an MSA of {msa['supplied_rows']} sequences (Neff80 {msa['neff80']}). "
                "Rerun every model with it so we can see whether evolutionary information helps.",
                {"best_tm": best["tm_score"] if best else None, "threshold": SAME_FOLD_TM},
            )
            B.status("evaluation", "waiting", "Asked Experiment for an MSA rerun")
            B.status("experiment", "working", "Rerun requested by Evaluation")
            return {"scores": scores, "condition": "msa", "revision": 1, "next_step": "experiment"}

        all_scores = state.get("scores", []) + scores
        ranking = sorted(
            [item for item in all_scores if item["status"] == "verified"],
            key=lambda item: item["tm_score"] or 0, reverse=True,
        )
        top = ranking[0] if ranking else None
        B.message(
            "evaluation", "coordinator", "result",
            f"{len(ranking)} verified results ranked",
            (
                f"Best: {top['model']} ({CONDITION_LABEL[top['condition']]}) with TM-score {top['tm_score']:.3f}, "
                f"RMSD {top['rmsd']:.2f} Å. "
                if top else "No prediction passed verification. "
            )
            + f"{sum(1 for item in all_scores if item['status'] != 'verified')} result(s) failed verification.",
            {"ranking": [{k: item.get(k) for k in ("model", "condition", "tm_score", "rmsd", "status")} for item in ranking]},
        )
        B.status("evaluation", "done", f"{len(ranking)} verified")
        return {"scores": scores, "next_step": "report"}

    async def _evaluation_explore(self, state: PipelineState) -> dict:
        template = state.get("features", {}).get("template", {})
        priors = []
        for model in state["candidates"]:
            rows = [r for r in cache.load_bundle().get("records", []) if r["model"] == model]
            if rows:
                best_tm = max(r["tm_score"] for r in rows)
                mean_tm = sum(r["tm_score"] for r in rows) / len(rows)
                priors.append({"model": model, "mean_tm": round(mean_tm, 3), "best_tm": round(best_tm, 3), "runs": len(rows)})
        priors.sort(key=lambda item: item["mean_tm"], reverse=True)
        B.tool("evaluation", "reference.lookup",
               "No experimentally solved reference on file, so accuracy cannot be measured for this sequence")
        if template.get("best_identity") and template["best_identity"] >= 0.9:
            body = (
                f"PDB already has a near-identical structure ({template['best_pdb']}, {template['best_identity']:.0%} identity). "
                "Use it as the reference, or as a template, before spending GPU time."
            )
        else:
            body = (
                "Without a reference I can only give expectations. On our template-sparse benchmark, mean TM-score by model: "
                + ", ".join(f"{p['model']} {p['mean_tm']:.3f}" for p in priors)
                + f". None reached the {SAME_FOLD_TM} same-fold threshold, so treat any single prediction with caution."
            )
        B.message("evaluation", "coordinator", "result", "What can and cannot be measured", body, {"priors": priors})
        B.status("evaluation", "done", "Expectations reported")
        return {"scores": [{"priors": priors}], "next_step": "report"}

    # --------------------------------------------------------------- report
    async def report(self, state: PipelineState) -> dict:
        B.status("coordinator", "working", "Writing the answer")
        result = self._result_payload(state)
        facts = json.dumps(_facts_for_llm(state, result), default=str)[: self.settings.llm_max_evidence_chars]
        answer = None
        if self.settings.llm_configured:
            prompt = (
                "You are the Coordinator of a team of RNA research agents. Write the reply to the user's "
                "request using ONLY the facts below (they come from the Literature, Features, Experiment "
                "and Evaluation agents). Format: one-sentence answer first. Then a short list 'What the "
                "agents found' (template status, best model and its TM-score/RMSD, the effect of adding "
                "the MSA, any result Evaluation rejected and why). Then 'Caveats' with at most two points. "
                "Under 230 words. No tables (the interface shows one). Do not invent numbers, papers or "
                "claims. TM-score above 0.45 means the predicted fold matches. Mirror the user's language "
                "(English, Urdu or Roman Urdu).\n\n"
                f"User request: {state['request']}\n\nFacts:\n{facts}"
            )
            try:
                answer = await self.reasoner.complete(prompt, max_tokens=900, temperature=0.2)
                if answer:
                    B.tool("coordinator", "gemini.write" if self.reasoner.provider == "gemini" else "llm.write",
                           f"Answer drafted from {len(facts):,} characters of agent findings")
            except Exception as exc:
                logger.warning("pipeline report llm failed: %s", exc)
                B.tool("coordinator", "llm.write", "Language model unavailable; using the structured summary", ok=False)
        if not answer:
            answer = _fallback_answer(state, result)
        B.status("coordinator", "done", "Answer ready")
        return {"answer": answer, "result": result}

    def _result_payload(self, state: PipelineState) -> dict[str, Any]:
        target = state.get("target")
        features = state.get("features", {})
        literature = state.get("literature", {})
        payload: dict[str, Any] = {
            "mode": state.get("mode"),
            "sequence_length": len(state["sequence"]),
            "template": features.get("template"),
            "msa": features.get("msa"),
            "gc": features.get("gc"),
            "candidates": literature.get("candidates", []),
            "papers": literature.get("papers", []),
        }
        if not target:
            payload["plan"] = next((run["plan"] for run in state.get("runs", []) if "plan" in run), [])
            payload["priors"] = next((s["priors"] for s in state.get("scores", []) if "priors" in s), [])
            return payload
        scores = [item for item in state.get("scores", []) if "model" in item]
        verified = sorted([s for s in scores if s["status"] == "verified"], key=lambda s: s["tm_score"] or 0, reverse=True)
        comparison = []
        for model in state["candidates"]:
            row = {"model": model}
            for condition in ("baseline", "msa"):
                match = next((s for s in scores if s["model"] == model and s["condition"] == condition), None)
                if match:
                    row[condition] = {k: match.get(k) for k in ("tm_score", "rmsd", "gdt_ts", "lddt", "runtime_seconds", "peak_vram_mib", "status", "reason", "structure_url", "tm_source")}
            comparison.append(row)
        best = verified[0] if verified else None
        payload.update({
            "target": {k: target.get(k) for k in ("target_id", "pdb_id", "chain", "length", "release_date", "experimental_method", "resolution_angstrom", "sequence")},
            "comparison": comparison,
            "best": {k: best.get(k) for k in ("model", "condition", "tm_score", "rmsd", "structure_url")} if best else None,
            "rejected": [{k: s.get(k) for k in ("model", "condition", "reason")} for s in scores if s["status"] != "verified"],
            "native_url": f"/api/structures/{target['target_id']}/native",
            "threshold": SAME_FOLD_TM,
        })
        return payload


def _facts_for_llm(state: PipelineState, result: dict[str, Any]) -> dict[str, Any]:
    facts = {k: v for k, v in result.items() if k not in {"papers"}}
    if isinstance(facts.get("target"), dict):
        facts["target"] = {k: v for k, v in facts["target"].items() if k != "sequence"}
    facts["literature_takeaway"] = state.get("literature", {}).get("takeaway")
    facts["paper_titles"] = [f"{p['title']} ({p.get('year')})" for p in result.get("papers", [])[:8]]
    facts["warnings"] = state.get("warnings", [])
    return facts


def _fallback_answer(state: PipelineState, result: dict[str, Any]) -> str:
    template = result.get("template") or {}
    lines: list[str] = []
    if result.get("mode") == "benchmark":
        best = result.get("best")
        target = result["target"]
        if best:
            verdict = "matches the native fold" if (best["tm_score"] or 0) >= SAME_FOLD_TM else "does not reach the native fold"
            lines.append(
                f"On {target['target_id']}, **{best['model']}** ({CONDITION_LABEL[best['condition']]}) was the most accurate "
                f"model, with TM-score {best['tm_score']:.3f} and RMSD {best['rmsd']:.2f} Å; it {verdict} (threshold 0.45)."
            )
        lines += ["", "**What the agents found**"]
        lines.append(f"- Template search: the target {_template_phrase(template)}.")
        for row in result.get("comparison", []):
            base, msa = row.get("baseline"), row.get("msa")
            if base and msa and base.get("status") == "verified" and msa.get("status") == "verified":
                delta = (msa["tm_score"] or 0) - (base["tm_score"] or 0)
                lines.append(f"- {row['model']}: TM-score {base['tm_score']:.3f} → {msa['tm_score']:.3f} with the MSA ({delta:+.3f}).")
        for item in result.get("rejected", []):
            lines.append(f"- Rejected {item['model']} ({CONDITION_LABEL.get(item['condition'], item['condition'])}): {item['reason']}")
        lines += ["", "**Caveats**", "- Two-target benchmark; treat the ranking as indicative.",
                  "- Predictions were replayed from earlier GPU runs; scoring was recomputed live."]
    else:
        lines.append(f"Your {result['sequence_length']}-nt sequence {_template_phrase(template)}.")
        priors = result.get("priors") or []
        if priors:
            lines.append(f"Based on our template-sparse benchmark, start with **{priors[0]['model']}** (mean TM-score {priors[0]['mean_tm']:.3f}).")
        lines += ["", "No reference structure is on file, so accuracy cannot be measured for this sequence."]
    return "\n".join(lines)


def _template_phrase(template: dict[str, Any]) -> str:
    cls = template.get("class")
    if cls == "no template":
        return "has no usable template in PDB"
    if cls == "template available":
        return f"already has a near-identical structure in PDB ({template['best_pdb']}, {template['best_identity']:.0%} identity)"
    if cls == "template-sparse" and template.get("best_pdb"):
        return f"is template-sparse (best usable PDB hit {template['best_pdb']} at {template['best_identity']:.0%} identity)"
    return f"has template status: {cls or 'unknown'}"


def _parse_json(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            return {}
        try:
            payload = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
    return payload if isinstance(payload, dict) else {}
