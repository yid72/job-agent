import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  JOB_STATUSES,
  formatSalary,
  listCompanies,
  listJobs,
  searchCompany,
  updateJobStatus,
  type Company,
  type JobStatus,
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
              <th className="num">Score</th>
              <th>Role</th>
              <th>Location</th>
              <th>Salary</th>
              <th title="Return-to-office policy">RTO</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((j, i) => (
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
