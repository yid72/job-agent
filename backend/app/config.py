from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BASE = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str
    resume_dir: Path = _BASE / "resumes"
    embedding_model: str = "all-MiniLM-L6-v2"
    rerank_model: str = "claude-haiku-4-5"
    max_jobs_to_embed: int = 3000
    companies_file: Path = _BASE / "companies.json"
    job_db_file: Path = _BASE / "jobs.db"
    target_companies_file: Path = _BASE / "app" / "data" / "target_companies.json"
    memory_dir: Path = _BASE / "memory"
    criteria_file: Path = _BASE / "criteria.json"

    # Agent
    agent_model: str = "claude-opus-5-5"
    agent_effort: str = "medium"  # low | medium | high | xhigh | max
    agent_max_iterations: int = 25
    agent_web_tools: bool = True  # Anthropic-hosted web_search / web_fetch


settings = Settings()
