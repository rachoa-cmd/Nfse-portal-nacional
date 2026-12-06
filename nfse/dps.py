"""Montagem do XML da DPS (Declaração de Prestação de Serviço) — leiaute 1.01.

Ordem dos elementos conforme DPS_v1.01.xsd / tiposComplexos_v1.01.xsd (xs:sequence).
"""
import datetime
import os
import re
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

from . import VERSAO_APLICATIVO
from . import validacao as v

NS = "http://www.sped.fazenda.gov.br/nfse"
VERSAO_LEIAUTE = "1.01"
SCHEMAS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "schemas")


class DPSErro(Exception):
    def __init__(self, erros):
        self.erros = erros if isinstance(erros, list) else [erros]
        super().__init__("; ".join(self.erros))


def dec2(valor) -> str:
    return str(Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def gerar_id_dps(cod_mun: str, doc_prestador: str, serie: str, ndps: int) -> str:
    """Id = 'DPS' + cMun(7) + tpInsc(1: 1=CPF, 2=CNPJ) + inscrição(14) + série(5) + nDPS(15) = 45 posições."""
    doc = v.normalizar_doc(doc_prestador)
    tp_insc = "1" if len(doc) == 11 else "2"
    return f"DPS{cod_mun}{tp_insc}{doc.zfill(14)}{str(int(serie)).zfill(5)}{str(ndps).zfill(15)}"


def data_hora_emissao(fuso: str = "-03:00", agora=None):
    """dhEmi no formato AAAA-MM-DDThh:mm:ss±hh:mm.

    Recuamos 60 s para evitar rejeição por data de emissão posterior ao processamento
    (relógio local adiantado em relação ao servidor da Sefin)."""
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", fuso or "-03:00")
    sinal = -1 if m.group(1) == "-" else 1
    tz = datetime.timezone(sinal * datetime.timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))
    agora = (agora or datetime.datetime.now(datetime.timezone.utc)).astimezone(tz) - datetime.timedelta(seconds=60)
    agora = agora.replace(microsecond=0)
    return agora.isoformat(), agora.date().isoformat()


def deve_enviar_paliq(p: dict) -> bool:
    """Regras de preenchimento de pAliq (Anexo I — regras E0595, E0600, E0611, E0617, E0621, E0625...).

    Em município conveniado ao Sistema Nacional a alíquota é a parametrizada pelo município
    e informá-la costuma gerar rejeição; ela só vai no XML nos cenários em que o leiaute exige."""
    modo = p.get("envio_paliq", "auto")
    if modo == "sempre":
        return True
    if modo == "nunca":
        return False
    op, ret = int(p["op_simp_nac"]), int(p["tp_ret_issqn"])
    conveniado = bool(p.get("municipio_conveniado", True))
    if op == 2 or int(p["trib_issqn"]) != 1 or int(p["reg_esp_trib"]) != 0:
        return False
    if op == 1:  # não optante
        return not conveniado
    # op == 3: ME/EPP
    if int(p.get("reg_ap_trib_sn") or 1) == 1:  # ISSQN apurado pelo Simples
        return ret in (2, 3)
    return not conveniado


