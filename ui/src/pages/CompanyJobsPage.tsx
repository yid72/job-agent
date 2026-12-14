import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  JOB_STATUSES,
  formatPosted,
  getLastSearch,
  timeAgo,
  formatSalary,
  listCompanies,
  listJobs,
  searchCompany,
  updateJobStatus,
  type Company,
  type JobStatus,
  type LastSearch,
  type StoredJob,
} from '../api.ts'

export default function CompanyJobsPage() {
  const { company } = useParams()
  const navigate = useNavigate()
  const [companies, setCompanies] = useState<Company[]>([])
  const [jobs, setJobs] = useState<StoredJob[]>([])
  const [statusFilter, setStatusFilter] = useState<JobStatus | ''>('')
  const [loading, setLoading] = useState(false)
  const [searching, setSearching] = useState(false)
  const [rerank, setRerank] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [lastSearch, setLastSearch] = useState<LastSearch | null>(null)
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({ key: 'score', dir: 'desc' })

  function sortBy(key: SortKey) {
    // First click: best/newest first; clicking the same column again flips the order.
    setSort((s) => (s.key === key ? { key, dir: s.dir === 'desc' ? 'asc' : 'desc' } : { key, dir: 'desc' }))
  }

  const sortedJobs = sortJobs(jobs, sort.key, sort.dir)
  const [now, setNow] = useState(() => Date.now())

  // Keep "x minutes ago" current while the page is open.
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(id)
  }, [])

  const loadLastSearch = useCallback(async () => {
    if (!company) return
    try {
      setLastSearch(await getLastSearch(company))
    } catch {
      setLastSearch(null) // optional detail; the job list still works
    }
  }, [company])

  useEffect(() => {
    loadLastSearch()
  }, [loadLastSearch])

  useEffect(() => {
    listCompanies()
      .then(setCompanies)
      .catch((e: Error) => setError(e.message))
  }, [])

  const loadJobs = useCallback(async () => {
    if (!company) return
    setLoading(true)
    setError(null)
    try {
      setJobs(await listJobs(company, statusFilter || undefined))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [company, statusFilter])

  useEffect(() => {
    setJobs([])
    setNotice(null)
    loadJobs()
  }, [loadJobs])

  async function runSearch() {
    if (!company) return
    setSearching(true)
    setError(null)
    setNotice(null)
    try {
      const res = await searchCompany(company, rerank)
      if (res.companies_failed.length) {
        const reason = res.failure_reasons[company] ?? res.failure_reasons[company.toLowerCase()]
        setError(`Search failed for ${company}${reason ? `: ${reason}` : '.'}`)
      } else {
        setNotice(`Scraped ${res.total_jobs_scraped} jobs, ${res.total_jobs_after_filter} passed filters.`)
      }
      await loadJobs()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSearching(false)
      setNow(Date.now())
      loadLastSearch()
    }
  }

  async function changeStatus(job: StoredJob, status: JobStatus) {
    try {
      await updateJobStatus(job.id, status)
      setJobs((prev) =>
        statusFilter && status !== statusFilter
          ? prev.filter((j) => j.id !== job.id)
          : prev.map((j) => (j.id === job.id ? { ...j, status } : j)),
      )
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <section>
      <header className="page-header">
        <h1>Matched jobs</h1>
        <div className="controls">
          <select
            value={company ?? ''}
            onChange={(e) => navigate(e.target.value ? `/jobs/${encodeURIComponent(e.target.value)}` : '/jobs')}
          >
            <option value="">Select a company…</option>
            {companies.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as JobStatus | '')}>
            <option value="">All statuses</option>
            {JOB_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <label className="checkbox" title="Claude re-scores the top matches and explains each one. Uses paid API credits.">
            <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} />
            Rank with Claude
          </label>
          <button className="primary" onClick={runSearch} disabled={!company || searching}>
            {searching ? 'Searching…' : 'Run search'}
          </button>
        </div>
      </header>

      {!company && <p className="muted">Pick a company to see its matched jobs.</p>}
      {company && lastSearch?.company === company.toLowerCase() && (
        <p className="muted last-search">
          {lastSearch.searched_at ? (
            <span title={new Date(lastSearch.searched_at).toLocaleString()}>
              Last searched {timeAgo(lastSearch.searched_at, now)}
              {lastSearch.error
                ? ' (failed)'
                : lastSearch.jobs_fetched != null && ` · ${lastSearch.jobs_fetched} postings fetched`}
            </span>
          ) : (
            'Not searched yet. Click “Run search” to fetch current postings.'
          )}
        </p>
      )}
      {notice && <p className="notice">{notice}</p>}
      {error && <p className="error">{error}</p>}
      {loading && <p className="muted">Loading…</p>}
      {company && !loading && !error && jobs.length === 0 && (
        <p className="muted">No matched jobs stored for {company}. Click “Run search” to find some.</p>
      )}

      {jobs.length > 0 && (
        <table>
          <thead>
            <tr>
              <th className="num">#</th>
              <SortHeader label="Score" column="score" sort={sort} onSort={sortBy} className="num" />
              <th>Role</th>
              <th>Location</th>
              <th>Salary</th>
              <th title="Return-to-office policy">RTO</th>
              <SortHeader label="Posted" column="posted" sort={sort} onSort={sortBy} />
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {sortedJobs.map((j, i) => (
              <tr key={j.id} className={j.status === 'dismissed' || j.status === 'closed' ? 'dim' : ''}>
                <td className="num muted">{i + 1}</td>
                <td className="num">{j.similarity != null ? j.similarity.toFixed(2) : '—'}</td>
                <td>
                  <a href={j.url} target="_blank" rel="noreferrer" className="name">
                    {j.title}
                  </a>
                  {j.reason && <div className="reason">{j.reason}</div>}
                </td>
                <td>{j.location ?? '—'}</td>
                <td className="nowrap">{formatSalary(j) ?? <span className="muted">—</span>}</td>
                <td>
                  {j.workplace ? (
                    <span className={`badge workplace-${j.workplace.toLowerCase()}`} title={j.workplace_detail ?? undefined}>
                      {j.workplace}
                    </span>
                  ) : (
                    <span className="muted" title="Not stated in the posting">—</span>
                  )}
                  {j.workplace_detail && /^\d/.test(j.workplace_detail) && (
                    <div className="reason">{j.workplace_detail}</div>
                  )}
                </td>
                <td className="nowrap">
                  <PostedCell date={j.posted_at} />
                </td>
                <td>
                  <select value={j.status} onChange={(e) => changeStatus(j, e.target.value as JobStatus)}>
                    {JOB_STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

function PostedCell({ date }: { date: string | null }) {
  const posted = formatPosted(date)
  if (!posted) return <span className="muted" title="The job board didn't say">—</span>
  return (
    <span title={date ?? undefined}>
      {posted.label}
      <div className="reason">{posted.ago}</div>
    </span>
  )
}

type SortKey = 'score' | 'posted'

// Missing values always sort last, whichever direction.
function sortJobs(jobs: StoredJob[], key: SortKey, dir: 'asc' | 'desc'): StoredJob[] {
  const value = (j: StoredJob) => (key === 'score' ? j.similarity : j.posted_at)
  return [...jobs].sort((a, b) => {
    const va = value(a)
    const vb = value(b)
    if (va == null || vb == null) return va == null ? (vb == null ? 0 : 1) : -1
    const cmp = va < vb ? -1 : va > vb ? 1 : 0
    return dir === 'asc' ? cmp : -cmp
  })
}

function SortHeader({
  label,
  column,
  sort,
  onSort,
  className,
}: {
  label: string
  column: SortKey
  sort: { key: SortKey; dir: 'asc' | 'desc' }
  onSort: (key: SortKey) => void
  className?: string
}) {
  const active = sort.key === column
  return (
    <th className={className} aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
      <button type="button" className={`sort-header${active ? ' active' : ''}`} onClick={() => onSort(column)}>
        {label}
        <span aria-hidden>{active ? (sort.dir === 'desc' ? ' ↓' : ' ↑') : ' ↕'}</span>
      </button>
    </th>
  )
}
