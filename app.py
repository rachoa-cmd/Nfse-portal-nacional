"""Sistema web para emissão de NFS-e no padrão nacional (Sefin Nacional).

Uso:  python app.py   →  http://localhost:5000
Variáveis opcionais: NFSE_USUARIO / NFSE_SENHA (administrador inicial e acesso de recuperação),
NFSE_PORTA, NFSE_HOST, NFSE_DATA_DIR, NFSE_CA_BUNDLE (cadeia de CAs para o TLS com a Sefin),
NFSE_TIMEOUT, NFSE_COOKIE_SEGURO=1 (cookie só por HTTPS; use atrás de proxy com TLS).

Login: com usuários cadastrados (ou NFSE_USUARIO definido) o acesso exige login por sessão.
Sem nenhum dos dois (uso local num único computador) o sistema abre direto como administrador.
"""
import base64
import datetime
import hmac
import io
import os
import secrets
import threading
import time

from flask import Flask, g, jsonify, redirect, request, send_file, send_from_directory, session

from nfse import certificado, db, dps, emissao, sefin, usuarios
from nfse import validacao as v

app = Flask(__name__, static_folder="static", static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
db.inicializar()
usuarios.inicializar()

USUARIO, SENHA = os.environ.get("NFSE_USUARIO"), os.environ.get("NFSE_SENHA")


def _chave_secreta() -> bytes:
    caminho = os.path.join(db.DATA_DIR, ".chave_sessao")
    if not os.path.exists(caminho):
        os.makedirs(db.DATA_DIR, exist_ok=True)
        fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    with open(caminho, "rb") as f:
        return f.read()


app.secret_key = _chave_secreta()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("NFSE_COOKIE_SEGURO") == "1",
    SESSION_COOKIE_NAME="nfse_sessao",
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=12),
)

# administrador inicial: na primeira execução, cria o usuário do NFSE_USUARIO no banco
if USUARIO and SENHA and usuarios.contar() == 0:
    try:
        usuarios.criar("Administrador", USUARIO, SENHA, "admin")
    except usuarios.UsuarioErro:
        pass  # login fora do padrão: continua valendo só como acesso de recuperação

ROTAS_PUBLICAS = {"/login", "/api/login", "/style.css", "/logo.png", "/favicon.png", "/login.js"}
ROTAS_ADMIN = ("/api/usuarios", "/api/certificado")

# --- limite de tentativas de login (por IP) ---
_falhas, _falhas_lock = {}, threading.Lock()
LIMITE_FALHAS, JANELA = 8, 15 * 60


def _ip():
    # atrás do Caddy (127.0.0.1) o IP real vem no X-Forwarded-For
    if request.remote_addr in ("127.0.0.1", "::1") and request.headers.get("X-Forwarded-For"):
        return request.headers["X-Forwarded-For"].split(",")[0].strip()
    return request.remote_addr or "?"


def _bloqueado(ip) -> bool:
    agora = time.time()
    with _falhas_lock:
        lst = [t for t in _falhas.get(ip, []) if agora - t < JANELA]
        _falhas[ip] = lst
        return len(lst) >= LIMITE_FALHAS


def _registrar_falha(ip):
    with _falhas_lock:
        _falhas.setdefault(ip, []).append(time.time())


def login_exigido() -> bool:
    return bool(USUARIO) or usuarios.contar() > 0


def _usuario_da_sessao():
    if not login_exigido():
        return {"id": 0, "login": "local", "nome": "Uso local", "perfil": "admin", "local": True}
    if session.get("recuperacao") and USUARIO and session.get("login") == USUARIO:
        return {"id": 0, "login": USUARIO, "nome": "Acesso de recuperação", "perfil": "admin", "recuperacao": True}
    uid = session.get("uid")
    if not uid:
        return None
    r = usuarios.obter(uid)
    if not r or not r["ativo"] or session.get("v") != usuarios.versao_sessao(r):
        session.clear()
        return None
    return {"id": r["id"], "login": r["login"], "nome": r["nome"], "perfil": r["perfil"]}


