import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { listCompanies, type Category, type Company } from '../api.ts'

const CATEGORIES: (Category | 'all')[] = ['all', 'ai', 'fintech', 'other']

export default function CompaniesPage() {
  const [companies, setCompanies] = useState<Company[]>([])
  const [category, setCategory] = useState<Category | 'all'>('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listCompanies()
      .then(setCompanies)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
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
                  <a href={c.url} target="_blank" rel="noreferrer">
                    {URL.canParse(c.url) ? new URL(c.url).hostname : c.url}
                  </a>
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
