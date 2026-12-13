import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import CompaniesPage from './pages/CompaniesPage.tsx'
import CompanyJobsPage from './pages/CompanyJobsPage.tsx'

export default function App() {
  return (
    <div className="layout">
      <nav className="sidebar">
        <div className="brand">Job Agent</div>
        <NavLink to="/companies">Companies</NavLink>
        <NavLink to="/jobs">Matched jobs</NavLink>
      </nav>
      <main className="content">
        <Routes>
          <Route path="/" element={<Navigate to="/companies" replace />} />
          <Route path="/companies" element={<CompaniesPage />} />
          <Route path="/jobs" element={<CompanyJobsPage />} />
          <Route path="/jobs/:company" element={<CompanyJobsPage />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </div>
  )
}
