"""Onde estão os registros de uma sessão: sessoes/SESSAO/ ou, sem ela, agentes/.

A raiz do estado é a âncora; abaixo dela cada componente é aberto por
descritor, sem seguir link. O agente X grava em sessoes/X, então ali só X.json
vale, e só como registro da sessão X. Quem consulta só lê; criar, desfazer e
encerrar mudam a pasta inteira, e só fora do isolamento.

Uso pelos comandos de bin/:
  pasta_sessao.py ESTADO SESSAO NOME
      imprime o arquivo NOME de sessoes/SESSAO
  pasta_sessao.py --criar ESTADO SESSAO
      cria sessoes/SESSAO e imprime a identidade dela
  pasta_sessao.py --desfazer ESTADO SESSAO IDENTIDADE
      apaga a pasta que --criar criou
  pasta_sessao.py --liberar ESTADO SESSAO [IDENTIDADE]
      devolve ao dono a permissão de sessoes/SESSAO e imprime a identidade dela,
      ou nada se ela não existe
  pasta_sessao.py --encerrar ESTADO SESSAO PRAZO IDENTIDADE TRAVA CONFERENCIA -- TMUX...
      move sessoes/SESSAO para encerradas/ e imprime o caminho novo. TRAVA é o
      descritor da trava de abertura que quem chamou já segura, ou -
  pasta_sessao.py --apagar-chamada PASTA
      apaga a pasta de execução de uma chamada ao agy
  pasta_sessao.py --montada CAMINHO PRAZO
      espera até PRAZO segundos que nenhum processo tenha CAMINHO montado
A regra da pasta, para eles, é jangada_pasta_sessao em bin/jangada-config.
"""

import collections
import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from typing import NamedTuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sessoes import LIMITE, eh_sessao, nome_valido  # noqa: E402

FALHAS = (OSError, ValueError, RecursionError)
# Campos que dizem de qual abertura é o registro; o hook não os muda.
IDENTIDADE = ('worktree', 'ramo', 'base', 'raiz', 'execucao', 'desde')
ESPERA_TRAVA = 30
HISTORICOS = ('validar.jsonl', 'eventos-agentes.jsonl', 'delegacoes.jsonl')
# Arquivo comum pode crescer com o histórico antigo; pasta de sessão é gravável
# pelo agente, então cada arquivo dela (2 MiB) e a soma no comando (16 MiB) têm teto menor.
LIMITE_COMUM = 64 * 1024 * 1024
LIMITE_SESSAO = 2 * 1024 * 1024
LIMITE_TOTAL_SESSOES = 16 * 1024 * 1024
LINHA_HISTORICO_MAX = 1024 * 1024
ENCERRADA = re.compile(r'(.+)\.([0-9]{8}-[0-9]{6})-[0-9]+')


class Ocupada(Exception):
    """Outro processo segura uma das travas da sessão."""


class Mudou(Exception):
    """A pasta ou o registro não é mais o que quem chamou conferiu."""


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


def conferir_autoridade():
    if os.environ.get('JANGADA_ISOLADO'):
        raise ValueError('a pasta da sessão só muda fora do isolamento')


def abrir_privada(raiz_fd, nome):
    """Pasta do Core na raiz do estado, criada com 0700 se falta."""
    try:
        os.mkdir(nome, 0o700, dir_fd=raiz_fd)
    except FileExistsError:
        pass
    fd = os.open(nome, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=raiz_fd)
    if os.fstat(fd).st_uid != os.geteuid():
        os.close(fd)
        raise ValueError(nome + '/ é de outro dono.')
    return fd


@contextlib.contextmanager
def privada(raiz_fd, nome):
    fd = abrir_privada(raiz_fd, nome)
    try:
        yield fd
    finally:
        os.close(fd)


@contextlib.contextmanager
def abrir_estado(raiz):
    with pasta_leitura(Path(raiz).resolve()) as fd:
        if fd is None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(raiz))
        yield fd


def identidade(info):
    return f'{info.st_dev}:{info.st_ino}'


def criar(raiz, sessao):
    """sessoes/SESSAO nova. Quem chama segura a trava de abertura da sessão."""
    conferir_autoridade()
    if not nome_valido(sessao):
        raise ValueError('Nome de sessão inválido.')
    with abrir_estado(raiz) as estado, privada(estado, 'sessoes') as sessoes:
        os.mkdir(sessao, 0o700, dir_fd=sessoes)
        return identidade(os.stat(sessao, dir_fd=sessoes, follow_symlinks=False))


