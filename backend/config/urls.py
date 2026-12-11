from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.attendance.api import (
    AttendanceCorrectionViewSet,
    AttendanceDailyStatusView,
    AttendanceDashboardView,
    AttendanceHolidayViewSet,
    AttendancePolicyView,
    AttendanceRecordViewSet,
    AttendanceRevisionViewSet,
    AttendanceShiftViewSet,
    AttendanceTodayView,
    BreakEndView,
    BreakStartView,
    ClockInView,
    ClockOutView,
    EmployeeShiftAssignmentViewSet,
)
from apps.audit.api import AuditLogViewSet
from apps.core.dashboard import DashboardSummaryView
from apps.departments.api import (
    BranchViewSet,
    DepartmentViewSet,
    JobGradeViewSet,
    OrganizationChartView,
    PositionViewSet,
    WorkLocationViewSet,
)
from apps.employees.api import EmployeeNotificationViewSet, EmployeeViewSet
from apps.leaves.api import (
    LeaveApprovalInboxView,
    LeaveApproverDelegatesView,
    LeaveBalanceAdjustmentView,
    LeaveBalanceEntryViewSet,
    LeaveBalanceView,
    LeaveCalendarView,
    LeaveDashboardView,
    LeaveNotificationViewSet,
    LeavePolicyView,
    LeaveRequestViewSet,
    LeaveTypeViewSet,
    LeaveWorkflowStepViewSet,
)
from apps.organizations.api import OrganizationProfileView
from apps.payroll.api import (
    AllowanceTypeViewSet,
    DeductionTypeViewSet,
    EmployeeAllowanceViewSet,
    EmployeeDeductionViewSet,
    EmployeeLoanViewSet,
    EmployeeSalaryViewSet,
    PayslipView,
    PayrollDashboardView,
    PayrollReportView,
    PayrollPaymentViewSet,
    PayrollPeriodViewSet,
    PayrollRunViewSet,
    SalaryRevisionViewSet,
    SalaryStructureViewSet,
    StatutoryRuleViewSet,
)

router = DefaultRouter()
router.register("employees", EmployeeViewSet, basename="employee")
router.register("employee-notifications", EmployeeNotificationViewSet, basename="employee-notification")
router.register("departments", DepartmentViewSet, basename="department")
router.register("positions", PositionViewSet, basename="position")
router.register("branches", BranchViewSet, basename="branch")
router.register("job-grades", JobGradeViewSet, basename="job-grade")
router.register("work-locations", WorkLocationViewSet, basename="work-location")
router.register("attendance/records", AttendanceRecordViewSet, basename="attendance-record")
router.register("attendance/reports", AttendanceRecordViewSet, basename="attendance-report")
router.register("attendance/shifts", AttendanceShiftViewSet, basename="attendance-shift")
router.register("attendance/shift-assignments", EmployeeShiftAssignmentViewSet, basename="attendance-shift-assignment")
router.register("attendance/holidays", AttendanceHolidayViewSet, basename="attendance-holiday")
router.register("attendance/corrections", AttendanceCorrectionViewSet, basename="attendance-correction")
router.register("attendance/revisions", AttendanceRevisionViewSet, basename="attendance-revision")
router.register("leave/types", LeaveTypeViewSet, basename="leave-type")
router.register("leave/workflow-steps", LeaveWorkflowStepViewSet, basename="leave-workflow-step")
router.register("leave/requests", LeaveRequestViewSet, basename="leave-request")
router.register("leave/reports", LeaveRequestViewSet, basename="leave-report")
router.register("leave/ledger", LeaveBalanceEntryViewSet, basename="leave-ledger")
router.register("leave/notifications", LeaveNotificationViewSet, basename="leave-notification")
router.register("payroll/salary-structures", SalaryStructureViewSet, basename="payroll-salary-structure")
router.register("payroll/salaries", EmployeeSalaryViewSet, basename="payroll-salary")
router.register("payroll/salary-revisions", SalaryRevisionViewSet, basename="payroll-salary-revision")
router.register("payroll/allowance-types", AllowanceTypeViewSet, basename="payroll-allowance-type")
router.register("payroll/allowances", EmployeeAllowanceViewSet, basename="payroll-allowance")
router.register("payroll/deduction-types", DeductionTypeViewSet, basename="payroll-deduction-type")
router.register("payroll/deductions", EmployeeDeductionViewSet, basename="payroll-deduction")
router.register("payroll/statutory-rules", StatutoryRuleViewSet, basename="payroll-statutory-rule")
router.register("payroll/periods", PayrollPeriodViewSet, basename="payroll-period")
router.register("payroll/runs", PayrollRunViewSet, basename="payroll-run")
router.register("payroll/loans", EmployeeLoanViewSet, basename="payroll-loan")
router.register("payroll/payments", PayrollPaymentViewSet, basename="payroll-payment")
router.register("audit-logs", AuditLogViewSet, basename="audit-log")

urlpatterns = [
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/dashboard/summary/", DashboardSummaryView.as_view(), name="dashboard-summary"),
    path("api/v1/organization/", OrganizationProfileView.as_view(), name="organization-profile"),
    path("api/v1/organization-chart/", OrganizationChartView.as_view(), name="organization-chart"),
    path("api/v1/attendance/dashboard/", AttendanceDashboardView.as_view(), name="attendance-dashboard"),
    path("api/v1/attendance/policy/", AttendancePolicyView.as_view(), name="attendance-policy"),
    path("api/v1/attendance/today/", AttendanceTodayView.as_view(), name="attendance-today"),
    path("api/v1/attendance/daily-status/", AttendanceDailyStatusView.as_view(), name="attendance-daily-status"),
    path("api/v1/attendance/clock-in/", ClockInView.as_view(), name="attendance-clock-in"),
    path("api/v1/attendance/clock-out/", ClockOutView.as_view(), name="attendance-clock-out"),
    path("api/v1/attendance/break-start/", BreakStartView.as_view(), name="attendance-break-start"),
    path("api/v1/attendance/break-end/", BreakEndView.as_view(), name="attendance-break-end"),
    path("api/v1/leave/dashboard/", LeaveDashboardView.as_view(), name="leave-dashboard"),
    path("api/v1/leave/policy/", LeavePolicyView.as_view(), name="leave-policy"),
    path("api/v1/leave/approvals/", LeaveApprovalInboxView.as_view(), name="leave-approval-inbox"),
    path("api/v1/leave/approver-delegates/", LeaveApproverDelegatesView.as_view(), name="leave-approver-delegates"),
    path("api/v1/leave/balances/", LeaveBalanceView.as_view(), name="leave-balances"),
    path("api/v1/leave/balances/adjustments/", LeaveBalanceAdjustmentView.as_view(), name="leave-balance-adjustments"),
    path("api/v1/leave/calendar/", LeaveCalendarView.as_view(), name="leave-calendar"),
    path("api/v1/payroll/dashboard/", PayrollDashboardView.as_view(), name="payroll-dashboard"),
    path("api/v1/payroll/reports/", PayrollReportView.as_view(), name="payroll-report"),
    path("api/v1/payroll/runs/<uuid:run_id>/payslip/", PayslipView.as_view(), name="payroll-payslip"),
    path("api/v1/", include(router.urls)),
]
