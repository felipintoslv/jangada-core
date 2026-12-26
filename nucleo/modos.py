"""Modo de provedor único por projeto: leitura conferida, ativação e retirada.

O registro fica em CONFIG/modos/SLUG.json. Quem só precisa saber o modo usa
"ler", que não altera nada. As recusas de "ligar" evitam o acionamento por
engano ou por instrução a um agente; não contêm processo hostil com o usuário
do dono, que pode gravar o arquivo direto.

A sessão aberta com o modo leva em ESTADO/revisoes/SESSAO.json o campo
modo_unico. "congelado" lê e confere essa cópia; "valer" decide se a sessão
ainda pode seguir, comparando com o modo de agora. "situacao" e "aviso" dizem o
mesmo a quem consulta, sem recusar nem alterar nada. As quatro só valem fora do
isolamento: dentro dele, revisoes/ é uma pasta que o agente grava.
"""
import argparse
import errno
import io
import json
import os
import re
import select
import secrets
import shutil
import signal
import stat
import sys
import termios
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from hook_agy import isolado, limpar  # noqa: E402
import pasta_sessao  # noqa: E402
from politica import LIMITE, NOME, campos, decodificar, exigir, seguro, texto  # noqa: E402

PROVEDORES = ('claude', 'codex', 'agy')
CAMPOS = {'versao', 'raiz', 'provedor', 'desde', 'ate', 'ativacao'}
CONGELADOS = {'provedor', 'ate', 'ativacao'}
# A marca que o jangada-validar grava, como em marca_unica de lá.
MARCA = {**dict.fromkeys(('cabeca', 'base', 'base_sha', 'ponto', 'candidate_sha', 'candidate_tree', 'reviewer',
                          'model', 'author', 'provedor', 'ativacao'), str),
         **dict.fromkeys(('limpo', 'local_verified', 'independent'), bool), 'num': int, 'ate': int}
# A situação entra uma vez por sessão numa resposta que tem limite de tamanho.
MOTIVO_MAX = 500
# Destinos de delegação que não saem do provedor, os mesmos de
# jangada_delegacao_unica em bin/jangada-config.
DELEGACOES = {'claude': ('claude', 'local'), 'codex': ('local',), 'agy': ('nativo', 'local')}
HORA = 3600
PRAZO_MAX = 7 * 24 * HORA
TOLERANCIA = 60
ATIVACAO = re.compile(r'[0-9a-f]{32}')
# A leitura e a lista só abrem nomes que terminam em .json.
ANTERIOR = '.anterior'
PASTA = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
# O executável do Claude instalado leva só o número da versão no nome.
CLAUDE_VERSAO = re.compile(r'/claude/versions/[^/]+$')


class Uso(ValueError):
    """Argumento inválido: sai com 2."""


class Incompleto(ValueError):
    """Falta um arquivo do Core, e não um dado da sessão."""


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


# --- modo congelado na sessão -------------------------------------------------

def ler_copia(estado, sessao):
    """Cópia protegida da sessão, ou None quando ela não existe."""
    exigir(pasta_sessao.nome_valido(sessao), 'nome de sessão inválido')
    with pasta_sessao.base(estado, 'revisoes') as fd:
        if fd is None:
            return None
        try:
            bruto = pasta_sessao.ler(fd, sessao + '.json')
        except FileNotFoundError:
            return None
    copia = decodificar(bruto.encode())
    exigir(type(copia) is dict, 'o registro não é objeto JSON')
    return copia


def par_do_modo(provedor):
    """Par de modelos do provedor. Fica em delegacao/, que só a sessão do modo exige."""
    pasta = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'delegacao')
    if pasta not in sys.path:
        sys.path.append(pasta)
    try:
        from modelos import par_unico
    except ImportError as erro:
        raise Incompleto(f'falta {pasta}/modelos.py nesta instalação, e sem ele a sessão de um provedor só não '
                         f'abre ({erro})') from erro
    return par_unico(provedor)


