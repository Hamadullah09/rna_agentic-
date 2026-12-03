"""FastAPI entry point for RNA-Agent."""

import json
from contextlib import asynccontextmanager
from pathlib import Path

# The project currently runs on Python 3.14.  Its AnyIO worker bridge can
# deadlock around this SQLite/SQLAlchemy stack, so bounded service calls stay
# on the request task.  Long-running model workflows have their own async
# lifecycle and are not moved into this compatibility path.
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.dependencies import (
    get_experiment_service,
    get_evaluation_service,
    get_benchmark_service,
    get_pdb_agent,
    get_workflow,
    get_dataset_service,
    get_feature_agent,
    get_remote_execution_service,
    get_remote_benchmark_service,
)
from app.logging_config import configure_logging
from app.schemas import (
    ChatResponse,
    ExperimentCreateRequest,
    ExperimentModelResponse,
    ExperimentResponse,
    EvaluationResponse,
    LeaderboardEntry,
    BenchmarkImportRequest,
    AgenticBenchmarkRunRequest,
    BenchmarkRunRequest,
    BenchmarkRunResponse,
    BenchmarkTargetResponse,
    DatasetBenchmarkConversionRequest,
    HealthResponse,
    PDBMetadataResponse,
    PDBSearchRequest,
    PDBSearchResponse,
    StanfordDatasetImportResponse,
    TemplateClassificationRequest,
    FeatureArtifactResponse,
    UserQuery,
    RemoteAgenticBenchmarkRunRequest,
    RemoteBackendCapability,
    RemoteJobResponse,
)
from database.session import init_db
from graph.workflow import ResearchWorkflow
from agents.pdb_agent import PDBAgent
from tools.http import ExternalToolError
from tools.rcsb import RNASequenceError
from experiments.service import ExperimentConflictError, ExperimentService
from experiments.registry import ModelUnavailableError
from evaluation.service import EvaluationService
from evaluation.metrics import EvaluationError
from evaluation.structure import StructureParseError
from benchmarks.service import BenchmarkService
from dataset_pipeline.stanford import DatasetImportError, StanfordDatasetService
from agents.feature_agent import FeatureAgent
from experiments.remote.service import RemoteExecutionService
from benchmarks.remote_service import RemoteBenchmarkService
from app.web_api import router as web_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    settings.create_storage_directories()
    init_db()
    yield


app = FastAPI(
    title="RNA-Agent API",
    description="Multi-agent research assistant for RNA 3D structure prediction",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(web_router)


_CACHED_EVALUATION_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "cache" / "rna3db_demo.json"
)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(status="ok", phase=5, llm_configured=settings.llm_configured)


@app.get("/cached-evaluations")
async def cached_evaluations() -> dict:
    """Return the offline RNA3DB evaluation bundle used by the demo view.

    The bundle is deliberately a read-only, checked-in cache: opening the
    Evaluation page never submits a model job or calls Kaggle.
    """
    if not _CACHED_EVALUATION_PATH.is_file():
        return {
            "schema_version": "rna3db-cached-evaluation-v1",
            "demo_mode": True,
            "live_inference": False,
            "targets": [],
            "models": [],
            "records": [],
            "sources": [],
        }
    try:
        return json.loads(_CACHED_EVALUATION_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Cached evaluation bundle is invalid: {exc}"
        ) from exc


@app.post("/chat", response_model=ChatResponse)
async def chat(
    query: UserQuery, workflow: ResearchWorkflow = Depends(get_workflow)
) -> ChatResponse:
    return await workflow.run(query)


@app.post("/pdb/search", response_model=PDBSearchResponse)
async def search_pdb(
    request: PDBSearchRequest, agent: PDBAgent = Depends(get_pdb_agent)
) -> PDBSearchResponse:
    try:
        return await agent.search(
            request.sequence,
            identity_cutoff=request.identity_cutoff,
            limit=request.limit,
        )
    except RNASequenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ExternalToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@app.get("/pdb/{pdb_id}", response_model=PDBMetadataResponse)
