"""Inicia o sistema no computador local e abre o navegador.

Usado pelo iniciar.bat (Windows). Também funciona em Linux/Mac:  python iniciar.py
- Faz backup automático da pasta data/ uma vez por dia (pasta backups/, mantém os 30 mais recentes).
- Se o sistema já estiver aberto, apenas abre o navegador.
- Se existir o arquivo certificados-ca.pem na pasta do sistema, ele é usado para validar o TLS da Sefin.
"""
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

PASTA = os.path.dirname(os.path.abspath(__file__))
os.chdir(PASTA)
sys.path.insert(0, PASTA)

HOST = "127.0.0.1"  # só este computador acessa o sistema
PORTA = int(os.environ.get("NFSE_PORTA", "5000"))

ca = os.path.join(PASTA, "certificados-ca.pem")
if os.path.exists(ca) and not os.environ.get("NFSE_CA_BUNDLE"):
    os.environ["NFSE_CA_BUNDLE"] = ca


def ja_rodando(porta):
    try:
        with urllib.request.urlopen(f"http://{HOST}:{porta}/api/ambiente", timeout=2) as r:
            return "ambiente" in json.loads(r.read().decode())
    except Exception:
        return False


def porta_livre(porta):
    with socket.socket() as s:
        return s.connect_ex((HOST, porta)) != 0


def abrir_navegador(url):
    time.sleep(1.5)
    webbrowser.open(url)


def main():
    import backup

    porta = PORTA
    for tentativa in range(10):
        if ja_rodando(porta):
            print(f"O sistema já está aberto. Abrindo o navegador em http://localhost:{porta}")
            webbrowser.open(f"http://localhost:{porta}")
            return
        if porta_livre(porta):
            break
        porta += 1
    else:
        sys.exit("Nenhuma porta livre encontrada entre %d e %d." % (PORTA, PORTA + 9))

    try:
        arq = backup.backup_diario()
        if arq:
            print(f"Backup do dia gravado em: {arq}")
    except Exception as e:  # backup nunca impede o uso do sistema
        print(f"Aviso: não foi possível fazer o backup automático ({e}).")

    from app import app

    url = f"http://localhost:{porta}"
    print("=" * 64)
    print(f"  NFS-e Nacional rodando em {url}")
    print("  NÃO FECHE esta janela enquanto estiver usando o sistema.")
    print("  Para encerrar, feche esta janela (ou pressione Ctrl+C).")
    print("=" * 64)
    threading.Thread(target=abrir_navegador, args=(url,), daemon=True).start()
    try:
        from waitress import serve
        serve(app, host=HOST, port=porta, threads=4)
    except ImportError:
        app.run(host=HOST, port=porta)


if __name__ == "__main__":
    main()