def congelado(estado, sessao):
    """O que a cópia protegida fixou na sessão aberta com o modo, já conferido.

    {} quando não há cópia ou ela não traz modo_unico. Levanta ValueError se a
    cópia não se lê ou se o que ela traz não é coerente com o provedor do modo."""
    try:
        copia = ler_copia(estado, sessao)
        if copia is None or 'modo_unico' not in copia:
            return {}
        modo = copia['modo_unico']
        campos(modo, CONGELADOS, CONGELADOS)
        provedor = modo['provedor']
        exigir(isinstance(provedor, str) and provedor in PROVEDORES, 'modo_unico com provedor inválido')
        exigir(type(modo['ate']) is int and modo['ate'] > 0, 'modo_unico com ate inválido')
        exigir(isinstance(modo['ativacao'], str) and ATIVACAO.fullmatch(modo['ativacao']),
               'modo_unico com ativacao inválida')
        exigir(copia.get('sessao') == sessao, 'o registro não é dessa sessão')
        agente = copia.get('agente')
        exigir(texto(agente) and not re.search(r'\s', agente) and os.path.basename(agente) == provedor,
               'autor diferente do provedor do modo')
        exigir(copia.get('revisor') == provedor, 'revisor diferente do provedor do modo')
        exigir(copia.get('delegar') in DELEGACOES[provedor], 'delegação fora do provedor do modo')
        exigir(copia.get('modelos_tarefa') == par_do_modo(provedor), 'modelos diferentes do par do modo')
        textos = {chave: '' if copia.get(chave) is None else copia[chave]
                  for chave in ('perfil', 'worktree', 'ramo', 'conta_agy')}
        exigir(all(texto(v) for v in textos.values()), 'campo de texto inválido')
        exigir(provedor == 'agy' or not textos['conta_agy'], 'conta do agy numa sessão de outro provedor')
        raiz = copia.get('raiz')
        exigir(texto(raiz) and os.path.isabs(raiz), 'raiz inválida')
        exigir(not textos['worktree'] or os.path.isabs(textos['worktree']), 'worktree inválido')
    except Incompleto:
        raise
    except (OSError, ValueError, TypeError, RecursionError) as erro:
        raise ValueError(f'a cópia protegida da sessão {limpar(str(sessao))} não serve: {erro}') from erro
    return dict(modo, sessao=sessao, agente=agente, revisor=provedor, delegar=copia['delegar'],
                modelos_tarefa=copia['modelos_tarefa'], raiz=raiz, dir=textos['worktree'] or raiz, **textos)


def motivo_de_nao_valer(config, fixo, agora):
    """Por que o modo congelado em fixo não é o de agora, ou '' se é."""
    if agora >= fixo['ate']:
        return f"o modo de provedor único dela venceu em {data(fixo['ate'])}"
    # O nome do projeto é o da sessão ou um começo dele antes de "--".
    partes, atual, erros = fixo['sessao'].split('--'), {}, []
    for i in range(1, len(partes) + 1):
        try:
            modo = ler(config, '--'.join(partes[:i]), fixo['raiz'], agora)
        except (OSError, ValueError, TypeError) as erro:
            erros.append(str(erro))
            continue
        if modo and all(modo[chave] == fixo[chave] for chave in CONGELADOS):
            return ''
        atual = atual or modo
    if atual:
        return 'o modo de provedor único do projeto foi ligado de novo depois que ela abriu'
    if erros:
        return f'o modo de provedor único do projeto está inválido ({erros[0]})'
    return 'o modo de provedor único do projeto foi desligado'


def valer(config, estado, sessao, agora=None):
    """Decide se a sessão aberta com o modo ainda pode reabrir ou ser entregue.

    Devolve o mesmo que congelado; levanta ValueError quando o modo dela venceu,
    foi desligado, está inválido ou foi ligado de novo."""
    fixo = congelado(estado, sessao)
    if not fixo:
        return {}
    motivo = motivo_de_nao_valer(config, fixo, time.time() if agora is None else agora)
    if not motivo:
        return fixo
    fim = f'Para encerrar, rode jangada-agente-fim {sessao}'
    if fixo['worktree']:
        fim += (f": os commits ficam no ramo {fixo['ramo']} de {fixo['raiz']}. O que não está em commit em "
                f"{fixo['worktree']} se perde, depois de o comando perguntar; copie antes o que quiser manter")
    else:
        fim += f": os arquivos de {fixo['raiz']} ficam como estão"
    raise ValueError(f'a sessão {sessao} não reabre nem é entregue: {motivo}. O trabalho foi mantido. {fim}')


# --- consulta ----------------------------------------------------------------

