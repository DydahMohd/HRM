import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError, apiUrl, isRecordValue, readApiResponse } from "../../lib/apiClient";
import type { ApiRequest } from "./apiTypes";

export interface AuthUser {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  roles: string[];
}

export interface AuthOrganization {
  id: string;
  name: string;
  slug: string;
}

export interface AuthSession {
  access: string;
  user: AuthUser;
  organization: AuthOrganization;
}

interface AuthContextValue {
  session: AuthSession | null;
  isReady: boolean;
  initializationError: string | null;
  login: (email: string, password: string, organizationSlug?: string) => Promise<void>;
  logout: () => Promise<void>;
  requestPasswordReset: (email: string) => Promise<void>;
  confirmPasswordReset: (uid: string, token: string, password: string) => Promise<void>;
  apiRequest: ApiRequest;
  apiFileRequest: (path: string, init?: RequestInit) => Promise<Blob>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function parseSession(value: unknown): AuthSession {
  if (!isRecordValue(value) || typeof value.access !== "string") {
    throw new Error("The authentication service returned an invalid session.");
  }
  const user = value.user;
  const organization = value.organization;
  if (
    !isRecordValue(user) ||
    typeof user.id !== "string" ||
    typeof user.email !== "string" ||
    typeof user.firstName !== "string" ||
    typeof user.lastName !== "string" ||
    !Array.isArray(user.roles) ||
    !user.roles.every((role) => typeof role === "string") ||
    !isRecordValue(organization) ||
    typeof organization.id !== "string" ||
    typeof organization.name !== "string" ||
    typeof organization.slug !== "string"
  ) {
    throw new Error("The authentication service returned an invalid session.");
  }

  return {
    access: value.access,
    user: {
      id: user.id,
      email: user.email,
      firstName: user.firstName,
      lastName: user.lastName,
      roles: user.roles,
    },
    organization: {
      id: organization.id,
      name: organization.name,
      slug: organization.slug,
    },
  };
}

function getErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The authentication service is unavailable.";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [isReady, setIsReady] = useState(false);
  const [initializationError, setInitializationError] = useState<string | null>(null);
  const sessionRef = useRef<AuthSession | null>(null);
  const csrfTokenRef = useRef<string | null>(null);
  const refreshPromiseRef = useRef<Promise<AuthSession | null> | null>(null);

  const updateSession = useCallback((next: AuthSession | null) => {
    sessionRef.current = next;
    setSession(next);
  }, []);

  const getCsrfToken = useCallback(async () => {
    if (csrfTokenRef.current) return csrfTokenRef.current;
    const response = await fetch(apiUrl("/api/v1/auth/csrf/"), {
      credentials: "include",
      headers: { Accept: "application/json" },
    });
    const payload = await readApiResponse(response);
    if (!isRecordValue(payload) || typeof payload.csrfToken !== "string") {
      throw new Error("The authentication service did not provide a CSRF token.");
    }
    csrfTokenRef.current = payload.csrfToken;
    return payload.csrfToken;
  }, []);

