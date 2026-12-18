import { Routes, Route, Navigate } from 'react-router-dom'
import Layout from './components/Layout'
import Overview from './pages/Overview'
import Sources from './pages/Sources'
import Inventory from './pages/Inventory'
import Drills from './pages/Drills'
import DrillDetail from './pages/DrillDetail'
import Reports from './pages/Reports'
import ReportDetail from './pages/ReportDetail'
import AuditLog from './pages/AuditLog'
import Settings from './pages/Settings'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/overview" replace />} />
        <Route path="/overview" element={<Overview />} />
        <Route path="/sources" element={<Sources />} />
        <Route path="/inventory" element={<Inventory />} />
        <Route path="/drills" element={<Drills />} />
        <Route path="/drills/:drillId" element={<DrillDetail />} />
        <Route path="/reports" element={<Reports />} />
        <Route path="/reports/:reportId" element={<ReportDetail />} />
        <Route path="/audit" element={<AuditLog />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/overview" replace />} />
      </Route>
    </Routes>
  )
}