def abrir_liberada(fd, nome, esperada=None):
    """Abre a subpasta NOME, sem seguir link, com a permissão do dono devolvida.

    O chmod vai pelo descritor: pelo nome, seguiria um link posto no lugar. Antes
    dele, a pasta precisa ser de quem chama e, com ESPERADA, ter essa identidade."""
    marca = os.open(nome, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
    try:
        info = os.fstat(marca)
        if info.st_uid != os.geteuid():
            raise PermissionError(errno.EPERM, 'pasta de outro dono', nome)
        if esperada is not None and identidade(info) != esperada:
            raise Mudou('a pasta ' + nome + ' é outra')
        modo = stat.S_IMODE(info.st_mode)
        if modo & 0o700 != 0o700:
            os.chmod(f'/proc/self/fd/{marca}', modo | 0o700)
        return os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=marca)
    finally:
        os.close(marca)


def liberar(raiz, sessao, esperada=None):
    """Identidade de sessoes/SESSAO, com a permissão do dono devolvida, ou None sem ela.

    O agente é dono da pasta e pode tirar a permissão; sem devolvê-la, nada lê o
    registro nem arquiva as evidências, e o nome fica preso."""
    conferir_autoridade()
    if not nome_valido(sessao):
        raise ValueError('Nome de sessão inválido.')
    with base(raiz, 'sessoes') as sessoes:
        if sessoes is None:
            return None
        try:
            pasta = abrir_liberada(sessoes, sessao, esperada)
        except FileNotFoundError:
            return None
        try:
            return identidade(os.fstat(pasta))
        finally:
            os.close(pasta)


def apagar_chamada(caminho):
    """Apaga por descritor a pasta em que o agy gravou, com subpasta fechada ou não."""
    from retencao import Recusa, apagar_arvore
    caminho = Path(caminho)
    if not re.fullmatch(r'apoio-runtime-[A-Za-z0-9_.-]+', caminho.name):
        raise ValueError('não é pasta de execução de uma chamada.')
    with pasta_leitura(caminho.parent) as mae:
        if mae is None:
            return
        try:
            pasta = abrir_liberada(mae, caminho.name)
        except FileNotFoundError:
            return
        try:
            apagar_arvore(pasta, os.fstat(pasta).st_dev, 0, [0], abrir=abrir_liberada)
        except Recusa as falha:
            raise ValueError(str(falha)) from None
        finally:
            os.close(pasta)
        os.rmdir(caminho.name, dir_fd=mae)


def desfazer(raiz, sessao, esperada):
    """Apaga a pasta que criar() devolveu; outra com o mesmo nome fica."""
    from retencao import Recusa, apagar_arvore
    conferir_autoridade()
    if not nome_valido(sessao):
        raise ValueError('Nome de sessão inválido.')
    with abrir_estado(raiz) as estado, pasta_leitura('sessoes', estado) as sessoes:
        if sessoes is None:
            return
        try:
            info = os.stat(sessao, dir_fd=sessoes, follow_symlinks=False)
        except FileNotFoundError:
            return
        if identidade(info) != esperada or not stat.S_ISDIR(info.st_mode):
            raise ValueError('sessoes/' + sessao + ' não é mais a pasta desta abertura.')
        pid = montada(Path(raiz).resolve() / 'sessoes' / sessao, 5)
        if pid is not None:
            raise ValueError(f'o processo {pid} ainda tem sessoes/{sessao} montada')
        pasta = abrir_liberada(sessoes, sessao, esperada)
        try:
            apagar_arvore(pasta, info.st_dev, 0, [0], abrir=abrir_liberada)
        except Recusa as falha:
            raise ValueError(str(falha)) from None
        finally:
            os.close(pasta)
        os.rmdir(sessao, dir_fd=sessoes)


def linhas_montagem(pid):
    with open(f'/proc/{pid}/mountinfo', encoding='utf-8', errors='surrogateescape') as arquivo:
        for linha in arquivo:
            campos = linha.split(' ')
            yield campos[2], *(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), c) for c in campos[3:5])


