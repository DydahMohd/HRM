import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { AppShell } from "./components/layout/AppShell";
import { ProtectedRoute } from "./features/auth/ProtectedRoute";
import { LoginPage } from "./features/auth/LoginPage";
import { ForgotPasswordPage, ResetPasswordPage } from "./features/auth/PasswordResetPages";
import { EmployeesPage } from "./features/employees/EmployeesPage";
import { EmployeeFormPage } from "./features/employees/EmployeeFormPage";
import { EmployeeProfilePage } from "./features/employees/EmployeeProfilePage";
import { OrganizationPage } from "./features/organization/OrganizationPage";
import { ESSPage } from "./features/ess/ESSPage";
import { useAuth } from "./features/auth/AuthContext";

function HomePage() {
  const { session } = useAuth();
  const employeeOnly = session?.user.roles.some((role) => role.toLowerCase() === "employee") && !session?.user.roles.some((role) => ["hr administrator", "hr officer", "finance officer", "super administrator"].includes(role.toLowerCase()));
  return employeeOnly ? <Navigate to="/ess" replace /> : <DashboardPage />;
}

const AttendancePage = lazy(() =>
  import("./features/attendance/AttendancePage").then(({ AttendancePage: page }) => ({ default: page })),
);
const LeavePage = lazy(() =>
  import("./features/leaves/LeavePage").then(({ LeavePage: page }) => ({ default: page })),
);
const PayrollPage = lazy(() =>
  import("./features/payroll/PayrollPage").then(({ PayrollPage: page }) => ({ default: page })),
);
const RecruitmentPage = lazy(() =>
  import("./features/recruitment/RecruitmentPage").then(({ RecruitmentPage: page }) => ({ default: page })),
);
const CareersPage = lazy(() =>
  import("./features/recruitment/CareersPage").then(({ CareersPage: page }) => ({ default: page })),
);
const PublicOfferPage = lazy(() =>
  import("./features/recruitment/PublicOfferPage").then(({ PublicOfferPage: page }) => ({ default: page })),
);
const PerformancePage = lazy(() =>
  import("./features/performance/PerformancePage").then(({ PerformancePage: page }) => ({ default: page })),
);
const TrainingPage = lazy(() => import("./features/training/TrainingPage").then(({ TrainingPage: page }) => ({ default: page })));
const ReportsPage = lazy(() => import("./features/reports/ReportsPage").then(({ ReportsPage: page }) => ({ default: page })));

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/careers/:organizationSlug" element={<Suspense fallback={<div className="employee-state">Loading careers…</div>}><CareersPage /></Suspense>} />
      <Route path="/offer/:token" element={<Suspense fallback={<div className="employee-state">Loading offer…</div>}><PublicOfferPage /></Suspense>} />
      <Route
        element={(
          <ProtectedRoute>
            <AppShell />
          </ProtectedRoute>
        )}
      >
        <Route path="/" element={<HomePage />} />
        <Route path="/ess" element={<ESSPage />} />
        <Route path="/employees" element={<EmployeesPage />} />
        <Route path="/employees/new" element={<EmployeeFormPage />} />
        <Route path="/employees/:id/edit" element={<EmployeeFormPage />} />
        <Route path="/employees/:id" element={<EmployeeProfilePage />} />
        <Route path="/organization" element={<OrganizationPage />} />
        <Route path="/attendance" element={<Suspense fallback={<div className="employee-state">Loading attendance…</div>}><AttendancePage /></Suspense>} />
        <Route path="/leave" element={<Suspense fallback={<div className="employee-state">Loading leave management…</div>}><LeavePage /></Suspense>} />
        <Route path="/payroll" element={<Suspense fallback={<div className="employee-state">Loading payroll…</div>}><PayrollPage /></Suspense>} />
        <Route path="/recruitment" element={<Suspense fallback={<div className="employee-state">Loading recruitment…</div>}><RecruitmentPage /></Suspense>} />
        <Route path="/performance" element={<Suspense fallback={<div className="employee-state">Loading performance…</div>}><PerformancePage /></Suspense>} />
        <Route path="/training" element={<Suspense fallback={<div className="employee-state">Loading training…</div>}><TrainingPage /></Suspense>} />
        <Route path="/reports" element={<Suspense fallback={<div className="employee-state">Loading reports…</div>}><ReportsPage /></Suspense>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
