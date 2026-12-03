"""Phase 1 SQLAlchemy models."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ResearchQuery(Base):
    __tablename__ = "research_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    query: Mapped[str] = mapped_column(Text)
    intent: Mapped[str] = mapped_column(String(64))
    response: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class APICache(Base):
    __tablename__ = "api_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), index=True)
    cache_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    response_json: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Experiment(Base):
    __tablename__ = "experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    model_name: Mapped[str] = mapped_column(String(80), index=True)
    model_version: Mapped[str] = mapped_column(String(40))
    execution_mode: Mapped[str] = mapped_column(String(20))
    execution_backend: Mapped[str] = mapped_column(String(30), default="local")
    sequence: Mapped[str] = mapped_column(Text)
    parameters_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(20), index=True, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=0)
    exit_code: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    stdout_text: Mapped[str | None] = mapped_column(Text)
    stderr_text: Mapped[str | None] = mapped_column(Text)
    output_path: Mapped[str | None] = mapped_column(String(500))
    runtime_seconds: Mapped[float | None] = mapped_column(Float)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class Evaluation(Base):
    __tablename__ = "evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experiment_id: Mapped[int] = mapped_column(Integer, index=True)
    model_name: Mapped[str] = mapped_column(String(80), index=True)
    reference_filename: Mapped[str] = mapped_column(String(255))
    reference_checksum: Mapped[str] = mapped_column(String(64), index=True)
    reference_path: Mapped[str] = mapped_column(String(500))
    atom_name: Mapped[str] = mapped_column(String(8), default="P")
    predicted_chain: Mapped[str] = mapped_column(String(8))
    reference_chain: Mapped[str] = mapped_column(String(8))
    matched_atoms: Mapped[int] = mapped_column(Integer)
    predicted_atoms: Mapped[int] = mapped_column(Integer)
    reference_atoms: Mapped[int] = mapped_column(Integer)
    coverage: Mapped[float] = mapped_column(Float)
    sequence_identity: Mapped[float] = mapped_column(Float)
    rmsd: Mapped[float] = mapped_column(Float)
    p_lddt: Mapped[float] = mapped_column(Float)
    gdt_ts: Mapped[float] = mapped_column(Float)
    tm_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class BenchmarkTarget(Base):
    __tablename__ = "benchmark_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    pdb_id: Mapped[str | None] = mapped_column(String(12), index=True)
    chain: Mapped[str] = mapped_column(String(8))
    atom_name: Mapped[str] = mapped_column(String(8), default="P")
    sequence: Mapped[str] = mapped_column(Text)
    template_class: Mapped[str] = mapped_column(String(20), index=True)
    template_cutoff: Mapped[str | None] = mapped_column(String(40))
    template_assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    best_template_pdb_id: Mapped[str | None] = mapped_column(String(12))
    best_template_entity_id: Mapped[str | None] = mapped_column(String(20))
    best_template_identity: Mapped[float | None] = mapped_column(Float)
    best_template_coverage: Mapped[float | None] = mapped_column(Float)
    best_template_release_date: Mapped[str | None] = mapped_column(String(40))
    template_evidence_json: Mapped[str] = mapped_column(Text, default="[]")
    reference_filename: Mapped[str] = mapped_column(String(255))
    reference_checksum: Mapped[str] = mapped_column(String(64), index=True)
    reference_path: Mapped[str] = mapped_column(String(500))
    method: Mapped[str | None] = mapped_column(String(120))
    resolution: Mapped[float | None] = mapped_column(Float)
    release_date: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    target_ids_json: Mapped[str] = mapped_column(Text)
    model_names_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), index=True)
    total_jobs: Mapped[int] = mapped_column(Integer)
    completed_jobs: Mapped[int] = mapped_column(Integer, default=0)
    failed_jobs: Mapped[int] = mapped_column(Integer, default=0)
    mode: Mapped[str] = mapped_column(String(30), default="standard")
    execution_backend: Mapped[str] = mapped_column(String(30), default="local")
    remote_stage: Mapped[str | None] = mapped_column(String(30))
    cutoff: Mapped[str | None] = mapped_column(String(40))
    excluded_targets_json: Mapped[str] = mapped_column(Text, default="[]")
    feature_snapshot_json: Mapped[str] = mapped_column(Text, default="[]")
    agent_trace_json: Mapped[str] = mapped_column(Text, default="[]")
    llm_report_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BenchmarkResult(Base):
    __tablename__ = "benchmark_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    benchmark_run_id: Mapped[int] = mapped_column(Integer, index=True)
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    model_name: Mapped[str] = mapped_column(String(80), index=True)
    experiment_id: Mapped[int | None] = mapped_column(Integer)
    evaluation_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), index=True)
    error_message: Mapped[str | None] = mapped_column(Text)
    model_version: Mapped[str | None] = mapped_column(String(80))
    runtime_seconds: Mapped[float | None] = mapped_column(Float)
    candidate_index: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class RemoteJob(Base):
    """Persistent external-compute job and artifact synchronization ledger."""

    __tablename__ = "remote_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experiment_id: Mapped[int | None] = mapped_column(Integer, index=True)
    benchmark_run_id: Mapped[int | None] = mapped_column(Integer, index=True)
    benchmark_result_id: Mapped[int | None] = mapped_column(Integer, index=True)
    target_id: Mapped[int | None] = mapped_column(Integer, index=True)
    parent_job_id: Mapped[int | None] = mapped_column(Integer, index=True)
    stage: Mapped[str] = mapped_column(String(30), index=True)
    backend: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(30), index=True, default="packaged")
    accelerator: Mapped[str] = mapped_column(String(20), default="none")
    remote_ref: Mapped[str | None] = mapped_column(String(255), index=True)
    package_path: Mapped[str] = mapped_column(String(500))
    output_path: Mapped[str | None] = mapped_column(String(500))
    request_manifest_json: Mapped[str] = mapped_column(Text, default="{}")
    result_manifest_json: Mapped[str] = mapped_column(Text, default="{}")
    logs_text: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=1)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class FeatureArtifact(Base):
    """Externally discovered or user-registered model input with provenance."""

    __tablename__ = "feature_artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    source_name: Mapped[str] = mapped_column(String(120))
    source_url: Mapped[str | None] = mapped_column(String(500))
    database_version: Mapped[str | None] = mapped_column(String(120))
    retrieval_date: Mapped[str] = mapped_column(String(20))
    filename: Mapped[str] = mapped_column(String(255))
    checksum: Mapped[str] = mapped_column(String(64), index=True)
    stored_path: Mapped[str] = mapped_column(String(500))
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class Conversation(Base):
    """A chat thread in the web app, scoped to an anonymous browser client id."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )


class ChatMessage(Base):
    """One turn. Assistant turns keep the full agent event log and results."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(36), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
