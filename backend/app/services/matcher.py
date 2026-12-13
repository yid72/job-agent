import json
import logging
from typing import Sequence

import anthropic
import numpy as np
from sentence_transformers import SentenceTransformer

from app.config import settings
from app.schemas import JobPosting, MatchResult
from app.services.usage_tracker import UsageTracker

logger = logging.getLogger(__name__)

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(settings.embedding_model)
    return _model


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def embed_and_rank(
    resume_text: str,
    jobs: Sequence[JobPosting],
    top_k: int,
) -> list[tuple[JobPosting, float]]:
    model = _get_model()
    jobs = list(jobs)[: settings.max_jobs_to_embed]
    corpus = [f"{j.title}\n{j.location or ''}\n{j.description}" for j in jobs]
    embeddings = model.encode(
        [resume_text] + corpus, convert_to_numpy=True, normalize_embeddings=True
    )
    resume_emb = embeddings[0]
    job_embs = embeddings[1:]
    scored = [(_job, _cosine(resume_emb, emb)) for _job, emb in zip(jobs, job_embs)]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]


async def rerank_with_llm(
    resume_text: str,
    candidates: list[tuple[JobPosting, float]],
    tracker: UsageTracker | None = None,
) -> list[MatchResult]:
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    jobs_payload = [
        {
            "index": i,
            "title": j.title,
            "location": j.location,
            "description": j.description[:1000],
        }
        for i, (j, _) in enumerate(candidates)
    ]
    prompt = (
        "You are a job-matching assistant. Given the resume and a list of job postings, "
        "rank them from best to worst fit and provide a one-sentence reason for each.\n\n"
        f"RESUME:\n{resume_text[:3000]}\n\n"
        f"JOBS (JSON):\n{json.dumps(jobs_payload, indent=2)}\n\n"
        "Respond ONLY with a JSON array ordered best-to-worst: "
        '[{"index": <int>, "reason": "<string>"}, ...]'
    )
    fallback = [MatchResult(job=j, similarity=s) for j, s in candidates]
    try:
        message = await client.messages.create(
            model=settings.rerank_model,
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIError as e:
        logger.warning("LLM rerank failed, falling back to embedding order: %s", e)
        return fallback
    if tracker:
        tracker.record(
            settings.rerank_model,
            message.usage.input_tokens,
            message.usage.output_tokens,
        )
    text = message.content[0].text.strip()
    # Tolerate ```json fenced output.
    text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        rankings: list[dict] = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("LLM rerank returned non-JSON output, falling back to embedding order")
        return fallback
    job_map = {i: (j, s) for i, (j, s) in enumerate(candidates)}
    results = []
    for item in rankings:
        idx = item["index"]
        if idx in job_map:
            job, sim = job_map[idx]
            results.append(MatchResult(job=job, similarity=sim, reason=item.get("reason")))
    return results


async def match_jobs(
    resume_text: str,
    jobs: list[JobPosting],
    top_k: int,
    rerank: bool,
    tracker: UsageTracker | None = None,
) -> list[MatchResult]:
    fetch_k = top_k * 3 if rerank else top_k
    candidates = embed_and_rank(resume_text, jobs, top_k=fetch_k)
    if rerank and candidates:
        reranked = await rerank_with_llm(resume_text, candidates[: top_k * 2], tracker)
        return reranked[:top_k]
    return [MatchResult(job=j, similarity=s) for j, s in candidates[:top_k]]
