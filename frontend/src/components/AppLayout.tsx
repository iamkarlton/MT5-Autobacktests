import type { ReactNode } from "react";
import { NavLink, Outlet } from "react-router-dom";

function NavIcon({ children }: { children: ReactNode }) {
  return <span className="nav-icon" aria-hidden>{children}</span>;
}

export default function AppLayout() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="sidebar-logo" aria-hidden>
            <svg viewBox="0 0 32 32" fill="none">
              <rect x="4" y="4" width="11" height="11" rx="3" fill="#9b51e0" />
              <rect x="17" y="4" width="11" height="11" rx="3" fill="#38bdf8" opacity="0.85" />
              <rect x="4" y="17" width="11" height="11" rx="3" fill="#38bdf8" opacity="0.55" />
              <rect x="17" y="17" width="11" height="11" rx="3" fill="#9b51e0" opacity="0.7" />
            </svg>
          </div>
          <div className="sidebar-brand-text">
            <strong>MT5 Autobacktests</strong>
            <span>OHLC → Tick → WFA</span>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Navigation principale">
          <p className="sidebar-nav-label">Pipeline</p>
          <NavLink to="/" end>
            <NavIcon>
              <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
                <path d="M10 4v12M4 10h12" strokeLinecap="round" />
                <circle cx="10" cy="10" r="7" />
              </svg>
            </NavIcon>
            Nouveau test
          </NavLink>
          <NavLink to="/queue">
            <NavIcon>
              <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
                <path d="M3 6h14M3 10h10M3 14h6" strokeLinecap="round" />
              </svg>
            </NavIcon>
            File de tâches
          </NavLink>
          <NavLink to="/runs">
            <NavIcon>
              <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
                <path d="M4 4h5v5H4zM11 4h5v5h-5zM4 11h5v5H4zM11 11h5v5h-5z" />
              </svg>
            </NavIcon>
            Bibliothèque
          </NavLink>
          <p className="sidebar-nav-label">Configuration</p>
          <NavLink to="/ea">
            <NavIcon>
              <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5">
                <path d="M6 4h8l2 3v9a1 1 0 01-1 1H5a1 1 0 01-1-1V7l2-3z" />
                <path d="M8 9h4M8 12h4" strokeLinecap="round" />
              </svg>
            </NavIcon>
            Gestion EA
          </NavLink>
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-footer-card">
            <div className="sidebar-avatar" aria-hidden>
              MT5
            </div>
            <div>
              <strong>MetaTrader 5</strong>
              <span>Optimisation génétique</span>
            </div>
          </div>
        </div>
      </aside>

      <div className="app-main">
        <main className="main">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
