"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const brl = (v) => Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const hoje = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
const fmtDoc = (d) => { d = String(d || "").replace(/[^0-9A-Za-z]/g, "").toUpperCase();
  if (d.length === 11) return d.replace(/(\w{3})(\w{3})(\w{3})(\w{2})/, "$1.$2.$3-$4");
  if (d.length === 14) return d.replace(/(\w{2})(\w{3})(\w{3})(\w{4})(\w{2})/, "$1.$2.$3/$4-$5");
  return d; };

let PARAM = {}, CLIENTES = [];
const semAcento = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
// busca por nome, CPF/CNPJ (com ou sem máscara) ou nome de filho
function clienteCasa(c, termo) {
  const t = semAcento(termo).trim(); if (!t) return true;
  const dig = t.replace(/[^0-9a-z]/g, "");
  return semAcento(c.nome).includes(t) || (dig && semAcento(c.documento).includes(dig)) ||
    (c.filhos || []).some((f) => semAcento(f).includes(t));
}
const fmtCnae = (c) => { c = String(c || "").replace(/\D/g, ""); return c.length === 7 ? `${c.slice(0, 4)}-${c[4]}/${c.slice(5)}` : c; };

async function api(metodo, url, corpo) {
  if (metodo !== "GET" && corpo === undefined) corpo = {};
  const r = await fetch(url, { method: metodo, headers: corpo ? { "Content-Type": "application/json" } : {}, body: corpo ? JSON.stringify(corpo) : undefined });
  const js = await r.json().catch(() => ({}));
  if (r.status === 401 && js.login) { location.href = "/login"; throw new Error("Sessão expirada"); }
  if (!r.ok) throw Object.assign(new Error((js.erros || [r.statusText]).join("\n")), { erros: js.erros || [r.statusText] });
  return js;
}
function toast(msg, tipo = "ok") {
  const t = $("#toast"); t.textContent = msg; t.className = "mostrar " + tipo;
  clearTimeout(t._h); t._h = setTimeout(() => (t.className = ""), 4000);
}

// ---------- abas ----------
$$("nav button").forEach((b) => b.addEventListener("click", () => abrirAba(b.dataset.aba)));
function abrirAba(nome) {
  $$("nav button").forEach((b) => b.classList.toggle("ativo", b.dataset.aba === nome));
  $$(".aba").forEach((s) => s.classList.toggle("ativa", s.id === "aba-" + nome));
  ({ notas: carregarNotas, clientes: carregarClientes, parametros: carregarParametros, usuarios: carregarUsuarios, emitir: prepararEmissao })[nome]?.();
}

