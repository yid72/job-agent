import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { describeBoard, getCareersSites, listCompanies, type Category, type Company } from '../api.ts'

const CATEGORIES: (Category | 'all')[] = ['all', 'ai', 'fintech', 'other']

export default function CompaniesPage() {
  const [companies, setCompanies] = useState<Company[]>([])
  const [category, setCategory] = useState<Category | 'all'>('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [sites, setSites] = useState<Record<string, string | null> | null>(null)

  useEffect(() => {
    listCompanies()
      .then(setCompanies)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
    getCareersSites()
      .then(setSites)
      .catch(() => setSites({})) // optional detail; the board label still shows
  }, [])

  const visible = category === 'all' ? companies : companies.filter((c) => c.category === category)

  return (
    <section>
      <header className="page-header">
        <h1>Companies</h1>
        <div className="tabs">
          {CATEGORIES.map((c) => (
            <button key={c} className={c === category ? 'active' : ''} onClick={() => setCategory(c)}>
              {c}
            </button>
          ))}
        </div>
      </header>

      {loading && <p className="muted">Loading…</p>}
      {error && <p className="error">{error}</p>}
      {!loading && !error && companies.length === 0 && (
        <p className="muted">
          No companies saved. Seed them with <code>POST /companies/load-defaults</code>.
        </p>
      )}

      {visible.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Category</th>
              <th>Job board</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {visible.map((c) => (
              <tr key={c.name}>
                <td className="name">{c.name}</td>
                <td>
                  <span className={`badge ${c.category}`}>{c.category}</span>
                </td>
                <td>
                  <BoardCell company={c} host={sites ? (sites[c.name] ?? null) : undefined} />
                </td>
                <td>
                  <Link to={`/jobs/${encodeURIComponent(c.name)}`}>Matched jobs →</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

// host: undefined while loading, null when unknown
function BoardCell({ company, host }: { company: Company; host: string | null | undefined }) {
  const { label, supported } = describeBoard(company.url)
  // Greenhouse/Lever-backed companies often show their jobs on their own site.
  const ownSite = host && !/greenhouse\.io$|lever\.co$|ashbyhq\.com$|workable\.com$|myworkdayjobs\.com$/.test(host) ? host : null
  return (
    <>
      <a href={company.url} target="_blank" rel="noreferrer" title={company.url}>
        {ownSite ?? label}
      </a>
      {supported && ownSite && <div className="reason">Jobs read via {label}</div>}
      {supported && host === null && (
        <div className="reason error" title="The board's API returned no jobs, or couldn't be reached.">
          No postings found; this board may have moved
        </div>
      )}
      {!supported && (
        <div className="reason" title="No Greenhouse/Lever/Apple integration, so searches scrape job links from the page HTML.">
          Generic page scrape; finds nothing if jobs load via JavaScript
        </div>
      )}
    </>
  )
}
