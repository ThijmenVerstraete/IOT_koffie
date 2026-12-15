import {
  sendBrewCommand,
  fetchSensorData,
  fetchStats,
  fetchPrediction,
  getToken,
  getUser,
  logout,
} from "./api.js";

if (!getToken()) window.location.replace("/login");

document.getElementById("user-name").textContent = getUser()?.name ?? "?";
document.getElementById("logout-btn").addEventListener("click", logout);

// ---- Elementen ----
const cupsInput = document.getElementById("cups");
const cupsValue = document.getElementById("cups-value");
const strengthInput = document.getElementById("strength");
const strengthValue = document.getElementById("strength-value");
const brewBtn = document.getElementById("brew-btn");
const statusEl = document.getElementById("status");
const tempEl = document.getElementById("temperature");
const waterEl = document.getElementById("water");
const waterChip = document.getElementById("water-chip");
const jugWater = document.getElementById("jug-water");
const jugWave = jugWater.querySelector(".wave");
const cupFill = document.getElementById("cup-fill");
const cupLiquid = document.getElementById("cup-liquid");
const cupCaption = document.getElementById("cup-caption");
const steam = document.getElementById("steam");

// Hoogte (in SVG-eenheden) van de binnenkant van de kan en het kopje
const JUG_HEIGHT = 120;
const CUP_HEIGHT = 86;
const CUP_FULL = 0.85; // hoe vol het kopje wordt

const STRENGTH_LABELS = { 1: "Mild", 2: "Medium", 3: "Sterk" };
const DRINKS = {
  koffie: {
    name: "koffie",
    button: "Koffie zetten",
    done: "Je koffie is klaar! ☕",
  },
  choco: {
    name: "warme choco",
    button: "Warme choco maken",
    done: "Je warme choco is klaar! 🍫",
  },
};
let drink = "koffie";
const WATER_PER_CUP = 10; // % water per kopje (voorbeeldwaarde)

let state = { temperature: 20, water: 80, brewing: false };

// ---- UI updates ----
function render() {
  tempEl.textContent = state.temperature.toFixed(1);
  waterEl.textContent = Math.round(state.water);
  const level = Math.min(Math.max(state.water, 0), 100) / 100;
  jugWater.style.transform = `translateY(${(1 - level) * JUG_HEIGHT}px)`;
  const low = state.water < 20;
  jugWave.classList.toggle("low", low);
  waterChip.classList.toggle("low", low);
}

// ---- Koffietas ----
function setCupLevel(level, mode = "", seconds = null) {
  cupFill.classList.remove("no-anim", "brewing");
  if (mode) cupFill.classList.add(mode);
  // Vul-duur komt van de server, zodat het kopje even snel vult als in het echt
  cupFill.style.transitionDuration = seconds === null ? "" : `${seconds}s`;
  cupFill.style.transform = `translateY(${(1 - level) * CUP_HEIGHT}px)`;
}

function emptyCup() {
  steam.classList.remove("on");
  setCupLevel(0, "no-anim");
  cupFill.getBoundingClientRect(); // forceer reflow zodat de animatie opnieuw start
}

const delay = (ms) => new Promise((r) => setTimeout(r, ms));

cupsInput.addEventListener("input", () => {
  cupsValue.textContent = cupsInput.value;
});

strengthInput.addEventListener("input", () => {
  strengthValue.textContent = STRENGTH_LABELS[strengthInput.value];
});

document.querySelectorAll(".drink-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    drink = btn.dataset.drink;
    document
      .querySelectorAll(".drink-btn")
      .forEach((b) => b.classList.toggle("active", b === btn));
    brewBtn.textContent = DRINKS[drink].button;
    cupLiquid.classList.toggle("koffie", drink === "koffie");
    cupLiquid.classList.toggle("choco", drink === "choco");
  });
});