// ---------- emitir ----------
async function prepararEmissao() {
  [PARAM, CLIENTES] = await Promise.all([api("GET", "/api/parametros"), api("GET", "/api/clientes")]);
  montarSelectClientes();
  $("#e-data").value = hoje();
  if (!$("#e-aliquota").value) $("#e-aliquota").value = PARAM.aliquota_padrao ?? "";
  if (!$("#e-ctribnac").value) $("#e-ctribnac").value = PARAM.ctribnac_padrao || "";
  if (!$("#e-cnbs").value) $("#e-cnbs").value = PARAM.cnbs_padrao || "";
  if (!$("#e-desc").value) $("#e-desc").value = PARAM.descricao_padrao || "";
  infoAliquota(); calcularIss(); seloAmbiente();
}
function montarSelectClientes() {
  const sel = $("#e-cliente"), atual = sel.value, termo = $("#e-busca").value;
  const lista = CLIENTES.filter((c) => clienteCasa(c, termo));
  const rotulo = (c) => `${esc(c.nome)} — ${esc(c.documento_formatado)}` +
    (PARAM.cnae_educacao && c.filhos?.length ? ` · filhos: ${esc(c.filhos.join(", "))}` : "");
  sel.innerHTML = `<option value="">${termo ? `— ${lista.length} encontrado(s) —` : "— selecione —"}</option>` +
    lista.map((c) => `<option value="${c.id}">${rotulo(c)}</option>`).join("");
  if (lista.some((c) => String(c.id) === atual)) sel.value = atual;
  else if (termo && lista.length === 1) { sel.value = lista[0].id; sel.dispatchEvent(new Event("change")); }
  mostrarFilhosSelecionado();
}
function mostrarFilhosSelecionado() {
  const c = CLIENTES.find((x) => String(x.id) === $("#e-cliente").value);
  $("#e-filhos").textContent = PARAM.cnae_educacao && c?.filhos?.length ? "Filhos: " + c.filhos.join(", ") : "";
}
$("#e-busca").addEventListener("input", montarSelectClientes);
function infoAliquota() {
  const msgs = { 2: "MEI: alíquota não vai no XML.", };
  const p = PARAM, op = +p.op_simp_nac, ret = +p.tp_ret_issqn, conv = p.municipio_conveniado !== false && p.municipio_conveniado !== "false";
  let vai;
  if (p.envio_paliq === "sempre") vai = true; else if (p.envio_paliq === "nunca") vai = false;
  else if (op === 2 || +p.trib_issqn !== 1 || +p.reg_esp_trib !== 0) vai = false;
  else if (op === 1) vai = !conv; else vai = (+p.reg_ap_trib_sn || 1) === 1 ? [2, 3].includes(ret) : !conv;
  $("#e-aliq-info").textContent = msgs[op] || (vai ? "Será enviada no XML (pAliq)." : "Informativa: a Sefin aplica a alíquota parametrizada pelo município.");
}
function calcularIss() {
  const v = parseFloat($("#e-valor").value) || 0, a = parseFloat($("#e-aliquota").value) || 0;
  $("#e-iss").textContent = brl(Math.round(v * a) / 100);
}
["#e-valor", "#e-aliquota"].forEach((s) => $(s).addEventListener("input", calcularIss));
$("#e-cliente").addEventListener("change", (ev) => {
  const c = CLIENTES.find((x) => String(x.id) === ev.target.value);
  mostrarFilhosSelecionado();
  if (!c) return;
  $("#e-nome").value = c.nome; $("#e-doc").value = c.documento_formatado;
  $("#e-valor").value = c.valor_padrao || "";
  $("#e-desc").value = c.descricao_servico || PARAM.descricao_padrao || "";
  calcularIss();
});
function entradaEmissao() {
  return { cliente_id: $("#e-cliente").value || null, tomador_nome: $("#e-nome").value, tomador_doc: $("#e-doc").value,
    valor: $("#e-valor").value, aliquota: $("#e-aliquota").value, ctribnac: $("#e-ctribnac").value,
    cnbs: $("#e-cnbs").value, descricao: $("#e-desc").value };
}
function mostrarErros(alvo, titulo, erros) {
  alvo.innerHTML = `<div class="alerta erro"><strong>${esc(titulo)}</strong><ul>${(erros || []).map((e) => `<li>${esc(typeof e === "string" ? e : `${e.codigo} — ${e.descricao} ${e.complemento || ""}`)}</li>`).join("")}</ul></div>`;
}
$("#btn-previa").addEventListener("click", async () => {
  try {
    const r = await api("POST", "/api/notas/previa", entradaEmissao());
    abrirXml(`Prévia da DPS ${r.assinado ? "(assinada)" : "(sem assinatura — certificado não configurado)"} · XSD: ${r.xsd}`, r.xml);
  } catch (e) { mostrarErros($("#resultado"), "Corrija antes de transmitir:", e.erros); }
});
$("#form-emitir").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const amb = +PARAM.ambiente === 1 ? "PRODUÇÃO (com validade fiscal)" : "produção restrita (teste)";
  if (!confirm(`Transmitir a NFS-e para ${$("#e-nome").value} no valor de ${brl($("#e-valor").value)}?\nAmbiente: ${amb}`)) return;
  const btn = $("#btn-emitir"); btn.disabled = true; btn.textContent = "Transmitindo…";
  try {
    const r = await api("POST", "/api/notas", entradaEmissao());
    if (r.status === "autorizada") {
      $("#resultado").innerHTML = `<div class="alerta ok"><strong>NFS-e autorizada${r.numero_nfse ? " nº " + esc(r.numero_nfse) : ""}.</strong>
        <div>Chave de acesso: <code>${esc(r.chave_acesso)}</code></div>
        ${r.alertas?.length ? `<div>Alertas: ${r.alertas.map((a) => esc(a.codigo + " " + a.descricao)).join("; ")}</div>` : ""}
        <div class="acoes"><a href="/api/notas/${r.id}/xml?tipo=nfse">Baixar XML da NFS-e</a></div></div>`;
      $("#e-cliente").value = ""; ["#e-nome", "#e-doc", "#e-valor"].forEach((s) => ($(s).value = "")); calcularIss();
      toast("NFS-e autorizada");
    } else mostrarErros($("#resultado"), r.status === "erro" ? "Falha na comunicação — a nota pode ser reenviada em “Notas emitidas”." : "DPS rejeitada pela Sefin Nacional:", r.erros);
  } catch (e) { mostrarErros($("#resultado"), "Não foi possível transmitir:", e.erros); }
  finally { btn.disabled = false; btn.textContent = "Transmitir NFS-e"; }
});

