"""Git com prazo, memória limitada e encerramento de todos os seus filhos."""

import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys
import threading

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from retencao import ler as ler_regular  # noqa: E402

CORE = Path(__file__).resolve().parents[1]
BLINDAGEM = ('core.fsmonitor=false', 'core.hooksPath=/dev/null', 'core.sshCommand=ssh',
             'core.pager=cat', 'safe.bareRepository=explicit', 'core.commitGraph=false')
CONSULTAS_LEVES = {'rev-parse', 'symbolic-ref', 'show-ref', 'config',
                  'check-ref-format', 'version', 'var'}
PRAZO_LEVE, PRAZO_PESADO = 60, 600
MEMORIA = 4 * 1024 ** 3
SEM_GRAFTS = '/dev/null/grafts'
REMOVER_AMBIENTE = '''GIT_DIR GIT_COMMON_DIR GIT_WORK_TREE GIT_IMPLICIT_WORK_TREE GIT_PREFIX GIT_INDEX_FILE
GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_OBJECT_STORAGE_FORMAT GIT_REF_STORAGE_FORMAT
GIT_REFERENCE_BACKEND GIT_NAMESPACE GIT_REPLACE_REF_BASE GIT_SHALLOW_FILE GIT_GRAFT_FILE GIT_CONFIG'''.split()


class SinalRecebido(Exception):
    """InterruptedError seria consumido pelo seletor usado por communicate()."""


def conferir_pasta(pasta, *, env=None, raiz=''):
    """Uma conferência por pasta, antes do primeiro Git; espelho protegido dispensa."""
    resultado = subprocess.run(['bash', '-c', 'set -o pipefail; source "$1/bin/jangada-config" || exit "$?"; '
                                'jangada_git_conferir "$2" "$3"',
                                'jangada-conferir', str(CORE), str(pasta), str(raiz)],
                               env=env, stdin=subprocess.DEVNULL, capture_output=True)
    if resultado.returncode:
        raise ValueError(resultado.stderr.decode('utf-8', 'replace').strip()
                         or f'git recusado em {pasta}')


def prazo_pesado(ambiente):
    casa = Path(ambiente.get('HOME', '/nonexistent'))
    config = Path(ambiente.get('XDG_CONFIG_HOME') or casa / '.config')
    valor = str(PRAZO_PESADO)
    try:
        caminho = os.path.realpath(config / 'jangada/jangada.conf')
        texto = ler_regular(None, caminho).decode('utf-8', 'surrogateescape')
    except (OSError, ValueError):
        return PRAZO_PESADO
    for linha in texto.splitlines():
        chave, _, conteudo = linha.rstrip().partition('=')
        if chave == 'JANGADA_GIT_PRAZO':
            valor = conteudo
    return int(valor) if re.fullmatch(r'[1-9][0-9]{0,8}', valor) else PRAZO_PESADO


def prazo_git(args, ambiente):
    argumentos = iter(args)
    for argumento in argumentos:
        if argumento in ('-C', '-c', '--git-dir', '--work-tree', '--config-env'):
            next(argumentos, None)
        elif not argumento.startswith('-'):
            return PRAZO_LEVE if argumento in CONSULTAS_LEVES else prazo_pesado(ambiente)
    return prazo_pesado(ambiente)


def limitar_memoria():
    atual, _teto = resource.getrlimit(resource.RLIMIT_DATA)
    limite = MEMORIA if atual == resource.RLIM_INFINITY else min(atual, MEMORIA)
    resource.setrlimit(resource.RLIMIT_DATA, (limite, limite))


def matar_grupo(processo, sinal):
    try:
        os.killpg(processo.pid, sinal)
    except ProcessLookupError:
        pass


def git(pasta, *args, consulta=False, prazo=None, env=None, text=False, mensagem=None):
    """Falha comum mantém o retorno do Git; prazo ou interrupção sempre recusa."""
    ambiente = dict(os.environ if env is None else env)
    for nome in REMOVER_AMBIENTE:
        ambiente.pop(nome, None)
    ambiente.update(GIT_NO_REPLACE_OBJECTS='1', GIT_GRAFT_FILE=SEM_GRAFTS)
    args = tuple(map(str, args))
    limite = prazo_git(args, ambiente)
    if prazo is not None:
        limite = min(limite, prazo)
    lugar = str(mensagem or pasta)
    comando = ['git', *(arg for opcao in BLINDAGEM for arg in ('-c', opcao)), *args]
    anteriores = {}

    def interromper(numero, _quadro):
        raise SinalRecebido(numero)

    processo = None
    try:
        if threading.current_thread() is threading.main_thread():
            for numero in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                anteriores[numero] = signal.signal(numero, interromper)
        processo = subprocess.Popen(comando, cwd=pasta, env=ambiente, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    start_new_session=True, preexec_fn=limitar_memoria, text=text)
        try:
            saida, erro = processo.communicate(timeout=limite)
        except BaseException as falha:
            for numero in anteriores:
                signal.signal(numero, signal.SIG_IGN)
            matar_grupo(processo, signal.SIGTERM)
            try:
                processo.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            finally:
                matar_grupo(processo, signal.SIGKILL)
                processo.communicate()
            if isinstance(falha, subprocess.TimeoutExpired):
                raise TimeoutError(f'prazo do git vencido em {lugar} ({limite:g} s); operação recusada') from falha
            if isinstance(falha, SinalRecebido):
                raise InterruptedError(f'o git foi interrompido em {lugar}; operação recusada') from falha
            raise
    finally:
        if processo is not None:
            matar_grupo(processo, signal.SIGKILL)
        for numero, anterior in anteriores.items():
            signal.signal(numero, anterior)
    if processo.returncode in (124, 137, 129, 130, 143) or processo.returncode < 0:
        raise InterruptedError(f'o git foi interrompido em {lugar}; operação recusada')
    if erro and not consulta:
        if text:
            sys.stderr.write(erro)
        else:
            sys.stderr.buffer.write(erro)
    return subprocess.CompletedProcess(comando, processo.returncode, saida, erro)
