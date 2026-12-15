import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  CourseCatalogue,
  EnrollmentRows,
  TrainingDashboardCards,
  TrainingQueryState,
} from "./TrainingPage";

const course = {
  id: "course-1", title: "Safety at Work", code: "safety", category: "Safety",
  provider: "Internal", delivery_method: "online", duration_hours: "2.00", status: "published",
};
const enrollment = {
  id: "enrollment-1", employee: "employee-1", employee_name: "Alex Doe", is_self: true,
  course: "course-1", course_title: "Safety at Work", status: "in_progress",
  progress: 40, due_date: "2026-12-20", notes: "private",
};

describe("Training & Development interface", () => {
  it("renders the course catalogue and permission-specific actions", () => {
    const requestEnrollment = vi.fn();
    const employeeView = renderToStaticMarkup(createElement(CourseCatalogue, {
      courses: [course], canManage: false, onEnroll: requestEnrollment,
      onPublish: vi.fn(), onArchive: vi.fn(),
    }));
    expect(employeeView).toContain("Safety at Work");
    expect(employeeView).toContain("Request enrollment");
    expect(employeeView).not.toContain("Publish</button>");

    const adminView = renderToStaticMarkup(createElement(CourseCatalogue, {
      courses: [{ ...course, status: "draft" }], canManage: true, onEnroll: vi.fn(),
      onPublish: vi.fn(), onArchive: vi.fn(),
    }));
    expect(adminView).toContain("Publish");
    expect(adminView).not.toContain("Request enrollment");
  });

  it("renders enrollment states, progress, and administrator approval actions", () => {
    const view = renderToStaticMarkup(createElement(EnrollmentRows, {
      enrollments: [enrollment], canManage: false, onApprove: vi.fn(), onReject: vi.fn(), onProgress: vi.fn(),
      onFail: vi.fn(),
    }));
    expect(view).toContain("in progress");
    expect(view).toContain("40%");
    expect(view).toContain("Update progress");
    expect(view).not.toContain("private");

    const approval = renderToStaticMarkup(createElement(EnrollmentRows, {
      enrollments: [{ ...enrollment, status: "requested" }], canManage: true,
      onApprove: vi.fn(), onReject: vi.fn(), onProgress: vi.fn(),
      onFail: vi.fn(),
    }));
    expect(approval).toContain("Approve");
    expect(approval).toContain("Reject");
  });

  it("renders dashboard metrics and loading, empty, and error states", () => {
    const dashboard = renderToStaticMarkup(createElement(TrainingDashboardCards, { dashboard: {
      published_courses: 4, enrollments: 12, requested: 2, active: 5, completed: 5,
      completion_rate: 50, overdue: 1,
    } }));
    expect(dashboard).toContain("Published courses");
    expect(dashboard).toContain("50.0%");

    expect(renderToStaticMarkup(createElement(TrainingQueryState, {
      loading: true, label: "courses", children: null,
    }))).toContain("Loading courses");
    expect(renderToStaticMarkup(createElement(TrainingQueryState, {
      loading: false, empty: true, label: "courses", children: null,
    }))).toContain("No courses yet");
    expect(renderToStaticMarkup(createElement(TrainingQueryState, {
      loading: false, error: new Error("Access denied"), label: "courses", children: null,
    }))).toContain("Access denied");
  });
});