def ler_marca(estado, sessao):
    """A marca .unico da sessão, ou {} se ela falta, é link ou não tem a forma que o validar grava."""
    try:
        with pasta_sessao.base(estado, 'revisoes') as fd:
            marca = {} if fd is None else decodificar(pasta_sessao.ler(fd, f'validacao-{sessao}.unico').encode())
        certa = (type(marca) is dict and set(marca) == set(MARCA)
                 and all(type(marca[campo]) is tipo for campo, tipo in MARCA.items())
                 and marca['local_verified'] and not marca['independent'])
    except (OSError, ValueError, RecursionError):
        return {}
    return marca if certa else {}


def marca_vale(marca, fixo, candidato, base_sha):
    provedor = fixo['provedor']
    esperado = dict({chave: fixo[chave] for chave in CONGELADOS}, candidate_sha=candidato, base_sha=base_sha,
                    reviewer=provedor, author=provedor, model=fixo['modelos_tarefa']['revisor']['modelo'])
    return all(marca.get(chave) == valor for chave, valor in esperado.items())


def marca_integracao(config, estado, sessao, candidato, base_sha, ramo_base):
    """Marca da sessão ainda ativa; a árvore e a limpeza são conferidas pelo integrador."""
    fixo = valer(config, estado, sessao)
    exigir(fixo, 'a sessão não tem modo de provedor único na cópia protegida')
    marca = ler_marca(estado, sessao)
    exigir(marca and marca_vale(marca, fixo, candidato, base_sha)
           and marca['cabeca'] == candidato and marca['base'] == ramo_base,
           'a marca .unico não confere com a sessão, o provedor, a ativação, o prazo ou os commits')
    return marca


def situacao(config, estado, sessao, entrega=None, agora=None):
    """O que mostrar da sessão aberta com o modo, ou {} se ela não é do modo.

    Não recusa: com a cópia ilegível, "vale" é None e o motivo diz por quê. Com
    ENTREGA, o commit do ramo e o da base de agora, traz também a marca da
    aprovação do próprio provedor e se ela é dessa entrega e deste modo."""
    fixo = None
    try:
        fixo = congelado(estado, sessao)
    except (OSError, ValueError) as erro:
        saida = dict(provedor=None, ate=None, vale=None, motivo=str(erro))
    else:
        if not fixo:
            return {}
        motivo = motivo_de_nao_valer(config, fixo, time.time() if agora is None else agora)
        saida = dict(provedor=fixo['provedor'], ate=fixo['ate'], vale=not motivo, motivo=motivo)
    saida['motivo'] = limpar(saida['motivo'])[:MOTIVO_MAX]
    if entrega is not None:
        marca = ler_marca(estado, sessao)
        saida.update(marca=marca, marca_atual=bool(marca and saida['vale'] and marca_vale(marca, fixo, *entrega)))
    return saida


def aviso(dados):
    """Texto de situacao: uma linha, e outra quando há marca."""
    if dados['vale'] is None:
        linhas = [f"provedor único: situação desconhecida ({dados['motivo']})"]
    elif dados['vale']:
        linhas = [f"provedor único ({dados['provedor']}) até {data(dados['ate'])}"]
    else:
        linhas = [f"provedor único: não vale mais ({dados['motivo']})"]
    if dados.get('marca'):
        commit = limpar(dados['marca']['candidate_sha'])[:12]
        linhas.append(f'aprovada só pelo próprio provedor (commit {commit})' if dados['marca_atual'] else
                      f'a marca do próprio provedor ({commit}) não é do commit, da base e do modo de agora')
    return '\n'.join(linhas)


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
    """Agente pelo executável, pelo comm ou pelo argv[0].

    Os outros argumentos são dados. Claude e agy são executáveis nativos, e o
    codex.js só abre o nativo codex, de que descendem os comandos do agente."""
    if CLAUDE_VERSAO.search(executavel):
        return 'claude'
    nomes = [comm, os.path.basename(executavel)] + [os.path.basename(a).lstrip('-') for a in argumentos[:1]]
    return next((n for n in nomes if n in PROVEDORES), '')


def tmux_do_jangada(cadeia):
    if os.path.basename(os.environ.get('TMUX', '').rsplit(',', 2)[0]) == 'jangada':
        return True
    for comm, _, argumentos in cadeia:
        if comm.startswith('tmux') and ('-Ljangada' in argumentos
                                        or ('-L', 'jangada') in zip(argumentos, argumentos[1:])):
            return True
    return False