def validar(p: dict, nota: dict) -> list:
    e = []
    if int(p["ambiente"]) not in (1, 2):
        e.append("Ambiente inválido.")
    if not v.tipo_doc(p["prestador_doc"]):
        e.append("CPF/CNPJ do prestador inválido (Parâmetros).")
    if not v.cod_ibge_valido(p["cod_municipio_emissor"]):
        e.append("Código IBGE do município emissor deve ter 7 dígitos (Parâmetros).")
    loc = p.get("cod_municipio_prestacao") or p["cod_municipio_emissor"]
    if not v.cod_ibge_valido(loc):
        e.append("Código IBGE do local da prestação inválido (Parâmetros).")
    try:
        if not 1 <= int(p["serie"]) <= 49999:
            e.append("Série da DPS para aplicativo próprio deve estar entre 00001 e 49999 (regra E0010).")
    except (TypeError, ValueError):
        e.append("Série da DPS inválida.")
    if int(p["op_simp_nac"]) not in (1, 2, 3):
        e.append("Situação no Simples Nacional inválida.")
    if not v.tipo_doc(nota["tomador_doc"]):
        e.append("CPF/CNPJ do cliente (tomador) inválido.")
    if not (nota.get("tomador_nome") or "").strip():
        e.append("Nome/Razão social do cliente é obrigatório.")
    elif len(nota["tomador_nome"]) > 300:
        e.append("Nome/Razão social do cliente excede 300 caracteres.")
    if not v.ctribnac_valido(nota["ctribnac"]):
        e.append("Código de tributação nacional do ISS (cTribNac) deve ter 6 dígitos, ex.: 010701.")
    if nota.get("ctribmun") and not v.ctribmun_valido(nota["ctribmun"]):
        e.append("Código de tributação municipal deve ter 3 dígitos.")
    if nota.get("cnbs") and not v.cnbs_valido(nota["cnbs"]):
        e.append("Código NBS deve ter 9 dígitos.")
    desc = (nota.get("descricao") or "").strip()
    if not desc:
        e.append("Descrição do serviço (xDescServ) é obrigatória no leiaute.")
    elif len(desc) > 2000:
        e.append("Descrição do serviço excede 2000 caracteres.")
    try:
        if Decimal(str(nota["valor"])) <= 0:
            e.append("Valor do serviço deve ser maior que zero.")
    except Exception:
        e.append("Valor do serviço inválido.")
    if deve_enviar_paliq(p):
        try:
            aliq = Decimal(str(nota.get("aliquota")))
            if not (Decimal("0") < aliq <= Decimal("5")):
                e.append("Alíquota do ISS deve ser maior que 0 e no máximo 5% (regra E0595).")
        except Exception:
            e.append("Alíquota do ISS é obrigatória neste cenário.")
    if p.get("p_tot_trib_sn") not in ("", None) and int(p["op_simp_nac"]) == 3:
        try:
            if not Decimal("0") <= Decimal(str(p["p_tot_trib_sn"])) < Decimal("100"):
                e.append("Percentual de tributos do Simples inválido.")
        except Exception:
            e.append("Percentual de tributos do Simples inválido.")
    return e


def _el(pai, tag, texto=None):
    el = etree.SubElement(pai, f"{{{NS}}}{tag}")
    if texto is not None:
        el.text = str(texto)
    return el


