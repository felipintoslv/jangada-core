"""Leitura e conferência da política de projeto, sem execução de comandos."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata

LIMITE = 65536
NOME = re.compile(r"[A-Za-z0-9._-]+\Z")

# O sufixo ctl cobre hyprctl, systemctl e semelhantes. Esses nomes ficam fora
# da lista porque testes/fronteiras.sh recusa hyprctl em nucleo/.
RECUSADOS = set("""sh bash zsh dash fish env xargs find git ssh scp rsync curl wget nc
ncat socat sudo su doas pacman yay paru pip pip3 uv npm npx pnpm yarn cargo tmux
bwrap docker podman chmod chown rm dd mkfs install.sh""".split())


def exigir(condicao, mensagem):
    if not condicao:
        raise ValueError(mensagem)


def objeto(pares):
    resultado = {}
    for chave, valor in pares:
        exigir(chave not in resultado, f"chave repetida: {chave}")
        resultado[chave] = valor
    return resultado


def decodificar(dados):
    try:
        return json.loads(dados.decode("utf-8"), object_pairs_hook=objeto,
                          parse_constant=lambda valor: exigir(False, f"valor inválido: {valor}"))
    except RecursionError as erro:
        raise ValueError("JSON excede o limite de aninhamento") from erro


def texto(valor):
    return isinstance(valor, str) and not any(
        unicodedata.category(c) in ("Cc", "Cs") for c in valor)


def campos(valor, permitidos, obrigatorios):
    exigir(type(valor) is dict, "esperado objeto JSON")
    exigir(not valor.keys() - permitidos, "campo desconhecido")
    exigir(obrigatorios <= valor.keys(), "campo obrigatório ausente")


def conferir(politica, raiz):
    campos(politica, {"versao", "raiz", "mediacao", "timeout_max_s", "saida_max_bytes", "executar"},
           {"versao", "raiz"})
    p = dict(versao=1, mediacao=False, timeout_max_s=180, saida_max_bytes=262144, executar=[])
    p.update(politica)
    exigir(type(p["versao"]) is int and p["versao"] == 1, "versao deve ser 1")
    exigir(texto(p["raiz"]) and os.path.isabs(p["raiz"]), "raiz deve ser caminho absoluto")
    exigir(os.path.realpath(p["raiz"]) == os.path.realpath(raiz),
           f"raízes diferentes: política {p['raiz']!r}; repositório {raiz!r}")
    exigir(type(p["mediacao"]) is bool, "mediacao deve ser booleana")
    for chave, minimo, maximo in (("timeout_max_s", 1, 600), ("saida_max_bytes", 1024, 1048576)):
        exigir(type(p[chave]) is int and minimo <= p[chave] <= maximo, f"{chave} fora do intervalo")
    exigir(type(p["executar"]) is list and len(p["executar"]) <= 64, "executar deve ter até 64 regras")
    ids = set()
    regras = []
    for regra in p["executar"]:
        campos(regra, {"id", "binario", "script_relativo", "prefixo_obrigatorio", "proibir_flags", "argumentos_obrigatorios"}, {"id"})
        identificador = regra["id"]
        exigir(isinstance(identificador, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", identificador), "id inválido")
        exigir(identificador not in ids, "id repetido")
        ids.add(identificador)
        exigir(("binario" in regra) != ("script_relativo" in regra), "regra exige binario ou script_relativo")
        if "binario" in regra:
            b = regra["binario"]
            exigir(isinstance(b, str) and NOME.fullmatch(b) and b not in (".", ".."), "binario inválido")
            exigir(b != "jangada" and not b.startswith("jangada-") and b not in RECUSADOS and not b.endswith("ctl"), f"binario recusado: {b}")
        else:
            s = regra["script_relativo"]
            exigir(texto(s) and all(c not in ("", ".", "..") for c in s.split("/")), "script_relativo inválido")
        r = dict(regra)
        for chave in ("prefixo_obrigatorio", "proibir_flags", "argumentos_obrigatorios"):
            lista = r.setdefault(chave, [])
            exigir(type(lista) is list and all(texto(v) for v in lista), f"{chave} deve ser lista de textos sem controle")
        exigir(not r["argumentos_obrigatorios"], "argumentos_obrigatorios só aceita lista vazia")
        regras.append(r)
    p["executar"] = regras
    return p


def resumo(politica):
    dados = json.dumps(politica, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(dados).hexdigest()


def seguro(fd, pasta=False):
    st = os.fstat(fd)
    exigir((stat.S_ISDIR(st.st_mode) if pasta else stat.S_ISREG(st.st_mode)), "tipo de arquivo inválido")
    exigir(st.st_uid == os.getuid() and not st.st_mode & 0o022, "dono ou permissões inseguros")
    if not pasta:
        exigir(st.st_nlink == 1 and st.st_size <= LIMITE, "arquivo excede 64 KiB ou possui ligações extras")


def ler(config, slug, raiz, sem_mediacao=False, sem_politica=False):
    exigir(isinstance(slug, str) and NOME.fullmatch(slug) and slug not in (".", ".."), "slug inválido")
    try:
        cf = os.open(config, os.O_RDONLY | os.O_DIRECTORY)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    try:
        try:
            df = os.open("projetos", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=cf)
        except FileNotFoundError:
            return {}
        try:
            seguro(cf, pasta=True)
            seguro(df, pasta=True)
            try:
                fd = os.open(slug + ".json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=df)
            except FileNotFoundError:
                return {}
            try:
                seguro(fd)
                with os.fdopen(fd, "rb", closefd=False) as arquivo:
                    dados = arquivo.read(LIMITE + 1)
                exigir(len(dados) <= LIMITE, "arquivo excede 64 KiB")
            finally:
                os.close(fd)
        finally:
            os.close(df)
    finally:
        os.close(cf)
    p = conferir(decodificar(dados), raiz)
    if sem_mediacao:
        p["mediacao"] = False
    if sem_politica:
        p["executar"] = []
    return {"politica_sessao": p, "politica_sha256": resumo(p)}


def conferir_congelada(registro):
    exigir(type(registro) is dict, "registro deve ser objeto")
    presentes = [c in registro for c in ("politica_sessao", "politica_sha256")]
    exigir(presentes[0] == presentes[1], "par da política congelada incompleto")
    if not presentes[0]:
        return False
    exigir(texto(registro.get("raiz")) and registro["raiz"], "raiz do registro inválida")
    p = conferir(registro["politica_sessao"], registro["raiz"])
    exigir(p == registro["politica_sessao"], "política congelada incompleta")
    exigir(resumo(p) == registro["politica_sha256"], "hash da política congelada divergente")
    return True


def conferir_registro(caminho, pasta, agente, perfil):
    try:
        fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return
            with os.fdopen(fd, "rb", closefd=False) as arquivo:
                dados = arquivo.read(1048577)
            if len(dados) > 1048576:
                return
            r = decodificar(dados)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return
    if type(r) is dict and conferir_congelada(r):
        autor = r.get("agente")
        exigir(texto(autor) and os.path.basename(autor.split(" ", 1)[0]) == agente,
               "provedor da sessão difere do registro protegido")
        exigir(r.get("perfil", "") == perfil,
               "perfil da sessão difere do registro protegido")
        destino = r.get("worktree") or r["raiz"]
        exigir(texto(destino) and os.path.realpath(pasta) == os.path.realpath(destino),
               "pasta da sessão difere do registro protegido")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    leitura = sub.add_parser("ler")
    leitura.add_argument("config")
    leitura.add_argument("slug")
    leitura.add_argument("raiz")
    leitura.add_argument("--sem-mediacao", action="store_true")
    leitura.add_argument("--sem-politica-projeto", action="store_true")
    congelada = sub.add_parser("conferir")
    congelada.add_argument("registro")
    congelada.add_argument("pasta")
    congelada.add_argument("agente")
    congelada.add_argument("perfil")
    args = parser.parse_args()
    try:
        if args.comando == "ler":
            print(json.dumps(ler(args.config, args.slug, args.raiz, args.sem_mediacao,
                                 args.sem_politica_projeto), ensure_ascii=False))
        else:
            conferir_registro(args.registro, args.pasta, args.agente, args.perfil)
    except RecursionError:
        print("política de projeto: JSON excede o limite de aninhamento", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError) as erro:
        print(f"política de projeto: {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
