"""Teste ponta a ponta com certificado autoassinado e um servidor Sefin simulado (mTLS).

    python -m tests.test_fluxo          (a partir da pasta do projeto)

Se a pasta ./schemas tiver os XSD oficiais (DPS_v1.01.xsd e dependências), o XML também
é validado contra o esquema.
"""
import base64
import datetime
import gzip
import json
import os
import shutil
import ssl
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

TMP = tempfile.mkdtemp(prefix="nfse-teste-")
os.environ["NFSE_DATA_DIR"] = os.path.join(TMP, "data")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives.serialization import pkcs12  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from lxml import etree  # noqa: E402

CNPJ_PREST = "11222333000181"


def gerar_cert(cn, san_dns=None):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    agora = datetime.datetime.now(datetime.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(key.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(agora - datetime.timedelta(days=1))
         .not_valid_after(agora + datetime.timedelta(days=365)))
    if san_dns:
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(san_dns)]), critical=False)
        b = b.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    return key, b.sign(key, hashes.SHA256())


RECEBIDO = {}


class SefinFake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, status, corpo):
        dados = json.dumps(corpo).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_POST(self):
        assert self.path == "/SefinNacional/nfse", self.path
        assert self.connection.getpeercert(binary_form=True), "sem certificado de cliente (mTLS)"
        corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        xml = gzip.decompress(base64.b64decode(corpo["dpsXmlGZipB64"]))
        RECEBIDO["xml"] = xml
        if os.environ.get("NFSE_SALVAR_DPS"):
            open(os.environ["NFSE_SALVAR_DPS"], "wb").write(xml)
        from nfse import assinatura
        if not assinatura.verificar(xml):
            return self._json(400, {"erros": [{"Codigo": "E0714", "Descricao": "Assinatura inválida"}]})
        raiz = etree.fromstring(xml)
        ns = {"n": "http://www.sped.fazenda.gov.br/nfse"}
        id_dps = raiz.find("n:infDPS", ns).get("Id")
        if raiz.findtext(".//n:toma/n:xNome", namespaces=ns) == "REJEITAR":
            return self._json(400, {"idDPS": id_dps, "erros": [{"Codigo": "E0014", "Descricao": "DPS duplicada"}]})
        chave = "3" + "0" * 49
        nfse = (f'<NFSe xmlns="{ns["n"]}" versao="1.01"><infNFSe Id="NFS{chave}"><nNFSe>123</nNFSe>'
                f'</infNFSe>{xml.decode().split("?>", 1)[1]}</NFSe>')
        self._json(201, {"tipoAmbiente": 2, "idDps": id_dps, "chaveAcesso": chave,
                         "nfseXmlGZipB64": base64.b64encode(gzip.compress(nfse.encode())).decode(), "alertas": []})

    def do_GET(self):
        self._json(404, {"erros": [{"Codigo": "E2404", "Descricao": "Não encontrada"}]})


