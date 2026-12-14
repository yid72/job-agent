import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import AgentPage from './pages/AgentPage.tsx'
import CompaniesPage from './pages/CompaniesPage.tsx'
import CompanyJobsPage from './pages/CompanyJobsPage.tsx'
import CriteriaPage from './pages/CriteriaPage.tsx'

export default function App() {
  return (
    <div className="layout">
      <nav className="sidebar">
        <div className="brand">Tech Job Agent</div>
        <NavLink to="/companies">Companies</NavLink>
        <NavLink to="/jobs">Matched jobs</NavLink>
        <NavLink to="/criteria">Search criteria</NavLink>
        <NavLink to="/agent">Agent</NavLink>
      </nav>
      <main className="content">
        <Routes>
          <Route path="/" element={<Navigate to="/companies" replace />} />
          <Route path="/companies" element={<CompaniesPage />} />
          <Route path="/jobs" element={<CompanyJobsPage />} />
          <Route path="/jobs/:company" element={<CompanyJobsPage />} />
          <Route path="/criteria" element={<CriteriaPage />} />
          <Route path="/agent" element={<AgentPage />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </div>
  )
}
