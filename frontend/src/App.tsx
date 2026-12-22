import { NavLink, Route, Routes } from "react-router-dom";
import { HealthWidget } from "./components/HealthWidget";
import { OverviewPage } from "./pages/OverviewPage";
import { NewDeploymentPage } from "./pages/NewDeploymentPage";
import { DeploymentDetailPage } from "./pages/DeploymentDetailPage";
import { FirewallManagerPage } from "./pages/FirewallManagerPage";
import { HistoryPage } from "./pages/HistoryPage";

export default function App() {
  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <h1>Cloud Deployment Automation</h1>
          <p>Local-only prototype &middot; No login</p>
        </div>

        <nav className="nav" aria-label="Main navigation">
          <NavLink to="/" end>
            Overview
          </NavLink>
          <NavLink to="/deployments/new">New Deployment</NavLink>
          <NavLink to="/firewall">Firewall Manager</NavLink>
          <NavLink to="/history">History</NavLink>
        </nav>

        <div className="sidebar-footer">
          <HealthWidget />
        </div>
      </aside>

      <main className="main">
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/deployments/new" element={<NewDeploymentPage />} />
          <Route path="/deployments/:id" element={<DeploymentDetailPage />} />
          <Route path="/firewall" element={<FirewallManagerPage />} />
          <Route path="/history" element={<HistoryPage />} />
        </Routes>
      </main>
    </div>
  );
}