@app.before_request
def autenticar():
    if request.path in ROTAS_PUBLICAS:
        return None
    g.usuario = _usuario_da_sessao()
    if g.usuario is None:
        if request.path.startswith("/api/"):
            return jsonify({"erros": ["Sessão expirada. Entre novamente."], "login": True}), 401
        return redirect("/login")
    # proteção contra envio de formulário de outro site: alterações só via JSON
    if request.method in ("POST", "PUT") and request.path.startswith("/api/") \
            and not (request.content_type or "").startswith("application/json"):
        return jsonify({"erros": ["Requisição inválida."]}), 415
    eh_admin = g.usuario["perfil"] == "admin"
    if not eh_admin and (request.path.startswith(ROTAS_ADMIN) and not (
            request.path == "/api/certificado" and request.method == "GET")):
        return jsonify({"erros": ["Acesso permitido só para administradores."]}), 403
    if not eh_admin and request.path == "/api/parametros" and request.method != "GET":
        return jsonify({"erros": ["Acesso permitido só para administradores."]}), 403
    return None


@app.get("/login")
def pagina_login():
    if not login_exigido():
        return redirect("/")
    return send_from_directory(app.static_folder, "login.html")


@app.post("/api/login")
def api_login():
    ip = _ip()
    if _bloqueado(ip):
        return jsonify({"erros": ["Muitas tentativas. Aguarde 15 minutos e tente de novo."]}), 429
    d = request.get_json(force=True, silent=True) or {}
    login, senha = (d.get("login") or "").strip(), d.get("senha") or ""
    r = usuarios.autenticar(login, senha)
    session.clear()
    if r:
        session.permanent = True
        session.update(uid=r["id"], v=usuarios.versao_sessao(r))
        return jsonify({"ok": True})
    if USUARIO and SENHA and hmac.compare_digest(login, USUARIO) and hmac.compare_digest(senha, SENHA):
        session.permanent = True
        session.update(recuperacao=True, login=USUARIO)
        return jsonify({"ok": True})
    _registrar_falha(ip)
    return jsonify({"erros": ["Usuário ou senha incorretos."]}), 401


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/eu")
def api_eu():
    return jsonify({**g.usuario, "login_exigido": login_exigido()})


@app.put("/api/eu/senha")
def api_minha_senha():
    if not g.usuario.get("id"):
        return erro("Este acesso não tem senha própria para alterar.")
    d = request.get_json(force=True) or {}
    r = usuarios.obter(g.usuario["id"])
    if not usuarios.autenticar(r["login"], d.get("atual") or ""):
        return erro("Senha atual incorreta.")
    try:
        usuarios.definir_senha(r["id"], d.get("nova") or "")
    except usuarios.UsuarioErro as e:
        return erro(e.erros)
    session["v"] = usuarios.versao_sessao(usuarios.obter(r["id"]))
    return jsonify({"ok": True})


# ---------------- usuários (somente admin) ----------------
@app.get("/api/usuarios")
def get_usuarios():
    return jsonify(usuarios.listar())


@app.post("/api/usuarios")
def post_usuario():
    d = request.get_json(force=True) or {}
    try:
        return jsonify(usuarios.criar(d.get("nome"), d.get("login"), d.get("senha"), d.get("perfil") or "emissor")), 201
    except usuarios.UsuarioErro as e:
        return erro(e.erros)


@app.put("/api/usuarios/<int:uid>")
def put_usuario(uid):
    d = request.get_json(force=True) or {}
    try:
        u = usuarios.atualizar(uid, d.get("nome"), d.get("perfil"), d.get("ativo"))
        if d.get("senha"):
            usuarios.definir_senha(uid, d["senha"])
        return jsonify(u)
    except usuarios.UsuarioErro as e:
        return erro(e.erros)


