"""Modo de provedor único por projeto: leitura conferida, ativação e retirada.

O registro fica em CONFIG/modos/SLUG.json. Quem só precisa saber o modo usa
"ler", que não altera nada. As recusas de "ligar" evitam o acionamento por
engano ou por instrução a um agente; não contêm processo hostil com o usuário
do dono, que pode gravar o arquivo direto.
"""
import argparse
import errno
import io
import itertools
import json
import os
import re
import secrets
import shutil
import stat
import sys
import termios
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from hook_agy import isolado, limpar  # noqa: E402
from politica import LIMITE, NOME, campos, decodificar, exigir, seguro, texto  # noqa: E402

PROVEDORES = ('claude', 'codex', 'agy')
CAMPOS = {'versao', 'raiz', 'provedor', 'desde', 'ate', 'ativacao'}
HORA = 3600
PRAZO_MAX = 7 * 24 * HORA
TOLERANCIA = 60
ATIVACAO = re.compile(r'[0-9a-f]{32}')
# A leitura e a lista só abrem nomes que terminam em .json.
ANTERIOR = '.anterior'
PASTA = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
INTERPRETADORES = re.compile(r'(?:node|nodejs|bun|deno|sh|bash|python[0-9.]*)')
# O executável do Claude instalado leva só o número da versão no nome.
CLAUDE_VERSAO = re.compile(r'/claude/versions/[^/]+$')


class Uso(ValueError):
    """Argumento inválido: sai com 2."""


def conferir(modo, raiz, agora):
    campos(modo, CAMPOS, CAMPOS)
    exigir(type(modo['versao']) is int and modo['versao'] == 1, 'versao deve ser 1')
    exigir(texto(modo['raiz']) and os.path.isabs(modo['raiz']), 'raiz deve ser caminho absoluto')
    exigir(modo['raiz'] == os.path.realpath(raiz),
           f"raízes diferentes: modo {modo['raiz']!r}; repositório {os.fspath(raiz)!r}")
    exigir(modo['provedor'] in PROVEDORES, 'provedor deve ser claude, codex ou agy')
    for chave in ('desde', 'ate'):
        exigir(type(modo[chave]) is int and modo[chave] > 0, f'{chave} deve ser inteiro em segundos')
    exigir(modo['desde'] <= agora + TOLERANCIA, 'desde está no futuro')
    exigir(modo['desde'] < modo['ate'] <= modo['desde'] + PRAZO_MAX, 'prazo deve terminar até 7 dias depois de desde')
    exigir(isinstance(modo['ativacao'], str) and ATIVACAO.fullmatch(modo['ativacao']), 'ativacao inválida')
    return modo


def nome_do_arquivo(slug):
    exigir(isinstance(slug, str) and NOME.fullmatch(slug) and slug not in ('.', '..'), 'slug inválido')
    return slug + '.json'


def abrir_modos(cf):
    """Abre CONFIG/modos sem seguir link. None quando não existe."""
    try:
        return os.open('modos', PASTA | os.O_NOFOLLOW, dir_fd=cf)
    except FileNotFoundError:
        return None
    except OSError as erro:
        if erro.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError('a pasta modos é link simbólico ou não é pasta; confira e apague à mão') from erro
        raise


def abrir_config(config):
    try:
        return os.open(config, PASTA)
    except (FileNotFoundError, NotADirectoryError):
        return None


def ler_arquivo(df, nome):
    try:
        fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=df)
    except OSError as erro:
        if erro.errno == errno.ELOOP:
            raise ValueError('o arquivo é link simbólico') from erro
        raise
    with os.fdopen(fd, 'rb') as arquivo:
        seguro(fd)
        dados = arquivo.read(LIMITE + 1)
    exigir(len(dados) <= LIMITE, 'arquivo excede 64 KiB')
    return decodificar(dados)


def ler(config, slug, raiz, agora=None):
    """Modo ativo do projeto, ou {} quando não há ou já venceu."""
    nome = nome_do_arquivo(slug)
    agora = time.time() if agora is None else agora
    cf = abrir_config(config)
    if cf is None:
        return {}
    try:
        df = abrir_modos(cf)
        if df is None:
            return {}
        try:
            seguro(cf, pasta=True)
            seguro(df, pasta=True)
            try:
                modo = ler_arquivo(df, nome)
            except FileNotFoundError:
                return {}
        finally:
            os.close(df)
    finally:
        os.close(cf)
    conferir(modo, raiz, agora)
    return modo if agora < modo['ate'] else {}


