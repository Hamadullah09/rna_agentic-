from types import SimpleNamespace

import pytest

from app.config import Settings
from app.web_api import extract_sequence, plan_route
from evaluation import benchmark_cache as cache
from graph.events import AgentBus, current_bus
from graph.pipeline import ResearchPipeline


class FakePubMed:
    async def search(self, query, limit=3):
        return []


class FakePDB:
    async def search(self, sequence, identity_cutoff=None, limit=None):
        return SimpleNamespace(matches=[])


class OfflineReasoner:
    provider = None

    async def complete(self, *args, **kwargs):
        return None


def _pipeline():
    settings = Settings(gemini_api_key=None, groq_api_key=None, groq_model=None)
    return ResearchPipeline(settings, OfflineReasoner(), FakePDB(), pubmed=FakePubMed())


async def _run(target_id):
    target = cache.get_target(target_id)
    bus = AgentBus()
    token = current_bus.set(bus)
    try:
        state = await _pipeline().run(f"Run the agents on {target_id}", target["sequence"], target)
    finally:
        current_bus.reset(token)
    return state, bus


@pytest.mark.asyncio
async def test_evaluation_requests_msa_rerun_and_verifies_scores():
    state, bus = await _run("9CFN_B")
    feedback = [e for e in bus.events if e["type"] == "message" and e["kind"] == "feedback"]
    assert any("Rerun" in e["title"] for e in feedback)
    result = state["result"]
    assert result["best"]["model"] == "NuFold"
    assert not result["rejected"]
    conditions = {c for row in result["comparison"] for c in ("baseline", "msa") if row.get(c)}
    assert conditions == {"baseline", "msa"}
    # Literature and Features both run before Experiment starts.
    order = [e["agent"] for e in bus.events if e["type"] == "agent" and e["state"] == "done"]
    assert order.index("literature") < order.index("experiment")
    assert order.index("features") < order.index("experiment")


@pytest.mark.asyncio
async def test_evaluation_rejects_artifact_identical_to_reference():
    state, _ = await _run("8HZL_B")
    rejected = state["result"]["rejected"]
    assert [(r["model"], r["condition"]) for r in rejected] == [("RhoFold+", "baseline")]
    assert "identical to the reference" in rejected[0]["reason"]


def test_routing():
    assert plan_route("Run the agents on 9CFN", None)["route"] == "pipeline"
    route = plan_route("Is this template-sparse? GGGAAACUCCCAGGAUUCGAUCC", None)
    assert route["route"] == "pipeline" and route["target"] is None
    assert plan_route("Which model performed best on Target 1?", None)["route"] == "qa"
    assert plan_route("Why did the MSA not help?", {"mode": "benchmark"})["route"] == "followup"
    assert extract_sequence(">x\nGGGAAACUCC\nCAGGAUUCG") == "GGGAAACUCCCAGGAUUCG"
