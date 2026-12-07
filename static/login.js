"use strict";
document.getElementById("form-login").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = document.getElementById("l-btn"), err = document.getElementById("l-erro");
  btn.disabled = true; err.hidden = true;
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ login: document.getElementById("l-login").value.trim(), senha: document.getElementById("l-senha").value }) });
    const js = await r.json().catch(() => ({}));
    if (r.ok) { location.href = "/"; return; }
    err.textContent = (js.erros || ["Não foi possível entrar."]).join(" "); err.hidden = false;
  } catch { err.textContent = "Sem conexão com o servidor."; err.hidden = false; }
  btn.disabled = false;
});