def main():
    # certificado do servidor fake (localhost) e do prestador (e-CNPJ simulado)
    skey, scert = gerar_cert("localhost", "localhost")
    spem = os.path.join(TMP, "srv.pem")
    with open(spem, "wb") as f:
        f.write(scert.public_bytes(serialization.Encoding.PEM))
        f.write(skey.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    os.environ["NFSE_CA_BUNDLE"] = spem
    ckey, ccert = gerar_cert(f"EMPRESA TESTE LTDA:{CNPJ_PREST}")
    pfx = pkcs12.serialize_key_and_certificates(b"teste", ckey, ccert, None, serialization.BestAvailableEncryption(b"1234"))

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(spem)
    ctx.verify_mode = ssl.CERT_OPTIONAL
    ctx.load_verify_locations(cadata=ccert.public_bytes(serialization.Encoding.PEM).decode())
    srv = HTTPServer(("localhost", 0), SefinFake)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    porta = srv.server_address[1]

    import app as aplicacao
    from nfse import assinatura, dps
    c = aplicacao.app.test_client()
    ok = lambda r: (r.status_code < 300) or sys.exit(f"Falhou {r.status_code}: {r.get_data(as_text=True)}")

    ok(c.post("/api/certificado", json={"arquivo_base64": base64.b64encode(pfx).decode(), "senha": "1234"}))
    assert c.get("/api/parametros").json["prestador_doc"] == CNPJ_PREST, "CNPJ não lido do certificado"
    ok(c.put("/api/parametros", json={
        "cod_municipio_emissor": "3550308", "op_simp_nac": 1, "aliquota_padrao": 2.5, "ctribnac_padrao": "010701",
        "cnbs_padrao": "115013000", "descricao_padrao": "Suporte técnico em TI", "url_sefin": f"https://localhost:{porta}/SefinNacional"}))

    # validações de cadastro
    assert c.post("/api/clientes", json={"nome": "X", "documento": "123"}).status_code == 400
    cli = c.post("/api/clientes", json={"nome": "Cliente & Filhos Ltda", "documento": "11.444.777/0001-61", "valor_padrao": 1500}).json
    ok(c.post("/api/clientes", json={"nome": "Maria", "documento": "529.982.247-25", "valor_padrao": 300.5}))

    # CNAE de educação libera filhos no cadastro
    assert c.put("/api/parametros", json={"cnae_principal": "123"}).status_code == 400
    assert c.get("/api/parametros").json["cnae_educacao"] is False
    ok(c.put("/api/parametros", json={"cnae_principal": "8513-9/00"}))
    assert c.get("/api/parametros").json["cnae_educacao"] is True
    resp = c.post("/api/clientes", json={"nome": "José Pai", "documento": "39053344705", "valor_padrao": 800,
                                         "filhos": ["Ana  Clara", " ", "Pedro"]})
    ok(resp)
    jid = resp.json["id"]
    assert resp.json["filhos"] == ["Ana Clara", "Pedro"], resp.json
    ok(c.put(f"/api/clientes/{jid}", json={"nome": "José Pai", "documento": "39053344705", "valor_padrao": 850}))
    assert c.get("/api/clientes").json[[x["id"] for x in c.get("/api/clientes").json].index(jid)]["filhos"] == ["Ana Clara", "Pedro"]
    assert c.delete(f"/api/clientes/{jid}").json["resultado"] == "excluido"

    # prévia
    pv = c.post("/api/notas/previa", json={"cliente_id": cli["id"]}).json
    assert pv["assinado"] and "<pAliq>" not in pv["xml"], "pAliq não deveria ir (não optante, município conveniado)"
    print("XSD:", pv["xsd"])

    # emissão autorizada
    r = c.post("/api/notas", json={"cliente_id": cli["id"]})
    assert r.status_code == 201 and r.json["status"] == "autorizada", r.json
    assert r.json["numero_nfse"] == "123"
    xml = RECEBIDO["xml"]
    assert assinatura.verificar(xml)
    erros_xsd = dps.validar_xsd(xml)
    assert not erros_xsd, erros_xsd
    raiz = etree.fromstring(xml)
    ns = {"n": dps.NS}
    id_dps = raiz.find("n:infDPS", ns).get("Id")
    assert len(id_dps) == 45 and id_dps == f"DPS35503082{CNPJ_PREST}00900000000000000001", id_dps
    assert raiz.findtext(".//n:vServ", namespaces=ns) == "1500.00"
    assert raiz.findtext(".//n:toma/n:xNome", namespaces=ns) == "Cliente & Filhos Ltda"
    assert raiz.find(".//n:prest/n:xNome", ns) is None
    hoje = raiz.findtext("n:infDPS/n:dCompet", namespaces=ns)
    assert raiz.findtext("n:infDPS/n:dhEmi", namespaces=ns).startswith(hoje)

    # ME/EPP com retenção → pAliq obrigatório; pTotTribSN
    ok(c.put("/api/parametros", json={"op_simp_nac": 3, "reg_ap_trib_sn": 1, "tp_ret_issqn": 2, "p_tot_trib_sn": "6"}))
    pv = c.post("/api/notas/previa", json={"cliente_id": cli["id"], "aliquota": 3}).json
    assert "<regApTribSN>1</regApTribSN>" in pv["xml"] and "<tpRetISSQN>2</tpRetISSQN><pAliq>3.00</pAliq>" in pv["xml"]
    assert "<pTotTribSN>6.00</pTotTribSN>" in pv["xml"]
    assert c.post("/api/notas/previa", json={"cliente_id": cli["id"], "aliquota": 7}).status_code == 400
    # MEI → nunca pAliq nem regApTribSN
    ok(c.put("/api/parametros", json={"op_simp_nac": 2, "tp_ret_issqn": 1}))
    pv = c.post("/api/notas/previa", json={"cliente_id": cli["id"]}).json
    assert "<pAliq>" not in pv["xml"] and "regApTribSN" not in pv["xml"] and "<indTotTrib>0</indTotTrib>" in pv["xml"]
    if dps.validar_xsd(b"<x/>") is not None:
        assert dps.validar_xsd(pv["xml"].encode()) == [], "prévia MEI fora do XSD"

    # rejeição e reenvio (E0014 → novo número)
    r = c.post("/api/notas", json={"tomador_nome": "REJEITAR", "tomador_doc": "52998224725", "valor": 10})
    assert r.json["status"] == "rejeitada" and r.json["erros"][0]["codigo"] == "E0014"
    nid = r.json["id"]
    nd_antes = c.get(f"/api/notas/{nid}").json["ndps"]
    c.post(f"/api/notas/{nid}/reenviar", json={})
    assert c.get(f"/api/notas/{nid}").json["ndps"] > nd_antes, "reenvio após E0014 deveria usar novo nDPS"

    notas = c.get("/api/notas").json
    assert len(notas) == 2 and c.get(f"/api/notas/{notas[-1]['id']}/xml?tipo=nfse").status_code == 200
    # ---------- usuários e permissões ----------
    assert c.get("/api/eu").json["login_exigido"] is False  # sem usuários: uso local
    ok(c.post("/api/usuarios", json={"nome": "Rafael Admin", "login": "rafael", "senha": "segredo123", "perfil": "admin"}))
    assert c.get("/api/eu").status_code == 401  # agora exige login
    assert c.get("/").status_code == 302 and c.get("/login").status_code == 200
    assert c.post("/api/login", json={"login": "rafael", "senha": "errada"}).status_code == 401
    ok(c.post("/api/login", json={"login": "Rafael", "senha": "segredo123"}))
    assert c.get("/api/eu").json["perfil"] == "admin"
    assert c.post("/api/usuarios", json={"nome": "Curta", "login": "ze", "senha": "123", "perfil": "emissor"}).status_code == 400
    emi = c.post("/api/usuarios", json={"nome": "Ana Emissora", "login": "ana", "senha": "senhaana1", "perfil": "emissor"}).json
    assert "senha_hash" not in emi
    assert c.post("/api/usuarios", json={"nome": "Dup", "login": "ana", "senha": "senhaana1"}).status_code == 400
    eu_admin = c.get("/api/eu").json["id"]
    assert c.put(f"/api/usuarios/{eu_admin}", json={"perfil": "emissor"}).status_code == 400, "último admin"
    assert c.delete(f"/api/usuarios/{eu_admin}").status_code == 400
    # formulário de outro site (sem JSON) é recusado
    assert c.post("/api/clientes", data="nome=x", content_type="application/x-www-form-urlencoded").status_code == 415

    e = aplicacao.app.test_client()
    ok(e.post("/api/login", json={"login": "ana", "senha": "senhaana1"}))
    assert e.put("/api/parametros", json={"serie": "2"}).status_code == 403
    assert e.post("/api/certificado", json={}).status_code == 403
    assert e.get("/api/usuarios").status_code == 403
    assert e.get("/api/parametros").status_code == 200 and e.get("/api/certificado").status_code == 200
    r = e.post("/api/notas", json={"cliente_id": cli["id"]})
    assert r.json["status"] == "autorizada", r.json
    assert e.get("/api/notas").json[0]["emitido_por"] == "ana"
    # troca de senha encerra sessões antigas
    outra = aplicacao.app.test_client()
    ok(outra.post("/api/login", json={"login": "ana", "senha": "senhaana1"}))
    assert e.put("/api/eu/senha", json={"atual": "errada", "nova": "novasenha9"}).status_code == 400
    ok(e.put("/api/eu/senha", json={"atual": "senhaana1", "nova": "novasenha9"}))
    assert e.get("/api/eu").status_code == 200 and outra.get("/api/eu").status_code == 401
    # usuário com notas é inativado, não excluído; inativo não entra
    assert c.delete(f"/api/usuarios/{emi['id']}").json["resultado"] == "inativado"
    assert e.get("/api/eu").status_code == 401
    assert e.post("/api/login", json={"login": "ana", "senha": "novasenha9"}).status_code == 401
    # bloqueio por tentativas
    b = aplicacao.app.test_client()
    codigos = [b.post("/api/login", json={"login": "x", "senha": "y"}, environ_base={"REMOTE_ADDR": "10.9.9.9"}).status_code for _ in range(10)]
    assert codigos[-1] == 429, codigos
    ok(c.post("/api/logout", json={}))
    assert c.get("/api/eu").status_code == 401

    srv.shutdown()
    print("OK — todos os testes passaram.")
    print("Exemplo de DPS enviada:\n", xml.decode()[:1500])


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
