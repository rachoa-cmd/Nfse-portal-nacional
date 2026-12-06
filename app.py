"""Sistema web para emissão de NFS-e no padrão nacional (Sefin Nacional).

Uso:  python app.py   →  http://localhost:5000
Variáveis opcionais: NFSE_USUARIO / NFSE_SENHA (login básico), NFSE_PORTA, NFSE_HOST,
NFSE_DATA_DIR, NFSE_CA_BUNDLE (cadeia de CAs para o TLS com a Sefin), NFSE_TIMEOUT.
"""
import base64
import hmac
import io
import os

from flask import Flask, Response, jsonify, request, send_file, send_from_directory

from nfse import certificado, db, dps, emissao, sefin
from nfse import validacao as v

app = Flask(__name__, static_folder="static", static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
db.inicializar()

USUARIO, SENHA = os.environ.get("NFSE_USUARIO"), os.environ.get("NFSE_SENHA")


@app.before_request
def autenticar():
    if not USUARIO:
        return None
    a = request.authorization
    if a and hmac.compare_digest(a.username or "", USUARIO) and hmac.compare_digest(a.password or "", SENHA or ""):
        return None
    return Response("Autenticação necessária", 401, {"WWW-Authenticate": 'Basic realm="NFS-e"'})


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
    r = emissao.emitir(request.get_json(force=True) or {})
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
