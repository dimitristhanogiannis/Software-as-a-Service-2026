import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "leaflet.markercluster";
import "leaflet.markercluster/dist/MarkerCluster.css";
import "leaflet.markercluster/dist/MarkerCluster.Default.css";
import {
  Activity,
  BarChart3,
  BatteryCharging,
  CalendarDays,
  Download,
  Filter,
  LocateFixed,
  LoaderCircle,
  LogIn,
  LogOut,
  MapPin,
  RefreshCw,
  ShieldCheck,
  UserPlus,
  Users,
  XCircle,
} from "lucide-react";

const DEFAULT_ORCHESTRATOR_URL =
  import.meta.env.VITE_ORCHESTRATOR_URL || "http://localhost:8080";

const initialFilters = {
  provider: "",
  status: "",
  minCap: "",
  radiusKm: "",
};

const providerApiTypeOptions = [
  { value: "redPlug", label: "Profile A: Points + reserve" },
  { value: "greenPlug", label: "Profile B: ChargingPoints + reservations" },
  { value: "bluePlug", label: "Profile C: Locations + hold" },
];
const statusOptions = ["AVAILABLE", "RESERVED", "UNKNOWN"];
const DEFAULT_HOLD_MINUTES = 60;
const MIN_HOLD_MINUTES = 1;
const POINT_SELECTION_DEBOUNCE_MS = 800;

const palette = {
  AVAILABLE: "#22c55e",
  RESERVED: "#f97316",
  UNKNOWN: "#64748b",
};

const generatedProviderColors = ["#0ea5e9", "#f59e0b", "#14b8a6", "#a855f7", "#e11d48", "#84cc16", "#6366f1", "#f97316"];

const initialSignupForm = {
  accountType: "ev_user",
  username: "",
  providerName: "",
  email: "",
  password: "",
  confirmPassword: "",
  vatNumber: "",
  brandColor: "#0ea5e9",
  apiBaseUrl: "",
  apiKey: "",
  authType: "Bearer",
  apiType: "redPlug",
};

function isHexColor(value) {
  return /^#[0-9a-fA-F]{6}$/.test(String(value || ""));
}

function generatedProviderColor(provider) {
  const name = String(provider || "");
  if (!name) return "#cbd5e1";
  let hash = 0;
  for (let index = 0; index < name.length; index += 1) {
    hash = (hash * 31 + name.charCodeAt(index)) >>> 0;
  }
  return generatedProviderColors[hash % generatedProviderColors.length];
}

function providerColor(provider, providerColors = {}) {
  const chosenColor = providerColors[provider];
  return isHexColor(chosenColor) ? chosenColor : generatedProviderColor(provider);
}

function providerNamesFromPoints(points, fallbackNames = []) {
  const providers = new Set(fallbackNames.filter(Boolean));
  points.forEach((point) => {
    if (point.provider) providers.add(point.provider);
  });
  return Array.from(providers).sort((left, right) => left.localeCompare(right));
}

function buildQuery(filters) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (String(value).trim() !== "") params.set(key, String(value).trim());
  });
  return params.toString();
}

