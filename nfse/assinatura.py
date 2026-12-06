"""Assinatura XMLDSig enveloped da DPS (referência ao Id de infDPS).

Parâmetros usados pelo Sistema Nacional NFS-e: C14N inclusiva (20010315), transformações
enveloped-signature + C14N, RSA com SHA-1 (padrão) ou SHA-256, KeyInfo apenas com o
certificado do titular, sem prefixo de namespace (E1228).
"""
import base64
import copy
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography import x509
from lxml import etree

DS = "http://www.w3.org/2000/09/xmldsig#"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
ALG = {
    "sha1": ("http://www.w3.org/2000/09/xmldsig#rsa-sha1", "http://www.w3.org/2000/09/xmldsig#sha1", hashes.SHA1, hashlib.sha1),
    "sha256": ("http://www.w3.org/2001/04/xmldsig-more#rsa-sha256", "http://www.w3.org/2001/04/xmlenc#sha256", hashes.SHA256, hashlib.sha256),
}


def _ds(pai, tag, **attrs):
    return etree.SubElement(pai, f"{{{DS}}}{tag}", **attrs)


def _c14n(el) -> bytes:
    """C14N inclusiva de um subelemento.

    A c14n de subárvore do libxml2 emite xmlns="" indevidos nos descendentes quando o
    namespace padrão foi declarado num ancestral (o digest deixa de bater na Sefin).
    Copiar o elemento para um documento próprio leva as declarações de namespace em escopo
    para o próprio elemento, o que produz o mesmo resultado da C14N inclusiva da subárvore
    (o documento não usa atributos xml:*)."""
    return etree.tostring(copy.deepcopy(el), method="c14n", exclusive=False, with_comments=False)


def assinar(raiz, certificado, algoritmo: str = "sha1", tag_assinada: str = "infDPS"):
    """Assina in-place o elemento filho `tag_assinada` de `raiz` e devolve a raiz."""
    sig_uri, dig_uri, hash_cls, hashlib_fn = ALG[algoritmo]
    alvo = raiz.find(f"{{{raiz.nsmap[None]}}}{tag_assinada}")
    ref_id = alvo.get("Id")
    digest = base64.b64encode(hashlib_fn(_c14n(alvo)).digest()).decode()

    sig = etree.SubElement(raiz, f"{{{DS}}}Signature", nsmap={None: DS})
    si = _ds(sig, "SignedInfo")
    _ds(si, "CanonicalizationMethod", Algorithm=C14N)
    _ds(si, "SignatureMethod", Algorithm=sig_uri)
    ref = _ds(si, "Reference", URI=f"#{ref_id}")
    tr = _ds(ref, "Transforms")
    _ds(tr, "Transform", Algorithm=ENVELOPED)
    _ds(tr, "Transform", Algorithm=C14N)
    _ds(ref, "DigestMethod", Algorithm=dig_uri)
    _ds(ref, "DigestValue").text = digest

    valor = certificado.chave.sign(_c14n(si), padding.PKCS1v15(), hash_cls())
    _ds(sig, "SignatureValue").text = base64.b64encode(valor).decode()
    ki = _ds(sig, "KeyInfo")
    x5 = _ds(ki, "X509Data")
    _ds(x5, "X509Certificate").text = base64.b64encode(certificado.cert_der()).decode()
    return raiz


def verificar(xml: bytes) -> bool:
    """Verificação independente (re-parse do XML serializado)."""
    raiz = etree.fromstring(xml)
    sig = raiz.find(f"{{{DS}}}Signature")
    si = sig.find(f"{{{DS}}}SignedInfo")
    ref = si.find(f"{{{DS}}}Reference")
    alg = "sha256" if "sha256" in si.find(f"{{{DS}}}SignatureMethod").get("Algorithm") else "sha1"
    _, _, hash_cls, hashlib_fn = ALG[alg]
    alvo = raiz.xpath("//*[@Id=$i]", i=ref.get("URI")[1:])[0]
    # transformação enveloped: a assinatura está fora de infDPS, então o digest é direto
    if base64.b64encode(hashlib_fn(_c14n(alvo)).digest()).decode() != ref.find(f"{{{DS}}}DigestValue").text:
        return False
    cert = x509.load_der_x509_certificate(base64.b64decode(sig.find(f".//{{{DS}}}X509Certificate").text))
    try:
        cert.public_key().verify(
            base64.b64decode(sig.find(f"{{{DS}}}SignatureValue").text), _c14n(si), padding.PKCS1v15(), hash_cls()
        )
        return True
    except InvalidSignature:
        return False