@app.delete("/api/usuarios/<int:uid>")
def delete_usuario(uid):
    if uid == g.usuario.get("id"):
        return erro("Você não pode excluir o próprio usuário.")
    try:
        return jsonify({"resultado": usuarios.excluir(uid)})
    except usuarios.UsuarioErro as e:
        return erro(e.erros)


def erro(msgs, status=400):
    return jsonify({"erros": msgs if isinstance(msgs, list) else [msgs]}), status


@app.errorhandler(emissao.EmissaoErro)
@app.errorhandler(dps.DPSErro)
def _erro_negocio(e):
    return erro(e.erros)


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


# ---------------- parâmetros ----------------
@app.get("/api/parametros")
def get_parametros():
    p = db.obter_parametros()
    p["cert_senha"] = "********" if p.get("cert_senha") else ""
    p["cnae_educacao"] = v.cnae_educacao(p.get("cnae_principal", ""))
    return jsonify(p)


@app.put("/api/parametros")
def put_parametros():
    d = request.get_json(force=True) or {}
    d.pop("cert_senha", None)  # senha só é gravada junto com o certificado
    d.pop("cnae_educacao", None)
    erros = []
    if "cnae_principal" in d:
        d["cnae_principal"] = v.somente_digitos(d["cnae_principal"])
        if d["cnae_principal"] and not v.cnae_valido(d["cnae_principal"]):
            erros.append("CNAE principal deve ter 7 dígitos, ex.: 8513-9/00.")
    if d.get("prestador_doc"):
        d["prestador_doc"] = v.normalizar_doc(d["prestador_doc"])
        if not v.tipo_doc(d["prestador_doc"]):
            erros.append("CPF/CNPJ do prestador inválido.")
    for campo in ("cod_municipio_emissor", "cod_municipio_prestacao"):
        if d.get(campo) and not v.cod_ibge_valido(d[campo]):
            erros.append(f"{campo}: código IBGE deve ter 7 dígitos.")
    if d.get("ctribnac_padrao") and not v.ctribnac_valido(v.somente_digitos(d["ctribnac_padrao"])):
        erros.append("Código de tributação nacional padrão deve ter 6 dígitos.")
    if "serie" in d:
        try:
            if not 1 <= int(d["serie"]) <= 49999:
                raise ValueError
            d["serie"] = str(int(d["serie"]))
        except (TypeError, ValueError):
            erros.append("Série deve estar entre 1 e 49999 (faixa de aplicativo próprio).")
    if erros:
        return erro(erros)
    for k in ("ctribnac_padrao", "ctribmun_padrao", "cnbs_padrao"):
        if k in d:
            d[k] = v.somente_digitos(d[k])
    db.salvar_parametros(d)
    return get_parametros()


@app.get("/api/certificado")
def get_certificado():
    try:
        c = certificado.carregar(db.obter_parametros().get("cert_senha", ""))
    except certificado.CertificadoErro as e:
        return jsonify({"configurado": True, "erro": str(e)})
    return jsonify({"configurado": False} if c is None else {"configurado": True, **c.info()})


@app.post("/api/certificado")
def post_certificado():
    d = request.get_json(force=True) or {}
    try:
        pfx = base64.b64decode(d.get("arquivo_base64", ""))
        c = certificado.salvar(pfx, d.get("senha", ""))
    except (ValueError, certificado.CertificadoErro) as e:
        return erro(str(e))
    db.salvar_parametros({"cert_senha": d.get("senha", "")})
    info = c.info()
    p = db.obter_parametros()
    if info["documento"] and not p.get("prestador_doc"):
        db.salvar_parametros({"prestador_doc": info["documento"]})
    return jsonify({"configurado": True, **info})


