// Typed client for the job-agent FastAPI backend (proxied at /api by Vite).

export type Category = 'ai' | 'fintech' | 'other'
export type JobStatus = 'new' | 'seen' | 'applied' | 'dismissed' | 'closed'

export const JOB_STATUSES: JobStatus[] = ['new', 'seen', 'applied', 'dismissed', 'closed']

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
  salary_min: number | null
  salary_max: number | null
  salary_currency: string | null
  workplace: 'Onsite' | 'Hybrid' | 'Remote' | null
  workplace_detail: string | null
  similarity: number | null
  reason: string | null
  status: JobStatus
  found_at: string
}

export interface SearchResponse {
  companies_searched: number
  companies_failed: string[]
  failure_reasons: Record<string, string>
  total_jobs_scraped: number
  total_jobs_after_filter: number
  top_k: number
}

// "$190k–$235k" (USD) or "EUR 90k–120k"
export function formatSalary(job: Pick<StoredJob, 'salary_min' | 'salary_max' | 'salary_currency'>): string | null {
  if (job.salary_min == null) return null
  const k = (n: number) => `${Math.round(n / 1000)}k`
  const prefix = !job.salary_currency || job.salary_currency === 'USD' ? '$' : `${job.salary_currency} `
  const max = job.salary_max ?? job.salary_min
  return max !== job.salary_min ? `${prefix}${k(job.salary_min)}–${k(max)}` : `${prefix}${k(job.salary_min)}`
}

// Which job board the backend reads a company's jobs from (mirrors backend job_scraper._detect_board).
export function describeBoard(url: string): { label: string; supported: boolean } {
  const gh = url.match(/greenhouse\.io\/(?:embed\/job_board\?for=)?([\w-]+)/)
  if (gh) return { label: `Greenhouse · ${gh[1]}`, supported: true }
  const lever = url.match(/jobs\.lever\.co\/([\w-]+)/)
  if (lever) return { label: `Lever · ${lever[1]}`, supported: true }
  if (url.includes('jobs.apple.com')) return { label: 'Apple Jobs', supported: true }
  const host = URL.canParse(url) ? new URL(url).hostname.replace(/^www\./, '') : url
  return { label: host, supported: false }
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
  const data = await request<Record<string, Omit<Company, 'name'>>>('/companies')
  return Object.entries(data)
    .map(([name, meta]) => ({ name, ...meta }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

// {company: host its job links point to}; null when unknown. Looks up each board, so it's slower than listCompanies.
export function getCareersSites(): Promise<Record<string, string | null>> {
  return request<Record<string, string | null>>('/companies/careers-sites')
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

// --- Search criteria ---

export type Workplace = 'Onsite' | 'Hybrid' | 'Remote'
export const WORKPLACES: Workplace[] = ['Onsite', 'Hybrid', 'Remote']

export interface SearchCriteria {
  regions: string[]
  include_unknown_location: boolean
  min_level: 'any' | 'senior' | 'staff' | 'principal'
  include_unleveled: boolean
  workplaces: Workplace[]
  include_unknown_workplace: boolean
  min_salary: number | null
  include_unknown_salary: boolean
  role_keywords: string[]
  exclude_keywords: string[]
}

export interface CriteriaOptions {
  criteria: SearchCriteria
  defaults: SearchCriteria
  regions: { id: string; label: string }[]
  levels: { id: SearchCriteria['min_level']; label: string }[]
}

export function getCriteria(): Promise<CriteriaOptions> {
  return request<CriteriaOptions>('/criteria')
}

export function saveCriteria(criteria: SearchCriteria): Promise<SearchCriteria> {
  return request<SearchCriteria>('/criteria', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(criteria),
  })
}