def recusar_agente(*, integracao=False):
    """Levanta ValueError se quem chama não parece ser o dono num terminal comum."""
    acao = 'integra entrega de provedor único' if integracao else 'liga o modo'
    exigir('JANGADA_ISOLADO' not in os.environ and not isolado(),
           f'dentro do isolamento não se {acao}; use um terminal comum')
    for variavel in ('JANGADA_SESSAO', 'JANGADA_COORDENADOR'):
        exigir(variavel not in os.environ, f'{variavel} está definida: este terminal é de uma sessão; '
               'use um terminal comum')
    try:
        cadeia = ancestrais()
    except (OSError, ValueError, IndexError, StopIteration) as erro:
        raise ValueError('não foi possível conferir de que processo veio o pedido') from erro
    exigir(not tmux_do_jangada(cadeia), f'dentro do tmux do jangada não se {acao}; use um terminal comum')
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


def confirmar_integracao(config, estado, sessao, candidato, base_sha, ramo_base):
    """A suíte já terminou; só o dono no terminal autoriza o commit exibido."""
    recusar_agente(integracao=True)
    fixo = valer(config, estado, sessao)
    exigir(fixo and re.fullmatch(r'[0-9a-f]{40}', candidato)
           and re.fullmatch(r'[0-9a-f]{40}', base_sha), 'sessão ou commits inválidos para confirmar integração')
    arquivos, suite = json.load(sys.stdin)
    from entrega_unica import limpo

    linhas = [f'Sessão: {limpo(sessao)}', f'Provedor único: {fixo["provedor"]}',
              f'Prazo: {data(fixo["ate"])}', f'Base: {limpo(ramo_base)} em {base_sha}',
              f'Commit: {candidato}', 'Arquivos:']
    situacoes = dict(A='adicionado', M='modificado', D='removido', R='renomeado', T='tipo alterado')
    # Arquivos, destaques e pulados já passaram por sanitizar no executor.
    for item in arquivos['arquivos']:
        situacao = situacoes[item['status'][0]]
        linha = f'{situacao}: {item["destino"] or item["origem"]}'
        if item['status'].startswith('R'):
            linha += f' (origem: {item["origem"]})'
        antes, depois = item['modo_origem'], item['modo_destino']
        if antes != depois:
            modo = (f'novo: {depois}' if antes == '000000' else f'removido: {antes}'
                    if depois == '000000' else f'{antes} para {depois}')
            linha += f' (modo {modo})'
        linhas.append(linha)
    linhas.append('Destaques:')
    for item in arquivos['destaques']:
        descricao = item.get('motivo')
        if not descricao:
            tipo = 'link' if item['modo'] == '120000' else 'submódulo'
            descricao = f'{tipo} para {item["destino"]}'
        linhas.append(f'{item["caminho"]}: {descricao}')
    linhas.append('Resultado: projeto sem suíte' if suite['sem_suite'] else f'Resultado da suíte isolada: {suite["codigo"]}')
    linhas.append('Pulados:')
    linhas.extend(suite['pulados'])
    linhas.append(f'Pulados omitidos: {suite["pulados_omitidos"]}; cortados: {suite["pulados_cortados"]}')
    linhas.append('Aviso: não houve revisão de outro provedor.')
    tty = abrir_terminal()
    try:
        resposta = perguntar(tty, '\n'.join(linhas) + '\nPara integrar, digite os 12 primeiros caracteres do commit: ')
    finally:
        os.close(tty)
    exigir(resposta == candidato[:12], 'o commit digitado não confere; nada foi integrado')


def saida_integracao():
    """Preserva os escapes do executor e filtra os demais caracteres externos."""
    from entrega_unica import limpo
    sys.stdin.reconfigure(errors='surrogateescape')
    for linha in sys.stdin:
        print('\\'.join(limpo(trecho) for trecho in linha.rstrip('\n').split('\\')), flush=True)


def esperar_filtro_integracao(pid):
    """Limita a espera mesmo quando outro processo mantém o cano aberto."""
    pid = int(pid)
    exigir(pid > 0, 'PID do filtro inválido')
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    try:
        if not select.select([fd], [], [], 2)[0]:
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            if not select.select([fd], [], [], 0.5)[0]:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        os.close(fd)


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


def registros(config, agora):
    """(slug, modo, erro) de cada registro; modo None quando ele é inválido."""
    cf = abrir_config(config)
    df = None
    try:
        df = None if cf is None else abrir_modos(cf)
        if df is None:
            return
        seguro(cf, pasta=True)
        seguro(df, pasta=True)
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
                yield slug, None, erro
                continue
            yield slug, modo, None
    finally:
        for fd in (df, cf):
            if fd is not None:
                os.close(fd)


