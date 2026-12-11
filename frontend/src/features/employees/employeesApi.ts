import type { ApiRequest } from "../auth/apiTypes";
import { isRecordValue } from "../../lib/apiClient";

export type EmployeeStatus =
  | "active"
  | "on_leave"
  | "inactive"
  | "suspended"
  | "terminated"
  | "resigned"
  | "retired";

export type EmploymentType =
  | "full_time"
  | "part_time"
  | "fixed_term"
  | "temporary"
  | "contractor"
  | "intern";

export interface EmployeeSummary {
  id: string;
  employee_number: string;
  first_name: string;
  middle_name: string;
  last_name: string;
  preferred_name: string;
  full_name: string;
  department: string | null;
  department_id: string | null;
  position: string | null;
  position_id: string | null;
  branch: string | null;
  branch_id: string | null;
  work_location_detail: string | null;
  work_location_id: string | null;
  manager: string | null;
  manager_id: string | null;
  employment_type: EmploymentType;
  status: EmployeeStatus;
  hire_date: string;
  email: string | null;
  phone: string | null;
  profile_photo_url: string | null;
}

export interface EmployeeDetail extends EmployeeSummary {
  date_of_birth?: string | null;
  gender?: string;
  nationality?: string;
  marital_status?: string;
  national_identification_number?: string;
  work_location?: string;
  salary?: string | null;
  salary_currency?: string;
  contacts?: Array<{ kind: string; value: string; is_primary: boolean }>;
  addresses?: Array<{
    kind: string;
    line_1: string;
    line_2: string;
    city: string;
    region: string;
    postal_code: string;
    country_code: string;
    is_primary: boolean;
  }>;
  emergency_contacts?: Array<{
    name: string;
    relationship: string;
    phone: string;
    email: string;
    address: string;
    priority: number;
  }>;
  documents?: EmployeeDocument[];
  contracts?: EmploymentContract[];
}

export interface EmployeePage {
  count: number;
  next: string | null;
  previous: string | null;
  results: EmployeeSummary[];
}

export interface DepartmentOption {
  id: string;
  name: string;
  code: string;
  status: string;
}

export interface PositionOption {
  id: string;
  title: string;
  department: string | null;
  status: string;
}

export interface BranchOption {
  id: string;
  name: string;
  code: string;
  status: string;
}

export interface WorkLocationOption {
  id: string;
  name: string;
  kind: string;
  branch: string | null;
  status: string;
}

export interface EmployeeDocument {
  id: string;
  document_type: string;
  name: string;
  mime_type: string;
  contract: string | null;
  created_at: string;
  download_url: string | null;
}

export interface EmploymentContract {
  id: string;
  employee: string;
  employee_name: string;
  contract_type: string;
  status: string;
  start_date: string;
  end_date: string | null;
  renewed_from: string | null;
}

export interface EmployeeHistory {
  id: string;
  event_type: string;
  effective_date: string;
  reason?: string;
  changes?: Record<string, unknown>;
  actor_name: string;
  created_at: string;
}

export interface ContractNotification {
  id: string;
  employee_id: string;
  employee_name: string;
  employee_number: string;
  expected_end_date: string;
  days_before: number;
  read_at: string | null;
  created_at: string;
}

function isContractNotification(value: unknown): value is ContractNotification {
  return (
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.employee_id === "string" &&
    typeof value.employee_name === "string" &&
    typeof value.employee_number === "string" &&
    typeof value.expected_end_date === "string" &&
    typeof value.days_before === "number" &&
    (value.read_at === null || typeof value.read_at === "string") &&
    typeof value.created_at === "string"
  );
}

export interface EmployeeFilters {
  search?: string;
  department?: string;
  status?: string;
  employment_type?: string;
  hire_date_from?: string;
  hire_date_to?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
}

function isEmployeeSummary(value: unknown): value is EmployeeSummary {
  return (
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.employee_number === "string" &&
    typeof value.first_name === "string" &&
    typeof value.last_name === "string" &&
    typeof value.full_name === "string" &&
    typeof value.middle_name === "string" &&
    typeof value.preferred_name === "string" &&
    typeof value.hire_date === "string" &&
    typeof value.status === "string" &&
    typeof value.employment_type === "string" &&
    (value.department === null || typeof value.department === "string") &&
    (value.department_id === null || typeof value.department_id === "string") &&
    (value.position === null || typeof value.position === "string") &&
    (value.position_id === null || typeof value.position_id === "string") &&
    (value.branch === null || typeof value.branch === "string") &&
    (value.branch_id === null || typeof value.branch_id === "string") &&
    (value.work_location_detail === null || typeof value.work_location_detail === "string") &&
    (value.work_location_id === null || typeof value.work_location_id === "string") &&
    (value.manager === null || typeof value.manager === "string") &&
    (value.manager_id === null || typeof value.manager_id === "string") &&
    (value.email === null || typeof value.email === "string") &&
    (value.phone === null || typeof value.phone === "string") &&
    (value.profile_photo_url === null || typeof value.profile_photo_url === "string")
  );
}

