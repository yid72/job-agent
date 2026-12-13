// Typed client for the job-agent FastAPI backend (proxied at /api by Vite).

export type Category = 'ai' | 'fintech' | 'other'
export type JobStatus = 'new' | 'seen' | 'applied' | 'dismissed'

export const JOB_STATUSES: JobStatus[] = ['new', 'seen', 'applied', 'dismissed']

export interface Company {
  name: string
  url: string
  category: Category
}

export interface StoredJob {
  id: string
  company: string
  title: string
  url: string
  location: string | null
  similarity: number | null
  reason: string | null
  status: JobStatus
  found_at: string
}

export interface SearchResponse {
  companies_searched: number
  companies_failed: string[]
  total_jobs_scraped: number
  total_jobs_after_filter: number
  top_k: number
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // non-JSON error body; keep statusText
    }
    throw new Error(`${res.status}: ${detail}`)
  }
  return res.json() as Promise<T>
}

export async function listCompanies(): Promise<Company[]> {
  const data = await request<Record<string, { url: string; category: Category }>>('/companies')
  return Object.entries(data)
    .map(([name, meta]) => ({ name, ...meta }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

export function listJobs(company: string, status?: JobStatus): Promise<StoredJob[]> {
  const params = new URLSearchParams({ company })
  if (status) params.set('status', status)
  return request<StoredJob[]>(`/search/results?${params}`)
}

// rerank=true asks Claude to re-score the top matches, which is billed to the backend's API key.
export function searchCompany(company: string, rerank: boolean, topK = 20): Promise<SearchResponse> {
  const params = new URLSearchParams({ company, rerank: String(rerank), top_k: String(topK) })
  return request<SearchResponse>(`/search?${params}`)
}

export function updateJobStatus(id: string, status: JobStatus): Promise<{ id: string; status: JobStatus }> {
  return request(`/jobs/${encodeURIComponent(id)}/status`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status }),
  })
}