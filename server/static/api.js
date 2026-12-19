// ---- Login token (bewaard in localStorage, blijft bij herladen) ----
const TOKEN_KEY = "token";
const USER_KEY = "user";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function getUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY));
  } catch {
    return null;
  }
}

function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

function goToLogin() {
  clearSession();
  window.location.replace("/login");
}

export async function login(username, password) {
  const res = await fetch("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(
      res.status === 401
        ? "Verkeerde gebruikersnaam of wachtwoord"
        : body.error || "Inloggen mislukt",
    );
  }
  localStorage.setItem(TOKEN_KEY, body.token);
  localStorage.setItem(USER_KEY, JSON.stringify(body.user));
  return body.user;
}

export async function logout() {
  try {
    await apiFetch("/api/logout", { method: "POST" });
  } finally {
    goToLogin();
  }
}

export async function apiFetch(url, options = {}) {
  const token = getToken();
  if (!token) {
    goToLogin();
    throw new Error("Niet ingelogd");
  }
  const res = await fetch(url, {
    ...options,
    headers: { ...(options.headers || {}), Authorization: `Bearer ${token}` },
  });
  if (res.status === 401) {
    goToLogin(); // token verlopen of ongeldig
    throw new Error("Niet ingelogd");
  }
  return res;
}

// ---- Calls to the Flask server ----
export async function sendBrewCommand({ machine, cups, strength, drink }) {
  const res = await apiFetch("/api/brew", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ machine, cups, strength, drink }),
  });

  const body = await res.json().catch(() => ({}));

  if (!res.ok) throw new Error(body.error || "Zetten mislukt");
  return body; // { ok, machine, cups, strength, drink, dose_seconds, fill_seconds }
}

export async function fetchSensorData() {
  const res = await apiFetch("/api/status");
  if (!res.ok) throw new Error("Status failed");
  // { mqtt, machines: [{ id, name, busy, temperature, ambient, water, distance }] }
  return res.json();
}

// Alleen admin: bijnaam van een machine aanpassen
export async function renameMachine(id, name) {
  const res = await apiFetch(`/api/machines/${encodeURIComponent(id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || "Opslaan mislukt");
  return body; // { ok, id, name }
}

export async function fetchStats(period) {
  const res = await apiFetch(`/api/stats?period=${period}`);
  if (!res.ok) throw new Error("Stats failed");
  return res.json(); // { labels: [...], cups: [...] }
}

export async function fetchPrediction() {
  const res = await apiFetch("/api/prediction");
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || "Voorspelling mislukt");
  return body; // { predicted_at, last_request_at, overdue, evaluation, top_features, ... }
}