def montada(alvo, prazo):
    """PID de um processo que ainda tem ALVO ou parte dele montado, ou None.

    A comparação usa dispositivo e caminho dentro do sistema de arquivos, lidos
    do mountinfo dos dois lados, que o processo não controla; st_dev não serve,
    porque no btrfs difere do dispositivo do mountinfo. Processo que sumiu ou
    zumbi (EINVAL) não monta nada; qualquer outra falha de leitura sobe."""
    alvo, limite = str(alvo), time.monotonic() + prazo
    melhor = None
    for dispositivo, raiz, ponto in linhas_montagem('self'):
        if (alvo == ponto or alvo.startswith(ponto.rstrip('/') + '/')) \
                and (melhor is None or len(ponto) >= len(melhor[2])):
            melhor = (dispositivo, raiz, ponto)
    if melhor is None:
        raise ValueError('mountinfo sem a montagem de ' + alvo)
    dispositivo, raiz, ponto = melhor
    caminho = raiz.rstrip('/') + alvo[len(ponto.rstrip('/')):]
    while True:
        usado = quem_monta(dispositivo, caminho)
        if usado is None or time.monotonic() >= limite:
            return usado
        time.sleep(0.1)


def quem_monta(dispositivo, caminho):
    vistos = set()
    for nome in os.listdir('/proc'):
        if not nome.isdigit() or int(nome) == os.getpid():
            continue
        try:
            espaco = os.readlink(f'/proc/{nome}/ns/mnt')
        except OSError:
            espaco = None
        if espaco and espaco in vistos:
            continue
        try:
            if any(d == dispositivo and (r == caminho or r.startswith(caminho + '/'))
                   for d, r, _ in linhas_montagem(nome)):
                return nome
        except (FileNotFoundError, ProcessLookupError):
            continue
        except OSError as erro:
            if erro.errno != errno.EINVAL:
                raise
            continue
        if espaco:
            vistos.add(espaco)
    return None


def travar(fd, prazo, motivo):
    limite = time.monotonic() + prazo
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= limite:
                raise Ocupada(motivo) from None
            time.sleep(0.1)


