import { sendBrewCommand, fetchSensorData, fetchStats, getToken, getUser, logout } from "./api.js";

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
const MIN_BREW_MS = 4000; // duur van de vul-animatie

const STRENGTH_LABELS = { 1: "Mild", 2: "Medium", 3: "Sterk" };
const DRINKS = {
  koffie: { name: "koffie", button: "Koffie zetten", done: "Je koffie is klaar! ☕" },
  choco: { name: "warme choco", button: "Warme choco maken", done: "Je warme choco is klaar! 🍫" },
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
function setCupLevel(level, mode = "") {
  cupFill.classList.remove("no-anim", "brewing");
  if (mode) cupFill.classList.add(mode);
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
    document.querySelectorAll(".drink-btn").forEach((b) => b.classList.toggle("active", b === btn));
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
  statusEl.textContent = `Bezig met ${cups} kopje(s) ${STRENGTH_LABELS[strength].toLowerCase()} ${DRINKS[drink].name}...`;

  emptyCup();
  cupCaption.textContent = `Bezig… (${cups}×)`;
  setCupLevel(CUP_FULL, "brewing");

  try {
    await Promise.all([sendBrewCommand({ cups, strength, drink }), delay(MIN_BREW_MS)]);
  } catch (err) {
    state.brewing = false;
    brewBtn.disabled = false;
    statusEl.textContent = "Zetten mislukt, probeer opnieuw";
    cupCaption.textContent = "Mislukt";
    setCupLevel(0);
    return;
  }

  steam.classList.add("on");
  cupCaption.textContent = drink === "koffie" ? "Klaar! ☕" : "Klaar! 🍫";

  state.brewing = false;
  brewBtn.disabled = false;
  statusEl.textContent = DRINKS[drink].done;
  pollSensors();
  loadStats();
});

// ---- Grafiek: koffieverbruik ----
let chart = null;
let period = "day";

async function loadStats() {
  if (typeof Chart === "undefined") return; // Chart.js (CDN) not loaded
  try {
    const data = await fetchStats(period);
    const labels = data.labels.map((l) => (period === "hour" ? l.slice(11) : l.slice(5)));
    if (!chart) {
      chart = new Chart(document.getElementById("usage-chart"), {
        type: "bar",
        data: { labels, datasets: [{ label: "Kopjes", data: data.cups, backgroundColor: "#6f4e37", borderRadius: 4 }] },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { y: { beginAtZero: true, ticks: { precision: 0 }, title: { display: true, text: "Kopjes" } } },
        },
      });
    } else {
      chart.data.labels = labels;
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
    document.querySelectorAll(".period-btn").forEach((b) => b.classList.toggle("active", b === btn));
    loadStats();
  });
});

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
