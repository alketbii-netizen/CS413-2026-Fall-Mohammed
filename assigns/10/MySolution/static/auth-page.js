import { AuthAdapter } from "./auth-adapter.js";
const auth = new AuthAdapter();
const form = document.getElementById("auth-form");
const msg = document.getElementById("auth-msg"), ok = document.getElementById("auth-ok");
form.onsubmit = async (e) => {
  e.preventDefault(); msg.hidden = true; ok.hidden = true;
  const u = document.getElementById("username").value, p = document.getElementById("password").value;
  try {
    if (form.dataset.mode === "register") {
      const r = await auth.register(u, p);
      ok.textContent = r.message; ok.hidden = false;
      setTimeout(() => { location.href = "/signin"; }, 1500);
    } else {
      await auth.login(u, p);
      location.href = "/studio/";
    }
  } catch (err) { msg.textContent = err.message; msg.hidden = false; }
};
