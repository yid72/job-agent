import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { WORKPLACES, getCriteria, saveCriteria, type CriteriaOptions, type SearchCriteria } from '../api.ts'

export default function CriteriaPage() {
  const [options, setOptions] = useState<CriteriaOptions | null>(null)
  const [form, setForm] = useState<SearchCriteria | null>(null)
  const [roles, setRoles] = useState('')
  const [excludes, setExcludes] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    getCriteria()
      .then((o) => {
        setOptions(o)
        load(o.criteria)
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  function load(c: SearchCriteria) {
    setForm(c)
    setRoles(c.role_keywords.join('\n'))
    setExcludes(c.exclude_keywords.join('\n'))
  }

  function update<K extends keyof SearchCriteria>(key: K, value: SearchCriteria[K]) {
    setForm((f) => (f ? { ...f, [key]: value } : f))
    setNotice(null)
  }

  function toggle<T>(list: T[], item: T, on: boolean): T[] {
    return on ? [...list, item] : list.filter((x) => x !== item)
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!form) return
    setSaving(true)
    setError(null)
    try {
      const lines = (s: string) => s.split('\n').map((l) => l.trim()).filter(Boolean)
      const saved = await saveCriteria({ ...form, role_keywords: lines(roles), exclude_keywords: lines(excludes) })
      load(saved)
      setNotice('Saved. The next search (and new agent conversations) will use these criteria.')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  if (!options || !form) {
    return (
      <section>
        <h1>Search criteria</h1>
        {error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}
      </section>
    )
  }

  return (
    <section>
      <header className="page-header">
        <h1>Search criteria</h1>
      </header>
      <p className="muted criteria-intro">
        Jobs must match all of these to appear in search results. Jobs already saved stay in your list until the next
        search of that company.
      </p>

      <form className="criteria" onSubmit={onSubmit}>
        <Field label="Locations" hint="A job matches if any of its listed locations is in one of these.">
          <div className="checks">
            {options.regions.map((r) => (
              <Check
                key={r.id}
                label={r.label}
                checked={form.regions.includes(r.id)}
                onChange={(on) => update('regions', toggle(form.regions, r.id, on))}
              />
            ))}
          </div>
          <Check
            label="Include jobs with no location listed"
            checked={form.include_unknown_location}
            onChange={(on) => update('include_unknown_location', on)}
            muted
          />
        </Field>

        <Field label="Experience level" hint="Read from the job title (Senior, Staff, Principal…).">
          <select value={form.min_level} onChange={(e) => update('min_level', e.target.value as SearchCriteria['min_level'])}>
            {options.levels.map((l) => (
              <option key={l.id} value={l.id}>
                {l.label}
              </option>
            ))}
          </select>
          <Check
            label='Include titles with no level (e.g. "Software Engineer, API")'
            checked={form.include_unleveled}
            onChange={(on) => update('include_unleveled', on)}
            muted
          />
        </Field>

        <Field label="In office" hint="Read from the posting; many postings don't say.">
          <div className="checks">
            {WORKPLACES.map((w) => (
              <Check
                key={w}
                label={w}
                checked={form.workplaces.includes(w)}
                onChange={(on) => update('workplaces', toggle(form.workplaces, w, on))}
              />
            ))}
          </div>
          <Check
            label="Include jobs whose RTO policy isn't stated"
            checked={form.include_unknown_workplace}
            onChange={(on) => update('include_unknown_workplace', on)}
            muted
          />
        </Field>

        <Field label="Minimum salary" hint="Annual, USD. Compared with the top of the posted range.">
          <input
            type="number"
            min={0}
            step={10000}
            placeholder="No minimum"
            value={form.min_salary ?? ''}
            onChange={(e) => update('min_salary', e.target.value === '' ? null : Number(e.target.value))}
          />
          <Check
            label="Include jobs with no salary listed"
            checked={form.include_unknown_salary}
            onChange={(on) => update('include_unknown_salary', on)}
            muted
          />
        </Field>

        <Field label="Max roles per company" hint="Each search keeps this many of the company's best-ranked roles.">
          <input
            type="number"
            min={1}
            max={200}
            value={form.max_per_company}
            onChange={(e) => update('max_per_company', Math.max(1, Number(e.target.value) || 1))}
          />
        </Field>

        <Field label="Target roles" hint="One per line. The title must contain at least one.">
          <textarea rows={6} value={roles} onChange={(e) => setRoles(e.target.value)} />
        </Field>

        <Field label="Excluded title words" hint="One per line. Titles containing any of these are dropped.">
          <textarea rows={6} value={excludes} onChange={(e) => setExcludes(e.target.value)} />
        </Field>

        {error && <p className="error">{error}</p>}
        {notice && <p className="notice">{notice}</p>}
        <div className="controls">
          <button type="submit" className="primary" disabled={saving}>
            {saving ? 'Saving…' : 'Save'}
          </button>
          <button type="button" onClick={() => load(options.defaults)} disabled={saving}>
            Reset to defaults
          </button>
        </div>
      </form>
    </section>
  )
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <fieldset>
      <legend>{label}</legend>
      {hint && <p className="muted hint">{hint}</p>}
      {children}
    </fieldset>
  )
}

function Check({
  label,
  checked,
  onChange,
  muted,
}: {
  label: string
  checked: boolean
  onChange: (on: boolean) => void
  muted?: boolean
}) {
  return (
    <label className={`checkbox${muted ? ' muted' : ''}`}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  )
}
