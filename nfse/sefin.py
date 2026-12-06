"""Cliente da API Sefin Nacional (emissão síncrona de NFS-e a partir da DPS).

- POST {base}/nfse       corpo JSON {"dpsXmlGZipB64": "<DPS assinada, GZip, Base64>"}
- GET  {base}/dps/{id}   verifica se já existe NFS-e gerada para o Id da DPS
- GET  {base}/nfse/{ch}  consulta a NFS-e pela chave de acesso
Autenticação por TLS mútuo com o certificado A1 ICP-Brasil do emitente.
"""
import base64
import gzip
import http.client
import json
import os
import re
import ssl
import urllib.parse

URLS = {
    1: "https://sefin.nfse.gov.br/SefinNacional",
    2: "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
}
TIMEOUT = int(os.environ.get("NFSE_TIMEOUT", "60"))


class SefinErro(Exception):
    pass


def compactar(xml: bytes) -> str:
    return base64.b64encode(gzip.compress(xml)).decode()


def descompactar(b64: str) -> bytes:
    return gzip.decompress(base64.b64decode(b64))


def _get(d: dict, *nomes):
    """Busca chave ignorando maiúsculas/minúsculas (a API varia o casing)."""
    low = {k.lower(): val for k, val in d.items()} if isinstance(d, dict) else {}
    for n in nomes:
        if n.lower() in low:
            return low[n.lower()]
    return None


def _erros(corpo: dict) -> list:
    itens = _get(corpo, "erros", "erro") or []
    if isinstance(itens, dict):
        itens = [itens]
    saida = []
    for e in itens:
        if isinstance(e, dict):
            cod = _get(e, "codigo") or ""
            desc = _get(e, "descricao", "mensagem") or ""
            comp = _get(e, "complemento") or ""
            saida.append({"codigo": cod, "descricao": desc, "complemento": comp})
        else:
            saida.append({"codigo": "", "descricao": str(e), "complemento": ""})
    return saida


class ClienteSefin:
    def __init__(self, certificado, ambiente: int, url_base: str = ""):
        self.cert = certificado
        self.base = (url_base or URLS[int(ambiente)]).rstrip("/")

    def _requisicao(self, metodo: str, caminho: str, corpo=None):
        url = urllib.parse.urlparse(self.base + caminho)
        ctx = ssl.create_default_context(cafile=os.environ.get("NFSE_CA_BUNDLE") or None)
        with self.cert.arquivos_pem() as (cpath, kpath, senha):
            ctx.load_cert_chain(cpath, kpath, password=senha)
        conn = http.client.HTTPSConnection(url.hostname, url.port or 443, context=ctx, timeout=TIMEOUT)
        dados = json.dumps(corpo).encode() if corpo is not None else None
        cab = {"Accept": "application/json"}
        if dados is not None:
            cab["Content-Type"] = "application/json"
        try:
            conn.request(metodo, url.path, body=dados, headers=cab)
            resp = conn.getresponse()
            bruto = resp.read()
        except (OSError, http.client.HTTPException) as e:
            raise SefinErro(f"Falha de comunicação com a Sefin Nacional ({self.base}): {e}") from e
        finally:
            conn.close()
        try:
            js = json.loads(bruto.decode("utf-8")) if bruto else {}
        except ValueError:
            js = {"bruto": bruto.decode("utf-8", "replace")[:2000]}
        return resp.status, js

    def emitir(self, xml_assinado: bytes) -> dict:
        status, js = self._requisicao("POST", "/nfse", {"dpsXmlGZipB64": compactar(xml_assinado)})
        return self._interpretar(status, js)

    def consultar_dps(self, id_dps: str) -> dict:
        status, js = self._requisicao("GET", f"/dps/{id_dps}")
        r = {"http": status, "existe": status == 200, "chave_acesso": _get(js, "chaveAcesso"), "resposta": js}
        if status != 200:
            r["erros"] = _erros(js)
        return r

    def consultar_nfse(self, chave: str) -> dict:
        status, js = self._requisicao("GET", f"/nfse/{chave}")
        return self._interpretar(status, js)

    @staticmethod
    def _interpretar(status: int, js: dict) -> dict:
        r = {"http": status, "resposta": js, "autorizada": False, "erros": _erros(js), "alertas": []}
        alertas = _get(js, "alertas") or []
        r["alertas"] = _erros({"erros": alertas}) if alertas else []
        b64 = _get(js, "nfseXmlGZipB64")
        if 200 <= status < 300 and b64:
            xml = descompactar(b64).decode("utf-8")
            r.update(
                autorizada=True,
                xml_nfse=xml,
                chave_acesso=_get(js, "chaveAcesso"),
                id_dps=_get(js, "idDps", "idDPS"),
                numero_nfse=(re.search(r"<nNFSe>(\d+)</nNFSe>", xml) or [None, None])[1],
            )
        elif not r["erros"]:
            r["erros"] = [{"codigo": f"HTTP {status}", "descricao": json.dumps(js, ensure_ascii=False)[:500], "complemento": ""}]
        return r