function parsePage<T>(value: unknown, parseItem: (item: unknown) => item is T): {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
} {
  if (
    !isRecordValue(value) ||
    typeof value.count !== "number" ||
    !(value.next === null || typeof value.next === "string") ||
    !(value.previous === null || typeof value.previous === "string") ||
    !Array.isArray(value.results) ||
    !value.results.every(parseItem)
  ) {
    throw new Error("The employee service returned an invalid paginated response.");
  }
  return {
    count: value.count,
    next: value.next,
    previous: value.previous,
    results: value.results,
  };
}

function queryString(filters: EmployeeFilters) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return params.toString();
}

export async function fetchEmployees(
  apiRequest: ApiRequest,
  filters: EmployeeFilters = {},
  signal?: AbortSignal,
): Promise<EmployeePage> {
  const query = queryString(filters);
  const payload = await apiRequest(`/api/v1/employees/${query ? `?${query}` : ""}`, { signal });
  return parsePage(payload, isEmployeeSummary);
}

export async function fetchAllEmployees(
  apiRequest: ApiRequest,
  filters: EmployeeFilters = {},
): Promise<EmployeeSummary[]> {
  const firstPage = await fetchEmployees(apiRequest, { ...filters, page: 1, page_size: 100 });
  const rows = [...firstPage.results];
  const pageCount = Math.ceil(firstPage.count / 100);
  for (let page = 2; page <= pageCount; page += 1) {
    const result = await fetchEmployees(apiRequest, { ...filters, page, page_size: 100 });
    rows.push(...result.results);
  }
  return rows;
}

export async function fetchEmployee(apiRequest: ApiRequest, id: string, signal?: AbortSignal): Promise<EmployeeDetail> {
  const payload = await apiRequest(`/api/v1/employees/${encodeURIComponent(id)}/`, { signal });
  if (!isEmployeeSummary(payload)) {
    throw new Error("The employee service returned an invalid employee profile.");
  }
  return payload;
}

export async function fetchDepartments(apiRequest: ApiRequest, signal?: AbortSignal): Promise<DepartmentOption[]> {
  return fetchAllOptionPages(apiRequest, "/api/v1/departments/", (value): value is DepartmentOption =>
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.code === "string" &&
    typeof value.status === "string",
    signal,
  );
}

export async function fetchPositions(apiRequest: ApiRequest, signal?: AbortSignal): Promise<PositionOption[]> {
  return fetchAllOptionPages(apiRequest, "/api/v1/positions/", (value): value is PositionOption =>
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.title === "string" &&
    (value.department === null || typeof value.department === "string") &&
    typeof value.status === "string",
    signal,
  );
}

export async function fetchBranches(apiRequest: ApiRequest, signal?: AbortSignal): Promise<BranchOption[]> {
  return fetchAllOptionPages(apiRequest, "/api/v1/branches/", (value): value is BranchOption =>
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.code === "string" &&
    typeof value.status === "string",
    signal,
  );
}

export async function fetchWorkLocations(apiRequest: ApiRequest, signal?: AbortSignal): Promise<WorkLocationOption[]> {
  return fetchAllOptionPages(apiRequest, "/api/v1/work-locations/", (value): value is WorkLocationOption =>
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.kind === "string" &&
    (value.branch === null || typeof value.branch === "string") &&
    typeof value.status === "string",
    signal,
  );
}

async function fetchAllOptionPages<T>(
  apiRequest: ApiRequest,
  path: string,
  isItem: (value: unknown) => value is T,
  signal?: AbortSignal,
) {
  const rows: T[] = [];
  let page = 1;
  let count = 0;
  do {
    const payload = await apiRequest(`${path}?page=${page}&page_size=100`, { signal });
    const result = parsePage(payload, isItem);
    if (!result.results.length) break;
    rows.push(...result.results);
    count = result.count;
    page += 1;
  } while (rows.length < count);
  return rows;
}

export async function fetchContractNotifications(apiRequest: ApiRequest, signal?: AbortSignal) {
  return fetchAllOptionPages(
    apiRequest,
    "/api/v1/employee-notifications/",
    isContractNotification,
    signal,
  );
}

export async function fetchEmployeeArray<T>(
  apiRequest: ApiRequest,
  path: string,
  isItem: (value: unknown) => value is T,
  signal?: AbortSignal,
): Promise<T[]> {
  const payload = await apiRequest(path, { signal });
  if (!Array.isArray(payload) || !payload.every(isItem)) {
    throw new Error("The employee service returned an invalid list.");
  }
  return payload;
}

export function employeePath(id: string) {
  return `/api/v1/employees/${encodeURIComponent(id)}`;
}
