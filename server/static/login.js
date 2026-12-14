import { login, getToken } from "./api.js";

const form = document.getElementById("login-form");
const errorEl = document.getElementById("login-error");
const btn = document.getElementById("login-btn");

if (getToken()) window.location.replace("/"); // al ingelogd

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorEl.textContent = "";
  btn.disabled = true;
  try {
    await login(form.username.value, form.password.value);
    window.location.replace("/");
  } catch (err) {
    errorEl.textContent = err.message;
    form.password.value = "";
    form.password.focus();
  } finally {
    btn.disabled = false;
  }
});
