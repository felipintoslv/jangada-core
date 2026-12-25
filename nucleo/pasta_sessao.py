"""Onde estão os registros de uma sessão: sessoes/SESSAO/ ou, sem ela, agentes/.

Só leitura: nada aqui cria, grava ou apaga. A raiz do estado é a âncora; abaixo
dela cada componente é aberto por descritor, sem seguir link. O agente X grava
em sessoes/X, então ali só X.json vale, e só como registro da sessão X.

Uso pelos comandos de bin/: pasta_sessao.py ESTADO SESSAO NOME, que imprime o
arquivo NOME de sessoes/SESSAO. A regra da pasta, para eles, é
jangada_pasta_sessao em bin/jangada-config.
"""

import contextlib
import errno
import json
import os
from pathlib import Path
import stat
import sys
from typing import NamedTuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sessoes import LIMITE, eh_sessao, nome_valido  # noqa: E402

FALHAS = (OSError, ValueError, RecursionError)


class Pasta(NamedTuple):
    """Pasta aberta; fd None quando nem agentes/ existe. Vale só dentro do with."""
    fd: int | None
    propria: bool


class Sessao(NamedTuple):
    """Registro ou erro. Os dois vazios, só em proprias(): pasta sem registro."""
    nome: str
    propria: bool
    registro: dict | None = None
    erro: Exception | None = None


@contextlib.contextmanager
def pasta_leitura(caminho, pasta_fd=None):
    try:
        fd = os.open(caminho, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=pasta_fd)
    except FileNotFoundError:
        fd = None
    try:
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


def ler(fd, nome):
    arquivo_fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(arquivo_fd, 'rb') as arquivo:
        info = os.fstat(arquivo.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMITE:
            raise ValueError('Fonte deve ser regular e ter no máximo 1 MiB.')
        bruto = arquivo.read(LIMITE + 1)
    if len(bruto) > LIMITE:
        raise ValueError('Fonte excedeu 1 MiB.')
    return bruto.decode('utf-8')


def objeto(fd, nome):
    return como_objeto(ler(fd, nome))


def como_objeto(texto):
    dados = json.loads(texto)
    if not isinstance(dados, dict):
        raise ValueError('Registro deve ser objeto JSON.')
    return dados


def base(raiz, nome):
    """Pasta direta da raiz, dada por caminho ou por descritor já aberto."""
    if isinstance(raiz, int):
        return pasta_leitura(nome, raiz)
    return pasta_leitura(Path(raiz).resolve() / nome)


@contextlib.contextmanager
def resolver(raiz, sessao):
    """Pasta da sessão, aberta. Só a ausência de sessoes/SESSAO leva a agentes/."""
    if not nome_valido(sessao):
        raise ValueError('Nome de sessão inválido.')
    with base(raiz, 'sessoes') as sessoes:
        if sessoes is not None:
            with pasta_leitura(sessao, sessoes) as propria:
                if propria is not None:
                    yield Pasta(propria, True)
                    return
    with base(raiz, 'agentes') as agentes:
        yield Pasta(agentes, False)


def conferir(pasta, sessao, dados):
    """Recusa, em sessoes/SESSAO, registro que se diz de outra sessão."""
    if pasta.propria and dados.get('sessao') != sessao:
        raise ValueError('Registro não é da sessão ' + sessao + '.')
    return dados


def registro(pasta, sessao):
    if pasta.fd is None:
        # dir_fd=None abriria o nome na pasta corrente do processo.
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), sessao + '.json')
    return conferir(pasta, sessao, objeto(pasta.fd, sessao + '.json'))


def entradas(fd):
    """(nome, erro) de cada entrada de sessoes/, sem abrir nenhuma."""
    with os.scandir(fd) as itens:
        for item in itens:
            nome, erro = item.name, None
            try:
                info = os.stat(nome, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            except OSError as falha:
                yield nome, falha
                continue
            if not nome_valido(nome):
                erro = ValueError('Nome de sessão inválido.')
            elif not stat.S_ISDIR(info.st_mode):
                erro = ValueError('sessoes/' + nome + ' deve ser pasta sem link.')
            yield nome, erro


def pastas(raiz):
    """(nome, erro) de cada sessoes/X, com ou sem X.json."""
    with base(raiz, 'sessoes') as fd:
        if fd is not None:
            yield from entradas(fd)


def proprias(raiz):
    """Uma Sessao por entrada de sessoes/, inclusive a pasta sem registro."""
    with base(raiz, 'sessoes') as fd:
        if fd is None:
            return
        for nome, erro in entradas(fd):
            dados = None
            if erro is None:
                try:
                    with pasta_leitura(nome, fd) as pasta:
                        if pasta is None:
                            continue
                        try:
                            dados = registro(Pasta(pasta, True), nome)
                        except FileNotFoundError:
                            pass
                except FALHAS as falha:
                    erro = ValueError('sessoes/' + nome + ': ' + str(falha))
            yield Sessao(nome, True, dados, erro)


def registro_agentes(fd, nome):
    """Regra de agentes/ para um arquivo .json; None se não é registro de sessão."""
    if not eh_sessao(nome):
        return None
    try:
        if stat.S_ISDIR(os.stat(nome, dir_fd=fd, follow_symlinks=False).st_mode):
            return None
        if not nome_valido(nome[:-5]):
            raise ValueError('Nome de sessão inválido.')
        return objeto(fd, nome)
    except FileNotFoundError:
        return None


def listar(raiz, ler_agentes=registro_agentes):
    """Uma Sessao por registro, com o conteúdo ou com o erro, uma vez cada.

    Entrada em sessoes/X, mesmo sem registro ou com erro, tira X.json de
    agentes/ da lista. Quem chama precisa olhar o erro de cada item. Pasta
    sessoes ou agentes inválida levanta exceção: a consulta inteira falha.
    ler_agentes troca só a regra de agentes/, onde cada consulta tem a sua.
    """
    novas = set()
    for sessao in proprias(raiz):
        novas.add(sessao.nome)
        if sessao.registro is not None or sessao.erro is not None:
            yield sessao
    with base(raiz, 'agentes') as fd:
        if fd is None:
            return
        with os.scandir(fd) as itens:
            for item in itens:
                nome = item.name[:-5]
                if not item.name.endswith('.json') or nome in novas:
                    continue
                dados = erro = None
                try:
                    dados = ler_agentes(fd, item.name)
                except FALHAS as falha:
                    erro = falha
                if dados is not None or erro is not None:
                    yield Sessao(nome, False, dados, erro)


def texto_proprio(raiz, sessao, nome):
    """Arquivo de sessoes/SESSAO; sem essa pasta recusa, em vez de ler agentes/."""
    if not nome_valido(nome):
        raise ValueError('Nome de arquivo inválido.')
    with resolver(raiz, sessao) as pasta:
        if not pasta.propria:
            raise ValueError('sessoes/' + sessao + ' não existe.')
        texto = ler(pasta.fd, nome)
        if nome == sessao + '.json':
            conferir(pasta, sessao, como_objeto(texto))
        return texto


if __name__ == '__main__':
    try:
        sys.stdout.buffer.write(texto_proprio(*sys.argv[1:]).encode('utf-8'))
    except FALHAS as falha:
        sys.exit('pasta_sessao: ' + str(falha))
