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
export function listAllJobs(): Promise<StoredJob[]> {
  return request<StoredJob[]>('/search/results')
}

// --- Agent ---

export type AgentEvent =
  | { type: 'session'; session_id: string }
  | { type: 'text'; text: string }
  | { type: 'tool_call'; id: string; name: string; input: Record<string, unknown>; server?: boolean }
  | { type: 'tool_result'; id: string; is_error: boolean; preview: string }
  | { type: 'error'; message: string }
  | { type: 'done'; session_id: string }

// Runs one agent turn, calling onEvent for each Server-Sent Event the backend streams.
// Each turn is billed to the backend's API key.
export async function streamAgentChat(
  message: string,
  sessionId: string | null,
  onEvent: (e: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/agent/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, session_id: sessionId }),
    signal,
  })
  if (!res.ok || !res.body) throw new Error(`${res.status}: ${res.statusText}`)

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) !== -1) {
      const frame = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      const data = frame
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trimStart())
        .join('\n')
      if (data) onEvent(JSON.parse(data) as AgentEvent)
    }
  }
}

export async function deleteAgentSession(sessionId: string): Promise<void> {
  await fetch(`/api/agent/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
}