// ---------- notas ----------
const SITUACAO = { autorizada: "Autorizada", rejeitada: "Rejeitada", erro: "Erro", pendente: "Pendente" };
async function carregarNotas() {
  const ns = await api("GET", "/api/notas");
  $("#t-notas tbody").innerHTML = ns.length ? ns.map((n) => `<tr>
    <td data-label="#">${n.id}</td><td data-label="Data">${esc(n.data_emissao.split("-").reverse().join("/"))}</td>
    <td data-label="Cliente"><div>${esc(n.tomador_nome)}<br><small>${esc(n.tomador_doc_formatado)}</small></div></td>
    <td data-label="Valor" class="num">${brl(n.valor)}</td><td data-label="DPS"><div>${esc(n.serie)}/${n.ndps}${+n.ambiente === 2 ? ' <span class="tag">teste</span>' : ""}</div></td>
    <td data-label="NFS-e">${esc(n.numero_nfse || "—")}</td>
    <td data-label="Situação"><div><span class="st ${n.status}">${SITUACAO[n.status] || n.status}</span>${n.mensagem && n.status !== "autorizada" ? `<br><small class="msg">${esc(n.mensagem)}</small>` : ""}</div></td>
    <td data-label="Emitida por">${esc(n.emitido_por || "—")}</td>
    <td class="acoes-linha">
      <button class="sec mini" data-ver="${n.id}">DPS</button>
      ${n.status === "autorizada" ? `<a class="mini" href="/api/notas/${n.id}/xml?tipo=nfse">XML NFS-e</a>` : ""}
      ${["rejeitada", "erro"].includes(n.status) ? `<button class="mini" data-reenviar="${n.id}">Reenviar</button>` : ""}
    </td></tr>`).join("") : '<tr><td colspan="9" class="vazio">Nenhuma nota emitida ainda.</td></tr>';
}
$("#t-notas").addEventListener("click", async (ev) => {
  const ver = ev.target.dataset.ver, re = ev.target.dataset.reenviar;
  if (ver) { const n = await api("GET", `/api/notas/${ver}`); abrirXml(`DPS ${n.id_dps}`, n.xml_dps || "(não gerado)"); }
  if (re && confirm("Consultar a Sefin e reenviar esta DPS?")) {
    ev.target.disabled = true;
    try { const r = await api("POST", `/api/notas/${re}/reenviar`); toast(r.status === "autorizada" ? "NFS-e autorizada" : "Ainda rejeitada: " + (r.erros || []).map((e) => e.codigo).join(", "), r.status === "autorizada" ? "ok" : "erro"); }
    catch (e) { toast(e.message, "erro"); }
    carregarNotas();
  }
});

