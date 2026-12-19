import {
  sendBrewCommand,
  fetchSensorData,
  fetchStats,
  fetchPrediction,
  renameMachine,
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
const ambientEl = document.getElementById("ambient");
const waterEl = document.getElementById("water");
const waterChip = document.getElementById("water-chip");
const busyChip = document.getElementById("busy-chip");
const machinePicker = document.getElementById("machine-picker");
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

// machines: lijst van de server, machineId: gekozen machine (onthouden in localStorage)
const MACHINE_KEY = "machine";
let state = { machines: [], machineId: localStorage.getItem(MACHINE_KEY), brewing: false };

const currentMachine = () => state.machines.find((m) => m.id === state.machineId);
const known = (value) => value !== null && value !== undefined;

// ---- UI updates ----
function render() {
  const m = currentMachine();
  tempEl.textContent = known(m?.temperature) ? m.temperature.toFixed(1) : "--";
  ambientEl.textContent = known(m?.ambient) ? m.ambient.toFixed(1) : "--";
  const water = m?.water;
  waterEl.textContent = known(water) ? Math.round(water) : "--";
  const level = known(water) ? Math.min(Math.max(water, 0), 100) / 100 : 0;
  jugWater.style.transform = `translateY(${(1 - level) * JUG_HEIGHT}px)`;
  const low = known(water) && water < 20;
  jugWave.classList.toggle("low", low);
  waterChip.classList.toggle("low", low);

  // Iemand anders is al aan het zetten op deze machine
  const busy = Boolean(m?.busy) && !state.brewing;
  busyChip.hidden = !busy;
  brewBtn.disabled = state.brewing || busy || !m;

  machinePicker.querySelectorAll(".drink-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.machine === state.machineId);
    btn.disabled = state.brewing; // niet wisselen tijdens het zetten
  });
}

// ---- Machinekeuze ----
function selectMachine(id) {
  state.machineId = id;
  localStorage.setItem(MACHINE_KEY, id);
  render();
}

// Knoppen alleen opnieuw opbouwen als er machines of namen veranderen
let pickerKey = "";
function renderPicker() {
  const key = JSON.stringify(state.machines.map((m) => [m.id, m.name]));
  if (key === pickerKey) return;
  pickerKey = key;
  machinePicker.replaceChildren(
    ...state.machines.map((m) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "drink-btn";
      btn.dataset.machine = m.id;
      btn.textContent = m.name;
      btn.addEventListener("click", () => selectMachine(m.id));
      return btn;
    }),
  );
  // Ene machine: geen keuze nodig
  machinePicker.hidden = state.machines.length < 2;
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
  const m = currentMachine();
  if (!m) return;

  if (known(m.water) && m.water < cups * WATER_PER_CUP) {
    statusEl.textContent = `Te weinig water in ${m.name}, vul het reservoir bij!`;
    return;
  }

  state.brewing = true;
  render();
  const what = `${cups} kopje(s) ${STRENGTH_LABELS[strength].toLowerCase()} ${DRINKS[drink].name} (${m.name})`;
  statusEl.textContent = `Bestelling versturen: ${what}...`;

  emptyCup();
  cupCaption.textContent = "Versturen…";

  let timing;
  try {
    timing = await sendBrewCommand({ machine: m.id, cups, strength, drink });
  } catch (err) {
    state.brewing = false;
    render();
    statusEl.textContent = `Zetten mislukt: ${err.message}`;
    cupCaption.textContent = "Mislukt";
    setCupLevel(0);
    return;
  }

  // Zoals de machine: doseren (servo) en vullen (relais) beginnen tegelijk
  const { dose_seconds: dose, fill_seconds: fill } = timing;
  const total = timing.total_seconds ?? Math.max(dose, fill);
  statusEl.textContent = `Bezig met ${what}...`;
  cupCaption.textContent = `Doseren & vullen… (${cups}×)`;
  setCupLevel(CUP_FULL, "brewing", fill);

  // Het deel dat het eerst klaar is, valt weg uit het onderschrift
  await delay(Math.min(dose, fill) * 1000);
  if (dose < fill) cupCaption.textContent = `Vullen… (${cups}×)`;
  else if (fill < dose) cupCaption.textContent = `Doseren… (${cups}×)`;
  await delay((total - Math.min(dose, fill)) * 1000);

  steam.classList.add("on");
  cupCaption.textContent = drink === "koffie" ? "Klaar! ☕" : "Klaar! 🍫";

  state.brewing = false;
  render();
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

document.querySelectorAll(".period-btn[data-period]").forEach((btn) => {
  btn.addEventListener("click", () => {
    period = btn.dataset.period;
    document
      .querySelectorAll(".period-btn[data-period]")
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

// ---- Machines een bijnaam geven (alleen admin) ----
const machinesPanel = document.getElementById("machines-panel");
const machineNames = document.getElementById("machine-names");

// Eén keer opbouwen per set machines, zodat het polsen niet door je typen heen schrijft
let namesKey = "";
function renderMachineNames() {
  if (!isAdmin) return;
  const key = state.machines.map((m) => m.id).join(",");
  if (key === namesKey) return;
  namesKey = key;
  machineNames.replaceChildren(
    ...state.machines.map((m) => {
      const form = document.createElement("form");
      form.className = "machine-name";
      const label = document.createElement("label");
      label.htmlFor = `machine-name-${m.id}`;
      label.textContent = `MQTT-id: ${m.id}`;
      const input = document.createElement("input");
      input.id = `machine-name-${m.id}`;
      input.value = m.name;
      input.maxLength = 40;
      input.required = true;
      const save = document.createElement("button");
      save.type = "submit";
      save.className = "period-btn";
      save.textContent = "Opslaan";
      const message = document.createElement("span");
      message.className = "message";
      form.append(label, input, save, message);

      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        save.disabled = true;
        message.classList.remove("error");
        message.textContent = "Opslaan…";
        try {
          const result = await renameMachine(m.id, input.value.trim());
          input.value = result.name;
          message.textContent = "Opgeslagen ✓";
          const machine = state.machines.find((x) => x.id === m.id);
          if (machine) machine.name = result.name;
          renderPicker();
          render();
        } catch (err) {
          message.classList.add("error");
          message.textContent = err.message;
        } finally {
          save.disabled = false;
        }
      });
      return form;
    }),
  );
}

if (isAdmin) machinesPanel.hidden = false;

// ---- Sensorwaarden ophalen ----
async function pollSensors() {
  try {
    const data = await fetchSensorData();
    state.machines = data.machines;
    if (!currentMachine() && state.machines.length) selectMachine(state.machines[0].id);
    renderPicker();
    renderMachineNames();
    render();
  } catch (err) {
    statusEl.textContent = "Geen verbinding met de server";
  }
}

render();
pollSensors();
loadStats();
setInterval(pollSensors, 2000);