async def pdb_metadata(
    pdb_id: str, agent: PDBAgent = Depends(get_pdb_agent)
) -> PDBMetadataResponse:
    try:
        metadata = await agent.client.get_entry_metadata(pdb_id)
        return PDBMetadataResponse(**metadata.model_dump(), url=metadata.url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ExternalToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@app.get("/experiments/models", response_model=list[ExperimentModelResponse])
async def experiment_models(
    service: ExperimentService = Depends(get_experiment_service),
) -> list[ExperimentModelResponse]:
    return service.models()


@app.post(
    "/experiments",
    response_model=ExperimentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_experiment_endpoint(
    request: ExperimentCreateRequest,
    service: ExperimentService = Depends(get_experiment_service),
) -> ExperimentResponse:
    try:
        return await service.create_and_run(request)
    except ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except (RNASequenceError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.get("/experiments", response_model=list[ExperimentResponse])
async def list_experiments_endpoint(
    service: ExperimentService = Depends(get_experiment_service),
) -> list[ExperimentResponse]:
    return service.list()


@app.get("/experiments/{experiment_id}", response_model=ExperimentResponse)
async def get_experiment_endpoint(
    experiment_id: int,
    service: ExperimentService = Depends(get_experiment_service),
) -> ExperimentResponse:
    try:
        return service.get(experiment_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.post("/experiments/{experiment_id}/retry", response_model=ExperimentResponse)
async def retry_experiment_endpoint(
    experiment_id: int,
    service: ExperimentService = Depends(get_experiment_service),
) -> ExperimentResponse:
    try:
        return await service.retry(experiment_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ExperimentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@app.get("/experiments/{experiment_id}/structure", response_class=FileResponse)
async def experiment_structure(
    experiment_id: int,
    service: ExperimentService = Depends(get_experiment_service),
) -> FileResponse:
    try:
        path = service.artifact(experiment_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return FileResponse(
        path,
        media_type="chemical/x-pdb",
        filename=f"rna-agent-experiment-{experiment_id}.pdb",
    )


@app.post(
    "/evaluations",
    response_model=EvaluationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_evaluation_endpoint(
    experiment_id: int = Form(...),
    reference_chain: str | None = Form(default=None),
    atom_name: str = Form(default="P"),
    file: UploadFile = File(...),
    service: EvaluationService = Depends(get_evaluation_service),
) -> EvaluationResponse:
    filename = file.filename or "reference.pdb"
    max_bytes = service.settings.evaluation_max_upload_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    await file.close()
    try:
        return service.evaluate(
            experiment_id, filename, content, reference_chain or None, atom_name
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (ValueError, StructureParseError, EvaluationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.get("/evaluations", response_model=list[EvaluationResponse])
async def list_evaluations_endpoint(
    service: EvaluationService = Depends(get_evaluation_service),
) -> list[EvaluationResponse]:
    return service.list()


@app.get("/evaluations/leaderboard", response_model=list[LeaderboardEntry])
async def evaluation_leaderboard(
    service: EvaluationService = Depends(get_evaluation_service),
) -> list[LeaderboardEntry]:
    return service.leaderboard()


@app.get("/evaluations/{evaluation_id}", response_model=EvaluationResponse)
async def get_evaluation_endpoint(
    evaluation_id: int,
    service: EvaluationService = Depends(get_evaluation_service),
) -> EvaluationResponse:
    try:
        return service.get(evaluation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.get("/evaluations/{evaluation_id}/reference", response_class=FileResponse)
async def evaluation_reference(
    evaluation_id: int,
    service: EvaluationService = Depends(get_evaluation_service),
) -> FileResponse:
    try:
        path = service.reference_artifact(evaluation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return FileResponse(path, media_type="chemical/x-pdb", filename=path.name)


@app.get("/evaluations/{evaluation_id}/report")
async def evaluation_report(
    evaluation_id: int,
    service: EvaluationService = Depends(get_evaluation_service),
) -> Response:
    try:
        report = service.report(evaluation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return Response(
        report,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="evaluation-{evaluation_id}.md"'},
    )


@app.post("/benchmarks/targets", response_model=BenchmarkTargetResponse, status_code=201)
async def create_benchmark_target(
    name: str = Form(...),
    chain: str | None = Form(default=None),
    atom_name: str = Form(default="P"),
    template_class: str = Form(default="unknown"),
    pdb_id: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    file: UploadFile = File(...),
    service: BenchmarkService = Depends(get_benchmark_service),
) -> BenchmarkTargetResponse:
    max_bytes = service.settings.evaluation_max_upload_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    await file.close()
    try:
        return service.create_target(
            name=name, filename=file.filename or "reference.pdb", content=content,
            chain=chain or None, atom_name=atom_name,
            template_class=template_class, pdb_id=pdb_id, notes=notes,
        )
    except (ValueError, StructureParseError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.post("/benchmarks/import-rcsb", response_model=BenchmarkTargetResponse, status_code=201)
async def import_benchmark_target(
    request: BenchmarkImportRequest,
    service: BenchmarkService = Depends(get_benchmark_service),
) -> BenchmarkTargetResponse:
    try:
        return await service.import_rcsb(**request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ExternalToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@app.get("/benchmarks/targets", response_model=list[BenchmarkTargetResponse])
async def list_benchmark_targets(
    service: BenchmarkService = Depends(get_benchmark_service),
) -> list[BenchmarkTargetResponse]:
    return service.list_targets()


@app.post("/benchmarks/templates/classify", response_model=list[BenchmarkTargetResponse])
async def classify_benchmark_templates(
    request: TemplateClassificationRequest,
    service: BenchmarkService = Depends(get_benchmark_service),
) -> list[BenchmarkTargetResponse]:
    try:
        return await service.classify_templates(request)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ExternalToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@app.get("/benchmarks/targets/{target_id}/reference", response_class=FileResponse)
async def benchmark_reference(
    target_id: int, service: BenchmarkService = Depends(get_benchmark_service)
) -> FileResponse:
    try:
        path = service.reference(target_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return FileResponse(path, media_type="chemical/x-pdb", filename=path.name)


@app.post("/benchmarks/runs", response_model=BenchmarkRunResponse, status_code=201)
async def run_benchmark(
    request: BenchmarkRunRequest,
    service: BenchmarkService = Depends(get_benchmark_service),
) -> BenchmarkRunResponse:
    try:
        return await service.run(request)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.post("/benchmarks/agentic-runs", response_model=BenchmarkRunResponse, status_code=201)
async def run_agentic_benchmark(
    request: AgenticBenchmarkRunRequest,
    service: BenchmarkService = Depends(get_benchmark_service),
) -> BenchmarkRunResponse:
    try:
        return await service.run_agentic(request)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except (ValueError, ExternalToolError) as exc:
        status_code = 503 if isinstance(exc, ExternalToolError) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from None


@app.get("/remote/backends", response_model=list[RemoteBackendCapability])
async def remote_backends(
    service: RemoteExecutionService = Depends(get_remote_execution_service),
) -> list[RemoteBackendCapability]:
    return service.capabilities()


@app.get("/remote/jobs", response_model=list[RemoteJobResponse])
async def remote_jobs(
    benchmark_run_id: int | None = None,
    experiment_id: int | None = None,
    service: RemoteExecutionService = Depends(get_remote_execution_service),
) -> list[RemoteJobResponse]:
    return service.list(
        benchmark_run_id=benchmark_run_id, experiment_id=experiment_id
    )


@app.post("/remote/jobs/{job_id}/sync", response_model=RemoteJobResponse)
async def sync_remote_job(
    job_id: int,
    service: RemoteExecutionService = Depends(get_remote_execution_service),
) -> RemoteJobResponse:
    try:
        return await service.sync(job_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.post(
    "/benchmarks/remote-agentic-runs",
    response_model=BenchmarkRunResponse,
    status_code=201,
)
async def submit_remote_agentic_benchmark(
    request: RemoteAgenticBenchmarkRunRequest,
    service: RemoteBenchmarkService = Depends(get_remote_benchmark_service),
) -> BenchmarkRunResponse:
    try:
        return await service.submit(request)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (ValueError, RuntimeError, ExternalToolError) as exc:
        status_code = 503 if isinstance(exc, (RuntimeError, ExternalToolError)) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from None


@app.post("/benchmarks/remote-agentic-runs/{run_id}/sync", response_model=BenchmarkRunResponse)
async def sync_remote_agentic_benchmark(
    run_id: int,
    service: RemoteBenchmarkService = Depends(get_remote_benchmark_service),
) -> BenchmarkRunResponse:
    try:
        return await service.sync(run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.post("/features", response_model=FeatureArtifactResponse, status_code=201)
async def register_feature_artifact(
    target_id: int = Form(...),
    kind: str = Form(...),
    source_name: str = Form(...),
    source_url: str | None = Form(default=None),
    database_version: str | None = Form(default=None),
    retrieval_date: str = Form(...),
    metadata_json: str = Form(default="{}"),
    file: UploadFile = File(...),
    agent: FeatureAgent = Depends(get_feature_agent),
) -> FeatureArtifactResponse:
    limit = agent.settings.dataset_max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    await file.close()
    try:
        import json
        metadata = json.loads(metadata_json)
        if not isinstance(metadata, dict):
            raise ValueError("metadata_json must contain a JSON object.")
        return agent.register(
            target_id=target_id, kind=kind, source_name=source_name,
            source_url=source_url, database_version=database_version,
            retrieval_date=retrieval_date, filename=file.filename or "feature.txt",
            content=content, metadata=metadata,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.get("/features", response_model=list[FeatureArtifactResponse])
async def list_feature_artifacts(
    target_id: int | None = None,
    agent: FeatureAgent = Depends(get_feature_agent),
) -> list[FeatureArtifactResponse]:
    try:
        return agent.list(target_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.get("/benchmarks/runs", response_model=list[BenchmarkRunResponse])
async def list_benchmark_runs(
    service: BenchmarkService = Depends(get_benchmark_service),
) -> list[BenchmarkRunResponse]:
    return service.list_runs()


@app.get("/benchmarks/runs/{run_id}", response_model=BenchmarkRunResponse)
async def get_benchmark_run(
    run_id: int, service: BenchmarkService = Depends(get_benchmark_service)
) -> BenchmarkRunResponse:
    try:
        return service.get_run(run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.get("/benchmarks/runs/{run_id}/report")
async def benchmark_report(
    run_id: int, service: BenchmarkService = Depends(get_benchmark_service)
) -> Response:
    try:
        report = service.report(run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return Response(report, media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="benchmark-{run_id}.md"'})


@app.get("/benchmarks/runs/{run_id}/csv")
async def benchmark_csv(
    run_id: int, service: BenchmarkService = Depends(get_benchmark_service)
) -> Response:
    try:
        content = service.csv_report(run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="benchmark-{run_id}.csv"'})


@app.post("/datasets/stanford/import", response_model=StanfordDatasetImportResponse, status_code=201)
async def import_stanford_dataset(
    name: str = Form(...),
    competition: str = Form(default="CASP15"),
    split: str = Form(default="validation"),
    cutoff: str | None = Form(default=None),
    sequences_file: UploadFile = File(...),
    labels_file: UploadFile | None = File(default=None),
    training_file: UploadFile | None = File(default=None),
    service: StanfordDatasetService = Depends(get_dataset_service),
) -> StanfordDatasetImportResponse:
    limit = service.settings.dataset_max_upload_mb * 1024 * 1024

    async def read_csv(upload: UploadFile | None) -> bytes | None:
        if upload is None:
            return None
        if not (upload.filename or "").lower().endswith(".csv"):
            raise HTTPException(status_code=415, detail="Stanford dataset inputs must be CSV files.")
        content = await upload.read(limit + 1)
        await upload.close()
        if len(content) > limit:
            raise HTTPException(status_code=413, detail="Dataset CSV exceeds the configured upload limit.")
        return content

    sequences = await read_csv(sequences_file)
    labels = await read_csv(labels_file)
    training = await read_csv(training_file)
    try:
        return service.import_dataset(
            name=name, competition=competition, split=split,
            benchmark_sequences=sequences or b"", labels=labels,
            training_sequences=training, cutoff=cutoff,
        )
    except DatasetImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.get("/datasets/stanford", response_model=list[StanfordDatasetImportResponse])
async def list_stanford_datasets(
    service: StanfordDatasetService = Depends(get_dataset_service),
) -> list[StanfordDatasetImportResponse]:
    return service.list_imports()


@app.get("/datasets/stanford/{import_id}/manifest", response_class=FileResponse)
async def stanford_dataset_manifest(
    import_id: str, service: StanfordDatasetService = Depends(get_dataset_service),
) -> FileResponse:
    try:
        path = service.manifest(import_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return FileResponse(path, media_type="application/json", filename=path.name)


@app.post(
    "/datasets/stanford/{import_id}/benchmarks",
    response_model=list[BenchmarkTargetResponse], status_code=201,
)
async def convert_stanford_dataset_to_benchmarks(
    import_id: str,
    request: DatasetBenchmarkConversionRequest,
    dataset_service: StanfordDatasetService = Depends(get_dataset_service),
    benchmark_service: BenchmarkService = Depends(get_benchmark_service),
) -> list[BenchmarkTargetResponse]:
    try:
        payloads = dataset_service.benchmark_payloads(import_id, request.target_ids)
        return [
            benchmark_service.create_target(
                **payload, template_class=request.template_class
            )
            for payload in payloads
        ]
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (DatasetImportError, ValueError, StructureParseError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


# The web app is plain static files served by this same process, so one
# container (Cloud Run) serves the UI, the API, and the agent event stream.
_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
if _WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=_WEB_DIR, html=True), name="web")