# --- recusas de ligar --------------------------------------------------------

def ancestrais(proc='/proc'):
    """(comm, executável, argumentos) deste processo até o primeiro."""
    cadeia, pid = [], os.getpid()
    while pid > 0:
        base = f'{proc}/{pid}'
        with open(f'{base}/status', encoding='utf-8', errors='replace') as arquivo:
            pai = next(int(linha.split()[1]) for linha in arquivo if linha.startswith('PPid:'))
        with open(f'{base}/comm', encoding='utf-8', errors='replace') as arquivo:
            comm = arquivo.read().rstrip('\n')
        with open(f'{base}/cmdline', encoding='utf-8', errors='replace') as arquivo:
            argumentos = arquivo.read().split('\0')[:-1]
        try:
            executavel = os.readlink(f'{base}/exe').removesuffix(' (deleted)')
        except OSError:
            # Processo de outro usuário, como o login: o nome basta.
            executavel = ''
        cadeia.append((comm, executavel, argumentos))
        pid = pai
    return cadeia


def agente_do_processo(comm, executavel, argumentos):
    nomes = [comm, os.path.basename(executavel)]
    if argumentos:
        chamado = os.path.basename(argumentos[0]).lstrip('-')
        nomes.append(chamado)
        if any(INTERPRETADORES.fullmatch(n) for n in (chamado, os.path.basename(executavel))):
            resto = argumentos[1:]
            opcoes = list(itertools.takewhile(lambda a: a.startswith('-'), resto))
            # Só antes do script -c e -e são código: depois dele são opções do
            # agente, como o -c do Codex.
            if not any(re.fullmatch(r'-[a-z]*[ce]', o) for o in opcoes):
                script = resto[len(opcoes):][:1]
                caminhos = [a for a in resto if '/' in a and not a.startswith('-')]
                nomes += [os.path.splitext(os.path.basename(a))[0] for a in script + caminhos]
    if CLAUDE_VERSAO.search(executavel):
        return 'claude'
    return next((n for n in nomes if n in PROVEDORES), '')


def tmux_do_jangada(cadeia):
    if os.path.basename(os.environ.get('TMUX', '').rsplit(',', 2)[0]) == 'jangada':
        return True
    for comm, _, argumentos in cadeia:
        if comm.startswith('tmux') and ('-Ljangada' in argumentos
                                        or ('-L', 'jangada') in zip(argumentos, argumentos[1:])):
            return True
    return False


def recusar_agente():
    """Levanta ValueError se quem chama não parece ser o dono num terminal comum."""
    exigir('JANGADA_ISOLADO' not in os.environ and not isolado(),
           'dentro do isolamento não se liga o modo; use um terminal comum')
    for variavel in ('JANGADA_SESSAO', 'JANGADA_COORDENADOR'):
        exigir(variavel not in os.environ, f'{variavel} está definida: este terminal é de uma sessão; '
               'use um terminal comum')
    try:
        cadeia = ancestrais()
    except (OSError, ValueError, IndexError, StopIteration) as erro:
        raise ValueError('não foi possível conferir de que processo veio o pedido') from erro
    exigir(not tmux_do_jangada(cadeia), 'dentro do tmux do jangada não se liga o modo; use um terminal comum')
    # O primeiro é este comando, que recebe o caminho do projeto como argumento:
    # um projeto chamado claude não é um agente.
    agente = next(filter(None, (agente_do_processo(*p) for p in cadeia[1:])), '')
    # O CLAUDECODE sobra em processo que o Claude soltou e que já não descende dele.
    agente = agente or ('claude' if os.environ.get('CLAUDECODE') else '')
    exigir(not agente, f'o pedido veio de um processo do {agente}; use um terminal comum')