def listar(config):
    linhas = []
    agora = time.time()
    for slug, modo, erro in registros(config, agora):
        if modo is None:
            linhas.append((limpar(slug), '-', '-', f'inválido: {limpar(str(erro))}'))
            continue
        situacao = 'ativo' if agora < modo['ate'] else 'vencido'
        linhas.append((slug, modo['provedor'], data(modo['ate']), f"{situacao}  {limpar(modo['raiz'])}"))
    if not linhas:
        print('nenhum projeto com um provedor só')
        return
    linhas.insert(0, ('PROJETO', 'PROVEDOR', 'ATÉ', 'SITUAÇÃO'))
    larguras = [max(len(linha[i]) for linha in linhas) for i in range(3)]
    for linha in linhas:
        print('  '.join([linha[i].ljust(larguras[i]) for i in range(3)] + [linha[3]]))


def ativos(config):
    """Imprime a raiz de cada modo ativo, e "-" por registro ou pasta inválidos.

    Não falha: a recusa do inválido é de "ler", feita só para o projeto dele."""
    agora = time.time()
    try:
        for _, modo, _ in registros(config, agora):
            if modo is None:
                print('-')
            elif agora < modo['ate']:
                print(modo['raiz'])
    except (OSError, ValueError):
        print('-')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='comando', required=True)
    for comando, argumentos in (('ler', ('config', 'slug', 'raiz')),
                                ('ligar', ('config', 'slug', 'raiz', 'provedor', 'prazo')),
                                ('desligar', ('config', 'slug', 'raiz')), ('lista', ('config',)),
                                ('ativos', ('config',)), ('congelado', ('estado', 'sessao')),
                                ('valer', ('config', 'estado', 'sessao')),
                                ('marca-integracao', ('config', 'estado', 'sessao', 'candidato', 'base_sha', 'ramo_base')),
                                ('confirmar-integracao', ('config', 'estado', 'sessao', 'candidato', 'base_sha', 'ramo_base')),
                                ('saida-integracao', ()),
                                ('esperar-filtro-integracao', ('pid',)),
                                ('situacao', ('config', 'estado', 'sessao', 'candidato', 'base_sha')),
                                ('aviso', ('config', 'estado', 'sessao', 'candidato', 'base_sha'))):
        p = sub.add_parser(comando)
        for argumento in argumentos:
            p.add_argument(argumento)
    args = parser.parse_args()
    rotulo_comando = 'jangada-agente-fim' if args.comando.endswith('integracao') else 'jangada-modo'
    try:
        if args.comando == 'ler':
            print(json.dumps(ler(args.config, args.slug, args.raiz), ensure_ascii=False))
        elif args.comando == 'ligar':
            ligar(args.config, args.slug, args.raiz, args.provedor, args.prazo)
        elif args.comando == 'desligar':
            desligar(args.config, args.slug, args.raiz)
        elif args.comando == 'ativos':
            ativos(args.config)
        elif args.comando == 'congelado':
            print(congelado(args.estado, args.sessao).get('provedor', ''))
        elif args.comando == 'valer':
            print(json.dumps(valer(args.config, args.estado, args.sessao), ensure_ascii=False))
        elif args.comando == 'marca-integracao':
            print(json.dumps(marca_integracao(args.config, args.estado, args.sessao,
                                             args.candidato, args.base_sha, args.ramo_base)))
        elif args.comando == 'confirmar-integracao':
            confirmar_integracao(args.config, args.estado, args.sessao, args.candidato, args.base_sha, args.ramo_base)
        elif args.comando == 'saida-integracao':
            saida_integracao()
        elif args.comando == 'esperar-filtro-integracao':
            esperar_filtro_integracao(args.pid)
        elif args.comando in ('situacao', 'aviso'):
            dados = situacao(args.config, args.estado, args.sessao, (args.candidato, args.base_sha))
            if args.comando == 'situacao':
                print(json.dumps(dados, ensure_ascii=False))
            elif dados:
                print(aviso(dados))
        else:
            listar(args.config)
    except KeyboardInterrupt:
        print(f'\n{rotulo_comando}: interrompido; nada foi alterado', file=sys.stderr)
        return 130
    except (OSError, ValueError, TypeError) as erro:
        print(f'{rotulo_comando}: {limpar(str(erro))}', file=sys.stderr)
        return 2 if isinstance(erro, Uso) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
