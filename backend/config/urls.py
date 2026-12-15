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
from apps.recruitment.api import (
    ApplicationViewSet,
    CandidateScreeningViewSet,
    CandidateViewSet,
    CareersView,
    InterviewAssessmentViewSet,
    InterviewViewSet,
    JobOfferViewSet,
    JobRequisitionViewSet,
    OnboardingTaskViewSet,
    OnboardingDocumentViewSet,
    OnboardingTemplateTaskViewSet,
    OnboardingTemplateViewSet,
    OnboardingViewSet,
    ProbationReviewViewSet,
    PublicApplicationView,
    PublicJobOfferView,
    RecruitmentDashboardView,
    RecruitmentCriterionViewSet,
    RecruitmentNotificationViewSet,
    RecruitmentReportView,
    RecruitmentWorkflowStepViewSet,
    VacancyViewSet,
)
from apps.performance.api import (
    PerformanceApprovalEventViewSet,
    AssessmentRevisionViewSet,
    AssessmentViewSet,
    CompetencyAssessmentViewSet,
    CompetencyMappingViewSet,
    CompetencyViewSet,
    DevelopmentRecommendationViewSet,
    FeedbackViewSet,
    KPIViewSet,
    ObjectiveViewSet,
    PerformanceCycleViewSet,
    PerformanceDashboardView,
    PerformanceEvidencePolicyViewSet,
    PerformanceEvidenceViewSet,
    PerformanceNotificationViewSet,
    PerformanceReminderPolicyViewSet,
    PerformanceReportView,
    PerformanceWorkflowStageViewSet,
    PIPHistoryViewSet,
    PIPViewSet,
    RatingScaleViewSet,
)
from apps.training.api import (
    TrainingApprovalHistoryViewSet,
    TrainingCertificateViewSet,
    TrainingCourseViewSet,
    TrainingDashboardView,
    TrainingEnrollmentViewSet,
    TrainingNotificationViewSet,
    TrainingReminderPolicyViewSet,
)
from apps.ess.api import ESSDashboardView, ESSProfileView, ESSPayrollView, ESSRequestsView, ESSAttendanceView, ESSNotificationsView, ESSTrainingView, ESSPerformanceView, ESSRequestViewSet, HRDocumentRequestViewSet, GeneralRequestViewSet, HRAnnouncementViewSet
from apps.reports.api import ReportCategoriesView, ReportDashboardView, ReportCategoryView, ReportExportView, CustomReportView, SavedReportView, SavedReportRunView, ReportScheduleView, ReportScheduleRunsView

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
router.register("recruitment/workflow-steps", RecruitmentWorkflowStepViewSet, basename="recruitment-workflow-step")
router.register("recruitment/requisitions", JobRequisitionViewSet, basename="recruitment-requisition")
router.register("recruitment/vacancies", VacancyViewSet, basename="recruitment-vacancy")
router.register("recruitment/candidates", CandidateViewSet, basename="recruitment-candidate")
router.register("recruitment/applications", ApplicationViewSet, basename="recruitment-application")
router.register("recruitment/screenings", CandidateScreeningViewSet, basename="recruitment-screening")
router.register("recruitment/interviews", InterviewViewSet, basename="recruitment-interview")
router.register("recruitment/interview-assessments", InterviewAssessmentViewSet, basename="recruitment-interview-assessment")
router.register("recruitment/criteria", RecruitmentCriterionViewSet, basename="recruitment-criterion")
router.register("recruitment/offers", JobOfferViewSet, basename="recruitment-offer")
router.register("recruitment/onboarding/templates", OnboardingTemplateViewSet, basename="recruitment-onboarding-template")
router.register("recruitment/onboarding/template-tasks", OnboardingTemplateTaskViewSet, basename="recruitment-onboarding-template-task")
router.register("recruitment/onboarding/documents", OnboardingDocumentViewSet, basename="recruitment-onboarding-document")
router.register("recruitment/onboarding", OnboardingViewSet, basename="recruitment-onboarding")
router.register("recruitment/onboarding/tasks", OnboardingTaskViewSet, basename="recruitment-onboarding-task")
router.register("recruitment/probation", ProbationReviewViewSet, basename="recruitment-probation")
router.register("recruitment/notifications", RecruitmentNotificationViewSet, basename="recruitment-notification")
router.register("performance/cycles", PerformanceCycleViewSet, basename="performance-cycle")
router.register("performance/approval-stages", PerformanceWorkflowStageViewSet, basename="performance-approval-stage")
router.register("performance/approval-history", PerformanceApprovalEventViewSet, basename="performance-approval-history")
router.register("performance/objectives", ObjectiveViewSet, basename="performance-objective")
router.register("performance/kpis", KPIViewSet, basename="performance-kpi")
router.register("performance/rating-scales", RatingScaleViewSet, basename="performance-rating-scale")
router.register("performance/assessments", AssessmentViewSet, basename="performance-assessment")
router.register("performance/assessment-revisions", AssessmentRevisionViewSet, basename="performance-assessment-revision")
router.register("performance/competencies", CompetencyViewSet, basename="performance-competency")
router.register("performance/competency-mappings", CompetencyMappingViewSet, basename="performance-competency-mapping")
router.register("performance/competency-assessments", CompetencyAssessmentViewSet, basename="performance-competency-assessment")
router.register("performance/feedback", FeedbackViewSet, basename="performance-feedback")
router.register("performance/evidence", PerformanceEvidenceViewSet, basename="performance-evidence")
router.register("performance/evidence-policy", PerformanceEvidencePolicyViewSet, basename="performance-evidence-policy")
router.register("performance/reminder-policy", PerformanceReminderPolicyViewSet, basename="performance-reminder-policy")
router.register("performance/pips", PIPViewSet, basename="performance-pip")
router.register("performance/pip-history", PIPHistoryViewSet, basename="performance-pip-history")
router.register("performance/development-recommendations", DevelopmentRecommendationViewSet, basename="performance-development-recommendation")
router.register("performance/notifications", PerformanceNotificationViewSet, basename="performance-notification")
router.register("training/courses", TrainingCourseViewSet, basename="training-course")
router.register("training/enrollments", TrainingEnrollmentViewSet, basename="training-enrollment")
router.register("training/certificates", TrainingCertificateViewSet, basename="training-certificate")
router.register("training/approval-history", TrainingApprovalHistoryViewSet, basename="training-approval-history")
router.register("training/notifications", TrainingNotificationViewSet, basename="training-notification")
router.register("training/reminder-policy", TrainingReminderPolicyViewSet, basename="training-reminder-policy")
router.register("audit-logs", AuditLogViewSet, basename="audit-log")
router.register("ess/profile-change-requests", ESSRequestViewSet, basename="ess-profile-change-request")
router.register("ess/document-requests", HRDocumentRequestViewSet, basename="ess-document-request")
router.register("ess/general-requests", GeneralRequestViewSet, basename="ess-general-request")
router.register("ess/announcements", HRAnnouncementViewSet, basename="ess-announcement")