function formatNumber(value, suffix = "") {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${parsed.toFixed(2)}${suffix}` : "--";
}

function parseApiDateTime(value) {
  if (!value) return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  const text = String(value).trim();
  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(text);
  const parsed = new Date(hasTimezone ? text : `${text}Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function activeReservationEndTime(reservation) {
  const startTime = parseApiDateTime(reservation.reservationStartTime);
  const durationMinutes = Number(reservation.durationMinutes);
  if (startTime && Number.isFinite(durationMinutes) && durationMinutes > 0) {
    return new Date(startTime.getTime() + durationMinutes * 60_000);
  }
  return parseApiDateTime(reservation.reservationEndTime);
}

function formatDateTime(value) {
  if (!value) return "--";
  const parsed = parseApiDateTime(value);
  if (!parsed) return String(value);
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(parsed);
}

function activeReservationsAt(reservations, nowMs) {
  return reservations
    .filter((reservation) => {
      if (String(reservation.status || "").toLowerCase() !== "reserved") return false;
      const endTime = activeReservationEndTime(reservation);
      return endTime && endTime.getTime() > nowMs;
    })
    .sort(
      (left, right) =>
        activeReservationEndTime(left).getTime() -
        activeReservationEndTime(right).getTime(),
    );
}

function formatCountdown(endTime, nowMs) {
  const remainingSeconds = Math.max(0, Math.ceil((endTime.getTime() - nowMs) / 1000));
  const hours = Math.floor(remainingSeconds / 3600);
  const minutes = Math.floor((remainingSeconds % 3600) / 60);
  const seconds = remainingSeconds % 60;
  const minuteText = String(minutes).padStart(2, "0");
  const secondText = String(seconds).padStart(2, "0");
  return hours ? `${hours}:${minuteText}:${secondText}` : `${minuteText}:${secondText}`;
}

function formatDay(value) {
  const parsed = new Date(`${value}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(parsed);
}

function formatCurrency(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" }).format(parsed)
    : "--";
}

function dateInputToday() {
  return new Date().toISOString().slice(0, 10);
}

function dateInputMonthStart() {
  const date = new Date();
  date.setDate(1);
  return date.toISOString().slice(0, 10);
}

function normalizeError(error) {
  if (typeof error?.detail === "string") return error.detail;
  if (typeof error?.error === "string") return error.error;
  if (error?.detail) return JSON.stringify(error.detail);
  if (error?.message) return error.message;
  return "Request failed";
}

function hasUpstreamStatus(value, status) {
  if (!value || typeof value !== "object") return false;
  if (Number(value.upstreamStatus) === status) return true;
  return Object.values(value).some((nested) => hasUpstreamStatus(nested, status));
}

const POINT_RATE_LIMIT_MESSAGE =
  "Live point information is temporarily unavailable. Please try again shortly.";

function statusColor(status) {
  return palette[String(status || "").toUpperCase()] || palette.UNKNOWN;
}

function parseReservationDuration(value) {
  const normalized = String(value).trim();
  if (!normalized) return null;
  if (!/^\d+$/.test(normalized)) return null;
  const minutes = Number(normalized);
  if (!Number.isSafeInteger(minutes) || minutes < MIN_HOLD_MINUTES) return null;
  return minutes;
}

function reservationDurationError(value) {
  const normalized = String(value).trim();
  if (!normalized) return "Duration is required.";
  if (!/^\d+$/.test(normalized)) return "Duration must be a whole number of minutes.";
  const minutes = Number(normalized);
  if (!Number.isSafeInteger(minutes) || minutes < MIN_HOLD_MINUTES) {
    return `Duration must be at least ${MIN_HOLD_MINUTES} minute.`;
  }
  return "";
}

function pointLabel(point) {
  return point.locationName || point.address || point.saasPlugId;
}

function apiUrl(baseUrl, path) {
  return `${baseUrl.replace(/\/$/, "")}${path}`;
}

function getBrowserLocation() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error("Current location is not available in this browser"));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        resolve({
          lat: position.coords.latitude,
          lon: position.coords.longitude,
          accuracy: position.coords.accuracy,
        });
      },
      () => reject(new Error("Location permission was denied or unavailable")),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 },
    );
  });
}

function App() {
  const baseUrl = DEFAULT_ORCHESTRATOR_URL;
  const [activeView, setActiveView] = useState("points");
  const [session, setSession] = useState(null);
  const [authMode, setAuthMode] = useState("login");
  const [loginForm, setLoginForm] = useState({ username: "", password: "" });
  const [signupForm, setSignupForm] = useState(initialSignupForm);
  const [filters, setFilters] = useState(initialFilters);
  const [userLocation, setUserLocation] = useState(null);
  const [locating, setLocating] = useState(false);
  const [points, setPoints] = useState([]);
  const [providers, setProviders] = useState([]);
  const [selectedPoint, setSelectedPoint] = useState(null);
  const [pointDetailsLoading, setPointDetailsLoading] = useState(false);
  const [pointDetailsError, setPointDetailsError] = useState("");
  const [reservations, setReservations] = useState([]);
  const [reservedReservations, setReservedReservations] = useState([]);
  const [reservationStatus, setReservationStatus] = useState("");
  const [reservationDuration, setReservationDuration] = useState(String(DEFAULT_HOLD_MINUTES));
  const [analytics, setAnalytics] = useState(null);
  const [invoices, setInvoices] = useState([]);
  const [invoiceFilters, setInvoiceFilters] = useState({ sort: "newest" });
  const [invoiceForm, setInvoiceForm] = useState({
    providerId: "",
    periodStartDate: dateInputMonthStart(),
    periodEndDate: dateInputToday(),
  });
  const [appStatus, setAppStatus] = useState(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const pointSelectionVersionRef = useRef(0);
  const pendingPointIdRef = useRef(null);

  const authHeaders = useMemo(() => {
    if (!session?.token) return {};
    return { Authorization: `Bearer ${session.token}` };
  }, [session]);
  const activeProviderNames = useMemo(
    () => providers.map((provider) => provider.providerName).filter(Boolean),
    [providers],
  );
  const providerColors = useMemo(
    () =>
      Object.fromEntries(
        providers
          .filter((provider) => provider.providerName && isHexColor(provider.brandColor))
          .map((provider) => [provider.providerName, provider.brandColor]),
      ),
    [providers],
  );
  const providerFilterOptions = useMemo(
    () => providerNamesFromPoints(points, filters.provider ? [...activeProviderNames, filters.provider] : activeProviderNames),
    [points, activeProviderNames, filters.provider],
  );
  const providerLegendOptions = useMemo(
    () => providerNamesFromPoints(points),
    [points],
  );
  async function request(path, options = {}) {
    const { auth, headers, ...fetchOptions } = options;
    const response = await fetch(apiUrl(baseUrl, path), {
      ...fetchOptions,
      headers: {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(auth ? authHeaders : {}),
        ...(headers || {}),
      },
    });
    const text = await response.text();
    const body = text ? JSON.parse(text) : null;
    if (!response.ok) {
      const requestError = new Error(normalizeError(body));
      requestError.status = response.status;
      requestError.rateLimited = response.status === 429 || hasUpstreamStatus(body, 429);
      throw requestError;
    }
    return body;
  }

  async function loadProviders() {
    try {
      const data = await request("/api/v1/providers");
      const rows = Array.isArray(data) ? data : [];
      setProviders(rows);
      return rows;
    } catch (err) {
      setError(err.message);
      return [];
    }
  }

  async function login(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    try {
      const data = await request("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify(loginForm),
      });
      setSession(data);
      setMessage(`Signed in as ${data.username} (${data.role})`);
    } catch (err) {
      setError(err.message);
    }
  }

  async function signup(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    const isProviderSignup = signupForm.accountType === "provider";
    const signupUsername = isProviderSignup ? signupForm.providerName.trim() : signupForm.username.trim();
    if (signupForm.password !== signupForm.confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    if (signupForm.password.length < 6) {
      setError("Password must be at least 6 characters.");
      return;
    }
    if (!signupUsername) {
      setError(isProviderSignup ? "Provider name is required." : "Username is required.");
      return;
    }
    if (isProviderSignup && !isHexColor(signupForm.brandColor)) {
      setError("Choose a valid provider color.");
      return;
    }
    if (isProviderSignup && !signupForm.apiBaseUrl.trim()) {
      setError("API base URL is required.");
      return;
    }
    if (isProviderSignup && !signupForm.apiKey.trim()) {
      setError("API key is required.");
      return;
    }
    try {
      await request(isProviderSignup ? "/api/v1/providers/register" : "/api/v1/auth/register", {
        method: "POST",
        body: JSON.stringify(
          isProviderSignup
            ? {
                providerName: signupUsername,
                email: signupForm.email.trim(),
                password: signupForm.password,
                vatNumber: signupForm.vatNumber.trim() || null,
                brandColor: signupForm.brandColor,
                apiBaseUrl: signupForm.apiBaseUrl.trim(),
                apiKey: signupForm.apiKey.trim(),
                authType: signupForm.authType,
                apiType: signupForm.apiType,
              }
            : {
                username: signupUsername,
                email: signupForm.email.trim(),
                password: signupForm.password,
              },
        ),
      });
      // Auto-login after successful registration
      const data = await request("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: signupUsername,
          password: signupForm.password,
        }),
      });
      setSession(data);
      setMessage(`${isProviderSignup ? "Provider account" : "Account"} created! Signed in as ${data.username}`);
      setSignupForm(initialSignupForm);
      if (isProviderSignup) await loadProviders();
    } catch (err) {
      setError(err.message);
    }
  }

  function logout() {
    pointSelectionVersionRef.current += 1;
    pendingPointIdRef.current = null;
    setSession(null);
    setSelectedPoint(null);
    setPointDetailsLoading(false);
    setPointDetailsError("");
    setReservations([]);
    setReservedReservations([]);
    setAnalytics(null);
    setInvoices([]);
    setAppStatus(null);
    setActiveView("points");
  }

  async function resolvePointFilters(nextFilters) {
    const searchFilters = { ...nextFilters };
    const hasRadius = String(searchFilters.radiusKm || "").trim() !== "";
    if (!hasRadius) {
      delete searchFilters.radiusKm;
      return searchFilters;
    }

    const radius = Number(searchFilters.radiusKm);
    if (!Number.isFinite(radius) || radius <= 0) {
      throw new Error("Radius must be greater than zero");
    }

    const location = userLocation || (await useCurrentLocation(false));
    searchFilters.lat = location.lat;
    searchFilters.lon = location.lon;
    return searchFilters;
  }

  async function loadPoints(nextFilters = filters, trackSearch = false) {
    setLoading(true);
    setError("");
    try {
      const effectiveFilters = await resolvePointFilters(nextFilters);
      const query = buildQuery(effectiveFilters);
      const data = await request(`/api/v1/points${query ? `?${query}` : ""}`, {
        auth: trackSearch && session?.role === "ev_user",
      });
      const rows = Array.isArray(data) ? data : [];
      setPoints(rows);
      if (selectedPoint && !rows.some((point) => point.saasPlugId === selectedPoint.saasPlugId)) {
        setSelectedPoint(null);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function useCurrentLocation(announce = true) {
    setLocating(true);
    setError("");
    try {
      const location = await getBrowserLocation();
      setUserLocation(location);
      if (announce) setMessage("Current location ready");
      return location;
    } catch (err) {
      setError(err.message);
      throw err;
    } finally {
      setLocating(false);
    }
  }

  function clearFilters() {
    setFilters(initialFilters);
    setUserLocation(null);
  }

  async function loadPointDetails(saasPlugId, trackClick = true) {
    const selectionVersion = pointSelectionVersionRef.current;
    if (trackClick) setPointDetailsLoading(true);
    if (trackClick) setPointDetailsError("");
    setError("");
    try {
      const data = await request(
        `/api/v1/points/${encodeURIComponent(saasPlugId)}${trackClick ? "" : "?trackClick=false"}`,
        { auth: trackClick && session?.role === "ev_user" },
      );
      if (
        selectionVersion !== pointSelectionVersionRef.current ||
        (pendingPointIdRef.current && pendingPointIdRef.current !== saasPlugId)
      ) {
        return null;
      }
      setSelectedPoint(data);
      setPointDetailsError("");
      return data;
    } catch (err) {
      if (selectionVersion === pointSelectionVersionRef.current) {
        if (trackClick && err.rateLimited) {
          setPointDetailsError(POINT_RATE_LIMIT_MESSAGE);
        } else {
          setError(err.rateLimited ? POINT_RATE_LIMIT_MESSAGE : err.message);
        }
      }
      return null;
    } finally {
      if (trackClick && selectionVersion === pointSelectionVersionRef.current) {
        setPointDetailsLoading(false);
      }
    }
  }

  function startPointSelection(saasPlugId) {
    pointSelectionVersionRef.current += 1;
    pendingPointIdRef.current = saasPlugId;
    setSelectedPoint(null);
    setPointDetailsLoading(true);
    setPointDetailsError("");
    setError("");
  }

  async function refreshPointAfterReservationChange(saasPlugId) {
    setError("");
    try {
      const data = await request(`/api/v1/points/${encodeURIComponent(saasPlugId)}?trackClick=false`);
      setSelectedPoint(data);
      setPoints((current) =>
        current.map((point) => (point.saasPlugId === data.saasPlugId ? { ...point, ...data } : point)),
      );
      return data;
    } catch (err) {
      setError(err.message);
      return null;
    }
  }

  async function reservePoint() {
    if (!selectedPoint || !session) return;
    const durationMinutes = parseReservationDuration(reservationDuration);
    if (!durationMinutes) {
      setMessage("");
      setError(reservationDurationError(reservationDuration));
      return;
    }

    setLoading(true);
    setError("");
    setMessage("");
    try {
      const reservation = await request("/api/v1/reservations", {
        method: "POST",
        auth: true,
        body: JSON.stringify({
          saasPlugId: selectedPoint.saasPlugId,
          durationMinutes,
        }),
      });
      setMessage(`Reservation ${reservation.reservationId} is ${reservation.status}`);
      await refreshPointAfterReservationChange(selectedPoint.saasPlugId);
      await loadReservations();
      await loadReservedReservations();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadReservations() {
    if (!session) return;
    setError("");
    try {
      const params = new URLSearchParams();
      if (session.role === "ev_user") params.set("userId", session.userId);
      if (session.role === "provider") params.set("provider", session.username);
      const data = await request(`/api/v1/reservations${params.toString() ? `?${params}` : ""}`, {
        auth: true,
      });
      setReservations(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadReservedReservations() {
    if (!session || session.role !== "ev_user") return;
    setError("");
    try {
      const params = new URLSearchParams({
        userId: String(session.userId),
        status: "reserved",
      });
      const data = await request(`/api/v1/reservations?${params.toString()}`, {
        auth: true,
      });
      setReservedReservations(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadAnalytics() {
    if (!session) return;
    setError("");
    try {
      const data =
        session.role === "operator"
          ? await request("/api/v1/analytics/global", { auth: true })
          : await request(`/api/v1/analytics/providers/${session.providerId}`, { auth: true });
      setAnalytics(data);
      await loadInvoices();
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadInvoices(nextFilters = invoiceFilters) {
    if (!session || !canViewAnalytics) return;
    const params = new URLSearchParams();
    if (nextFilters.sort) params.set("sort", nextFilters.sort);
    const path =
      session.role === "operator"
        ? `/api/v1/invoices${params.toString() ? `?${params}` : ""}`
        : `/api/v1/invoices/providers/${session.providerId}${params.toString() ? `?${params}` : ""}`;
    const data = await request(path, { auth: true });
    setInvoices(Array.isArray(data) ? data : []);
  }

  async function generateInvoice(event) {
    event.preventDefault();
    if (!session || !canViewAnalytics) return;
    setLoading(true);
    setError("");
    setMessage("");
    try {
      const providerId = session.role === "provider" ? session.providerId : Number(invoiceForm.providerId);
      if (!providerId) {
        setError("Choose a provider before generating an invoice.");
        return;
      }
      const invoice = await request("/api/v1/invoices/generate", {
        method: "POST",
        auth: true,
        body: JSON.stringify({
          providerId,
          periodStartDate: invoiceForm.periodStartDate,
          periodEndDate: invoiceForm.periodEndDate,
        }),
      });
      setMessage(`Invoice ${invoice.analyticsId} generated`);
      await loadAnalytics();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadAppStatus() {
    if (!session || session.role !== "operator") return;
    setStatusLoading(true);
    setError("");
    try {
      const data = await request("/api/v1/status/overview", { auth: true });
      setAppStatus(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setStatusLoading(false);
    }
  }

  useEffect(() => {
    localStorage.removeItem("saasplug.session");
    loadProviders();
    loadPoints();
  }, []);

  useEffect(() => {
    if (session) {
      if (session.role === "provider") {
        setInvoiceForm((current) => ({ ...current, providerId: String(session.providerId) }));
      }
      loadReservations();
      if (session.role === "ev_user") loadReservedReservations();
      if (session.role === "operator") loadAppStatus();
    }
  }, [session?.token]);

  useEffect(() => {
    if (!session) return undefined;
    const intervalId = window.setInterval(() => {
      loadReservations();
      if (session.role === "ev_user") loadReservedReservations();
      if (selectedPoint) loadPointDetails(selectedPoint.saasPlugId, false);
      loadPoints();
    }, 30000);
    return () => window.clearInterval(intervalId);
  }, [session?.token, session?.role, selectedPoint?.saasPlugId, filters, userLocation]);

  useEffect(() => {
    if (!session) return;
    if (session.role === "provider") {
      setInvoiceForm((current) => ({ ...current, providerId: String(session.providerId) }));
      return;
    }
    if (session.role === "operator") {
      setInvoiceForm((current) => {
        if (!providers.length) return { ...current, providerId: "" };
        const providerExists = providers.some((provider) => String(provider.providerId) === String(current.providerId));
        return providerExists ? current : { ...current, providerId: String(providers[0].providerId) };
      });
    }
  }, [session?.role, session?.providerId, providers]);

  const canViewAnalytics = session?.role === "operator" || session?.role === "provider";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <BatteryCharging size={28} />
          <div>
            <h1>saasPlug</h1>
            <span>Charging operations</span>
          </div>
        </div>
        {session ? (
          <nav className="app-nav" aria-label="Main navigation">
            <button
              className={activeView === "points" ? "nav-button active" : "nav-button"}
              onClick={() => setActiveView("points")}
            >
              <MapPin size={16} /> Points
            </button>
            <button
              className={activeView === "reservations" ? "nav-button active" : "nav-button"}
              onClick={() => {
                setActiveView("reservations");
                loadReservations();
              }}
            >
              <CalendarDays size={16} /> Reservations
            </button>
            {canViewAnalytics ? (
              <button
                className={activeView === "analytics" ? "nav-button active" : "nav-button"}
                onClick={() => {
                  setActiveView("analytics");
                  loadAnalytics();
                }}
              >
                <BarChart3 size={16} /> Analytics
              </button>
            ) : null}
          </nav>
        ) : null}
        {session ? (
          <button className="ghost" onClick={logout}>
            <LogOut size={16} /> Sign out
          </button>
        ) : null}
      </header>

      {!session ? (
        <section className="login-view">
          {authMode === "login" ? (
            <form className="login-card" onSubmit={login}>
              <div className="card-title">
                <ShieldCheck size={26} />
                <div>
                  <h2>Sign in</h2>
                  <p>Access your saasPlug workspace.</p>
                </div>
              </div>
              <label>
                Username
                <input
                  value={loginForm.username}
                  onChange={(event) => setLoginForm({ ...loginForm, username: event.target.value })}
                  autoComplete="username"
                />
              </label>
              <label>
                Password
                <input
                  type="password"
                  value={loginForm.password}
                  onChange={(event) => setLoginForm({ ...loginForm, password: event.target.value })}
                  autoComplete="current-password"
                />
              </label>
              <button type="submit">
                <LogIn size={16} /> Sign in
              </button>
              <p className="auth-toggle">
                Don&apos;t have an account?{" "}
                <button type="button" className="link-button" onClick={() => { setAuthMode("signup"); setError(""); setMessage(""); }}>
                  Sign up
                </button>
              </p>
            </form>
          ) : (
            <form className="login-card" onSubmit={signup}>
              <div className="card-title">
                <UserPlus size={26} />
                <div>
                  <h2>Create account</h2>
                  <p>
                    {signupForm.accountType === "provider"
                      ? "Register a charging provider account."
                      : "Sign up as an EV user to find & reserve charging points."}
                  </p>
                </div>
              </div>
              <label>
                Account type
                <select
                  value={signupForm.accountType}
                  onChange={(event) => setSignupForm({ ...signupForm, accountType: event.target.value })}
                >
                  <option value="ev_user">EV user</option>
                  <option value="provider">Provider</option>
                </select>
              </label>
              <label>
                {signupForm.accountType === "provider" ? "Provider name" : "Username"}
                <input
                  value={signupForm.accountType === "provider" ? signupForm.providerName : signupForm.username}
                  onChange={(event) =>
                    setSignupForm(
                      signupForm.accountType === "provider"
                        ? { ...signupForm, providerName: event.target.value }
                        : { ...signupForm, username: event.target.value },
                    )
                  }
                  autoComplete={signupForm.accountType === "provider" ? "organization" : "username"}
                  required
                />
              </label>
              <label>
                Email
                <input
                  type="email"
                  value={signupForm.email}
                  onChange={(event) => setSignupForm({ ...signupForm, email: event.target.value })}
                  autoComplete="email"
                  required
                />
              </label>
              {signupForm.accountType === "provider" ? (
                <>
                  <label>
                    Provider API structure
                    <select
                      value={signupForm.apiType}
                      onChange={(event) => setSignupForm({ ...signupForm, apiType: event.target.value })}
                    >
                      {providerApiTypeOptions.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Map color
                    <input
                      type="color"
                      value={signupForm.brandColor}
                      onChange={(event) => setSignupForm({ ...signupForm, brandColor: event.target.value })}
                    />
                  </label>
                  <label>
                    API base URL
                    <input
                      type="url"
                      value={signupForm.apiBaseUrl}
                      onChange={(event) => setSignupForm({ ...signupForm, apiBaseUrl: event.target.value })}
                      required
                    />
                  </label>
                  <label>
                    API key
                    <input
                      type="password"
                      value={signupForm.apiKey}
                      onChange={(event) => setSignupForm({ ...signupForm, apiKey: event.target.value })}
                      required
                    />
                  </label>
                  <label>
                    Auth type
                    <select
                      value={signupForm.authType}
                      onChange={(event) => setSignupForm({ ...signupForm, authType: event.target.value })}
                    >
                      <option value="Bearer">Bearer</option>
                      <option value="ApiKey">API key</option>
                    </select>
                  </label>
                  <label>
                    Tax/VAT ID
                    <input
                      value={signupForm.vatNumber}
                      onChange={(event) => setSignupForm({ ...signupForm, vatNumber: event.target.value })}
                    />
                  </label>
                </>
              ) : null}
              <label>
                Password
                <input
                  type="password"
                  value={signupForm.password}
                  onChange={(event) => setSignupForm({ ...signupForm, password: event.target.value })}
                  autoComplete="new-password"
                  required
                />
              </label>
              <label>
                Confirm password
                <input
                  type="password"
                  value={signupForm.confirmPassword}
                  onChange={(event) => setSignupForm({ ...signupForm, confirmPassword: event.target.value })}
                  autoComplete="new-password"
                  required
                />
              </label>
              <button type="submit">
                <UserPlus size={16} /> {signupForm.accountType === "provider" ? "Create provider" : "Create account"}
              </button>
              <p className="auth-toggle">
                Already have an account?{" "}
                <button type="button" className="link-button" onClick={() => { setAuthMode("login"); setError(""); setMessage(""); }}>
                  Sign in
                </button>
              </p>
            </form>
          )}
        </section>
      ) : (
        <>
          {activeView === "points" ? (
            <main className="workspace">
              <section className="map-column">
                <div className="toolbar">
                  <div>
                    <h2>Charging points</h2>
                    <p>{points.length} points in the current view</p>
                  </div>
                  <button onClick={() => loadPoints(filters, session.role === "ev_user")} disabled={loading}>
                    <RefreshCw size={16} /> Refresh
                  </button>
                </div>
                <Filters
                  filters={filters}
                  setFilters={setFilters}
                  providerChoices={providerFilterOptions}
                  locating={locating}
                  userLocation={userLocation}
                  onApply={(nextFilters) => loadPoints(nextFilters, session.role === "ev_user")}
                  onClear={clearFilters}
                  onUseLocation={() => useCurrentLocation(true)}
                />
                <PointMap
                  points={points}
                  selectedPoint={selectedPoint}
                  providerChoices={providerLegendOptions}
                  providerColors={providerColors}
                  userLocation={userLocation}
                  radiusKm={filters.radiusKm}
                  onSelectionStart={startPointSelection}
                  onSelect={loadPointDetails}
                />
              </section>

              <aside className="side-column">
                <SessionPanel session={session} />
                <PointDetails
                  session={session}
                  point={selectedPoint}
                  loading={pointDetailsLoading}
                  error={pointDetailsError}
                  reservationDuration={reservationDuration}
                  reservationDurationError={reservationDurationError(reservationDuration)}
                  onReservationDurationChange={setReservationDuration}
                  onReserve={reservePoint}
                />
                {session.role === "operator" ? (
                  <AppStatusPanel status={appStatus} loading={statusLoading} onRefresh={loadAppStatus} />
                ) : null}
                {session.role === "ev_user" ? (
                  <ActiveReservationsPanel reservations={reservedReservations} />
                ) : null}
              </aside>
            </main>
          ) : activeView === "reservations" ? (
            <ReservationsPage
              session={session}
              reservations={reservations}
              status={reservationStatus}
              setStatus={setReservationStatus}
              onRefresh={loadReservations}
            />
          ) : (
            <AnalyticsPage
              analytics={analytics}
              session={session}
              providers={providers}
              invoices={invoices}
              invoiceFilters={invoiceFilters}
              setInvoiceFilters={setInvoiceFilters}
              invoiceForm={invoiceForm}
              setInvoiceForm={setInvoiceForm}
              loading={loading}
              onRefresh={loadAnalytics}
              onFilterInvoices={loadInvoices}
              onGenerateInvoice={generateInvoice}
            />
          )}
        </>
      )}

      <div className="toast-stack">
        {message ? (
          <div className="toast ok">
            <span>{message}</span>
            <button type="button" className="toast-close" aria-label="Dismiss message" onClick={() => setMessage("")}>
              <XCircle size={16} />
            </button>
          </div>
        ) : null}
        {error ? (
          <div className="toast bad">
            <span>{error}</span>
            <button type="button" className="toast-close" aria-label="Dismiss error" onClick={() => setError("")}>
              <XCircle size={16} />
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function SessionPanel({ session }) {
  return (
    <section className="panel compact">
      <div className="card-title">
        <ShieldCheck size={20} />
        <div>
          <h3>{session.username}</h3>
          <p>{session.role === "operator" ? "admin/operator" : session.role}</p>
        </div>
      </div>
      {session.providerId ? <span className="pill">Provider ID {session.providerId}</span> : null}
    </section>
  );
}

function Filters({ filters, setFilters, providerChoices, locating, userLocation, onApply, onClear, onUseLocation }) {
  function update(key, value) {
    setFilters((current) => ({ ...current, [key]: value }));
  }

  function submit(event) {
    event.preventDefault();
    onApply(filters);
  }

  return (
    <form className="filters" onSubmit={submit}>
      <div className="filter-head">
        <Filter size={18} />
        <span>Search filters</span>
      </div>
      <label>
        Provider
        <select value={filters.provider} onChange={(event) => update("provider", event.target.value)}>
          <option value="">All</option>
          {providerChoices.map((provider) => (
            <option key={provider} value={provider}>
              {provider}
            </option>
          ))}
        </select>
      </label>
      <label>
        Status
        <select value={filters.status} onChange={(event) => update("status", event.target.value)}>
          <option value="">All</option>
          {statusOptions.map((status) => (
            <option key={status} value={status}>
              {status}
            </option>
          ))}
        </select>
      </label>
      <label>
        Min kW
        <input type="number" value={filters.minCap} onChange={(event) => update("minCap", event.target.value)} />
      </label>
      <label>
        Radius km
        <input
          type="number"
          min="0.1"
          step="0.1"
          value={filters.radiusKm}
          onChange={(event) => update("radiusKm", event.target.value)}
        />
      </label>
      <button type="button" className="ghost" onClick={onUseLocation} disabled={locating}>
        <LocateFixed size={16} /> {userLocation ? "Location set" : locating ? "Locating" : "Use location"}
      </button>
      <button type="submit">Apply</button>
      <button type="button" className="ghost" onClick={onClear}>
        Clear
      </button>
    </form>
  );
}

function PointMap({
  points,
  selectedPoint,
  providerChoices,
  providerColors,
  userLocation,
  radiusKm,
  onSelectionStart,
  onSelect,
}) {
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const userLayerRef = useRef(null);
  const onSelectRef = useRef(onSelect);
  const nodeRef = useRef(null);
  const fittedBoundsKeyRef = useRef("");
  const pointSelectionTimerRef = useRef(null);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(
    () => () => window.clearTimeout(pointSelectionTimerRef.current),
    [],
  );

  useEffect(() => {
    if (mapRef.current) return;
    mapRef.current = L.map(nodeRef.current, { zoomControl: false }).setView([37.9838, 23.7275], 11);
    L.control.zoom({ position: "topright" }).addTo(mapRef.current);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(mapRef.current);
    layerRef.current = L.markerClusterGroup({ chunkedLoading: true, showCoverageOnHover: false });
    mapRef.current.addLayer(layerRef.current);
    userLayerRef.current = L.layerGroup().addTo(mapRef.current);
  }, []);

  useEffect(() => {
    if (!mapRef.current || !layerRef.current) return;
    layerRef.current.clearLayers();
    const bounds = [];
    points.forEach((point) => {
      if (point.latitude == null || point.longitude == null) return;
      const statColor = statusColor(point.status);
      const provColor = providerColor(point.provider, providerColors);
      const marker = L.marker([point.latitude, point.longitude], {
        icon: L.divIcon({
          className: "point-marker",
          html: `<span style="--status-color:${statColor}; --provider-color:${provColor}"></span>`,
          iconSize: [26, 26],
          iconAnchor: [13, 24],
        }),
      });
      marker.bindPopup(`<strong>${point.saasPlugId}</strong><br>${point.provider} · ${point.status}`);
      marker.on("click", () => {
        window.clearTimeout(pointSelectionTimerRef.current);
        onSelectionStart(point.saasPlugId);
        pointSelectionTimerRef.current = window.setTimeout(
          () => onSelectRef.current(point.saasPlugId),
          POINT_SELECTION_DEBOUNCE_MS,
        );
      });
      marker.addTo(layerRef.current);
      bounds.push([point.latitude, point.longitude]);
    });
    const radius = Number(radiusKm);
    if (userLayerRef.current) {
      userLayerRef.current.clearLayers();
      if (userLocation) {
        L.circleMarker([userLocation.lat, userLocation.lon], {
          radius: 8,
          color: "#1f4f99",
          fillColor: "#1f6feb",
          fillOpacity: 0.9,
          weight: 3,
        })
          .bindPopup("Current location")
          .addTo(userLayerRef.current);
        bounds.push([userLocation.lat, userLocation.lon]);
        if (Number.isFinite(radius) && radius > 0) {
          L.circle([userLocation.lat, userLocation.lon], {
            radius: radius * 1000,
            color: "#1f6feb",
            fillColor: "#60a5fa",
            fillOpacity: 0.08,
            weight: 2,
          }).addTo(userLayerRef.current);
        }
      }
    }
    const pointBoundsKey = points
      .map((point) => `${point.saasPlugId}:${point.latitude ?? ""}:${point.longitude ?? ""}`)
      .sort()
      .join("|");
    const locationBoundsKey = userLocation
      ? `${userLocation.lat}:${userLocation.lon}:${radiusKm || ""}`
      : `:${radiusKm || ""}`;
    const boundsKey = `${pointBoundsKey}::${locationBoundsKey}`;
    if (bounds.length && boundsKey !== fittedBoundsKeyRef.current) {
      mapRef.current.fitBounds(bounds, { padding: [28, 28], maxZoom: 14 });
      fittedBoundsKeyRef.current = boundsKey;
    }
  }, [points, userLocation, radiusKm]);

  useEffect(() => {
    if (mapRef.current) setTimeout(() => mapRef.current.invalidateSize(), 40);
  }, [selectedPoint?.saasPlugId]);

  return (
    <div className="map-wrap">
      <div ref={nodeRef} className="map" />
      <div className="map-legend">
        <div className="legend-section">
          <span className="legend-label">Status</span>
          {statusOptions.map((status) => (
            <span key={status}>
              <i style={{ border: `3px solid ${statusColor(status)}`, background: '#fff' }} /> {status}
            </span>
          ))}
        </div>
        <div className="legend-separator" />
        <div className="legend-section">
          <span className="legend-label">Provider</span>
          {providerChoices.map((provider) => (
            <span key={provider}>
              <i style={{ background: providerColor(provider, providerColors) }} /> {provider}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function reserveBlockReason(point, session) {
  if (!point) return "";
  if (session?.role !== "ev_user") {
    if (session?.role === "provider") return "Provider accounts cannot reserve charging points. Use an EV user account.";
    if (session?.role === "operator") return "Admin accounts cannot reserve charging points. Use an EV user account.";
    return "Sign in with an EV user account to reserve.";
  }
  if (point.status !== "AVAILABLE") return "Only AVAILABLE points can be reserved.";
  return "";
}

function PointDetails({
  session,
  point,
  loading,
  error,
  reservationDuration,
  reservationDurationError,
  onReservationDurationChange,
  onReserve,
}) {
  if (loading) {
    return (
      <section className="panel empty point-details-loading" aria-live="polite" aria-busy="true">
        <LoaderCircle size={28} />
        <h3>Loading point details</h3>
        <p>Please wait while the latest information is fetched.</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="panel empty point-details-unavailable" role="status">
        <MapPin size={28} />
        <h3>Live information unavailable</h3>
        <p>{error}</p>
      </section>
    );
  }

  if (!point) {
    return (
      <section className="panel empty">
        <MapPin size={24} />
        <h3>Select a charging point</h3>
        <p>Click a marker to load point details.</p>
      </section>
    );
  }

  const blockedReason = reserveBlockReason(point, session);
  const canReserve = !blockedReason && !reservationDurationError;

  return (
    <section className="panel">
      <div className="detail-head">
        <div>
          <h3>{pointLabel(point)}</h3>
          <p>{point.saasPlugId}</p>
        </div>
        <span className="status-pill" style={{ "--status-color": statusColor(point.status) }}>
          {point.status}
        </span>
      </div>
      <div className="facts">
        <Fact label="Provider" value={point.provider} />
        <Fact label="Capacity" value={point.capacity ? `${point.capacity} kW` : "--"} />
        <Fact label="Connector" value={point.connectorType || "--"} />
        <Fact label="Address" value={point.address || "--"} />
        <Fact
          label="Reserved until"
          value={point.reservationEndTime ? formatDateTime(point.reservationEndTime) : "Not reserved"}
        />
      </div>
      <div className="reserve-row">
        <label className="hold-duration">
          <span>Duration</span>
          <input
            type="number"
            min={MIN_HOLD_MINUTES}
            step="1"
            inputMode="numeric"
            value={reservationDuration}
            onChange={(event) => onReservationDurationChange(event.target.value)}
            disabled={Boolean(blockedReason)}
          />
        </label>
        <button disabled={!canReserve} onClick={onReserve}>
          Reserve point
        </button>
      </div>
      {!blockedReason && reservationDurationError ? (
        <p className="reserve-note">{reservationDurationError}</p>
      ) : null}
      {blockedReason ? <p className="reserve-note">{blockedReason}</p> : null}
    </section>
  );
}

function ActiveReservationsPanel({ reservations }) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  const activeReservations = useMemo(
    () => activeReservationsAt(reservations, nowMs),
    [reservations, nowMs],
  );

  useEffect(() => {
    const intervalId = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(intervalId);
  }, []);

  return (
    <section className="panel active-reservations-panel">
      <div className="panel-row">
        <div className="card-title">
          <CalendarDays size={20} />
          <h3>Active Reservations</h3>
        </div>
        <span className="pill">{activeReservations.length}</span>
      </div>
      {activeReservations.length ? (
        <div className="active-reservation-list">
          {activeReservations.map((reservation) => (
            <div className="active-reservation-row" key={reservation.reservationId}>
              <strong>{reservation.saasPlugId}</strong>
              <span className="active-reservation-timer">
                {formatCountdown(activeReservationEndTime(reservation), nowMs)} remaining
              </span>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted">No active reservations.</p>
      )}
      <p className="active-reservation-note">
        Cancellation is unavailable. Reservations disappear here when their countdown ends and remain in history.
      </p>
    </section>
  );
}

function Fact({ label, value }) {
  return (
    <div className="fact">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function MetricCard({ label, value, helper }) {
  return (
    <div className="metric-card">
      <span>{label}</span>
      <strong>{value ?? 0}</strong>
      {helper ? <small>{helper}</small> : null}
    </div>
  );
}

function reservationScopeLabel(session) {
  if (session.role === "operator") return "All reservations";
  if (session.role === "provider") return `Reservations for ${session.username}`;
  return "Your reservations";
}

function dayKey(value) {
  const parsed = parseApiDateTime(value);
  if (!parsed) return "Unknown";
  return parsed.toISOString().slice(0, 10);
}

function aggregateReservations(reservations) {
  const statusCounts = { reserved: 0, failed: 0 };
  const providerCounts = new Map();
  const userIds = new Set();
  const dayCounts = new Map();

  reservations.forEach((reservation) => {
    const status = String(reservation.status || "unknown").toLowerCase();
    statusCounts[status] = (statusCounts[status] || 0) + 1;
    providerCounts.set(reservation.provider, (providerCounts.get(reservation.provider) || 0) + 1);
    if (reservation.userId != null) userIds.add(reservation.userId);
    dayCounts.set(dayKey(reservation.reservationStartTime), (dayCounts.get(dayKey(reservation.reservationStartTime)) || 0) + 1);
  });

  const dailyRows = Array.from(dayCounts.entries())
    .filter(([day]) => day !== "Unknown")
    .sort(([left], [right]) => left.localeCompare(right))
    .slice(-10)
    .map(([day, count]) => ({ day, count }));

  return {
    total: reservations.length,
    statusCounts,
    uniqueUsers: userIds.size,
    providerRows: Array.from(providerCounts.entries())
      .filter(([provider]) => provider)
      .sort((a, b) => b[1] - a[1])
      .map(([provider, count]) => ({ provider, count })),
    dailyRows,
  };
}

function ReservationsPage({ session, reservations, status, setStatus, onRefresh }) {
  const stats = aggregateReservations(reservations);
  const filteredReservations = status
    ? reservations.filter((reservation) => String(reservation.status || "").toLowerCase() === status)
    : reservations;

  function applyStatus(nextStatus) {
    setStatus(nextStatus);
  }

  return (
    <main className="reservations-page">
      <section className="page-head">
        <div>
          <h2>Reservations</h2>
          <p>{reservationScopeLabel(session)}</p>
        </div>
        <div className="reservation-actions">
          <label>
            Status
            <select value={status} onChange={(event) => applyStatus(event.target.value)}>
              <option value="">All</option>
              <option value="reserved">Successful</option>
              <option value="failed">Failed</option>
            </select>
          </label>
          <button onClick={() => onRefresh(status)}>
            <RefreshCw size={16} /> Refresh
          </button>
        </div>
      </section>

      <ReservationDashboard stats={stats} session={session} />

      <section className="reservations-table-wrap">
        {filteredReservations.length ? (
          <table className="reservations-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Point</th>
                {session.role !== "provider" ? <th>Provider</th> : null}
                {session.role !== "ev_user" ? <th>EV User</th> : null}
                {session.role !== "ev_user" ? <th>Email</th> : null}
                <th>Start</th>
                <th>End</th>
              </tr>
            </thead>
            <tbody>
              {filteredReservations.map((reservation) => (
                <tr key={reservation.reservationId}>
                  <td>{reservation.reservationId}</td>
                  <td>{reservation.saasPlugId}</td>
                  {session.role !== "provider" ? <td>{reservation.provider}</td> : null}
                  {session.role !== "ev_user" ? <td>{reservation.evUsername || reservation.userId}</td> : null}
                  {session.role !== "ev_user" ? <td>{reservation.evEmail || "--"}</td> : null}
                  <td>{formatDateTime(reservation.reservationStartTime)}</td>
                  <td>{formatDateTime(reservation.reservationEndTime)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="empty-state">
            <CalendarDays size={28} />
            <h3>No reservations found</h3>
            <p>There are no reservations in the current scope.</p>
          </div>
        )}
      </section>
    </main>
  );
}

function ReservationDashboard({ stats, session }) {
  const maxDayCount = Math.max(...stats.dailyRows.map((row) => row.count), 1);
  const maxProviderCount = Math.max(...stats.providerRows.map((row) => row.count), 1);
  const successfulReservations = stats.statusCounts.reserved || 0;
  const successRate = stats.total ? Math.round((successfulReservations / stats.total) * 100) : 0;

  return (
    <section className="dashboard-grid">
      <div className="metric-card">
        <span>Reservation Attempts</span>
        <strong>{stats.total}</strong>
        <small>{reservationScopeLabel(session)}</small>
      </div>
      <div className="metric-card">
        <span>{session.role === "ev_user" ? "Successful Reservations" : "Success Rate"}</span>
        <strong>{session.role === "ev_user" ? successfulReservations : `${successRate}%`}</strong>
        <small>
          {session.role === "ev_user"
            ? "Provider-confirmed reservations"
            : `${successfulReservations} of ${stats.total} attempts successful`}
        </small>
      </div>
      {session.role !== "ev_user" ? (
        <div className="metric-card">
          <span>Distinct EV Users</span>
          <strong>{stats.uniqueUsers}</strong>
          <small>In current scope</small>
        </div>
      ) : null}
      <div className="chart-panel wide">
        <div className="panel-row">
          <div className="card-title">
            <BarChart3 size={18} />
            <h3>Reservations Per Day</h3>
          </div>
        </div>
        {stats.dailyRows.length ? (
          <div className="bar-chart">
            {stats.dailyRows.map((row) => (
              <div className="bar-item" key={row.day}>
                <div className="bar-track">
                  <span style={{ height: `${Math.max(8, (row.count / maxDayCount) * 100)}%` }} />
                </div>
                <strong>{row.count}</strong>
                <small>{formatDay(row.day)}</small>
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">No reservation dates available.</p>
        )}
      </div>

      <div className="chart-panel">
        <div className="panel-row">
          <div className="card-title">
            <CalendarDays size={18} />
            <h3>Reservation Outcomes</h3>
          </div>
        </div>
        <div className="status-list">
          {Object.entries(stats.statusCounts).map(([statusName, count]) => (
            <div className="status-row" key={statusName}>
              <span>{statusName === "reserved" ? "successful" : statusName}</span>
              <strong>{count}</strong>
            </div>
          ))}
        </div>
      </div>

      {session.role !== "provider" ? (
        <div className="chart-panel">
          <div className="panel-row">
            <div className="card-title">
              <Users size={18} />
              <h3>Providers</h3>
            </div>
          </div>
          {stats.providerRows.length ? (
            <div className="provider-bars">
              {stats.providerRows.map((row) => (
                <div className="provider-bar" key={row.provider}>
                  <div>
                    <span>{row.provider}</span>
                    <strong>{row.count}</strong>
                  </div>
                  <i style={{ width: `${Math.max(8, (row.count / maxProviderCount) * 100)}%` }} />
                </div>
              ))}
            </div>
          ) : (
            <p className="muted">No provider data available.</p>
          )}
        </div>
      ) : null}
    </section>
  );
}

function AppStatusPanel({ status, loading, onRefresh }) {
  const pointCounts = status?.pointStatusCounts || {};
  const services = status?.services || [];
  const externalApis = status?.externalApis || [];
  const overall = status?.overallStatus || "unknown";

  return (
    <section className="panel">
      <div className="panel-row">
        <div className="card-title">
          <Activity size={20} />
          <h3>App Status</h3>
        </div>
        <button className="icon-button" onClick={onRefresh} disabled={loading} title="Refresh status">
          <RefreshCw size={16} />
        </button>
      </div>
      {status ? (
        <div className="status-overview">
          <div className={`overall-badge ${overall === "ok" ? "ok" : "warn"}`}>{overall}</div>
          <div className="mini-metrics">
            <div>
              <span>Available</span>
              <strong>{pointCounts.AVAILABLE || 0}</strong>
            </div>
            <div>
              <span>Reserved</span>
              <strong>{pointCounts.RESERVED || 0}</strong>
            </div>
            <div>
              <span>Unknown</span>
              <strong>{pointCounts.UNKNOWN || 0}</strong>
            </div>
          </div>
          <div className="health-list">
            <h4>Services</h4>
            {services.map((service) => (
              <div className="health-row" key={service.name}>
                <span>{service.name}</span>
                <strong className={service.status === "ok" ? "ok-text" : "bad-text"}>{service.status}</strong>
              </div>
            ))}
          </div>
          <div className="health-list">
            <h4>External APIs</h4>
            {externalApis.length ? (
              externalApis.map((api) => (
                <div className="health-row" key={api.provider}>
                  <span>{api.provider}</span>
                  <strong className={api.status === "ok" ? "ok-text" : "bad-text"}>{api.status}</strong>
                </div>
              ))
            ) : (
              <p className="muted">No provider health data.</p>
            )}
          </div>
        </div>
      ) : (
        <p className="muted">Load status to check services and provider APIs.</p>
      )}
    </section>
  );
}

function invoiceProviderOptionsFor(session, providers) {
  if (session.role === "provider") {
    return [{ id: session.providerId, name: session.username }];
  }
  return providers
    .filter((provider) => provider.providerId && provider.providerName)
    .map((provider) => ({ id: provider.providerId, name: provider.providerName }));
}

function invoiceActivityCount(invoice) {
  return Number(invoice.reservationsCount || 0);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function exportInvoicePdf(invoice) {
  const popup = window.open("", "_blank", "width=840,height=1100");
  if (!popup) return;
  const title = `saasPlug invoice ${invoice.analyticsId}`;
  popup.document.write(`
    <!doctype html>
    <html>
      <head>
        <title>${escapeHtml(title)}</title>
        <style>
          body { font-family: Arial, sans-serif; margin: 32px; color: #111827; }
          h1 { margin: 0 0 4px; font-size: 28px; }
          .muted { color: #64748b; }
          .head { display: flex; justify-content: space-between; gap: 24px; border-bottom: 2px solid #dbe3ef; padding-bottom: 18px; margin-bottom: 22px; }
          table { width: 100%; border-collapse: collapse; margin-top: 20px; }
          th, td { padding: 10px 8px; border-bottom: 1px solid #e5e7eb; text-align: right; }
          th:first-child, td:first-child { text-align: left; }
          tfoot td { font-weight: 700; }
          .total td { font-size: 18px; border-top: 2px solid #111827; }
          .status { display: inline-block; padding: 5px 9px; border: 1px solid #dbe3ef; border-radius: 999px; }
          @media print { button { display: none; } body { margin: 20mm; } }
        </style>
      </head>
      <body>
        <button onclick="window.print()">Save as PDF</button>
        <div class="head">
          <div>
            <h1>saasPlug Invoice #${escapeHtml(invoice.analyticsId)}</h1>
            <div class="muted">${escapeHtml(invoice.providerName || `Provider ${invoice.providerId}`)}</div>
          </div>
          <div>
            <div><strong>Period:</strong> ${escapeHtml(invoice.periodStartDate)} to ${escapeHtml(invoice.periodEndDate)}</div>
          </div>
        </div>
        <table>
          <thead>
            <tr><th>Line item</th><th>Count</th><th>Unit fee</th><th>Amount</th></tr>
          </thead>
          <tbody>
            <tr><td>Reservations</td><td>${escapeHtml(invoice.reservationsCount)}</td><td>${formatCurrency(invoice.reservationUnitFee)}</td><td>${formatCurrency(invoice.reservationsAmount)}</td></tr>
          </tbody>
          <tfoot>
            <tr><td colspan="3">Subtotal</td><td>${formatCurrency(invoice.subtotalAmount)}</td></tr>
            <tr><td colspan="3">VAT ${Number(invoice.vatRate || 0) * 100}%</td><td>${formatCurrency(invoice.vatAmount)}</td></tr>
            <tr class="total"><td colspan="3">Total</td><td>${formatCurrency(invoice.totalAmount)}</td></tr>
          </tfoot>
        </table>
        <script>window.onload = () => setTimeout(() => window.print(), 250);</script>
      </body>
    </html>
  `);
  popup.document.close();
}

function AnalyticsPage({
  analytics,
  session,
  providers,
  invoices,
  invoiceFilters,
  setInvoiceFilters,
  invoiceForm,
  setInvoiceForm,
  loading,
  onRefresh,
  onFilterInvoices,
  onGenerateInvoice,
}) {
  const providerChoices = invoiceProviderOptionsFor(session, providers);

  function updateInvoiceFilter(key, value) {
    const next = { ...invoiceFilters, [key]: value };
    setInvoiceFilters(next);
    onFilterInvoices(next);
  }

  return (
    <main className="analytics-page">
      <section className="page-head">
        <div>
          <h2>{session.role === "operator" ? "Global Analytics & Billing" : "Provider Analytics & Billing"}</h2>
          <p>Invoices consume billable reservations for their selected period.</p>
        </div>
        <button onClick={onRefresh}>
          <RefreshCw size={16} /> Refresh
        </button>
      </section>

      {analytics ? (
        <section className="dashboard-grid">
          {"totalEvents" in analytics ? (
            <>
              <MetricCard label="Open events" value={analytics.totalEvents} helper="Tracked analytics" />
              <MetricCard label="Searches" value={analytics.eventsByType?.SEARCH || 0} helper="Analytics only" />
              <MetricCard label="Clicks" value={analytics.eventsByType?.CLICK || 0} helper="Analytics only" />
              <MetricCard label="Reservations" value={analytics.eventsByType?.RESERVATION || 0} helper="Uninvoiced" />
            </>
          ) : (
            <>
              <MetricCard label="Searches" value={analytics.totalSearches} helper="Analytics only" />
              <MetricCard label="Clicks" value={analytics.totalClicks} helper="Analytics only" />
              <MetricCard label="Reservations" value={analytics.totalReservations} helper="Uninvoiced" />
              <MetricCard label="Provider" value={analytics.providerName} helper={`ID ${analytics.providerId}`} />
            </>
          )}
        </section>
      ) : null}

      <section className="invoice-tools">
        <form className="invoice-form" onSubmit={onGenerateInvoice}>
          <label>
            Provider
            <select
              value={invoiceForm.providerId}
              onChange={(event) => setInvoiceForm({ ...invoiceForm, providerId: event.target.value })}
              disabled={session.role === "provider" || !providerChoices.length}
            >
              {providerChoices.length ? (
                providerChoices.map((provider) => (
                  <option key={provider.id} value={provider.id}>
                    {provider.name}
                  </option>
                ))
              ) : (
                <option value="">No providers</option>
              )}
            </select>
          </label>
          <label>
            From
            <input
              type="date"
              value={invoiceForm.periodStartDate}
              onChange={(event) => setInvoiceForm({ ...invoiceForm, periodStartDate: event.target.value })}
            />
          </label>
          <label>
            To
            <input
              type="date"
              value={invoiceForm.periodEndDate}
              onChange={(event) => setInvoiceForm({ ...invoiceForm, periodEndDate: event.target.value })}
            />
          </label>
          <button type="submit" disabled={loading || !providerChoices.length}>
            Generate invoice
          </button>
        </form>
        <div className="invoice-filters">
          <label>
            Sort
            <select value={invoiceFilters.sort} onChange={(event) => updateInvoiceFilter("sort", event.target.value)}>
              <option value="newest">Newest period</option>
              <option value="oldest">Oldest period</option>
              <option value="activity_desc">Most activity</option>
              <option value="activity_asc">Least activity</option>
              <option value="amount_desc">Highest total</option>
              <option value="amount_asc">Lowest total</option>
            </select>
          </label>
        </div>
      </section>

      <section className="invoice-list">
        {invoices.length ? (
          invoices.map((invoice) => (
            <article className="invoice-card" key={invoice.analyticsId}>
              <div className="invoice-card-head">
                <div>
                  <h3>Invoice #{invoice.analyticsId}</h3>
                  <p>
                    {invoice.providerName || `Provider ${invoice.providerId}`} · {invoice.periodStartDate} to{" "}
                    {invoice.periodEndDate}
                  </p>
                </div>
              </div>
              <div className="invoice-breakdown">
                <InvoiceLine label="Reservations" count={invoice.reservationsCount} unit={invoice.reservationUnitFee} amount={invoice.reservationsAmount} />
              </div>
              <div className="invoice-totals">
                <span>Reservations {invoiceActivityCount(invoice)}</span>
                <span>Subtotal {formatCurrency(invoice.subtotalAmount)}</span>
                <span>VAT {formatCurrency(invoice.vatAmount)}</span>
                <strong>Total {formatCurrency(invoice.totalAmount)}</strong>
              </div>
              <div className="invoice-actions">
                <button type="button" className="ghost" onClick={() => exportInvoicePdf(invoice)}>
                  <Download size={15} /> Export PDF
                </button>
              </div>
            </article>
          ))
        ) : (
          <section className="chart-panel">
            <p className="muted">No invoices match the current filters.</p>
          </section>
        )}
      </section>
    </main>
  );
}

function InvoiceLine({ label, count, unit, amount }) {
  return (
    <div className="invoice-line">
      <span>{label}</span>
      <strong>{count}</strong>
      <small>{formatCurrency(unit)} each</small>
      <b>{formatCurrency(amount)}</b>
    </div>
  );
}

export default App;
