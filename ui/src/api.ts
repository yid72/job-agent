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
  posted_at: string | null // YYYY-MM-DD from the job board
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
  const ashby = url.match(/jobs\.ashbyhq\.com\/([\w.-]+)/)
  if (ashby) return { label: `Ashby · ${ashby[1]}`, supported: true }
  if (url.includes('jobs.apple.com')) return { label: 'Apple Jobs', supported: true }
  if (url.includes('careers.oracle.com')) return { label: 'Oracle Careers', supported: true }
  if (/jobs\.netflix\.com|explore\.jobs\.netflix\.net/.test(url)) return { label: 'Netflix Careers', supported: true }
  const workable = url.match(/apply\.workable\.com\/([\w-]+)/)
  if (workable) return { label: `Workable · ${workable[1]}`, supported: true }
  const workday = url.match(/([\w-]+)\.wd\d+\.myworkdayjobs\.com/)
  if (workday) return { label: `Workday · ${workday[1]}`, supported: true }
  const host = URL.canParse(url) ? new URL(url).hostname.replace(/^www\./, '') : url
  return { label: host, supported: false }
}

// "Dec 11" (with the year if not this year) and "3 days ago", from a YYYY-MM-DD date.
export function formatPosted(date: string | null): { label: string; ago: string } | null {
  const m = date?.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (!m) return null
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) // local date, no timezone shift
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const days = Math.round((today.getTime() - d.getTime()) / 86_400_000)
  const label = d.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    ...(d.getFullYear() !== today.getFullYear() && { year: 'numeric' }),
  })
  const ago =
    days <= 0 ? 'today'
    : days === 1 ? 'yesterday'
    : days < 14 ? `${days} days ago`
    : days < 60 ? `${Math.round(days / 7)} weeks ago`
    : days < 730 ? `${Math.round(days / 30)} months ago`
    : `${Math.round(days / 365)} years ago`
  return { label, ago }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') detail = body.detail
      // FastAPI validation errors: [{msg: "Value error, ..."}]
      else if (Array.isArray(body.detail))
        detail = body.detail.map((d: { msg?: string }) => (d.msg ?? '').replace(/^Value error, /, '')).join('; ')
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

const JSON_HEADERS = { 'Content-Type': 'application/json' }

export function addCompany(name: string, url: string, category: Category): Promise<unknown> {
  return request(`/companies?category=${category}`, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ name, job_site_url: url }),
  })
}

// Omitted fields stay unchanged. Renaming moves the company's saved jobs to the new name.
export function updateCompany(
  name: string,
  changes: { name?: string; url?: string; category?: Category },
): Promise<Company> {
  return request(`/companies/${encodeURIComponent(name)}`, {
    method: 'PATCH',
    headers: JSON_HEADERS,
    body: JSON.stringify({ name: changes.name, job_site_url: changes.url, category: changes.category }),
  })
}

export function deleteCompany(name: string): Promise<unknown> {
  return request(`/companies/${encodeURIComponent(name)}`, { method: 'DELETE' })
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

export interface LastSearch {
  company: string
  searched_at: string | null // UTC ISO timestamp; null if never searched
  jobs_fetched?: number | null
  error?: string | null
}

export function getLastSearch(company: string): Promise<LastSearch> {
  return request<LastSearch>(`/search/last?${new URLSearchParams({ company })}`)
}

// "just now", "5 minutes ago", "1 hour ago", "2 days ago"
export function timeAgo(iso: string, now = Date.now()): string {
  const secs = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  const units: [string, number][] = [
    ['year', 31_536_000],
    ['month', 2_592_000],
    ['week', 604_800],
    ['day', 86_400],
    ['hour', 3_600],
    ['minute', 60],
  ]
  for (const [unit, size] of units) {
    const n = Math.floor(secs / size)
    if (n >= 1) return `${n} ${unit}${n > 1 ? 's' : ''} ago`
  }
  return 'just now'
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
  max_per_company: number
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