  const refreshSession = useCallback(async (): Promise<AuthSession | null> => {
    if (refreshPromiseRef.current) return refreshPromiseRef.current;

    const refreshRequest = (async () => {
      const csrfToken = await getCsrfToken();
      const response = await fetch(apiUrl("/api/v1/auth/refresh/"), {
        method: "POST",
        credentials: "include",
        headers: {
          Accept: "application/json",
          "X-CSRFToken": csrfToken,
        },
      });
      if (response.status === 401) {
        updateSession(null);
        return null;
      }
      const next = parseSession(await readApiResponse(response));
      updateSession(next);
      setInitializationError(null);
      return next;
    })();

    refreshPromiseRef.current = refreshRequest;
    try {
      return await refreshRequest;
    } finally {
      refreshPromiseRef.current = null;
    }
  }, [getCsrfToken, updateSession]);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        await getCsrfToken();
        await refreshSession();
      } catch (error) {
        if (active) {
          updateSession(null);
          setInitializationError(getErrorMessage(error));
        }
      } finally {
        if (active) setIsReady(true);
      }
    })();
    return () => {
      active = false;
    };
  }, [getCsrfToken, refreshSession, updateSession]);

  const login = useCallback(async (email: string, password: string, organizationSlug?: string) => {
    const csrfToken = await getCsrfToken();
    const response = await fetch(apiUrl("/api/v1/auth/login/"), {
      method: "POST",
      credentials: "include",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({
        email,
        password,
        ...(organizationSlug ? { organization_slug: organizationSlug } : {}),
      }),
    });
    const next = parseSession(await readApiResponse(response));
    updateSession(next);
    setInitializationError(null);
  }, [getCsrfToken, updateSession]);

  const apiRequest = useCallback<ApiRequest>(async (path, init = {}) => {
    const execute = (accessToken: string | null) => {
      const headers = new Headers(init.headers);
      headers.set("Accept", "application/json");
      if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
      return fetch(apiUrl(path), {
        ...init,
        headers,
        credentials: "include",
      });
    };

    let response = await execute(sessionRef.current?.access ?? null);
    if (response.status === 401) {
      const refreshed = await refreshSession();
      if (!refreshed) {
        updateSession(null);
        throw new ApiError("Your session has expired. Please sign in again.", 401);
      }
      response = await execute(refreshed.access);
    }
    if (response.status === 401) updateSession(null);
    return readApiResponse(response);
  }, [refreshSession, updateSession]);

  const apiFileRequest = useCallback(async (path: string, init: RequestInit = {}) => {
    const execute = (accessToken: string | null) => {
      const headers = new Headers(init.headers);
      headers.set("Accept", "*/*");
      if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
      return fetch(apiUrl(path), {
        ...init,
        headers,
        credentials: "include",
      });
    };

    let response = await execute(sessionRef.current?.access ?? null);
    if (response.status === 401) {
      const refreshed = await refreshSession();
      if (!refreshed) {
        updateSession(null);
        throw new ApiError("Your session has expired. Please sign in again.", 401);
      }
      response = await execute(refreshed.access);
    }
    if (response.status === 401) updateSession(null);
    if (!response.ok) {
      await readApiResponse(response);
    }
    return response.blob();
  }, [refreshSession, updateSession]);

  const logout = useCallback(async () => {
    const csrfToken = await getCsrfToken();
    const headers = new Headers({ "X-CSRFToken": csrfToken });
    const access = sessionRef.current?.access;
    if (access) headers.set("Authorization", `Bearer ${access}`);
    const response = await fetch(apiUrl("/api/v1/auth/logout/"), {
      method: "POST",
      credentials: "include",
      headers,
    });
    if (!response.ok) await readApiResponse(response);
    updateSession(null);
  }, [getCsrfToken, updateSession]);

  const requestPasswordReset = useCallback(async (email: string) => {
    const csrfToken = await getCsrfToken();
    const response = await fetch(apiUrl("/api/v1/auth/password-reset/"), {
      method: "POST",
      credentials: "include",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ email }),
    });
    await readApiResponse(response);
  }, [getCsrfToken]);

  const confirmPasswordReset = useCallback(async (uid: string, token: string, password: string) => {
    const csrfToken = await getCsrfToken();
    const response = await fetch(apiUrl("/api/v1/auth/password-reset/confirm/"), {
      method: "POST",
      credentials: "include",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ uid, token, new_password: password }),
    });
    await readApiResponse(response);
  }, [getCsrfToken]);

  const value = useMemo<AuthContextValue>(() => ({
    session,
    isReady,
    initializationError,
    login,
    logout,
    requestPasswordReset,
    confirmPasswordReset,
    apiRequest,
    apiFileRequest,
  }), [
    session,
    isReady,
    initializationError,
    login,
    logout,
    requestPasswordReset,
    confirmPasswordReset,
    apiRequest,
    apiFileRequest,
  ]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within AuthProvider.");
  return context;
}
