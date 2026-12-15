import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ESSEmployeeSummary, ESSShortcutGrid } from "./ESSPage";

describe("Employee Self-Service workspace", () => {
  it("renders a personalized summary from employee records", () => {
    const view = renderToStaticMarkup(createElement(ESSEmployeeSummary, { employee: {
      name: "Alex Doe", employee_number: "E-001", department: "Operations", position: "Analyst",
      manager: "Casey Manager", status: "active", hire_date: "2024-01-10",
    }, pendingTasks: 3 }));
    expect(view).toContain("Alex Doe");
    expect(view).toContain("E-001");
    expect(view).toContain("3");
  });

  it("offers employee service navigation without HR administration links", () => {
    const view = renderToStaticMarkup(createElement(ESSShortcutGrid));
    expect(view).toContain("My Attendance");
    expect(view).toContain("My Leave");
    expect(view).toContain("My Payroll");
    expect(view).toContain("Announcements");
    expect(view).not.toContain("Employees");
    expect(view).not.toContain("Recruitment");
  });
});