// ---- Koffie zetten ----
brewBtn.addEventListener("click", async () => {
  const cups = Number(cupsInput.value);
  const strength = Number(strengthInput.value);

  if (state.water < cups * WATER_PER_CUP) {
    statusEl.textContent = "Te weinig water, vul het reservoir bij!";
    return;
  }

  state.brewing = true;
  brewBtn.disabled = true;
  const what = `${cups} kopje(s) ${STRENGTH_LABELS[strength].toLowerCase()} ${DRINKS[drink].name}`;
  statusEl.textContent = `Bestelling versturen: ${what}...`;

  emptyCup();
  cupCaption.textContent = "Versturen…";

  let timing;
  try {
    timing = await sendBrewCommand({ cups, strength, drink });
  } catch (err) {
    state.brewing = false;
    brewBtn.disabled = false;
    statusEl.textContent = `Zetten mislukt: ${err.message}`;
    cupCaption.textContent = "Mislukt";
    setCupLevel(0);
    return;
  }

  // Zelfde volgorde als de machine: eerst doseren (servo), dan vullen (relais)
  statusEl.textContent = `Doseren: ${what}...`;
  cupCaption.textContent = `Doseren… (${cups}×)`;
  await delay(timing.dose_seconds * 1000);

  statusEl.textContent = `Bezig met ${what}...`;
  cupCaption.textContent = `Vullen… (${cups}×)`;
  setCupLevel(CUP_FULL, "brewing", timing.fill_seconds);
  await delay(timing.fill_seconds * 1000);

  steam.classList.add("on");
  cupCaption.textContent = drink === "koffie" ? "Klaar! ☕" : "Klaar! 🍫";

  state.brewing = false;
  brewBtn.disabled = false;
  statusEl.textContent = DRINKS[drink].done;
  pollSensors();
  loadStats();
  loadPrediction();
});

// ---- Grafiek: koffieverbruik ----
let chart = null;
let period = "day";
const usageMeanEl = document.getElementById("usage-mean");
const usageMedianEl = document.getElementById("usage-median");
const MEAN_COLOR = "#c08a3e";
const MEDIAN_COLOR = "#3f8f5a";

const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

const formatNumber = (n) => n.toLocaleString("nl-NL", { maximumFractionDigits: 1 });

// Horizontale stippellijn over de hele grafiek
const referenceLine = (label, value, color, count) => ({
  type: "line",
  label,
  data: Array(count).fill(value),
  borderColor: color,
  borderWidth: 2,
  borderDash: [6, 4],
  pointRadius: 0,
  pointHitRadius: 0,
  fill: false,
});

async function loadStats() {
  if (typeof Chart === "undefined") return; // Chart.js (CDN) not loaded
  try {
    const data = await fetchStats(period);
    const labels = data.labels.map((l) =>
      period === "hour" ? l.slice(11) : l.slice(5),
    );
    // Per uur (24 uur) of per dag (7 dagen); lege uren/dagen tellen mee als 0
    const avg = mean(data.cups);
    const med = median(data.cups);
    const unit = period === "hour" ? "kopjes per uur" : "kopjes per dag";
    usageMeanEl.textContent = `${formatNumber(avg)} ${unit}`;
    usageMedianEl.textContent = `${formatNumber(med)} ${unit}`;
    const lines = [
      referenceLine("Gemiddelde", avg, MEAN_COLOR, labels.length),
      referenceLine("Mediaan", med, MEDIAN_COLOR, labels.length),
    ];
    if (!chart) {
      chart = new Chart(document.getElementById("usage-chart"), {
        type: "bar",
        data: {
          labels,
          datasets: [
            {
              label: "Kopjes",
              data: data.cups,
              backgroundColor: "#6f4e37",
              borderRadius: 4,
            },
            ...lines,
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: {
              labels: {
                // Alleen de lijnen in de legende; de staven spreken voor zich
                filter: (item) => item.datasetIndex > 0,
                usePointStyle: true,
                pointStyle: "line",
              },
            },
            tooltip: {
              callbacks: {
                label: (ctx) => `${ctx.dataset.label}: ${formatNumber(ctx.parsed.y)}`,
              },
            },
          },
          scales: {
            y: {
              beginAtZero: true,
              ticks: { precision: 0 },
              title: { display: true, text: "Kopjes" },
            },
          },
        },
      });
    } else {
      chart.data.labels = labels;
      chart.data.datasets = [chart.data.datasets[0], ...lines];
      chart.data.datasets[0].data = data.cups;
      chart.update();
    }
  } catch (err) {
    console.error(err);
  }
}