# ---------------- clientes ----------------
def _validar_cliente(d):
    d = {
        "nome": (d.get("nome") or "").strip(),
        "documento": v.normalizar_doc(d.get("documento")),
        "email": (d.get("email") or "").strip(),
        "valor_padrao": d.get("valor_padrao") or 0,
        "descricao_servico": (d.get("descricao_servico") or "").strip(),
        "ativo": 1 if d.get("ativo", True) else 0,
        # None = campo não enviado pela tela (CNAE fora de educação): mantém os filhos já gravados
        "filhos": None if d.get("filhos") is None else [" ".join(str(n).split()) for n in d["filhos"] if str(n).strip()],
    }
    erros = []
    if d["filhos"] is not None:
        if len(d["filhos"]) > 20:
            erros.append("Informe no máximo 20 filhos por cliente.")
        if any(len(n) > 150 for n in d["filhos"]):
            erros.append("Nome do filho excede 150 caracteres.")
    if not d["nome"]:
        erros.append("Informe o nome/razão social.")
    if not v.tipo_doc(d["documento"]):
        erros.append("CPF/CNPJ inválido.")
    try:
        d["valor_padrao"] = round(float(d["valor_padrao"]), 2)
        if d["valor_padrao"] < 0:
            raise ValueError
    except (TypeError, ValueError):
        erros.append("Valor da nota inválido.")
    return d, erros


@app.get("/api/clientes")
def get_clientes():
    cs = db.listar_clientes(request.args.get("todos") == "1")
    for c in cs:
        c["documento_formatado"] = v.formatar_doc(c["documento"])
    return jsonify(cs)


@app.post("/api/clientes")
@app.put("/api/clientes/<int:cid>")
def salvar_cliente(cid=None):
    d, erros = _validar_cliente(request.get_json(force=True) or {})
    if erros:
        return erro(erros)
    try:
        cid = db.salvar_cliente(d, cid)
    except db.sqlite3.IntegrityError:
        return erro("Já existe cliente com este CPF/CNPJ.")
    return jsonify(db.obter_cliente(cid))


@app.delete("/api/clientes/<int:cid>")
def delete_cliente(cid):
    return jsonify({"resultado": db.excluir_cliente(cid)})


# ---------------- notas ----------------
@app.get("/api/notas")
def get_notas():
    ns = db.listar_notas()
    for n in ns:
        n["tomador_doc_formatado"] = v.formatar_doc(n["tomador_doc"])
    return jsonify(ns)


@app.get("/api/notas/<int:nid>")
def get_nota(nid):
    n = db.obter_nota(nid)
    return jsonify(n) if n else erro("Nota não encontrada.", 404)


@app.post("/api/notas/previa")
def previa():
    return jsonify(emissao.previsualizar(request.get_json(force=True) or {}))


@app.post("/api/notas")
def post_nota():
    r = emissao.emitir(request.get_json(force=True) or {}, emitido_por=g.usuario["login"])
    return jsonify(r), (201 if r["status"] == "autorizada" else 200)


@app.post("/api/notas/<int:nid>/reenviar")
def post_reenviar(nid):
    return jsonify(emissao.reenviar(nid))


@app.get("/api/notas/<int:nid>/xml")
def get_xml(nid):
    n = db.obter_nota(nid)
    tipo = request.args.get("tipo", "nfse")
    conteudo = (n or {}).get("xml_nfse" if tipo == "nfse" else "xml_dps")
    if not conteudo:
        return erro("XML não disponível.", 404)
    nome = f"{'NFSe' if tipo == 'nfse' else 'DPS'}_{n['chave_acesso'] or n['id_dps']}.xml"
    return send_file(io.BytesIO(conteudo.encode("utf-8")), mimetype="application/xml", as_attachment=True, download_name=nome)


@app.get("/api/ambiente")
def get_ambiente():
    p = db.obter_parametros()
    return jsonify({"ambiente": int(p["ambiente"]), "url": p.get("url_sefin") or sefin.URLS[int(p["ambiente"])],
                    "xsd_instalado": dps.validar_xsd(b"<x/>") is not None})


if __name__ == "__main__":
    app.run(host=os.environ.get("NFSE_HOST", "127.0.0.1"), port=int(os.environ.get("NFSE_PORTA", "5000")))