// ---------- clientes ----------
async function carregarClientes() {
  [PARAM, CLIENTES] = await Promise.all([api("GET", "/api/parametros"), api("GET", "/api/clientes")]);
  $("#c-filhos-box").hidden = !PARAM.cnae_educacao;
  $("#t-clientes").classList.toggle("sem-filhos", !PARAM.cnae_educacao);
  $("#c-busca").placeholder = PARAM.cnae_educacao ? "Pesquisar: nome, CPF/CNPJ ou filho" : "Pesquisar: nome ou CPF/CNPJ";
  if (!$("#c-filhos").children.length) linhaFilho("");
  desenharClientes();
}
function desenharClientes() {
  const lista = CLIENTES.filter((c) => clienteCasa(c, $("#c-busca").value));
  $("#t-clientes tbody").innerHTML = lista.length ? lista.map((c) => `<tr>
    <td data-label="Nome"><strong>${esc(c.nome)}</strong></td><td data-label="CPF/CNPJ">${esc(c.documento_formatado)}</td>
    <td data-label="Filhos" class="col-filhos">${esc((c.filhos || []).join(", ")) || "—"}</td>
    <td data-label="Valor da nota" class="num">${brl(c.valor_padrao)}</td><td data-label="E-mail">${esc(c.email || "—")}</td>
    <td class="acoes-linha"><button class="sec mini" data-editar="${c.id}">Editar</button><button class="sec mini" data-excluir="${c.id}">Excluir</button></td>
  </tr>`).join("") : `<tr><td colspan="6" class="vazio">${CLIENTES.length ? "Nenhum cliente encontrado." : "Nenhum cliente cadastrado."}</td></tr>`;
}
$("#c-busca").addEventListener("input", desenharClientes);
function linhaFilho(nome) {
  const div = document.createElement("div"); div.className = "filho";
  div.innerHTML = `<input maxlength="150" placeholder="Nome completo do filho(a)" value="${esc(nome)}"><button type="button" class="sec mini" title="Remover" aria-label="Remover">✕</button>`;
  div.querySelector("button").addEventListener("click", () => { div.remove(); if (!$("#c-filhos").children.length) linhaFilho(""); });
  $("#c-filhos").appendChild(div); return div;
}
function definirFilhos(lista) { $("#c-filhos").innerHTML = ""; (lista.length ? lista : [""]).forEach(linhaFilho); }
$("#c-add-filho").addEventListener("click", () => linhaFilho("").querySelector("input").focus());
$("#t-clientes").addEventListener("click", async (ev) => {
  const ed = ev.target.dataset.editar, ex = ev.target.dataset.excluir;
  if (ed) { const c = CLIENTES.find((x) => String(x.id) === ed);
    $("#c-id").value = c.id; $("#c-nome").value = c.nome; $("#c-doc").value = c.documento_formatado; $("#c-valor").value = c.valor_padrao;
    $("#c-email").value = c.email || ""; $("#c-desc").value = c.descricao_servico || ""; definirFilhos(c.filhos || []);
    $("#form-cliente").scrollIntoView({ behavior: "smooth" }); $("#c-nome").focus({ preventScroll: true }); }
  if (ex && confirm("Excluir este cliente? (clientes com notas são apenas inativados)")) {
    const r = await api("DELETE", `/api/clientes/${ex}`); toast(r.resultado === "inativado" ? "Cliente inativado" : "Cliente excluído"); carregarClientes(); }
});
$("#c-limpar").addEventListener("click", () => { $("#form-cliente").reset(); $("#c-id").value = ""; definirFilhos([]); });
$("#c-doc").addEventListener("blur", (e) => (e.target.value = fmtDoc(e.target.value)));
$("#e-doc").addEventListener("blur", (e) => (e.target.value = fmtDoc(e.target.value)));
$("#form-cliente").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const id = $("#c-id").value;
  const d = { nome: $("#c-nome").value, documento: $("#c-doc").value, valor_padrao: $("#c-valor").value || 0, email: $("#c-email").value, descricao_servico: $("#c-desc").value };
  if (PARAM.cnae_educacao) d.filhos = $$("#c-filhos input").map((i) => i.value.trim()).filter(Boolean);
  try { await api(id ? "PUT" : "POST", id ? `/api/clientes/${id}` : "/api/clientes", d); toast("Cliente salvo"); $("#form-cliente").reset(); $("#c-id").value = ""; definirFilhos([]); carregarClientes(); }
  catch (e) { toast(e.message, "erro"); }
});