urlpatterns = [
    path("api/v1/reports/categories/", ReportCategoriesView.as_view(), name="report-categories"),
    path("api/v1/reports/dashboard/", ReportDashboardView.as_view(), name="reports-dashboard"),
    path("api/v1/reports/custom/run/", CustomReportView.as_view(), name="custom-report-run"),
    path("api/v1/reports/saved/", SavedReportView.as_view(), name="saved-reports"),
    path("api/v1/reports/saved/<uuid:report_id>/run/", SavedReportRunView.as_view(), name="saved-report-run"),
    path("api/v1/reports/schedules/", ReportScheduleView.as_view(), name="report-schedules"),
    path("api/v1/reports/schedules/<uuid:schedule_id>/runs/", ReportScheduleRunsView.as_view(), name="report-schedule-runs"),
    path("api/v1/reports/<str:category>/export/", ReportExportView.as_view(), name="report-export"),
    path("api/v1/reports/<str:category>/", ReportCategoryView.as_view(), name="category-report"),
    path("api/v1/ess/dashboard/", ESSDashboardView.as_view(), name="ess-dashboard"),
    path("api/v1/ess/profile/", ESSProfileView.as_view(), name="ess-profile"),
    path("api/v1/ess/payroll/", ESSPayrollView.as_view(), name="ess-payroll"),
    path("api/v1/ess/requests/", ESSRequestsView.as_view(), name="ess-requests"),
    path("api/v1/ess/attendance/", ESSAttendanceView.as_view(), name="ess-attendance"),
    path("api/v1/ess/notifications/", ESSNotificationsView.as_view(), name="ess-notifications"),
    path("api/v1/ess/training/", ESSTrainingView.as_view(), name="ess-training"),
    path("api/v1/ess/performance/", ESSPerformanceView.as_view(), name="ess-performance"),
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
    path("api/v1/recruitment/dashboard/", RecruitmentDashboardView.as_view(), name="recruitment-dashboard"),
    path("api/v1/performance/dashboard/", PerformanceDashboardView.as_view(), name="performance-dashboard"),
    path("api/v1/performance/reports/", PerformanceReportView.as_view(), name="performance-reports"),
    path("api/v1/training/dashboard/", TrainingDashboardView.as_view(), name="training-dashboard"),
    path("api/v1/recruitment/reports/", RecruitmentReportView.as_view(), name="recruitment-reports"),
    path("api/v1/recruitment/public-offers/<uuid:token>/", PublicJobOfferView.as_view(), name="recruitment-public-offer"),
    path("api/v1/careers/<slug:organization_slug>/", CareersView.as_view(), name="careers"),
    path(
        "api/v1/careers/<slug:organization_slug>/vacancies/<uuid:vacancy_id>/apply/",
        PublicApplicationView.as_view(),
        name="careers-apply",
    ),
    path("api/v1/", include(router.urls)),
]
