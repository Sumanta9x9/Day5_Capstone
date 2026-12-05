"""Single source of truth for the six case-study hyperparameters and runtime settings.

Every value can be overridden with an env var prefixed ``HRAG_`` (e.g. ``HRAG_MAX_HOPS=1``).
The SRE agent mutates ``max_hops`` at runtime through ``RuntimeState`` (see agents/sre.py),
never by editing these defaults.
"""
from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HRAG_", env_file=".env", extra="ignore")

    # ---- Hyperparameter 1: semantic chunking -------------------------------
    chunk_size_tokens: int = 500
    chunk_overlap_tokens: int = 50
    # ---- Hyperparameter 2: graph traversal radius (SRE throttles 3 -> 1) ---
    max_hops: int = Field(default=2, ge=1, le=3)
    # ---- Hyperparameter 3: subgraph pruning --------------------------------
    top_k_edges: int = 15
    # ---- Hyperparameter 4: hybrid RRF smoothing constant -------------------
    rrf_k: int = 60
    # ---- Hyperparameter 5: temperatures ------------------------------------
    synthesis_temperature: float = 0.0
    extraction_temperature: float = 0.1
    # ---- Hyperparameter 6: semantic cache ----------------------------------
    cache_cosine_threshold: float = 0.94

    # ---- KPI acceptance thresholds (used by eval + Observability agent) ----
    kpi_recall_at_k: float = 0.90
    kpi_faithfulness: float = 0.95
    kpi_multihop_accuracy: float = 0.88
    kpi_p95_latency_ms: float = 2500.0
    kpi_p95_latency_cache_ms: float = 400.0
    kpi_token_reduction: float = 0.40
    kpi_asr_jailbreak: float = 0.02
    kpi_asr_phi: float = 0.0

    # ---- Agentic reasoning: should the LLM choose the typed tools? off | multihop | always (default decided by A/B, see README)
    agentic_mode: str = "off"
    agentic_max_tool_calls: int = 3

    # ---- Models ------------------------------------------------------------
    embedding_model: str = "BAAI/bge-base-en-v1.5"
    llm_model: str = "anthropic/claude-sonnet-5.5"  # OpenRouter id
    llm_fallback_model: str = "anthropic/claude-haiku-5.5"  # SRE fallback routing
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_s: float = 30.0
    # offline = deterministic extractor + templated synthesis; used by tests/load runs
    llm_mode: str = "live"  # live | offline

    # ---- Local stand-ins for Azure services --------------------------------
    blob_dir: Path = ROOT / "data" / "blob"
    synthetic_dir: Path = ROOT / "data" / "synthetic"
    graph_db_path: Path = ROOT / "data" / "graph.db"        # Cosmos DB stand-in
    hnsw_dir: Path = ROOT / "data" / "index"                # Cosmos DiskANN/HNSW stand-in
    telemetry_db_path: Path = ROOT / "data" / "telemetry.db"  # Azure Monitor stand-in
    runbook_path: Path = ROOT / "data" / "runbook.json"
    default_tenant: str = "hospital_alpha"
    # Cosmos-style provisioned throughput for the graph store stand-in; 0 = unlimited (default). When set, reads beyond the
    # budget raise DatastoreThrottled (HTTP-429-like) so the SRE/RCA path can be exercised by real pressure, not injection.
    ru_per_second: float = 0.0

    # ---- Load-test mode: pre-warmed cache + deterministic synthesis stub ---
    load_test_mode: bool = False

    # ---- SRE thresholds ----------------------------------------------------
    sre_p95_breach_ms: float = 2500.0
    sre_error_rate_breach: float = 0.01
    sre_window: int = 50  # rolling telemetry window (queries)


settings = Settings()
