from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BASE = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str
    resume_dir: Path = _BASE / "resumes"
    embedding_model: str = "all-MiniLM-L6-v2"
    rerank_model: str = "claude-haiku-4-5"
    max_jobs_to_embed: int = 200
    companies_file: Path = _BASE / "companies.json"
    job_db_file: Path = _BASE / "jobs.db"
    target_companies_file: Path = _BASE / "app" / "data" / "target_companies.json"


settings = Settings()
