import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  addCompany,
  deleteCompany,
  describeBoard,
  getCareersSites,
  listCompanies,
  updateCompany,
  type Category,
  type Company,
} from '../api.ts'

const CATEGORY_LIST: Category[] = ['ai', 'fintech', 'other']
const CATEGORIES: (Category | 'all')[] = ['all', ...CATEGORY_LIST]

interface Draft {
  name: string
  url: string
  category: Category
}

const EMPTY_DRAFT: Draft = { name: '', url: '', category: 'ai' }

export default function CompaniesPage() {
  const [companies, setCompanies] = useState<Company[]>([])
  const [category, setCategory] = useState<Category | 'all'>('all')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [sites, setSites] = useState<Record<string, string | null> | null>(null)
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<string | null>(null) // name of the row being edited

  const refresh = useCallback(async (withSites = true) => {
    try {
      setCompanies(await listCompanies())
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
    if (withSites) {
      getCareersSites()
        .then(setSites)
        .catch(() => setSites({})) // optional detail; the board label still shows
    }
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  const q = query.trim().toLowerCase()
  const visible = companies.filter(
    (c) => (category === 'all' || c.category === category) && (!q || c.name.includes(q)),
  )

  async function onAdd(d: Draft) {
    await addCompany(d.name, d.url, d.category)
    setAdding(false)
    setNotice(`Added ${d.name}. Open Matched jobs and click “Run search” to fetch its postings.`)
    await refresh()
  }

  async function onSave(original: Company, d: Draft) {
    const changes = {
      name: d.name.trim().toLowerCase() !== original.name ? d.name : undefined,
      url: d.url.trim() !== original.url ? d.url : undefined,
      category: d.category !== original.category ? d.category : undefined,
    }
    if (changes.name || changes.url || changes.category) {
      await updateCompany(original.name, changes)
      setNotice(`Saved ${d.name}.`)
    }
    setEditing(null)
    await refresh(Boolean(changes.name || changes.url))
  }

  async function onDelete(c: Company) {
    if (!window.confirm(`Remove ${c.name} from your companies? Its saved jobs stay in the database.`)) return
    setError(null)
    try {
      await deleteCompany(c.name)
      setNotice(`Removed ${c.name}.`)
      setCompanies((prev) => prev.filter((x) => x.name !== c.name))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <section>
      <header className="page-header">
        <h1>Companies</h1>
        <div className="controls">
          <button
            className="primary"
            onClick={() => {
              setAdding(true)
              setEditing(null)
              setNotice(null)
            }}
            disabled={adding}
          >
            Add company
          </button>
        </div>
      </header>

      {adding && (
        <CompanyForm
          title="Add a company"
          initial={EMPTY_DRAFT}
          submitLabel="Add"
          onSubmit={onAdd}
          onCancel={() => setAdding(false)}
        />
      )}

      {notice && <p className="notice">{notice}</p>}
      {error && <p className="error">{error}</p>}
      {loading && <p className="muted">Loading…</p>}
      {!loading && !error && companies.length === 0 && (
        <p className="muted">No companies saved. Click “Add company” to add one.</p>
      )}
      {/* Keep the table (and its name filter) visible even when nothing matches. */}
      {companies.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>
                Name
                <input
                  type="search"
                  className="column-filter"
                  placeholder="Filter…"
                  aria-label="Filter companies by name"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </th>
              <th>
                Category
                <select
                  className="column-filter"
                  aria-label="Filter companies by category"
                  value={category}
                  onChange={(e) => setCategory(e.target.value as Category | 'all')}
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c === 'all' ? 'All' : c}
                    </option>
                  ))}
                </select>
              </th>
              <th>Job board</th>
              <th />
              <th />
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  No companies match{q ? ` “${query.trim()}”` : ''}
                  {category !== 'all' ? ` in ${category}` : ''}.
                </td>
              </tr>
            )}
            {visible.map((c) =>
              editing === c.name ? (
                <tr key={c.name}>
                  <td colSpan={5}>
                    <CompanyForm
                      title={`Edit ${c.name}`}
                      initial={{ name: c.name, url: c.url, category: c.category }}
                      submitLabel="Save"
                      onSubmit={(d) => onSave(c, d)}
                      onCancel={() => setEditing(null)}
                      renameHint
                    />
                  </td>
                </tr>
              ) : (
                <tr key={c.name}>
                  <td className="name">{c.name}</td>
                  <td>
                    <span className={`badge ${c.category}`}>{c.category}</span>
                  </td>
                  <td>
                    <BoardCell company={c} host={sites ? sites[c.name] : undefined} />
                  </td>
                  <td>
                    <Link to={`/jobs/${encodeURIComponent(c.name)}`}>Matched jobs →</Link>
                  </td>
                  <td className="row-actions">
                    <button
                      type="button"
                      onClick={() => {
                        setEditing(c.name)
                        setAdding(false)
                        setNotice(null)
                      }}
                    >
                      Edit
                    </button>
                    <button type="button" className="danger" onClick={() => onDelete(c)}>
                      Delete
                    </button>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      )}
    </section>
  )
}

function CompanyForm({
  title,
  initial,
  submitLabel,
  onSubmit,
  onCancel,
  renameHint,
}: {
  title: string
  initial: Draft
  submitLabel: string
  onSubmit: (d: Draft) => Promise<void>
  onCancel: () => void
  renameHint?: boolean
}) {
  const [draft, setDraft] = useState<Draft>(initial)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const board = draft.url.trim() ? describeBoard(draft.url.trim()) : null

  async function submit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await onSubmit({ ...draft, name: draft.name.trim(), url: draft.url.trim() })
    } catch (err) {
      setError((err as Error).message)
      setSaving(false)
    }
  }

  return (
    <form className="company-form" onSubmit={submit}>
      <h2>{title}</h2>
      <div className="company-form-fields">
        <label>
          Name
          <input
            required
            autoFocus
            value={draft.name}
            onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            placeholder="e.g. Acme AI"
          />
        </label>
        <label className="grow">
          Job site URL
          <input
            required
            type="url"
            value={draft.url}
            onChange={(e) => setDraft({ ...draft, url: e.target.value })}
            placeholder="https://jobs.ashbyhq.com/acme"
          />
        </label>
        <label>
          Category
          <select value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value as Category })}>
            {CATEGORY_LIST.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="muted hint">
        {board
          ? board.supported
            ? `Recognized as ${board.label}; searches read its job API.`
            : 'Not a supported job board; searches will try to scrape job links from the page, which often finds nothing.'
          : 'Supported: Greenhouse, Lever, Ashby, Workable and Workday board URLs, plus Apple, Oracle and Netflix.'}
        {renameHint && ' Renaming keeps the company’s saved jobs.'}
      </p>
      {error && <p className="error">{error}</p>}
      <div className="controls">
        <button type="submit" className="primary" disabled={saving}>
          {saving ? 'Saving…' : submitLabel}
        </button>
        <button type="button" onClick={onCancel} disabled={saving}>
          Cancel
        </button>
      </div>
    </form>
  )
}

// host: undefined while loading or not looked up yet, null when unknown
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
