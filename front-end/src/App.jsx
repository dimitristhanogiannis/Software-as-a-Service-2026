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
  CheckCircle2,
  Filter,
  LocateFixed,
  LogIn,
  LogOut,
  MapPin,
  RefreshCw,
  ShieldCheck,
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

const providerOptions = ["redPlug", "greenPlug", "bluePlug"];
const statusOptions = ["AVAILABLE", "RESERVED", "UNKNOWN"];
const DEFAULT_HOLD_MINUTES = 60;
const MIN_HOLD_MINUTES = 1;

const palette = {
  AVAILABLE: "#22c55e",
  RESERVED: "#f97316",
  UNKNOWN: "#64748b",
};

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

function formatDateTime(value) {
  if (!value) return "--";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(parsed);
}

function formatDay(value) {
  const parsed = new Date(`${value}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(parsed);
}

function normalizeError(error) {
  if (typeof error?.detail === "string") return error.detail;
  if (typeof error?.error === "string") return error.error;
  if (error?.detail) return JSON.stringify(error.detail);
  if (error?.message) return error.message;
  return "Request failed";
}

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
  const [loginForm, setLoginForm] = useState({ username: "", password: "" });
  const [filters, setFilters] = useState(initialFilters);
  const [userLocation, setUserLocation] = useState(null);
  const [locating, setLocating] = useState(false);
  const [points, setPoints] = useState([]);
  const [selectedPoint, setSelectedPoint] = useState(null);
  const [reservations, setReservations] = useState([]);
  const [activeHolds, setActiveHolds] = useState([]);
  const [reservationStatus, setReservationStatus] = useState("");
  const [reservationDuration, setReservationDuration] = useState(String(DEFAULT_HOLD_MINUTES));
  const [analytics, setAnalytics] = useState(null);
  const [appStatus, setAppStatus] = useState(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const authHeaders = useMemo(() => {
    if (!session?.token) return {};
    return { Authorization: `Bearer ${session.token}` };
  }, [session]);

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
    if (!response.ok) throw new Error(normalizeError(body));
    return body;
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

  function logout() {
    setSession(null);
    setSelectedPoint(null);
    setReservations([]);
    setActiveHolds([]);
    setAnalytics(null);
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

  async function loadPoints(nextFilters = filters) {
    setLoading(true);
    setError("");
    try {
      const effectiveFilters = await resolvePointFilters(nextFilters);
      const query = buildQuery(effectiveFilters);
      const data = await request(`/api/v1/points${query ? `?${query}` : ""}`);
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

  async function loadPointDetails(saasPlugId) {
    setError("");
    try {
      const data = await request(`/api/v1/points/${encodeURIComponent(saasPlugId)}`);
      setSelectedPoint(data);
      return data;
    } catch (err) {
      setError(err.message);
      return null;
    }
  }

  async function refreshPointAfterReservationChange(saasPlugId) {
    setError("");
    try {
      const data = await request(`/api/v1/points/${encodeURIComponent(saasPlugId)}`);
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
      await loadActiveHolds();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadReservations(statusValue = reservationStatus) {
    if (!session) return;
    setError("");
    try {
      const params = new URLSearchParams();
      if (session.role === "ev_user") params.set("userId", session.userId);
      if (session.role === "provider") params.set("provider", session.username);
      if (statusValue) params.set("status", statusValue);
      const data = await request(`/api/v1/reservations${params.toString() ? `?${params}` : ""}`, {
        auth: true,
      });
      setReservations(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadActiveHolds() {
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
      setActiveHolds(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message);
    }
  }

  async function updateReservationStatus(reservationId, status) {
    setLoading(true);
    setError("");
    setMessage("");
    try {
      const result = await request(`/api/v1/reservations/${reservationId}`, {
        method: "PATCH",
        auth: true,
        body: JSON.stringify({ status }),
      });
      setMessage(`Reservation ${result.reservationId} marked ${result.status}`);
      await loadActiveHolds();
      await loadReservations();
      if (selectedPoint) await refreshPointAfterReservationChange(selectedPoint.saasPlugId);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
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
    } catch (err) {
      setError(err.message);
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
    loadPoints();
  }, []);

  useEffect(() => {
    if (session) {
      loadReservations();
      if (session.role === "ev_user") loadActiveHolds();
      if (session.role === "operator") loadAppStatus();
    }
  }, [session?.token]);

  useEffect(() => {
    if (!session) return undefined;
    const intervalId = window.setInterval(() => {
      loadReservations();
      if (session.role === "ev_user") loadActiveHolds();
      if (selectedPoint) loadPointDetails(selectedPoint.saasPlugId);
      loadPoints();
    }, 30000);
    return () => window.clearInterval(intervalId);
  }, [session?.token, session?.role, selectedPoint?.saasPlugId, filters, userLocation]);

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
          </form>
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
                  <button onClick={() => loadPoints()} disabled={loading}>
                    <RefreshCw size={16} /> Refresh
                  </button>
                </div>
                <Filters
                  filters={filters}
                  setFilters={setFilters}
                  locating={locating}
                  userLocation={userLocation}
                  onApply={loadPoints}
                  onClear={clearFilters}
                  onUseLocation={() => useCurrentLocation(true)}
                />
                <PointMap
                  points={points}
                  selectedPoint={selectedPoint}
                  userLocation={userLocation}
                  radiusKm={filters.radiusKm}
                  onSelect={loadPointDetails}
                />
              </section>

              <aside className="side-column">
                <SessionPanel session={session} />
                <PointDetails
                  session={session}
                  point={selectedPoint}
                  reservationDuration={reservationDuration}
                  reservationDurationError={reservationDurationError(reservationDuration)}
                  onReservationDurationChange={setReservationDuration}
                  onReserve={reservePoint}
                />
                {session.role === "operator" ? (
                  <AppStatusPanel status={appStatus} loading={statusLoading} onRefresh={loadAppStatus} />
                ) : null}
                {session.role === "ev_user" ? (
                  <ActiveHoldsPanel holds={activeHolds} loading={loading} onUpdate={updateReservationStatus} />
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
            <AnalyticsPage analytics={analytics} role={session.role} onRefresh={loadAnalytics} />
          )}
        </>
      )}

      <div className="toast-stack">
        {message ? <div className="toast ok">{message}</div> : null}
        {error ? <div className="toast bad">{error}</div> : null}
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

function Filters({ filters, setFilters, locating, userLocation, onApply, onClear, onUseLocation }) {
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
          {providerOptions.map((provider) => (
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

function PointMap({ points, selectedPoint, userLocation, radiusKm, onSelect }) {
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const userLayerRef = useRef(null);
  const onSelectRef = useRef(onSelect);
  const nodeRef = useRef(null);
  const fittedBoundsKeyRef = useRef("");

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    if (mapRef.current) return;
    mapRef.current = L.map(nodeRef.current, { zoomControl: false }).setView([37.9838, 23.7275], 11);
    L.control.zoom({ position: "bottomright" }).addTo(mapRef.current);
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
      const color = statusColor(point.status);
      const marker = L.marker([point.latitude, point.longitude], {
        icon: L.divIcon({
          className: "point-marker",
          html: `<span style="--marker-color:${color}"></span>`,
          iconSize: [26, 26],
          iconAnchor: [13, 24],
        }),
      });
      marker.bindPopup(`<strong>${point.saasPlugId}</strong><br>${point.provider} · ${point.status}`);
      marker.on("click", () => onSelectRef.current(point.saasPlugId));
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
        {statusOptions.map((status) => (
          <span key={status}>
            <i style={{ background: statusColor(status) }} /> {status}
          </span>
        ))}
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
  reservationDuration,
  reservationDurationError,
  onReservationDurationChange,
  onReserve,
}) {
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
        <Fact label="Reserved until" value={point.reservationEndTime || "Not reserved"} />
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

function Fact({ label, value }) {
  return (
    <div className="fact">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function reservationScopeLabel(session) {
  if (session.role === "operator") return "All reservations";
  if (session.role === "provider") return `Reservations for ${session.username}`;
  return "Your reservations";
}

function dayKey(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Unknown";
  return parsed.toISOString().slice(0, 10);
}

function aggregateReservations(reservations) {
  const statusCounts = { reserved: 0, failed: 0, completed: 0, cancelled: 0 };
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

  function applyStatus(nextStatus) {
    setStatus(nextStatus);
    onRefresh(nextStatus);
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
              <option value="reserved">Reserved</option>
              <option value="failed">Failed</option>
              <option value="completed">Completed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </label>
          <button onClick={() => onRefresh(status)}>
            <RefreshCw size={16} /> Refresh
          </button>
        </div>
      </section>

      <ReservationDashboard stats={stats} session={session} />

      <section className="reservations-table-wrap">
        {reservations.length ? (
          <table className="reservations-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Point</th>
                {session.role !== "provider" ? <th>Provider</th> : null}
                {session.role !== "ev_user" ? <th>User ID</th> : null}
                <th>Status</th>
                <th>Start</th>
                <th>End</th>
              </tr>
            </thead>
            <tbody>
              {reservations.map((reservation) => (
                <tr key={reservation.reservationId}>
                  <td>{reservation.reservationId}</td>
                  <td>{reservation.saasPlugId}</td>
                  {session.role !== "provider" ? <td>{reservation.provider}</td> : null}
                  {session.role !== "ev_user" ? <td>{reservation.userId}</td> : null}
                  <td>
                    <span className="pill">{reservation.status}</span>
                  </td>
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

  return (
    <section className="dashboard-grid">
      <div className="metric-card">
        <span>Total</span>
        <strong>{stats.total}</strong>
        <small>{reservationScopeLabel(session)}</small>
      </div>
      <div className="metric-card">
        <span>Reserved</span>
        <strong>{stats.statusCounts.reserved || 0}</strong>
        <small>Current active holds</small>
      </div>
      <div className="metric-card">
        <span>{session.role === "ev_user" ? "Account" : "Users"}</span>
        <strong>{session.role === "ev_user" ? (stats.total ? 1 : 0) : stats.uniqueUsers}</strong>
        <small>{session.role === "operator" ? "Distinct EV users" : "In current scope"}</small>
      </div>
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
            <h3>Status Split</h3>
          </div>
        </div>
        <div className="status-list">
          {Object.entries(stats.statusCounts).map(([statusName, count]) => (
            <div className="status-row" key={statusName}>
              <span>{statusName}</span>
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

function ActiveHoldsPanel({ holds, loading, onUpdate }) {
  return (
    <section className="panel active-holds-panel">
      <div className="panel-row">
        <div className="card-title">
          <CalendarDays size={20} />
          <h3>Active Holds</h3>
        </div>
        <span className="pill">{holds.length}</span>
      </div>
      {holds.length ? (
        <div className="hold-list">
          {holds.map((hold) => (
            <div className="hold-row" key={hold.reservationId}>
              <div>
                <strong>{hold.saasPlugId}</strong>
                <span>Until {formatDateTime(hold.reservationEndTime)}</span>
              </div>
              <div className="hold-actions">
                <button
                  type="button"
                  className="ghost"
                  disabled={loading}
                  onClick={() => onUpdate(hold.reservationId, "cancelled")}
                >
                  <XCircle size={15} /> Cancel
                </button>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => onUpdate(hold.reservationId, "completed")}
                >
                  <CheckCircle2 size={15} /> Complete
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted">No active holds.</p>
      )}
    </section>
  );
}

function AnalyticsPage({ analytics, role, onRefresh }) {
  return (
    <main className="analytics-page">
      <section className="page-head">
        <div>
          <h2>{role === "operator" ? "Global Analytics" : "Provider Analytics"}</h2>
          <p>Analytics are kept separate from operational status.</p>
        </div>
        <button onClick={onRefresh}>
          <RefreshCw size={16} /> Refresh
        </button>
      </section>
      <section className="chart-panel analytics-panel">
        {analytics ? (
          <pre className="json-view">{JSON.stringify(analytics, null, 2)}</pre>
        ) : (
          <p className="muted">Load analytics for this role.</p>
        )}
      </section>
    </main>
  );
}

export default App;
