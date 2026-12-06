"""Backup da pasta data/ (banco de dados, certificado e notas) em backups/*.zip.

    python backup.py           backup imediato
    python backup.py --pasta "D:\\Backup NFSe"   grava também uma cópia em outra pasta (pendrive, Google Drive...)

Usa a API de backup do SQLite, então é seguro mesmo com o sistema aberto.
"""
import datetime
import glob
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile

PASTA = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("NFSE_DATA_DIR", os.path.join(PASTA, "data"))
DESTINO = os.path.join(PASTA, "backups")
MANTER = 30


def fazer_backup(copia_em=None) -> str:
    if not os.path.isdir(DATA):
        raise FileNotFoundError("Pasta data/ ainda não existe (o sistema nunca foi aberto).")
    os.makedirs(DESTINO, exist_ok=True)
    nome = f"nfse-backup-{datetime.datetime.now():%Y-%m-%d_%H%M%S}.zip"
    arq = os.path.join(DESTINO, nome)
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(arq, "w", zipfile.ZIP_DEFLATED) as z:
        for raiz, _, arquivos in os.walk(DATA):
            for a in arquivos:
                origem = os.path.join(raiz, a)
                rel = os.path.relpath(origem, os.path.dirname(DATA))
                if a.endswith(".db"):
                    copia = os.path.join(tmp, a)
                    with sqlite3.connect(origem) as src, sqlite3.connect(copia) as dst:
                        src.backup(dst)
                    z.write(copia, rel)
                elif not a.endswith(("-wal", "-shm", "-journal")):
                    z.write(origem, rel)
    for velho in sorted(glob.glob(os.path.join(DESTINO, "nfse-backup-*.zip")))[:-MANTER]:
        os.remove(velho)
    if copia_em:
        os.makedirs(copia_em, exist_ok=True)
        shutil.copy2(arq, copia_em)
    return arq


def backup_diario():
    """Faz no máximo um backup automático por dia. Retorna o arquivo criado ou None."""
    if not os.path.isdir(DATA):
        return None
    hoje = f"nfse-backup-{datetime.date.today():%Y-%m-%d}_"
    if any(os.path.basename(f).startswith(hoje) for f in glob.glob(os.path.join(DESTINO, "*.zip"))):
        return None
    return fazer_backup()


if __name__ == "__main__":
    copia = None
    if "--pasta" in sys.argv:
        copia = sys.argv[sys.argv.index("--pasta") + 1]
    try:
        print("Backup gravado em:", fazer_backup(copia))
        if copia:
            print("Cópia gravada em:", copia)
    except Exception as e:
        sys.exit(f"Erro no backup: {e}")
