"""Usuários do sistema: login com senha (hash scrypt/pbkdf2 do Werkzeug) e perfis.

Perfis:
  admin   — tudo, inclusive parâmetros, certificado digital e cadastro de usuários
  emissor — emitir notas, consultar notas e cadastrar clientes
"""
import re

from werkzeug.security import check_password_hash, generate_password_hash

from . import db

PERFIS = ("admin", "emissor")
SENHA_MIN = 8


class UsuarioErro(Exception):
    def __init__(self, erros):
        self.erros = erros if isinstance(erros, list) else [erros]
        super().__init__("; ".join(self.erros))


def inicializar():
    with db.conectar() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                login TEXT NOT NULL UNIQUE COLLATE NOCASE,
                senha_hash TEXT NOT NULL,
                perfil TEXT NOT NULL DEFAULT 'emissor',
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                ultimo_acesso TEXT
            );
            """
        )
        cols = [r["name"] for r in con.execute("PRAGMA table_info(notas)")]
        if "emitido_por" not in cols:
            con.execute("ALTER TABLE notas ADD COLUMN emitido_por TEXT")


def _publico(r) -> dict:
    d = dict(r)
    d.pop("senha_hash", None)
    return d


def versao_sessao(r) -> str:
    """Muda quando a senha muda: invalida sessões abertas com a senha antiga."""
    return r["senha_hash"][-16:]


def validar_senha(senha: str) -> list:
    if not senha or len(senha) < SENHA_MIN:
        return [f"A senha precisa ter pelo menos {SENHA_MIN} caracteres."]
    return []


def contar() -> int:
    with db.conectar() as con:
        return con.execute("SELECT COUNT(*) c FROM usuarios").fetchone()["c"]


def listar():
    with db.conectar() as con:
        return [_publico(r) for r in con.execute("SELECT * FROM usuarios ORDER BY nome")]


def obter(uid):
    with db.conectar() as con:
        return con.execute("SELECT * FROM usuarios WHERE id=?", (uid,)).fetchone()


def autenticar(login: str, senha: str):
    with db.conectar() as con:
        r = con.execute("SELECT * FROM usuarios WHERE login=? AND ativo=1", ((login or "").strip(),)).fetchone()
        if r and check_password_hash(r["senha_hash"], senha or ""):
            con.execute("UPDATE usuarios SET ultimo_acesso=datetime('now','localtime') WHERE id=?", (r["id"],))
            return r
    # custo parecido mesmo quando o login não existe (evita descobrir logins pelo tempo de resposta)
    check_password_hash(generate_password_hash("x"), senha or "")
    return None


def _admins_ativos(con, exceto=None) -> int:
    return con.execute(
        "SELECT COUNT(*) c FROM usuarios WHERE perfil='admin' AND ativo=1 AND id<>?", (exceto or 0,)
    ).fetchone()["c"]


def criar(nome: str, login: str, senha: str, perfil: str = "emissor") -> dict:
    nome, login = (nome or "").strip(), (login or "").strip().lower()
    erros = []
    if not nome:
        erros.append("Informe o nome.")
    if not re.fullmatch(r"[a-z0-9._-]{3,30}", login):
        erros.append("Login: 3 a 30 caracteres, só letras minúsculas, números, ponto, hífen ou sublinhado.")
    if perfil not in PERFIS:
        erros.append("Perfil inválido.")
    erros += validar_senha(senha)
    if erros:
        raise UsuarioErro(erros)
    with db._lock, db.conectar() as con:
        try:
            cur = con.execute(
                "INSERT INTO usuarios (nome, login, senha_hash, perfil) VALUES (?,?,?,?)",
                (nome, login, generate_password_hash(senha), perfil),
            )
        except db.sqlite3.IntegrityError:
            raise UsuarioErro("Já existe um usuário com este login.")
        return _publico(con.execute("SELECT * FROM usuarios WHERE id=?", (cur.lastrowid,)).fetchone())


def atualizar(uid: int, nome=None, perfil=None, ativo=None) -> dict:
    with db._lock, db.conectar() as con:
        r = con.execute("SELECT * FROM usuarios WHERE id=?", (uid,)).fetchone()
        if not r:
            raise UsuarioErro("Usuário não encontrado.")
        novo_perfil = perfil if perfil is not None else r["perfil"]
        novo_ativo = int(bool(ativo)) if ativo is not None else r["ativo"]
        if novo_perfil not in PERFIS:
            raise UsuarioErro("Perfil inválido.")
        if r["perfil"] == "admin" and r["ativo"] and (novo_perfil != "admin" or not novo_ativo) \
                and _admins_ativos(con, exceto=uid) == 0:
            raise UsuarioErro("É preciso manter pelo menos um administrador ativo.")
        con.execute(
            "UPDATE usuarios SET nome=?, perfil=?, ativo=? WHERE id=?",
            ((nome or r["nome"]).strip(), novo_perfil, novo_ativo, uid),
        )
        return _publico(con.execute("SELECT * FROM usuarios WHERE id=?", (uid,)).fetchone())


def definir_senha(uid: int, senha: str):
    erros = validar_senha(senha)
    if erros:
        raise UsuarioErro(erros)
    with db._lock, db.conectar() as con:
        con.execute("UPDATE usuarios SET senha_hash=? WHERE id=?", (generate_password_hash(senha), uid))


def excluir(uid: int) -> str:
    with db._lock, db.conectar() as con:
        r = con.execute("SELECT * FROM usuarios WHERE id=?", (uid,)).fetchone()
        if not r:
            raise UsuarioErro("Usuário não encontrado.")
        if r["perfil"] == "admin" and r["ativo"] and _admins_ativos(con, exceto=uid) == 0:
            raise UsuarioErro("É preciso manter pelo menos um administrador ativo.")
        emitiu = con.execute("SELECT 1 FROM notas WHERE emitido_por=? LIMIT 1", (r["login"],)).fetchone()
        if emitiu:  # preserva o histórico de quem emitiu
            con.execute("UPDATE usuarios SET ativo=0 WHERE id=?", (uid,))
            return "inativado"
        con.execute("DELETE FROM usuarios WHERE id=?", (uid,))
        return "excluido"
