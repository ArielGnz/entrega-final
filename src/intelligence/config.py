"""Configuración centralizada. TODO valor sensible o variable (modelos, rutas,
endpoints) viene del entorno / .env; nada está escrito a fuego en el código."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM
    openai_api_key: SecretStr = Field(default=SecretStr(""))
    llm_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_key: SecretStr = Field(default=SecretStr(""))

    # Vector store: "pinecone" (si hay PINECONE_API_KEY) o "local" (numpy en disco)
    pinecone_api_key: SecretStr = Field(default=SecretStr(""))
    index_name: str = "intelligence-system-index"
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    vector_store: str = ""  # vacío = auto

    # Persistencia
    checkpoint_db_path: Path = Path("data/state/checkpoints.sqlite")
    sales_db_path: Path = Path("data/state/ventas.sqlite")
    index_dir: Path = Path("data/index")
    docs_dir: Path = Path("data/docs")

    # Redis (opcional)
    redis_url: str = ""
    cache_ttl_seconds: int = 300
    rate_limit_per_minute: int = 30

    # Observabilidad
    phoenix_collector_endpoint: str = ""
    phoenix_project_name: str = "intelligence-system"
    local_trace_dir: Path = Path("traces")

    # Precios por 1M de tokens (solo para ESTIMAR costo en reportes locales)
    price_input_per_1m: float = 0.15
    price_output_per_1m: float = 0.60

    # Límites del grafo
    max_revisions: int = 2
    max_supervisor_steps: int = 10
    retrieval_k: int = 4


    @property
    def use_pinecone(self) -> bool:
        if self.vector_store:
            return self.vector_store.lower() == "pinecone"
        return bool(self.pinecone_api_key.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    return Settings()
