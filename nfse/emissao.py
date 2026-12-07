"""Orquestração: valida → reserva nDPS → monta DPS → assina → transmite → grava retorno."""
import json
from decimal import Decimal

from . import assinatura, certificado, db, dps, sefin
from . import validacao as v


class EmissaoErro(Exception):
    def __init__(self, erros):
        self.erros = erros if isinstance(erros, list) else [erros]
        super().__init__("; ".join(self.erros))


def _cert(p):
    c = certificado.carregar(p.get("cert_senha", ""))
    if c is None:
        raise EmissaoErro("Certificado digital A1 não configurado (Parâmetros > Certificado).")
    if c.info()["vencido"]:
        raise EmissaoErro("Certificado digital vencido.")
    return c


def dados_nota(p: dict, entrada: dict) -> dict:
    """Normaliza a entrada da tela. Data de emissão é sempre a do dia (não editável)."""
    cli = db.obter_cliente(int(entrada["cliente_id"])) if entrada.get("cliente_id") else None
    nome = (entrada.get("tomador_nome") or (cli or {}).get("nome") or "").strip()
    doc = v.normalizar_doc(entrada.get("tomador_doc") or (cli or {}).get("documento") or "")
    valor = entrada.get("valor")
    if valor in (None, ""):
        valor = (cli or {}).get("valor_padrao") or 0
    aliquota = entrada.get("aliquota")
    if aliquota in (None, ""):
        aliquota = p.get("aliquota_padrao")
    dh_emi, d_compet = dps.data_hora_emissao(p.get("fuso_horario", "-03:00"))
    nota = {
        "cliente_id": cli["id"] if cli else None,
        "tomador_nome": nome,
        "tomador_doc": doc,
        "tomador_email": (cli or {}).get("email") or "",
        "valor": float(valor),
        "aliquota": float(aliquota) if aliquota not in (None, "") else None,
        "ctribnac": v.somente_digitos(entrada.get("ctribnac") or p.get("ctribnac_padrao")),
        "ctribmun": v.somente_digitos(entrada.get("ctribmun") or p.get("ctribmun_padrao")),
        "cnbs": v.somente_digitos(entrada.get("cnbs") or p.get("cnbs_padrao")),
        "descricao": (entrada.get("descricao") or (cli or {}).get("descricao_servico") or p.get("descricao_padrao") or "").strip(),
        "dh_emi": dh_emi,
        "d_compet": d_compet,
    }
    if nota["aliquota"] is not None:
        nota["valor_iss"] = float((Decimal(str(nota["valor"])) * Decimal(str(nota["aliquota"])) / 100).quantize(Decimal("0.01")))
    else:
        nota["valor_iss"] = None
    return nota


def gerar_xml(p, nota, assinar=True):
    raiz = dps.montar_dps(p, nota)
    if assinar:
        assinatura.assinar(raiz, _cert(p), p.get("algoritmo_assinatura", "sha1"))
    xml = dps.serializar(raiz)
    erros_xsd = dps.validar_xsd(xml)
    if erros_xsd:
        raise EmissaoErro(["XML não passou na validação do esquema XSD:"] + erros_xsd[:10])
    return xml


def previsualizar(entrada: dict) -> dict:
    p = db.obter_parametros()
    nota = dados_nota(p, entrada)
    nota["ndps"] = max(int(p.get("proximo_ndps") or 1), 1)
    erros = dps.validar(p, nota)
    if erros:
        raise EmissaoErro(erros)
    tem_cert = certificado.carregar(p.get("cert_senha", "")) is not None
    xml = gerar_xml(p, nota, assinar=tem_cert)
    return {
        "xml": xml.decode("utf-8"),
        "assinado": tem_cert,
        "paliq_enviado": dps.deve_enviar_paliq(p),
        "xsd": "validado" if dps.validar_xsd(xml) == [] else "esquemas não instalados",
    }


def emitir(entrada: dict, emitido_por: str = None) -> dict:
    p = db.obter_parametros()
    nota = dados_nota(p, entrada)
    nota["ndps"] = 1
    erros = dps.validar(p, nota)
    if erros:
        raise EmissaoErro(erros)
    cert = _cert(p)

    ambiente, serie = int(p["ambiente"]), str(int(p["serie"]))
    nota["ndps"] = db.reservar_numero_dps(ambiente, serie)
    id_dps = dps.gerar_id_dps(p["cod_municipio_emissor"], p["prestador_doc"], serie, nota["ndps"])
    nid = db.inserir_nota({
        "cliente_id": nota["cliente_id"], "tomador_nome": nota["tomador_nome"], "tomador_doc": nota["tomador_doc"],
        "tomador_email": nota["tomador_email"], "valor": nota["valor"], "aliquota": nota["aliquota"],
        "valor_iss": nota["valor_iss"], "ctribnac": nota["ctribnac"], "ctribmun": nota["ctribmun"],
        "cnbs": nota["cnbs"], "descricao": nota["descricao"], "data_emissao": nota["d_compet"],
        "dh_emi": nota["dh_emi"], "ambiente": ambiente, "serie": serie, "ndps": nota["ndps"], "id_dps": id_dps,
        "status": "pendente", "emitido_por": emitido_por,
    })
    return _transmitir(nid, p, cert, nota)


