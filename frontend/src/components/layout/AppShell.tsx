import { NavLink, Outlet } from "react-router-dom";
import { Building2, CalendarDays, Clock3, LayoutDashboard, LogOut, Menu, Moon, Sun, Users, WalletCards } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../features/auth/AuthContext";

export function AppShell() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const { session, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const employeesActive = location.pathname.startsWith("/employees");
  const organizationActive = location.pathname.startsWith("/organization");
  const attendanceActive = location.pathname.startsWith("/attendance");
  const leaveActive = location.pathname.startsWith("/leave");
  const payrollActive = location.pathname.startsWith("/payroll");

  async function handleLogout() {
    setLogoutError(null);
    try {
      await logout();
      navigate("/login", { replace: true });
    } catch (error) {
      setLogoutError(error instanceof Error ? error.message : "Could not end the session.");
    }
  }

  return (
    <div className="app-shell" data-theme={darkMode ? "dark" : "light"}>
      <aside className={`sidebar ${menuOpen ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <Building2 size={20} strokeWidth={2.2} />
          </div>
          <span>smart<span className="brand-accent">hr</span></span>
        </div>

        <div className="workspace-label">WORKSPACE</div>
        <nav aria-label="Main navigation">
          <NavLink
            to="/"
            end
            className={({ isActive }) =>
              `nav-link ${isActive ? "nav-link-active" : ""}`
            }
            onClick={() => setMenuOpen(false)}
          >
            <LayoutDashboard size={18} />
            <span>Dashboard</span>
          </NavLink>
          <NavLink
            to="/employees"
            className={({ isActive }) =>
              `nav-link ${isActive ? "nav-link-active" : ""}`
            }
            onClick={() => setMenuOpen(false)}
          >
            <Users size={18} />
            <span>Employees</span>
          </NavLink>
          <NavLink
            to="/organization"
            className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}
            onClick={() => setMenuOpen(false)}
          >
            <Building2 size={18} />
            <span>Organization</span>
          </NavLink>
          <NavLink
            to="/attendance"
            className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}
            onClick={() => setMenuOpen(false)}
          >
            <Clock3 size={18} />
            <span>Attendance</span>
          </NavLink>
          <NavLink
            to="/leave"
            className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}
            onClick={() => setMenuOpen(false)}
          >
            <CalendarDays size={18} />
            <span>Leave</span>
          </NavLink>
          <NavLink
            to="/payroll"
            className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}
            onClick={() => setMenuOpen(false)}
          >
            <WalletCards size={18} />
            <span>Payroll</span>
          </NavLink>
        </nav>

        <div className="sidebar-bottom">
          <div className="rollout-card">
            <span className="rollout-indicator" />
            <div>
              <strong>{session?.organization.name ?? "Organization"}</strong>
              <span>{session?.user.roles.join(", ") ?? "Member"}</span>
            </div>
          </div>
          <div className="profile-summary">
            <div className="avatar avatar-navy" aria-hidden="true">
              {session ? `${session.user.firstName[0] ?? ""}${session.user.lastName[0] ?? ""}` : "HR"}
            </div>
            <div className="profile-copy">
              <strong>{session?.user.firstName} {session?.user.lastName}</strong>
              <span>{session?.user.email}</span>
            </div>
            <button type="button" className="logout-button" aria-label="Sign out" onClick={() => void handleLogout()}>
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <button
            className="icon-button mobile-menu-button"
            type="button"
            aria-label={menuOpen ? "Close navigation" : "Open navigation"}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            <Menu size={20} />
          </button>
          <div className="breadcrumbs">
            <span>{session?.organization.name ?? "Workspace"}</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{employeesActive ? "Employees" : organizationActive ? "Organization" : attendanceActive ? "Attendance" : leaveActive ? "Leave" : payrollActive ? "Payroll" : "Overview"}</strong>
          </div>
          <div className="topbar-right">
            <span className="header-user">{session?.user.email}</span>
            <button
              className="theme-toggle"
              type="button"
              aria-label={`Switch to ${darkMode ? "light" : "dark"} theme`}
              aria-pressed={darkMode}
              onClick={() => setDarkMode((enabled) => !enabled)}
            >
              {darkMode ? <Sun size={16} /> : <Moon size={16} />}
              <span>{darkMode ? "Light" : "Dark"}</span>
            </button>
            <div className="release-badge">
              <span />
              Secure
            </div>
          </div>
        </header>
        {menuOpen && (
          <button
            className="sidebar-scrim"
            type="button"
            aria-label="Close navigation"
            onClick={() => setMenuOpen(false)}
          />
        )}
        <main className="page-content">
          {logoutError && <p className="auth-error" role="alert">{logoutError}</p>}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
