import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import { useAuth } from './lib/auth'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Projects from './pages/Projects'
import ProjectDetail from './pages/ProjectDetail'
import Packages from './pages/Packages'
import PackageDetail from './pages/PackageDetail'
import Spools from './pages/Spools'
import SpoolDetail from './pages/SpoolDetail'
import ShopFloor from './pages/ShopFloor'
import CutList from './pages/CutList'
import Shipments from './pages/Shipments'
import Settings from './pages/Settings'

export default function App() {
  const { user, loading } = useAuth()
  if (loading) return <div className="h-full grid place-items-center text-vellum-mute mono text-xs tracking-widest">LOADING…</div>
  if (!user) return <Routes><Route path="*" element={<Login />} /></Routes>
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="projects" element={<Projects />} />
        <Route path="projects/:id" element={<ProjectDetail />} />
        <Route path="packages" element={<Packages />} />
        <Route path="packages/:id" element={<PackageDetail />} />
        <Route path="spools" element={<Spools />} />
        <Route path="spools/:id" element={<SpoolDetail />} />
        <Route path="shop" element={<ShopFloor />} />
        <Route path="cut-list" element={<CutList />} />
        <Route path="shipments" element={<Shipments />} />
        <Route path="settings/*" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