// ---------- parâmetros ----------
async function carregarParametros() {
  PARAM = await api("GET", "/api/parametros");
  const f = $("#form-param");
  for (const el of f.elements) if (el.name && el.name in PARAM) el.value = String(PARAM[el.name] ?? "");
  f.elements.prestador_doc.value = fmtDoc(PARAM.prestador_doc);
  f.elements.cnae_principal.value = fmtCnae(PARAM.cnae_principal);
  carregarCert(); seloAmbiente();
}
$("#form-param").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = {};
  for (const el of ev.target.elements) {
    if (!el.name) continue;
    let v = el.value;
    if (["ambiente", "op_simp_nac", "reg_ap_trib_sn", "reg_esp_trib", "trib_issqn", "tp_ret_issqn", "proximo_ndps"].includes(el.name)) v = parseInt(v, 10);
    else if (el.name === "aliquota_padrao") v = parseFloat(v || 0);
    else if (el.name === "municipio_conveniado") v = v === "true";
    d[el.name] = v;
  }
  if (d.ambiente === 1 && +PARAM.ambiente !== 1 && !confirm("Mudar para PRODUÇÃO? As notas passam a ter validade fiscal.")) return;
  try { PARAM = await api("PUT", "/api/parametros", d); ev.target.elements.cnae_principal.value = fmtCnae(PARAM.cnae_principal);
    toast(PARAM.cnae_educacao ? "Parâmetros salvos. Cadastro de filhos liberado em Clientes." : "Parâmetros salvos"); seloAmbiente(); }
  catch (e) { toast(e.message, "erro"); }
});
async function carregarCert() {
  const c = await api("GET", "/api/certificado");
  $("#cert-info").innerHTML = !c.configurado ? '<div class="alerta aviso">Nenhum certificado enviado. Ele é necessário para assinar a DPS e autenticar na Sefin.</div>'
    : c.erro ? `<div class="alerta erro">${esc(c.erro)}</div>`
    : `<div class="alerta ${c.vencido ? "erro" : c.dias_restantes < 30 ? "aviso" : "ok"}"><strong>${esc(c.titular)}</strong><br>
       Válido até ${new Date(c.valido_ate).toLocaleDateString("pt-BR")} (${c.vencido ? "VENCIDO" : c.dias_restantes + " dias"})</div>`;
}
$("#form-cert").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const arq = $("#cert-arq").files[0]; if (!arq) return;
  const b64 = await new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result.split(",")[1]); fr.readAsDataURL(arq); });
  try { await api("POST", "/api/certificado", { arquivo_base64: b64, senha: $("#cert-senha").value }); toast("Certificado instalado"); $("#form-cert").reset(); carregarCert(); carregarParametros(); }
  catch (e) { toast(e.message, "erro"); }
});

// ---------- util ----------
function seloAmbiente() {
  const prod = +PARAM.ambiente === 1, s = $("#selo-ambiente");
  s.textContent = prod ? "PRODUÇÃO" : "PRODUÇÃO RESTRITA"; s.className = "selo " + (prod ? "prod" : "teste");
}
function abrirXml(titulo, xml) {
  $("#dlg-titulo").textContent = titulo;
  $("#dlg-conteudo").textContent = String(xml).replace(/></g, ">\n<");
  $("#dlg-xml").showModal();
}

// ---------- conta / usuários ----------
let EU = {};
async function carregarEu() {
  EU = await api("GET", "/api/eu");
  const admin = EU.perfil === "admin";
  $$(".so-admin").forEach((el) => (el.hidden = !admin));
  $("#conta").hidden = !EU.login_exigido;
  $("#conta-nome").textContent = EU.nome?.split(" ")[0] || EU.login;
  $("#conta-perfil").textContent = `${EU.nome} (${EU.login}) · ${admin ? "Administrador" : "Emissor"}`;
  $("#btn-minha-senha").hidden = !EU.id;
}
$("#conta-btn").addEventListener("click", (ev) => { ev.stopPropagation(); $("#conta-menu").hidden = !$("#conta-menu").hidden; });
document.addEventListener("click", (ev) => { if (!ev.target.closest("#conta-menu")) $("#conta-menu").hidden = true; });
$("#btn-sair").addEventListener("click", async () => { await api("POST", "/api/logout", {}).catch(() => {}); location.href = "/login"; });
$("#btn-minha-senha").addEventListener("click", () => { $("#form-minha-senha").reset(); $("#conta-menu").hidden = true; $("#dlg-senha").showModal(); });
$("#form-minha-senha").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if ($("#ms-nova").value !== $("#ms-nova2").value) return toast("As senhas novas não conferem.", "erro");
  try { await api("PUT", "/api/eu/senha", { atual: $("#ms-atual").value, nova: $("#ms-nova").value }); $("#dlg-senha").close(); toast("Senha alterada"); }
  catch (e) { toast(e.message, "erro"); }
});

