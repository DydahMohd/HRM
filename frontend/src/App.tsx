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

const AttendancePage = lazy(() =>
  import("./features/attendance/AttendancePage").then(({ AttendancePage: page }) => ({ default: page })),
);
const LeavePage = lazy(() =>
  import("./features/leaves/LeavePage").then(({ LeavePage: page }) => ({ default: page })),
);
const PayrollPage = lazy(() =>
  import("./features/payroll/PayrollPage").then(({ PayrollPage: page }) => ({ default: page })),
);

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route
        element={(
          <ProtectedRoute>
            <AppShell />
          </ProtectedRoute>
        )}
      >
        <Route path="/" element={<DashboardPage />} />
        <Route path="/employees" element={<EmployeesPage />} />
        <Route path="/employees/new" element={<EmployeeFormPage />} />
        <Route path="/employees/:id/edit" element={<EmployeeFormPage />} />
        <Route path="/employees/:id" element={<EmployeeProfilePage />} />
        <Route path="/organization" element={<OrganizationPage />} />
        <Route path="/attendance" element={<Suspense fallback={<div className="employee-state">Loading attendance…</div>}><AttendancePage /></Suspense>} />
        <Route path="/leave" element={<Suspense fallback={<div className="employee-state">Loading leave management…</div>}><LeavePage /></Suspense>} />
        <Route path="/payroll" element={<Suspense fallback={<div className="employee-state">Loading payroll…</div>}><PayrollPage /></Suspense>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