@contextlib.contextmanager
def trava_abertura(estado, sessao, prazo, herdada=None):
    """revisoes/.travas/SESSAO.lock, a mesma do jangada-agente e do --restaurar.

    HERDADA é o descritor de quem chamou e já a segura: só vale se for desse
    arquivo, e a trava segue com ele depois daqui."""
    motivo = 'a sessão ' + sessao + ' está sendo aberta ou restaurada'
    with privada(estado, 'revisoes') as revisoes, privada(revisoes, '.travas') as travas:
        # Sem o flock no PATH, quem abre usa esta pasta como trava.
        if os.path.lexists(f'/proc/self/fd/{travas}/{sessao}.lock.d'):
            raise Ocupada(motivo)
        if herdada is not None:
            if identidade(os.fstat(herdada)) != identidade(os.stat(sessao + '.lock', dir_fd=travas, follow_symlinks=False)):
                raise ValueError('a trava recebida não é a de abertura da sessão.')
            travar(herdada, 0, motivo)
            yield
            return
        fd = os.open(sessao + '.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=travas)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                raise ValueError('trava de abertura inválida.')
            travar(fd, prazo, motivo)
            yield
        finally:
            os.close(fd)


def sessao_viva(tmux, sessao):
    resposta = subprocess.run([*tmux, 'has-session', '-t', '=' + sessao], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
    return resposta.returncode == 0


def conferir_registro(pasta, sessao, conferencia):
    """CONFERENCIA, em JSON, é o que quem chamou leu: a lista de valores de
    IDENTIDADE ou um objeto com os campos. Sem registro, que o agente pode
    apagar, quem responde é a identidade da pasta, já conferida."""
    try:
        dados = registro(Pasta(pasta, True), sessao)
    except FileNotFoundError:
        return
    except FALHAS as falha:
        raise Mudou(str(falha)) from None
    lidos = json.loads(conferencia)
    if isinstance(lidos, list):
        lidos = dict(zip(IDENTIDADE, lidos, strict=True))
    if any(dados.get(campo) != valor for campo, valor in lidos.items()):
        raise Mudou('outra abertura ou outro estado')


def encerrar(raiz, sessao, prazo, esperada, conferencia, tmux, herdada=None):
    """Move sessoes/SESSAO inteira para encerradas/, só pelo nome.

    ESPERADA é a identidade da pasta que quem chamou leu: outra com o mesmo nome
    é de outra abertura, com ou sem registro. Sob a trava de abertura e, depois dela, a da pasta: a ordem de quem abre.
    Nada é lido além do registro da conferência, nem copiado ou apagado."""
    conferir_autoridade()
    if not nome_valido(sessao):
        raise ValueError('Nome de sessão inválido.')
    with abrir_estado(raiz) as estado, trava_abertura(estado, sessao, min(prazo, ESPERA_TRAVA), herdada):
        if sessao_viva(tmux, sessao):
            raise ValueError('a sessão ' + sessao + ' ainda está aberta no tmux')
        pid = montada(Path(raiz).resolve() / 'sessoes' / sessao, prazo)
        if pid is not None:
            raise ValueError(f'o processo {pid} ainda tem sessoes/{sessao} montada')
        with pasta_leitura('sessoes', estado) as sessoes, privada(estado, 'encerradas') as encerradas:
            if sessoes is None:
                raise ValueError('sessoes/ não existe.')
            # Trocar uma pasta de lugar também exige permissão de escrita nela.
            pasta = abrir_liberada(sessoes, sessao, esperada)
            try:
                travar(pasta, 5, 'os registros de ' + sessao + ' estão em uso')
                if conferencia:
                    conferir_registro(pasta, sessao, conferencia)
                nome = f'{sessao}.{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}'
                if identidade(os.stat(sessao, dir_fd=sessoes, follow_symlinks=False)) != esperada \
                        or os.path.lexists(f'/proc/self/fd/{encerradas}/{nome}'):
                    raise ValueError('sessoes/' + sessao + ' mudou durante o encerramento.')
                os.rename(sessao, nome, src_dir_fd=sessoes, dst_dir_fd=encerradas)
            finally:
                os.close(pasta)
    return str(Path(raiz).resolve() / 'encerradas' / nome)


def sessao_encerrada(nome):
    """Nome da sessão em encerradas/SESSAO.AAAAMMDD-HHMMSS-PID, ou None."""
    achado = ENCERRADA.fullmatch(nome)
    return achado[1] if achado and nome_valido(achado[1]) else None


def _abrir_raiz(raiz):
    if isinstance(raiz, int):
        return contextlib.nullcontext(raiz)
    return pasta_leitura(Path(raiz).resolve())


def ler_jsonl_seguro(fd, nome, *, limite=LIMITE_COMUM, linha_max=LINHA_HISTORICO_MAX,
                     cauda_max=None, linhas_max=None, falhar=False,
                     cauda_se_exceder=False, rotulo=None, contador=None, teto_leitura=None):
    """Lê objetos JSON de um arquivo .jsonl regular, sem link, uma ligação e sem bloqueio.

    Com cauda_max e linhas_max, lê apenas a janela final. Sem cauda_max, arquivo
    acima de limite é ignorado ou, com cauda_se_exceder=True, lido pela cauda
    dentro do limite com aviso no stderr. Link, FIFO, ligação física ou linha
    estragada são ignorados; só com falhar=True erro de abertura ou tipo sobe ao
    chamador.
    """
    if fd is None or limite <= 0 or (teto_leitura is not None and teto_leitura <= 0):
        return []
    try:
        arquivo_fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return []
    except OSError:
        if falhar:
            raise
        return []
    brutas = []
    lidos = 0
    try:
        with os.fdopen(arquivo_fd, 'rb') as arquivo:
            info = os.fstat(arquivo.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                if falhar:
                    raise ValueError('Registro deve ser arquivo regular sem ligações adicionais.')
                return []
            if not cauda_se_exceder and info.st_size > limite:
                return []
            teto = limite if teto_leitura is None else min(limite, teto_leitura)
            if cauda_se_exceder and info.st_size > teto:
                tamanho = (f'{teto // (1024 * 1024)} MiB'
                           if teto >= 1024 * 1024 and teto % (1024 * 1024) == 0
                           else f'{teto} bytes')
                sys.stderr.write(f'aviso: {rotulo or nome} excedeu {tamanho}; lendo apenas a cauda.\n')
            if cauda_max is not None:
                janela = min(cauda_max, teto)
                cauda = info.st_size > janela
                if cauda:
                    arquivo.seek(info.st_size - janela)
                ultimas = collections.deque(maxlen=linhas_max)
                while lidos < janela:
                    linha = arquivo.readline(linha_max + 1)
                    if not linha:
                        break
                    lidos += len(linha)
                    longa = len(linha) > linha_max
                    pedaco = linha
                    while len(pedaco) > linha_max and not pedaco.endswith(b'\n') and lidos < janela:
                        pedaco = arquivo.readline(linha_max + 1)
                        if not pedaco:
                            break
                        lidos += len(pedaco)
                    if cauda:
                        # A primeira linha da cauda pode começar no meio.
                        cauda = False
                        ultimas.append(None)
                    else:
                        ultimas.append(None if longa else linha)
                brutas = [x for x in ultimas if x]
            else:
                cauda = False
                if cauda_se_exceder and info.st_size > teto:
                    arquivo.seek(info.st_size - teto)
                    cauda = True
                while lidos < teto:
                    linha = arquivo.readline(min(linha_max + 1, teto - lidos))
                    if not linha:
                        break
                    lidos += len(linha)
                    longa = len(linha) > linha_max
                    if longa:
                        pedaco = linha
                        while not pedaco.endswith(b'\n') and lidos < teto:
                            pedaco = arquivo.readline(min(linha_max + 1, teto - lidos))
                            if not pedaco:
                                break
                            lidos += len(pedaco)
                    if cauda:
                        # A primeira linha da cauda pode começar no meio.
                        cauda = False
                        continue
                    if not longa:
                        brutas.append(linha)
    except OSError:
        if falhar:
            raise
        return []
    finally:
        if contador is not None:
            contador[0] += lidos
    registros = []
    for linha in brutas:
        try:
            dados = json.loads(linha.decode('utf-8', 'replace'))
        except (ValueError, RecursionError):
            continue
        if isinstance(dados, dict):
            registros.append(dados)
    return registros


class OrigensProtegidas:
    """Projeto protegido das sessões, lido uma vez por comando.

    Sessão aberta: revisoes/SESSAO.json (nome da raiz). Sessão encerrada:
    consumo-tarefas.jsonl por (sessao, execucao). Duas linhas com projetos
    diferentes ou ausência de registro protegido deixam a sessão sem origem.
    Também controla o orçamento somado de leitura das pastas de sessão no comando.
    """

    def __init__(self, estado_fd, consumos=None, limite_total=LIMITE_TOTAL_SESSOES):
        self.estado_fd = estado_fd
        self._abertas = {}
        self._encerradas = None
        self._encerradas_por_sessao = None
        self._sessoes_encerradas = None
        self._consumos = consumos
        self.restante = limite_total
        self._avisou_limite = False

    def avisar_limite(self):
        if not self._avisou_limite:
            self._avisou_limite = True
            sys.stderr.write('aviso: históricos das sessões excederam o limite somado do comando; '
                             'sessões restantes ignoradas.\n')

    def consumir(self, lidos):
        if lidos <= 0:
            return
        self.restante = max(0, self.restante - lidos)
        if self.restante == 0:
            self.avisar_limite()

    def aberta(self, sessao):
        if sessao in self._abertas:
            return self._abertas[sessao]
        resultado = None
        try:
            with pasta_leitura('revisoes', self.estado_fd) as fd_rev:
                if fd_rev is not None:
                    dados = objeto(fd_rev, sessao + '.json')
                    raiz = dados.get('raiz')
                    execucao = dados.get('execucao')
                    if (dados.get('sessao') == sessao
                            and isinstance(raiz, str) and raiz
                            and (execucao is None or isinstance(execucao, str))):
                        projeto = Path(raiz).name
                        if projeto and projeto not in {'.', '..'}:
                            resultado = (projeto, execucao or None)
        except FALHAS:
            resultado = None
        self._abertas[sessao] = resultado
        return resultado

    def _carregar_encerradas(self):
        if self._encerradas is not None:
            return
        por_chave = {}
        por_sessao = {}
        registros = self._consumos
        if registros is None:
            registros = ler_jsonl_seguro(self.estado_fd, 'consumo-tarefas.jsonl', cauda_se_exceder=True)
        for d in registros:
            s = d.get('sessao')
            e = d.get('execucao')
            if not isinstance(s, str) or not nome_valido(s):
                continue
            if e is not None and not isinstance(e, str):
                continue
            p = d.get('projeto')
            proj = p if isinstance(p, str) and p else None
            por_chave.setdefault((s, e or None), set()).add(proj)
            por_sessao.setdefault(s, set()).add(proj)
        self._encerradas = {}
        self._encerradas_por_sessao = {}
        self._sessoes_encerradas = set()
        for chave, projetos in por_chave.items():
            if len(projetos) == 1:
                proj = next(iter(projetos))
                if proj is not None:
                    self._encerradas[chave] = proj
                    self._sessoes_encerradas.add(chave[0])
        for s, projetos in por_sessao.items():
            if len(projetos) == 1:
                proj = next(iter(projetos))
                if proj is not None:
                    self._encerradas_por_sessao[s] = proj
                    self._sessoes_encerradas.add(s)

    def tem_encerrada(self, sessao):
        self._carregar_encerradas()
        return sessao in self._sessoes_encerradas

    def encerrada(self, sessao, execucao):
        if execucao is not None and not isinstance(execucao, str):
            return None
        self._carregar_encerradas()
        if not execucao:
            return self._encerradas_por_sessao.get(sessao)
        return self._encerradas.get((sessao, execucao))


def _validar_linha_sessao(registro, campo_sessao, sessao, projeto, execucao_aberta=None):
    if registro.get(campo_sessao) != sessao:
        return None
    if execucao_aberta is not None:
        e = registro.get('execucao')
        if e is not None and (not isinstance(e, str) or e != execucao_aberta):
            return None
    if projeto is None:
        return None
    if 'projeto' in registro and registro['projeto'] not in (None, '', projeto):
        return None
    novo = dict(registro)
    novo[campo_sessao] = sessao
    novo['projeto'] = projeto
    return novo


def ler_historico(raiz, nome, *, sessao=None, origens=None, limite=LIMITE_COMUM,
                  limite_sessao=LIMITE_SESSAO, limite_total=LIMITE_TOTAL_SESSOES,
                  linha_max=LINHA_HISTORICO_MAX, cauda_max=None, linhas_max=None,
                  falhar_comum=False):
    """Soma um histórico .jsonl do arquivo comum, de sessoes/ e de encerradas/.

    Linhas vindas de pastas de sessão só contam para a sessão da pasta e para o
    projeto da origem protegida; divergências e entradas inválidas são puladas.
    """
    if nome not in HISTORICOS:
        raise ValueError('Histórico desconhecido: ' + str(nome))
    if sessao is not None and not nome_valido(sessao):
        raise ValueError('Nome de sessão inválido.')
    campo_sessao = 'rotulo' if nome == 'validar.jsonl' else 'sessao'
    opcoes = dict(linha_max=linha_max, cauda_max=cauda_max, linhas_max=linhas_max)
    resultado = []
    with _abrir_raiz(raiz) as estado_fd:
        if estado_fd is None:
            return resultado
        resultado.extend(ler_jsonl_seguro(estado_fd, nome, limite=limite, falhar=falhar_comum,
                                          cauda_se_exceder=True, **opcoes))
        cache = origens if origens is not None else OrigensProtegidas(estado_fd, limite_total=limite_total)

        def ler_pasta(pai_fd, entrada_nome, nome_sessao, aberta):
            linhas_pasta = []
            if cache.restante <= 0:
                cache.avisar_limite()
                return linhas_pasta
            if aberta:
                info = cache.aberta(nome_sessao)
                if info is None:
                    return linhas_pasta
                projeto_fixo, execucao_aberta = info
            else:
                if not cache.tem_encerrada(nome_sessao):
                    return linhas_pasta
                projeto_fixo, execucao_aberta = None, None
            try:
                with pasta_leitura(entrada_nome, pai_fd) as pasta_fd:
                    if pasta_fd is None:
                        return linhas_pasta
                    contador = [0]
                    origem = 'sessoes' if aberta else 'encerradas'
                    rotulo = f'{origem}/{entrada_nome}/{nome}'
                    lidos = ler_jsonl_seguro(pasta_fd, nome, limite=limite_sessao,
                                             cauda_se_exceder=True, rotulo=rotulo,
                                             contador=contador, teto_leitura=cache.restante, **opcoes)
                    cache.consumir(contador[0])
                    for reg in lidos:
                        proj = projeto_fixo if aberta else cache.encerrada(nome_sessao, reg.get('execucao'))
                        valido = _validar_linha_sessao(reg, campo_sessao, nome_sessao, proj, execucao_aberta)
                        if valido is not None:
                            linhas_pasta.append(valido)
            except OSError:
                return linhas_pasta
            return linhas_pasta

        # O orçamento somado vai primeiro às abertas e depois às encerradas da mais nova à mais antiga.
        abertas = []
        try:
            with pasta_leitura('sessoes', estado_fd) as fd_sessoes:
                if fd_sessoes is not None:
                    if sessao is not None:
                        abertas.extend(ler_pasta(fd_sessoes, sessao, sessao, True))
                    else:
                        with os.scandir(fd_sessoes) as itens:
                            nomes = sorted(e.name for e in itens if nome_valido(e.name))
                        for entrada_nome in nomes:
                            if cache.restante <= 0:
                                cache.avisar_limite()
                                break
                            abertas.extend(ler_pasta(fd_sessoes, entrada_nome, entrada_nome, True))
        except OSError:
            pass

        encerradas_blocos = []
        try:
            with pasta_leitura('encerradas', estado_fd) as fd_enc:
                if fd_enc is not None:
                    entradas_enc = []
                    with os.scandir(fd_enc) as itens:
                        for item in itens:
                            dona = sessao_encerrada(item.name)
                            if dona is not None and (sessao is None or dona == sessao):
                                data = item.name[len(dona) + 1:len(dona) + 16]
                                entradas_enc.append((data, item.name, dona))
                    entradas_enc.sort(key=lambda t: (t[0], t[1]), reverse=True)
                    for _, entrada_nome, dona in entradas_enc:
                        if cache.restante <= 0:
                            cache.avisar_limite()
                            break
                        bloco = ler_pasta(fd_enc, entrada_nome, dona, False)
                        if bloco:
                            encerradas_blocos.append(bloco)
        except OSError:
            pass

        for bloco in reversed(encerradas_blocos):
            resultado.extend(bloco)
        resultado.extend(abertas)
    return resultado


def _escrever_linha_json(item):
    try:
        linha = json.dumps(item, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
        sys.stdout.write(linha + '\n')
    except (ValueError, TypeError, RecursionError, UnicodeEncodeError):
        return


def emitir_historico(raiz, nome, com_revisoes=False):
    with _abrir_raiz(raiz) as estado_fd:
        if estado_fd is None:
            return
        for item in ler_historico(estado_fd, nome):
            if com_revisoes:
                item = dict(item, fora=False)
            _escrever_linha_json(item)
        if com_revisoes and nome == 'validar.jsonl':
            try:
                with pasta_leitura('revisoes', estado_fd) as fd_rev:
                    if fd_rev is not None:
                        for item in ler_jsonl_seguro(fd_rev, 'validar.jsonl', cauda_se_exceder=True):
                            _escrever_linha_json(dict(item, fora=True))
            except OSError:
                pass


def comando(argumentos):
    """Código de saída: 0 feito; 1 trava ocupada, ou montada no --montada; 3 a pasta ou o registro mudou; 2 outra falha."""
    try:
        match argumentos:
            case ['--criar', raiz, sessao]:
                print(criar(raiz, sessao))
            case ['--desfazer', raiz, sessao, esperada]:
                desfazer(raiz, sessao, esperada)
            case ['--liberar', raiz, sessao, *resto] if len(resto) < 2:
                print(liberar(raiz, sessao, *resto) or '', end='')
            case ['--encerrar', raiz, sessao, prazo, esperada, trava, conferencia, '--', *tmux] if tmux:
                print(encerrar(raiz, sessao, float(prazo), esperada, conferencia, tmux,
                               None if trava == '-' else int(trava)))
            case ['--apagar-chamada', caminho]:
                apagar_chamada(caminho)
            case ['--montada', caminho, prazo]:
                pid = montada(caminho, float(prazo))
                if pid is not None:
                    print(pid)
                    return 1
            case ['--historico', raiz, nome]:
                emitir_historico(raiz, nome, False)
            case ['--historico', raiz, nome, '--com-revisoes']:
                emitir_historico(raiz, nome, True)
            case [raiz, sessao, nome] if not raiz.startswith('--'):
                sys.stdout.buffer.write(texto_proprio(raiz, sessao, nome).encode('utf-8'))
            case _:
                raise ValueError('uso inválido')
    except Ocupada as falha:
        print('pasta_sessao: ' + str(falha), file=sys.stderr)
        return 1
    except Mudou as falha:
        print('pasta_sessao: a sessão mudou: ' + str(falha), file=sys.stderr)
        return 3
    except (*FALHAS, subprocess.SubprocessError) as falha:
        print('pasta_sessao: ' + str(falha), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(comando(sys.argv[1:]))
