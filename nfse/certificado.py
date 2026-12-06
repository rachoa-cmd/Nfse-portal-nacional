"""Leitura do certificado digital A1 (PKCS#12 / .pfx) do prestador."""
import datetime
import os
import re
import tempfile
from contextlib import contextmanager

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

from .db import DATA_DIR

CERT_PATH = os.path.join(DATA_DIR, "certificado.pfx")


class CertificadoErro(Exception):
    pass


class Certificado:
    def __init__(self, pfx: bytes, senha: str):
        try:
            chave, cert, cadeia = pkcs12.load_key_and_certificates(pfx, (senha or "").encode())
        except ValueError as e:
            raise CertificadoErro("Não foi possível abrir o certificado: senha incorreta ou arquivo inválido.") from e
        if chave is None or cert is None:
            raise CertificadoErro("O arquivo .pfx não contém chave privada e certificado.")
        self.chave = chave
        self.cert = cert
        self.cadeia = cadeia or []
        self.senha = senha or ""

    # ---- informações ----
    @property
    def titular(self) -> str:
        cn = self.cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
        return cn[0].value if cn else self.cert.subject.rfc4514_string()

    @property
    def documento(self) -> str:
        """CNPJ/CPF do titular. e-CNPJ ICP-Brasil costuma trazer 'RAZAO SOCIAL:CNPJ' no CN."""
        m = re.search(r":([0-9A-Z]{14}|[0-9]{11})$", self.titular)
        return m.group(1) if m else ""

    @property
    def validade(self) -> datetime.datetime:
        return self.cert.not_valid_after_utc

    def info(self) -> dict:
        agora = datetime.datetime.now(datetime.timezone.utc)
        return {
            "titular": self.titular,
            "documento": self.documento,
            "emissor": self.cert.issuer.rfc4514_string(),
            "valido_de": self.cert.not_valid_before_utc.isoformat(),
            "valido_ate": self.validade.isoformat(),
            "vencido": self.validade < agora,
            "dias_restantes": (self.validade - agora).days,
        }

    def cert_der(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.DER)

    @contextmanager
    def arquivos_pem(self):
        """Gera arquivos PEM temporários (chave cifrada com a senha) para o TLS mútuo."""
        senha = self.senha.encode() or b"nfse-temp"
        cert_pem = self.cert.public_bytes(serialization.Encoding.PEM) + b"".join(
            c.public_bytes(serialization.Encoding.PEM) for c in self.cadeia
        )
        key_pem = self.chave.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(senha),
        )
        dirpath = tempfile.mkdtemp(prefix="nfse-")
        cpath, kpath = os.path.join(dirpath, "c.pem"), os.path.join(dirpath, "k.pem")
        try:
            for p, conteudo in ((cpath, cert_pem), (kpath, key_pem)):
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(conteudo)
            yield cpath, kpath, senha
        finally:
            for p in (cpath, kpath):
                try:
                    os.remove(p)
                except OSError:
                    pass
            try:
                os.rmdir(dirpath)
            except OSError:
                pass


def salvar(pfx: bytes, senha: str) -> Certificado:
    cert = Certificado(pfx, senha)  # valida antes de gravar
    os.makedirs(DATA_DIR, exist_ok=True)
    fd = os.open(CERT_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pfx)
    return cert


def carregar(senha: str):
    if not os.path.exists(CERT_PATH):
        return None
    with open(CERT_PATH, "rb") as f:
        return Certificado(f.read(), senha)