def montar_dps(p: dict, nota: dict) -> etree._Element:
    """Monta o elemento <DPS> (sem assinatura). `nota` deve conter ndps, dh_emi, d_compet."""
    erros = validar(p, nota)
    if erros:
        raise DPSErro(erros)

    doc_prest = v.normalizar_doc(p["prestador_doc"])
    doc_toma = v.normalizar_doc(nota["tomador_doc"])
    cod_mun = p["cod_municipio_emissor"]
    serie = str(int(p["serie"]))
    id_dps = gerar_id_dps(cod_mun, doc_prest, serie, nota["ndps"])

    dps = etree.Element(f"{{{NS}}}DPS", nsmap={None: NS}, versao=VERSAO_LEIAUTE)
    inf = etree.SubElement(dps, f"{{{NS}}}infDPS", Id=id_dps)
    _el(inf, "tpAmb", int(p["ambiente"]))
    _el(inf, "dhEmi", nota["dh_emi"])
    _el(inf, "verAplic", VERSAO_APLICATIVO)
    _el(inf, "serie", serie)
    _el(inf, "nDPS", int(nota["ndps"]))
    _el(inf, "dCompet", nota["d_compet"])
    _el(inf, "tpEmit", 1)  # 1 = Prestador
    _el(inf, "cLocEmi", cod_mun)

    # Prestador: nome e endereço NÃO são informados quando o emitente é o prestador (E0121/E0128)
    prest = _el(inf, "prest")
    _el(prest, "CPF" if len(doc_prest) == 11 else "CNPJ", doc_prest)
    if p.get("prestador_im"):
        _el(prest, "IM", p["prestador_im"].strip())
    if p.get("prestador_fone"):
        _el(prest, "fone", v.somente_digitos(p["prestador_fone"]))
    if p.get("prestador_email"):
        _el(prest, "email", p["prestador_email"].strip())
    reg = _el(prest, "regTrib")
    op = int(p["op_simp_nac"])
    _el(reg, "opSimpNac", op)
    if op == 3:  # regApTribSN só para ME/EPP (E0162)
        _el(reg, "regApTribSN", int(p.get("reg_ap_trib_sn") or 1))
    _el(reg, "regEspTrib", int(p["reg_esp_trib"]))

    # Tomador (cliente)
    toma = _el(inf, "toma")
    _el(toma, "CPF" if len(doc_toma) == 11 else "CNPJ", doc_toma)
    _el(toma, "xNome", nota["tomador_nome"].strip())
    if nota.get("tomador_email"):
        _el(toma, "email", nota["tomador_email"].strip())

    # Serviço
    serv = _el(inf, "serv")
    loc = _el(serv, "locPrest")
    _el(loc, "cLocPrestacao", p.get("cod_municipio_prestacao") or cod_mun)
    cserv = _el(serv, "cServ")
    _el(cserv, "cTribNac", nota["ctribnac"])
    if nota.get("ctribmun"):
        _el(cserv, "cTribMun", nota["ctribmun"])
    _el(cserv, "xDescServ", nota["descricao"].strip())
    if nota.get("cnbs"):
        _el(cserv, "cNBS", nota["cnbs"])

    # Valores e tributação
    valores = _el(inf, "valores")
    vsp = _el(valores, "vServPrest")
    _el(vsp, "vServ", dec2(nota["valor"]))
    trib = _el(valores, "trib")
    tmun = _el(trib, "tribMun")
    _el(tmun, "tribISSQN", int(p["trib_issqn"]))
    _el(tmun, "tpRetISSQN", int(p["tp_ret_issqn"]))
    if deve_enviar_paliq(p):
        _el(tmun, "pAliq", dec2(nota["aliquota"]))
    tot = _el(trib, "totTrib")
    if op == 3 and p.get("p_tot_trib_sn") not in ("", None):
        _el(tot, "pTotTribSN", dec2(p["p_tot_trib_sn"]))
    else:
        _el(tot, "indTotTrib", 0)  # 0 = não informar valor aproximado (Decreto 8.264/2014)
    return dps


def serializar(dps) -> bytes:
    return b'<?xml version="1.0" encoding="UTF-8"?>' + etree.tostring(dps, encoding="UTF-8")


_schema = None


def _carregar_schema():
    """Carrega os XSD corrigindo padrões escritos com âncoras '^...$'.

    Em XML Schema '^' e '$' não são âncoras e sim caracteres literais; o XSD oficial da série
    (TSSerieDPS = '^0{0,4}\\d{1,5}$') faria o libxml2 rejeitar qualquer série válida."""
    import re as _re
    import shutil
    import tempfile

    tmp = tempfile.mkdtemp(prefix="nfse-xsd-")
    for nome in os.listdir(SCHEMAS_DIR):
        origem = os.path.join(SCHEMAS_DIR, nome)
        if nome.lower().endswith(".xsd"):
            with open(origem, encoding="utf-8") as f:
                txt = f.read()
            txt = _re.sub(r'pattern value="\^([^"]*?)\$"', r'pattern value="\1"', txt)
            with open(os.path.join(tmp, nome), "w", encoding="utf-8") as f:
                f.write(txt)
    try:
        return etree.XMLSchema(etree.parse(os.path.join(tmp, "DPS_v1.01.xsd")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def validar_xsd(xml: bytes):
    """Valida contra o XSD oficial se os esquemas estiverem em ./schemas (DPS_v1.01.xsd).
    Retorna None se não houver esquema, [] se válido ou lista de erros."""
    global _schema
    caminho = os.path.join(SCHEMAS_DIR, "DPS_v1.01.xsd")
    if not os.path.exists(caminho):
        return None
    if _schema is None:
        _schema = _carregar_schema()
    doc = etree.fromstring(xml)
    if _schema.validate(doc):
        return []
    return [f"Linha {err.line}: {err.message}" for err in _schema.error_log]