document.querySelectorAll(".period-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    period = btn.dataset.period;
    document
      .querySelectorAll(".period-btn")
      .forEach((b) => b.classList.toggle("active", b === btn));
    loadStats();
  });
});

// ---- Voorspelling volgende bestelling (alleen admin) ----
const isAdmin = getUser()?.role === "admin";
const predictionPanel = document.getElementById("prediction-panel");
const predictionMain = document.getElementById("prediction-main");
const predictionSub = document.getElementById("prediction-sub");
const predictionStats = document.getElementById("prediction-stats");

// "2026-12-09 12:46:56" (lokale tijd van de server) -> Date
const parseLocal = (s) => new Date(s.replace(" ", "T"));

function formatDuration(seconds) {
  seconds = Math.round(Math.abs(seconds));
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} u ${minutes % 60} min`;
  return `${Math.floor(hours / 24)} d ${hours % 24} u`;
}

function formatMoment(date) {
  const sameDay = date.toDateString() === new Date().toDateString();
  const time = date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" });
  if (sameDay) return time;
  const day = date.toLocaleDateString("nl-NL", { weekday: "short", day: "numeric", month: "short" });
  return `${day} ${time}`;
}

const FEATURE_LABELS = {
  hour: "uur",
  minute: "minuut",
  day_of_week: "weekdag",
  cups: "kopjes",
  strength: "sterkte",
  water_used: "waterverbruik",
  interval: "vorig interval",
  average_interval: "gem. interval",
};

async function loadPrediction() {
  if (!isAdmin) return;
  try {
    const p = await fetchPrediction();
    const predicted = parseLocal(p.predicted_at);
    const now = parseLocal(p.now);
    const diff = (predicted - now) / 1000;

    predictionMain.textContent = `Rond ${formatMoment(predicted)}`;
    predictionSub.textContent = p.overdue
      ? `Had ${formatDuration(diff)} geleden moeten komen — er is sindsdien niets besteld.`
      : `Over ongeveer ${formatDuration(diff)}.`;
    predictionMain.classList.toggle("overdue", p.overdue);

    const ev = p.evaluation;
    const beatsBaseline = ev.model_mae_s <= ev.baseline_mae_s;
    const stats = [
      ["Laatste bestelling", formatMoment(parseLocal(p.last_request_at))],
      ["Voorspeld interval", formatDuration(p.predicted_interval_s)],
      ["Typisch interval (mediaan)", formatDuration(p.median_interval_s)],
      [
        "Fout model / gok mediaan",
        `${formatDuration(ev.model_mae_s)} / ${formatDuration(ev.baseline_mae_s)} ${beatsBaseline ? "✅" : "⚠️"}`,
      ],
      ["Trainingsdata", `${p.training_size} bestellingen (laatste ${ev.test_size} als test)`],
      ["Belangrijkste factoren", p.top_features.map((f) => FEATURE_LABELS[f.name] ?? f.name).join(", ")],
    ];
    predictionStats.replaceChildren(
      ...stats.map(([label, value]) => {
        const div = document.createElement("div");
        const dt = document.createElement("dt");
        const dd = document.createElement("dd");
        dt.textContent = label;
        dd.textContent = value;
        div.append(dt, dd);
        return div;
      }),
    );
  } catch (err) {
    predictionMain.textContent = "Geen voorspelling";
    predictionMain.classList.remove("overdue");
    predictionSub.textContent = err.message;
    predictionStats.replaceChildren();
  }
}

if (isAdmin) {
  predictionPanel.hidden = false;
  document.getElementById("prediction-refresh").addEventListener("click", loadPrediction);
  loadPrediction();
  setInterval(loadPrediction, 60000);
}

// ---- Sensorwaarden ophalen ----
async function pollSensors() {
  try {
    const data = await fetchSensorData();
    state.temperature = data.temperature;
    state.water = data.water;
    render();
  } catch (err) {
    statusEl.textContent = "Geen verbinding met de server";
  }
}

render();
pollSensors();
loadStats();
setInterval(pollSensors, 2000);