let USUARIOS = [];
const fmtDataHora = (s) => (s ? s.replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, "$3/$2/$1 $4") : "—");
async function carregarUsuarios() {
  USUARIOS = await api("GET", "/api/usuarios");
  $("#t-usuarios tbody").innerHTML = USUARIOS.length ? USUARIOS.map((u) => `<tr class="${u.ativo ? "" : "inativo"}">
    <td data-label="Nome">${esc(u.nome)}${u.id === EU.id ? ' <span class="tag">você</span>' : ""}</td>
    <td data-label="Login">${esc(u.login)}</td>
    <td data-label="Perfil">${u.perfil === "admin" ? "Administrador" : "Emissor"}</td>
    <td data-label="Situação">${u.ativo ? "Ativo" : "Inativo"}</td>
    <td data-label="Último acesso">${fmtDataHora(u.ultimo_acesso)}</td>
    <td class="acoes-linha"><button class="sec mini" data-editar-u="${u.id}">Editar</button>
      ${u.id !== EU.id ? `<button class="sec mini" data-excluir-u="${u.id}">Excluir</button>` : ""}</td></tr>`).join("")
    : '<tr><td colspan="6" class="vazio">Nenhum usuário cadastrado.</td></tr>';
}
function limparUsuario() {
  $("#form-usuario").reset(); $("#u-id").value = ""; $("#u-login").readOnly = false;
  $("#u-titulo").textContent = "Novo usuário"; $("#u-senha-rot").textContent = "Senha inicial *";
  $("#u-senha").required = true; $("#u-ativo-box").hidden = true;
}
$("#u-cancelar").addEventListener("click", limparUsuario);
$("#t-usuarios").addEventListener("click", async (ev) => {
  const ed = ev.target.dataset.editarU, ex = ev.target.dataset.excluirU;
  if (ed) {
    const u = USUARIOS.find((x) => String(x.id) === ed);
    $("#u-id").value = u.id; $("#u-nome").value = u.nome; $("#u-login").value = u.login; $("#u-login").readOnly = true;
    $("#u-perfil").value = u.perfil; $("#u-ativo").checked = !!u.ativo; $("#u-ativo-box").hidden = false;
    $("#u-senha").value = ""; $("#u-senha").required = false;
    $("#u-senha-rot").textContent = "Nova senha (deixe em branco para manter)"; $("#u-titulo").textContent = `Editar usuário: ${u.login}`;
    $("#form-usuario").scrollIntoView({ behavior: "smooth" });
  }
  if (ex && confirm("Excluir este usuário? Se ele já emitiu notas, será apenas inativado para manter o histórico.")) {
    try { const r = await api("DELETE", `/api/usuarios/${ex}`); toast(r.resultado === "inativado" ? "Usuário inativado (tem notas emitidas)" : "Usuário excluído"); carregarUsuarios(); }
    catch (e) { toast(e.message, "erro"); }
  }
});
$("#form-usuario").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const id = $("#u-id").value;
  const d = { nome: $("#u-nome").value.trim(), perfil: $("#u-perfil").value };
  if ($("#u-senha").value) d.senha = $("#u-senha").value;
  if (id) d.ativo = $("#u-ativo").checked; else d.login = $("#u-login").value.trim().toLowerCase();
  try { await api(id ? "PUT" : "POST", id ? `/api/usuarios/${id}` : "/api/usuarios", d); toast("Usuário salvo"); limparUsuario();
    if (!EU.login_exigido) { alert("Usuário criado. A partir de agora o sistema exige login — entre com o usuário que você acabou de cadastrar."); location.href = "/login"; return; }
    carregarUsuarios(); }
  catch (e) { toast(e.message, "erro"); }
});

carregarEu().then(prepararEmissao).catch((e) => toast(e.message, "erro"));
