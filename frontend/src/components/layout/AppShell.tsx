import { NavLink, Outlet } from "react-router-dom";
import { Award, BookOpen, BriefcaseBusiness, Building2, CalendarDays, ChartNoAxesCombined, Clock3, LayoutDashboard, LogOut, Menu, Moon, Sun, Users, WalletCards } from "lucide-react";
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
  const recruitmentActive = location.pathname.startsWith("/recruitment");
  const performanceActive = location.pathname.startsWith("/performance");
  const trainingActive = location.pathname.startsWith("/training");
  const reportsActive = location.pathname.startsWith("/reports");
  const hasReportsAccess = session?.user.roles.some((role) => ["HR Administrator", "HR Officer", "Department Manager", "Finance Officer", "Finance Manager", "Payroll Officer", "Authorized Approver", "Executive"].includes(role)) ?? false;
  const hasPerformanceAccess = session?.user.roles.some((role) =>
    ["HR Administrator", "HR Officer", "Department Manager", "Employee", "Authorized Approver"].includes(role),
  ) ?? false;
  const hasTrainingAccess = session?.user.roles.some((role) =>
    ["HR Administrator", "HR Officer", "Department Manager", "Employee"].includes(role),
  ) ?? false;
  const employeeOnly = session?.user.roles.some((role) => role.toLowerCase() === "employee") && !session?.user.roles.some((role) => ["hr administrator", "hr officer", "finance officer", "super administrator"].includes(role.toLowerCase()));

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
          {employeeOnly ? <>
            <NavLink to="/ess" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><LayoutDashboard size={18} /><span>My Dashboard</span></NavLink>
            <NavLink to="/attendance" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><Clock3 size={18} /><span>My Attendance</span></NavLink>
            <NavLink to="/leave" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><CalendarDays size={18} /><span>My Leave</span></NavLink>
            <NavLink to="/ess#payroll" className="nav-link" onClick={() => setMenuOpen(false)}><WalletCards size={18} /><span>My Payroll</span></NavLink>
            {hasPerformanceAccess && <NavLink to="/performance" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><Award size={18} /><span>My Performance</span></NavLink>}
            {hasTrainingAccess && <NavLink to="/training" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><BookOpen size={18} /><span>My Training</span></NavLink>}
          </> : <>
          {(session?.user.roles.some((role) => ["HR Administrator", "HR Officer"].includes(role))) && <NavLink to="/ess" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><LayoutDashboard size={18} /><span>Employee Self-Service</span></NavLink>}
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
          <NavLink
            to="/recruitment"
            className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}
            onClick={() => setMenuOpen(false)}
          >
            <BriefcaseBusiness size={18} />
            <span>Recruitment</span>
          </NavLink>
          {hasPerformanceAccess && <NavLink
            to="/performance"
            className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}
            onClick={() => setMenuOpen(false)}
          >
            <Award size={18} />
            <span>Performance</span>
          </NavLink>}
          {hasTrainingAccess && <NavLink to="/training" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><BookOpen size={18} /><span>Training</span></NavLink>}
          {hasReportsAccess && <NavLink to="/reports" className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`} onClick={() => setMenuOpen(false)}><ChartNoAxesCombined size={18} /><span>Reports &amp; Analytics</span></NavLink>}
          </>}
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
            <strong>{employeesActive ? "Employees" : organizationActive ? "Organization" : attendanceActive ? "Attendance" : leaveActive ? "Leave" : payrollActive ? "Payroll" : recruitmentActive ? "Recruitment" : performanceActive ? "Performance" : trainingActive ? "Training" : reportsActive ? "Reports & Analytics" : "Overview"}</strong>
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