def abrir_terminal():
    try:
        return os.open('/dev/tty', os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError as erro:
        raise ValueError('sem terminal para confirmar; rode num terminal comum') from erro


def perguntar(tty, mensagem):
    # O que foi digitado antes da pergunta não vale como resposta.
    termios.tcflush(tty, termios.TCIFLUSH)
    os.write(tty, mensagem.encode())
    return os.read(tty, 4096).decode('utf-8', 'replace').strip()


# --- comandos ----------------------------------------------------------------

def segundos(prazo):
    m = re.fullmatch(r'([1-9][0-9]{0,2})([hd])', prazo, re.ASCII)
    total = int(m[1]) * (HORA if m[2] == 'h' else 24 * HORA) if m else 0
    if not HORA <= total <= PRAZO_MAX:
        raise Uso(f'prazo inválido: {limpar(prazo)!r}; use de 1h a 7d, como 12h ou 3d')
    return total


def data(epoch):
    return time.strftime('%d/%m/%Y %H:%M', time.localtime(epoch))


def de_outro_projeto(config, slug, raiz):
    """Raiz do modo ativo de um projeto homônimo, que ligar aqui apagaria."""
    cf = abrir_config(config)
    if cf is None:
        return ''
    try:
        df = abrir_modos(cf)
        if df is None:
            return ''
        try:
            modo = ler_arquivo(df, nome_do_arquivo(slug))
            conferir(modo, modo['raiz'], time.time())
        except (OSError, ValueError, TypeError, KeyError):
            return ''
        finally:
            os.close(df)
    finally:
        os.close(cf)
    return modo['raiz'] if modo['raiz'] != raiz and time.time() < modo['ate'] else ''


def trocar(df, nome, dados):
    """Grava dados em nome por temporário e rename, que troca o próprio link."""
    temporario = f'.{nome}.{secrets.token_hex(8)}'
    fd = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=df)
    try:
        with os.fdopen(fd, 'wb') as arquivo:
            os.fchmod(fd, 0o600)
            shutil.copyfileobj(dados, arquivo)
            arquivo.flush()
            os.fsync(fd)
        os.rename(temporario, nome, src_dir_fd=df, dst_dir_fd=df)
    except BaseException:
        os.unlink(temporario, dir_fd=df)
        raise


def guardar_anterior(df, nome):
    """Copia o registro atual, se for arquivo regular, antes de ele mudar."""
    try:
        fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=df)
    except FileNotFoundError:
        return
    except OSError as erro:
        if erro.errno == errno.ELOOP:
            return
        raise
    try:
        if stat.S_ISREG(os.fstat(fd).st_mode):
            with os.fdopen(fd, 'rb', closefd=False) as arquivo:
                trocar(df, nome + ANTERIOR, arquivo)
    finally:
        os.close(fd)


def gravar(config, nome, modo):
    os.makedirs(config, mode=0o700, exist_ok=True)
    cf = os.open(config, PASTA)
    try:
        seguro(cf, pasta=True)
        try:
            os.mkdir('modos', 0o700, dir_fd=cf)
        except FileExistsError:
            pass
        df = abrir_modos(cf)
        exigir(df is not None, 'a pasta modos sumiu durante a gravação')
        try:
            os.fchmod(df, 0o700)
            seguro(df, pasta=True)
            guardar_anterior(df, nome)
            trocar(df, nome, io.BytesIO(json.dumps(modo, ensure_ascii=False).encode() + b'\n'))
        finally:
            os.close(df)
    finally:
        os.close(cf)


def simulando():
    return os.environ.get('JANGADA_SIMULAR') == '1'


def ligar(config, slug, raiz, provedor, prazo):
    nome = nome_do_arquivo(slug)
    if provedor not in PROVEDORES:
        raise Uso('provedor deve ser claude, codex ou agy')
    duracao = segundos(prazo)
    recusar_agente()
    raiz = os.path.realpath(raiz)
    outra = de_outro_projeto(config, slug, raiz)
    exigir(not outra, f'o projeto {slug} de {limpar(outra)} tem o mesmo nome e já está com um provedor só; '
           'desligue-o antes')
    tty = abrir_terminal()
    try:
        agora = int(time.time())
        modo = conferir(dict(versao=1, raiz=raiz, provedor=provedor, desde=agora, ate=agora + duracao,
                             ativacao=secrets.token_hex(16)), raiz, agora)
        fim = data(modo['ate'])
        if simulando():
            print(f'JANGADA_SIMULAR=1: {slug} ({limpar(raiz)}) ficaria só com {provedor} até {fim}; nada foi gravado')
            return
        resposta = perguntar(
            tty, f'Projeto:   {slug} ({limpar(raiz)})\n'
                 f'Provedor:  {provedor}\n'
                 f'Até:       {fim}\n'
                 'Aviso: a revisão deixará de ser independente. O mesmo provedor que escreve revisa.\n'
                 f'Para ligar, digite o nome do projeto ({slug}): ')
    finally:
        os.close(tty)
    exigir(resposta == slug, 'o nome não confere; nada foi alterado')
    exigir(time.time() < modo['ate'], 'o prazo venceu antes da confirmação; nada foi alterado')
    gravar(config, nome, modo)
    print(f'{slug} fica só com {provedor} até {fim}; para voltar: jangada-modo dois --projeto PASTA')