def _transmitir(nid, p, cert, nota):
    try:
        xml = gerar_xml(p, nota)
    except (EmissaoErro, dps.DPSErro) as e:
        db.atualizar_nota(nid, {"status": "erro", "mensagem": "; ".join(e.erros)})
        raise
    db.atualizar_nota(nid, {"xml_dps": xml.decode("utf-8"), "dh_emi": nota["dh_emi"]})
    cli = sefin.ClienteSefin(cert, int(p["ambiente"]), p.get("url_sefin", ""))
    try:
        r = cli.emitir(xml)
    except sefin.SefinErro as e:
        # resposta pode ter se perdido: status "erro" permite reconsulta pelo Id antes de reenviar
        db.atualizar_nota(nid, {"status": "erro", "mensagem": str(e)})
        return {"id": nid, "status": "erro", "erros": [{"codigo": "COMUNICACAO", "descricao": str(e), "complemento": ""}]}
    return _gravar_retorno(nid, r)


def _gravar_retorno(nid, r):
    if r.get("autorizada"):
        msg = "; ".join(f"{a['codigo']} {a['descricao']}" for a in r["alertas"]) or "Autorizada"
        db.atualizar_nota(nid, {
            "status": "autorizada", "chave_acesso": r.get("chave_acesso"), "numero_nfse": r.get("numero_nfse"),
            "xml_nfse": r.get("xml_nfse"), "mensagem": msg,
            "resposta": json.dumps({k: x for k, x in r.items() if k != "xml_nfse"}, ensure_ascii=False, default=str)[:20000],
        })
    else:
        msg = "; ".join(f"{e['codigo']} - {e['descricao']} {e['complemento']}".strip() for e in r["erros"])
        db.atualizar_nota(nid, {"status": "rejeitada", "mensagem": msg,
                                "resposta": json.dumps(r, ensure_ascii=False, default=str)[:20000]})
    n = db.obter_nota(nid)
    return {"id": nid, "status": n["status"], "chave_acesso": n["chave_acesso"], "numero_nfse": n["numero_nfse"],
            "erros": r.get("erros", []), "alertas": r.get("alertas", [])}


def reenviar(nid: int) -> dict:
    """Para notas rejeitadas ou com falha de comunicação.

    1) Consulta a Sefin pelo Id da DPS: se a NFS-e já existe (resposta perdida), apenas recupera.
    2) Senão, reenvia. Se a rejeição anterior foi de numeração duplicada (E0014), usa novo nDPS."""
    n = db.obter_nota(nid)
    if not n or n["status"] not in ("rejeitada", "erro"):
        raise EmissaoErro("Somente notas rejeitadas ou com erro podem ser reenviadas.")
    p = db.obter_parametros()
    cert = _cert(p)
    cli = sefin.ClienteSefin(cert, int(n["ambiente"]), p.get("url_sefin", ""))
    try:
        c = cli.consultar_dps(n["id_dps"])
        if c["existe"] and c.get("chave_acesso"):
            return _gravar_retorno(nid, cli.consultar_nfse(c["chave_acesso"]))
    except sefin.SefinErro:
        pass
    if int(n["ambiente"]) != int(p["ambiente"]) or str(int(p["serie"])) != n["serie"]:
        raise EmissaoErro("Ambiente ou série foram alterados nos parâmetros; emita uma nova nota.")
    dh_emi, d_compet = dps.data_hora_emissao(p.get("fuso_horario", "-03:00"))
    nota = dict(n, dh_emi=dh_emi, d_compet=d_compet)
    if "E0014" in (n.get("mensagem") or ""):
        nota["ndps"] = db.reservar_numero_dps(int(n["ambiente"]), n["serie"])
        novo_id = dps.gerar_id_dps(p["cod_municipio_emissor"], p["prestador_doc"], n["serie"], nota["ndps"])
        db.atualizar_nota(nid, {"ndps": nota["ndps"], "id_dps": novo_id})
    db.atualizar_nota(nid, {"status": "pendente", "data_emissao": d_compet})
    return _transmitir(nid, p, cert, nota)
