from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "NCERT Lesson Planning Platform"
    debug: bool = True
    jwt_secret: str = "change-me-in-production-dev-secret-key-32bytes"
    jwt_expire_minutes: int = 1440

    database_url: str = "postgresql+asyncpg://ncert:ncert_dev_pass@localhost:5432/ncert_platform"
    database_url_sync: str = "postgresql+psycopg://ncert:ncert_dev_pass@localhost:5432/ncert_platform"

    redis_url: str = "redis://localhost:6379/0"

    minio_endpoint: str = "http://localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "ncert-assets"

    ollama_base_url: str = "http://localhost:11434"
    ollama_embed_model: str = "bge-m3"
    ollama_small_model: str = "qwen2.5:7b"

    cloud_llm_provider: str = "gemini"
    cloud_llm_api_key: str = ""
    cloud_llm_model: str = "gemini-2.5-flash"

    # ChromaDB & Microservice URLs
    chroma_host: str = "localhost"
    chroma_port: int = 8006
    chroma_persist_dir: Path = Path("data/chroma")
    chroma_collection: str = "ncert_elements"

    ingestion_service_url: str = "http://127.0.0.1:8001"
    rag_service_url: str = "http://127.0.0.1:8002"
    knowledge_service_url: str = "http://127.0.0.1:8003"
    pedagogy_service_url: str = "http://127.0.0.1:8004"
    planning_service_url: str = "http://127.0.0.1:8005"

    local_ncert_dir: Path = Path("NCERT")


@lru_cache
def get_settings() -> Settings:
    return Settings()