def desligar(config, slug, raiz):
    nome = nome_do_arquivo(slug)
    exigir('JANGADA_ISOLADO' not in os.environ and not isolado(),
           'dentro do isolamento não se desliga o modo; use um terminal comum')
    ja = f'{slug} ({limpar(raiz)}) já está com dois provedores'
    cf = abrir_config(config)
    if cf is None:
        print(ja)
        return
    try:
        df = abrir_modos(cf)
        if df is None:
            print(ja)
            return
        try:
            try:
                os.stat(nome, dir_fd=df, follow_symlinks=False)
            except FileNotFoundError:
                print(ja)
                return
            # O registro de um projeto homônimo é inválido para este e também sai.
            nota = ''
            try:
                anterior = ler_arquivo(df, nome)['raiz']
                if texto(anterior) and anterior != os.path.realpath(raiz):
                    nota = f'; o registro era de {limpar(anterior)}'
            except (OSError, ValueError, TypeError, KeyError):
                pass
            if simulando():
                print(f'JANGADA_SIMULAR=1: {slug} voltaria a dois provedores; nada foi removido{nota}')
                return
            try:
                guardar_anterior(df, nome)
            except OSError:
                # Registro ilegível ou disco cheio não impedem desligar: o
                # próprio registro vira a cópia.
                os.rename(nome, nome + ANTERIOR, src_dir_fd=df, dst_dir_fd=df)
            else:
                os.unlink(nome, dir_fd=df)
        finally:
            os.close(df)
    finally:
        os.close(cf)
    print(f'{slug} ({limpar(raiz)}) voltou a dois provedores{nota}')


def listar(config):
    linhas = []
    cf = abrir_config(config)
    df = None
    try:
        df = None if cf is None else abrir_modos(cf)
        if df is not None:
            seguro(cf, pasta=True)
            seguro(df, pasta=True)
            agora = time.time()
            for nome in sorted(os.listdir(df)):
                if nome.startswith('.') or not nome.endswith('.json'):
                    continue
                slug = nome.removesuffix('.json')
                try:
                    nome_do_arquivo(slug)
                    modo = ler_arquivo(df, nome)
                    conferir(modo, modo['raiz'] if type(modo) is dict and texto(modo.get('raiz')) else '/', agora)
                except FileNotFoundError:
                    continue
                except (OSError, ValueError, TypeError) as erro:
                    linhas.append((limpar(slug), '-', '-', f'inválido: {limpar(str(erro))}'))
                    continue
                situacao = 'ativo' if agora < modo['ate'] else 'vencido'
                linhas.append((slug, modo['provedor'], data(modo['ate']), f"{situacao}  {limpar(modo['raiz'])}"))
    finally:
        for fd in (df, cf):
            if fd is not None:
                os.close(fd)
    if not linhas:
        print('nenhum projeto com um provedor só')
        return
    linhas.insert(0, ('PROJETO', 'PROVEDOR', 'ATÉ', 'SITUAÇÃO'))
    larguras = [max(len(linha[i]) for linha in linhas) for i in range(3)]
    for linha in linhas:
        print('  '.join([linha[i].ljust(larguras[i]) for i in range(3)] + [linha[3]]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='comando', required=True)
    for comando, extras in (('ler', ('slug', 'raiz')), ('ligar', ('slug', 'raiz', 'provedor', 'prazo')),
                            ('desligar', ('slug', 'raiz')), ('lista', ())):
        p = sub.add_parser(comando)
        for argumento in ('config',) + extras:
            p.add_argument(argumento)
    args = parser.parse_args()
    try:
        if args.comando == 'ler':
            print(json.dumps(ler(args.config, args.slug, args.raiz), ensure_ascii=False))
        elif args.comando == 'ligar':
            ligar(args.config, args.slug, args.raiz, args.provedor, args.prazo)
        elif args.comando == 'desligar':
            desligar(args.config, args.slug, args.raiz)
        else:
            listar(args.config)
    except KeyboardInterrupt:
        print('\njangada-modo: interrompido; nada foi alterado', file=sys.stderr)
        return 130
    except (OSError, ValueError, TypeError) as erro:
        print(f'jangada-modo: {limpar(str(erro))}', file=sys.stderr)
        return 2 if isinstance(erro, Uso) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
