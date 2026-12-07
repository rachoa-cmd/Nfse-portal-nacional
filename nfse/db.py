"""Persistência em SQLite (arquivo data/nfse.db)."""
import json
import os
import sqlite3
import threading

DATA_DIR = os.environ.get("NFSE_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
DB_PATH = os.path.join(DATA_DIR, "nfse.db")
_lock = threading.Lock()

PARAMETROS_PADRAO = {
    # Ambiente: 1 = Produção, 2 = Produção restrita (homologação)
    "ambiente": 2,
    # Prestador (emitente)
    "prestador_doc": "",
    "prestador_im": "",
    "prestador_fone": "",
    "prestador_email": "",
    "cnae_principal": "",               # 7 dígitos; educação infantil/fundamental libera filhos no cadastro
    "cod_municipio_emissor": "",        # cLocEmi (IBGE 7 dígitos)
    "op_simp_nac": 1,                   # 1 Não optante | 2 MEI | 3 ME/EPP
    "reg_ap_trib_sn": 1,                # só ME/EPP: 1 tudo pelo SN | 2 ISS fora do SN | 3 ISS e federais fora do SN
    "reg_esp_trib": 0,                  # 0 Nenhum ... (ver README)
    # Numeração da DPS
    "serie": "900",                     # aplicativo próprio: 00001 a 49999
    "proximo_ndps": 1,
    "fuso_horario": "-03:00",
    # Pré-preenchimento de cada nova nota
    "aliquota_padrao": 5.00,
    "ctribnac_padrao": "",
    "ctribmun_padrao": "",
    "cnbs_padrao": "",
    "descricao_padrao": "",
    "cod_municipio_prestacao": "",      # vazio = mesmo do emissor
    # Tributação
    "trib_issqn": 1,                    # 1 Tributável | 2 Imunidade | 3 Exportação | 4 Não incidência
    "tp_ret_issqn": 1,                  # 1 Não retido | 2 Retido pelo tomador | 3 Retido pelo intermediário
    "municipio_conveniado": True,       # município de incidência aderente ao Sistema Nacional
    "envio_paliq": "auto",              # auto | sempre | nunca
    "p_tot_trib_sn": "",                # % total aproximado dos tributos do Simples (ME/EPP)
    # Assinatura / transmissão
    "algoritmo_assinatura": "sha1",     # sha1 (padrão do manual) | sha256
    "url_sefin": "",                    # vazio = URL oficial do ambiente
    "cert_senha": "",
}


def conectar():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def inicializar():
    with conectar() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS parametros (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                documento TEXT NOT NULL UNIQUE,
                email TEXT,
                valor_padrao REAL NOT NULL DEFAULT 0,
                descricao_servico TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS cliente_filhos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
                nome TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_cliente_filhos_nome ON cliente_filhos (nome);
            CREATE TABLE IF NOT EXISTS notas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER REFERENCES clientes(id),
                tomador_nome TEXT NOT NULL,
                tomador_doc TEXT NOT NULL,
                tomador_email TEXT,
                valor REAL NOT NULL,
                aliquota REAL,
                valor_iss REAL,
                ctribnac TEXT NOT NULL,
                ctribmun TEXT,
                cnbs TEXT,
                descricao TEXT NOT NULL,
                data_emissao TEXT NOT NULL,
                dh_emi TEXT,
                ambiente INTEGER NOT NULL,
                serie TEXT NOT NULL,
                ndps INTEGER NOT NULL,
                id_dps TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                chave_acesso TEXT,
                numero_nfse TEXT,
                mensagem TEXT,
                xml_dps TEXT,
                xml_nfse TEXT,
                resposta TEXT,
                criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                atualizado_em TEXT,
                UNIQUE (ambiente, serie, ndps)
            );
            """
        )


# ---------- parâmetros ----------
def obter_parametros() -> dict:
    with conectar() as con:
        rows = con.execute("SELECT chave, valor FROM parametros").fetchall()
    p = dict(PARAMETROS_PADRAO)
    for r in rows:
        try:
            p[r["chave"]] = json.loads(r["valor"])
        except ValueError:
            p[r["chave"]] = r["valor"]
    return p


def salvar_parametros(novos: dict):
    with _lock, conectar() as con:
        for k, v in novos.items():
            if k in PARAMETROS_PADRAO:
                con.execute(
                    "INSERT INTO parametros (chave, valor) VALUES (?, ?) "
                    "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                    (k, json.dumps(v)),
                )


def reservar_numero_dps(ambiente: int, serie: str) -> int:
    """Reserva o próximo nDPS de forma atômica (nunca reutiliza um número já gravado)."""
    with _lock, conectar() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT valor FROM parametros WHERE chave='proximo_ndps'").fetchone()
        proximo = int(json.loads(row["valor"])) if row else int(PARAMETROS_PADRAO["proximo_ndps"])
        maior = con.execute(
            "SELECT MAX(ndps) m FROM notas WHERE ambiente=? AND serie=?", (ambiente, serie)
        ).fetchone()["m"]
        numero = max(proximo, (maior or 0) + 1)
        con.execute(
            "INSERT INTO parametros (chave, valor) VALUES ('proximo_ndps', ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            (json.dumps(numero + 1),),
        )
        con.commit()
        return numero


# ---------- clientes ----------
def _filhos(con, cid):
    return [r["nome"] for r in con.execute("SELECT nome FROM cliente_filhos WHERE cliente_id=? ORDER BY id", (cid,))]


def listar_clientes(incluir_inativos=False):
    sql = "SELECT * FROM clientes" + ("" if incluir_inativos else " WHERE ativo=1") + " ORDER BY nome"
    with conectar() as con:
        return [dict(r, filhos=_filhos(con, r["id"])) for r in con.execute(sql).fetchall()]


def obter_cliente(cid):
    with conectar() as con:
        r = con.execute("SELECT * FROM clientes WHERE id=?", (cid,)).fetchone()
        return dict(r, filhos=_filhos(con, cid)) if r else None


def salvar_cliente(dados: dict, cid=None):
    """`dados["filhos"]`: lista de nomes, ou None para não alterar os filhos gravados."""
    campos = ("nome", "documento", "email", "valor_padrao", "descricao_servico", "ativo")
    valores = [dados.get(c) for c in campos]
    with _lock, conectar() as con:
        if cid:
            con.execute(
                "UPDATE clientes SET nome=?, documento=?, email=?, valor_padrao=?, descricao_servico=?, ativo=? WHERE id=?",
                (*valores, cid),
            )
        else:
            cid = con.execute(
                "INSERT INTO clientes (nome, documento, email, valor_padrao, descricao_servico, ativo) VALUES (?,?,?,?,?,?)",
                valores,
            ).lastrowid
        if dados.get("filhos") is not None:
            con.execute("DELETE FROM cliente_filhos WHERE cliente_id=?", (cid,))
            con.executemany("INSERT INTO cliente_filhos (cliente_id, nome) VALUES (?, ?)", [(cid, n) for n in dados["filhos"]])
        return cid


def excluir_cliente(cid):
    with _lock, conectar() as con:
        usado = con.execute("SELECT 1 FROM notas WHERE cliente_id=? LIMIT 1", (cid,)).fetchone()
        if usado:  # preserva histórico: apenas inativa
            con.execute("UPDATE clientes SET ativo=0 WHERE id=?", (cid,))
            return "inativado"
        con.execute("DELETE FROM cliente_filhos WHERE cliente_id=?", (cid,))
        con.execute("DELETE FROM clientes WHERE id=?", (cid,))
        return "excluido"


# ---------- notas ----------
def inserir_nota(n: dict) -> int:
    cols = list(n.keys())
    with _lock, conectar() as con:
        cur = con.execute(
            f"INSERT INTO notas ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            [n[c] for c in cols],
        )
        return cur.lastrowid


def atualizar_nota(nid: int, campos: dict):
    campos = dict(campos)
    sets = ", ".join(f"{k}=?" for k in campos) + ", atualizado_em=datetime('now','localtime')"
    with _lock, conectar() as con:
        con.execute(f"UPDATE notas SET {sets} WHERE id=?", [*campos.values(), nid])


def obter_nota(nid):
    with conectar() as con:
        r = con.execute("SELECT * FROM notas WHERE id=?", (nid,)).fetchone()
        return dict(r) if r else None


def listar_notas(limite=200):
    with conectar() as con:
        return [
            dict(r)
            for r in con.execute(
                "SELECT id, tomador_nome, tomador_doc, valor, aliquota, valor_iss, ctribnac, data_emissao, "
                "ambiente, serie, ndps, id_dps, status, chave_acesso, numero_nfse, mensagem, criado_em, emitido_por "
                "FROM notas ORDER BY id DESC LIMIT ?",
                (limite,),
            ).fetchall()
        ]
