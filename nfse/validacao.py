"""Validações locais (antes do envio) de documentos e códigos."""
import re


def somente_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def normalizar_doc(valor: str) -> str:
    """Remove máscara. Mantém letras (CNPJ alfanumérico, IN RFB 2.229/2024)."""
    return re.sub(r"[^0-9A-Za-z]", "", valor or "").upper()


def cpf_valido(cpf: str) -> bool:
    cpf = somente_digitos(cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for i in (9, 10):
        soma = sum(int(cpf[j]) * ((i + 1) - j) for j in range(i))
        dv = (soma * 10) % 11 % 10
        if dv != int(cpf[i]):
            return False
    return True


def cnpj_valido(cnpj: str) -> bool:
    """Valida CNPJ numérico e alfanumérico (valor do caractere = ASCII - 48)."""
    cnpj = normalizar_doc(cnpj)
    if not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", cnpj) or cnpj == cnpj[0] * 14:
        return False
    vals = [ord(c) - 48 for c in cnpj]
    for tam in (12, 13):
        pesos = list(range(tam - 7, 1, -1)) + list(range(9, 1, -1))
        soma = sum(v * p for v, p in zip(vals[:tam], pesos))
        dv = 0 if soma % 11 < 2 else 11 - soma % 11
        if dv != vals[tam]:
            return False
    return True


def tipo_doc(doc: str) -> str:
    """Retorna 'CPF', 'CNPJ' ou '' se inválido."""
    d = normalizar_doc(doc)
    if len(d) == 11 and d.isdigit() and cpf_valido(d):
        return "CPF"
    if len(d) == 14 and cnpj_valido(d):
        return "CNPJ"
    return ""


def formatar_doc(doc: str) -> str:
    d = normalizar_doc(doc)
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return d


def cod_ibge_valido(cod: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{7}", cod or ""))


def ctribnac_valido(cod: str) -> bool:
    """Código de Tributação Nacional: item(2)+subitem(2)+desdobro(2) da LC 116/2003."""
    return bool(re.fullmatch(r"[0-9]{6}", cod or ""))


def cnbs_valido(cod: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{9}", cod or ""))


def ctribmun_valido(cod: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{3}", cod or ""))


# CNAE 2.3: 8511-2/00 Educação infantil - creche; 8512-1/00 Educação infantil - pré-escola;
# 8513-9/00 Ensino fundamental
CNAE_EDUCACAO = ("8511", "8512", "8513")


def cnae_valido(cod: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{7}", somente_digitos(cod)))


def cnae_educacao(cod: str) -> bool:
    return somente_digitos(cod)[:4] in CNAE_EDUCACAO
