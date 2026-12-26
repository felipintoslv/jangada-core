"""Decisão e estado dos hooks do agy, chamado pelo bin/jangada-hook-agy.

Uso: hook_agy.py EVENTO ESTADO < evento.json

A guarda do pre-tool é de primeiro nível: recusa o comando proibido escrito
direto. Não interpreta sh -c, eval, xargs, python -c, heredoc nem texto
ofuscado; quem contém esses casos é o bwrap e a permissão do agy na janela.

A primeira linha da saída é a resposta do pre-tool. As demais são ações para o
bash, com os campos separados por US (\\x1f): só ele conhece a notificação, o
histórico e o aviso à interface.
"""

from datetime import datetime
import contextlib
import errno
import fcntl
import json
import os
import re
import secrets
import shlex
import stat
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import pasta_sessao  # noqa: E402

LIMITE = 1024 * 1024
RESUMO_MAX = 100
# O shlex monta cada palavra por concatenação; acima disto o custo passaria do
# prazo do hook, e a busca bruta, linear, decide no lugar dele.
COMANDO_MAX = 32 * 1024
TRAVA_ESPERA = 2
MOUNTINFO = '/proc/self/mountinfo'
MARCAS = ('/tmp/.jangada-isolado', '/tmp/.jangada-sem-autoridade')
SESSAO = re.compile(r'[A-Za-z0-9_.-]{1,255}')
CONVERSA = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')

ANSI = re.compile(r'(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]'
                  r'|(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?')
BIDI = '\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c'
CONTROLES = re.compile('[\x00-\x1f\x7f-\x9f' + BIDI + ']')
CONTROLES_TEXTO = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f' + BIDI + ']')

PROIBIDOS = {'jangada-agente-fim', 'jangada-update', 'jangada-assinar', 'jangada-migrar',
             'jangada-versao', 'install.sh', 'tmux', 'sudo', 'pacman'}
CONTROLE = {'if', 'then', 'else', 'elif', 'fi', 'do', 'done', 'while', 'until', '!', '{', '}'}
GIT_COM_VALOR = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env',
                 '--attr-source'}
# Mesma lista de jangada_agy_permissoes_argumentos: o resto pergunta na janela.
# Com o canal de perguntas ligado, as duas ganham o jangada-perguntar.
P1_GIT = {'status', 'diff', 'log', 'show', 'add', 'commit'}
P1_SIMPLES = {'ls', 'cat', 'jangada-rodar'}
P1_DO_CANAL = 'jangada-perguntar'
METACARACTERES = re.compile(r'[&|;<>\\\r\n()`$]')
ATRIBUICAO = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])?\+?=')

PONTUACAO = ';&|()<>\n'
DESCRITOR = re.compile(r'[0-9]+|\{\w+\}')
OPERADOR = re.compile(r'&>>|&>|<<<|<<|>>|<&|>&|<>|>\||<|>|&&|\|\||\|&|[;|&()\n]')
# Pontuação entre aspas ou com escape vira um caractere de uso privado antes
# do shlex, que apaga as aspas e a confundiria com um operador.
OCULTAR = {ord(c): 0xE000 + i for i, c in enumerate(PONTUACAO)}
MOSTRAR = {v: k for k, v in OCULTAR.items()}

_ANTES, _DEPOIS = r'(?<![A-Za-z0-9_.-])', r'(?![A-Za-z0-9_.-])'
BRUTA = re.compile(_ANTES + '(?:' + '|'.join(re.escape(n).replace(r'jangada\-', r'jangada[-\s]+')
                                            for n in sorted(PROIBIDOS) + ['--forcar']) + ')' + _DEPOIS)
BRUTA_GIT = re.compile(_ANTES + 'git' + _DEPOIS)
BRUTA_PUSH = re.compile(_ANTES + 'push' + _DEPOIS)

PERGUNTAR = {'decision': 'ask'}


def isolado(mountinfo=MOUNTINFO, extra=None):
    """Procura as marcas montadas pelo jangada-isolar. Sem conseguir ler, conta
    como isolado. A marca do ambiente soma às fixas e nunca as substitui."""
    marcas = set(MARCAS)
    extra = os.environ.get('JANGADA_MARCA_ISOLADO') if extra is None else extra
    if extra:
        marcas.add(extra)
    try:
        with open(mountinfo, encoding='utf-8', errors='surrogateescape') as arquivo:
            pontos = [re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), linha.split(' ')[4])
                      for linha in arquivo]
    except (OSError, ValueError, IndexError):
        return True
    return not pontos or any(ponto in marcas for ponto in pontos)


def limpar(texto, manter_linhas=False):
    """Tira sequências ANSI, controles C0 e C1 e marcas de direção do texto."""
    texto = ANSI.sub('', texto.encode('utf-8', 'replace').decode('utf-8'))
    if manter_linhas:
        return CONTROLES_TEXTO.sub('', texto)
    return CONTROLES.sub('', re.sub(r'\s+', ' ', texto)).strip()


# --- comando ---------------------------------------------------------------

def normalizar(comando):
    """Ajusta o que o shlex lê diferente do shell: tira comentário (o dele
    começa no meio da palavra e engole a quebra de linha), junta linha
    continuada, marca a pontuação que não é operador e tira o descritor
    colado ao redirecionamento."""
    saida, aspas, i, inicio, palavra = [], '', 0, True, 0
    while i < len(comando):
        c = comando[i]
        if c == '\\' and aspas != "'":
            par = comando[i:i + 2]
            if par != '\\\n':
                palavra = len(saida) if inicio else palavra
                saida.append(par[0] + par[1:].translate(OCULTAR))
                inicio = False
            i += 2
            continue
        if aspas:
            saida.append(c.translate(OCULTAR))
            if c == aspas:
                aspas = ''
        elif c in '\'"':
            if saida and saida[-1] == '$':
                raise ValueError('aspas com cifrão')
            palavra = len(saida) if inicio else palavra
            aspas, inicio = c, False
            saida.append(c)
        elif c == '#' and inicio:
            while i < len(comando) and comando[i] != '\n':
                i += 1
            continue
        elif c in ' \t\r' or c in PONTUACAO:
            if c in '<>' and not inicio and DESCRITOR.fullmatch(''.join(saida[palavra:])):
                del saida[palavra:]
            saida.append(c)
            inicio = True
        else:
            palavra = len(saida) if inicio else palavra
            saida.append(c)
            inicio = False
        i += 1
    return ''.join(saida)


def segmentos(comando):
    """Palavras de cada comando simples, sem redirecionamentos."""
    lexico = shlex.shlex(normalizar(comando), posix=True, punctuation_chars=PONTUACAO)
    lexico.whitespace_split = True
    lexico.whitespace = ' \t\r'
    lexico.commenters = ''
    atual, alvo = [], False
    for parte in lexico:
        if not parte or parte.strip(PONTUACAO):
            if not alvo:
                atual.append(parte.translate(MOSTRAR))
            alvo = False
            continue
        for operador in OPERADOR.findall(parte):
            alvo = '<' in operador or '>' in operador
            if not alvo:
                yield atual
                atual = []
    yield atual


def segmento_proibido(palavras):
    if '--forcar' in palavras:
        return True
    i = 0
    while i < len(palavras):
        if palavras[i] == 'command':
            i += 1
            while i < len(palavras) and re.fullmatch(r'-[pvV]+|--', palavras[i]):
                i += 1
        elif palavras[i] in CONTROLE or ATRIBUICAO.match(palavras[i]):
            i += 1
        else:
            break
    if i == len(palavras):
        return False
    nome = os.path.basename(palavras[i])
    if nome == 'jangada' and i + 1 < len(palavras):
        nome = 'jangada-' + palavras[i + 1]
    if nome != 'git':
        return nome in PROIBIDOS
    i += 1
    while i < len(palavras) and palavras[i].startswith('-'):
        i += 2 if palavras[i] in GIT_COM_VALOR else 1
    return i < len(palavras) and palavras[i] == 'push'


def proibido(comando):
    """Diz se o comando está na lista vermelha e se foi possível lê-lo."""
    try:
        if len(comando) > COMANDO_MAX:
            raise ValueError('comando longo')
        return any(segmento_proibido(s) for s in segmentos(comando)), True
    except ValueError:
        # Também sem aspas nem escapes: senão "$'' s\udo" trocaria a recusa
        # do shlex por uma busca que não acha o nome.
        for texto in (comando, re.sub(r'\\\n|\$(?=[\'"])|[\'"\\]', '', comando)):
            git = BRUTA_GIT.search(texto)
            if BRUTA.search(texto) or (git and BRUTA_PUSH.search(texto, git.end())):
                return True, False
        return False, False


def na_lista_p1(comando):
    if METACARACTERES.search(comando):
        return False
    try:
        partes = shlex.split(comando)
    except ValueError:
        return False
    if not partes or partes[0] != 'git':
        return bool(partes) and (partes[0] in P1_SIMPLES
                                 or partes[0] == P1_DO_CANAL and bool(os.environ.get('JANGADA_PERGUNTAR_SOQUETE')))
    if len(partes) < 2 or partes[1] not in P1_GIT:
        return False
    # O git aceita opção longa abreviada; log e show também gravam com --output.
    return not any(p in ('-c', '-C') or p.startswith(('--git-dir', '--work-tree', '--ou', '--ext'))
                   for p in partes[2:])


def com_pergunta_ao_coordenador(dados):
    """Quem abre e fecha essa espera é o Core, fora do isolamento: os eventos do
    agente não mudam o estado enquanto ela dura."""
    return dados.get('motivo_espera') == 'pergunta_coordenador'


def verdadeiro(valor):
    if isinstance(valor, str):
        return valor.lower() not in ('', 'false', '0', 'no', 'nao', 'não')
    return bool(valor)


# --- estado da sessão ------------------------------------------------------

@contextlib.contextmanager
def pasta_travada(estado, sessao):
    """Pasta dos registros da sessão com a mesma trava do jangada_com_trava_dir,
    mas com espera menor: o agy encerra o hook em 5 s."""
    with pasta_sessao.resolver(estado, sessao) as pasta:
        if pasta.fd is None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), 'agentes')
        prazo = time.monotonic() + TRAVA_ESPERA
        while True:
            try:
                fcntl.flock(pasta.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > prazo:
                    raise
                time.sleep(0.05)
        yield pasta


def ler_sessao(fd, nome):
    arquivo_fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(arquivo_fd, 'rb') as arquivo:
        info = os.fstat(arquivo.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMITE:
            raise ValueError('registro deve ser regular e ter até 1 MiB')
        bruto = arquivo.read(LIMITE + 1)
    if len(bruto) > LIMITE:
        raise ValueError('registro excedeu 1 MiB')
    dados = json.loads(bruto)
    if not isinstance(dados, dict):
        raise ValueError('registro deve ser objeto JSON')
    return dados


def gravar_sessao(fd, nome, dados):
    bruto = (json.dumps(dados, ensure_ascii=False, indent=2) + '\n').encode('utf-8', 'replace')
    temporario = f'.hook-agy-{os.getpid()}-{secrets.token_hex(8)}'
    novo = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(novo, 'wb') as arquivo:
            arquivo.write(bruto)
        os.replace(temporario, nome, src_dir_fd=fd, dst_dir_fd=fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporario, dir_fd=fd)
        raise


def alterar(estado, sessao, mudar):
    """Aplica mudar(dados) sob a trava. Devolve (estado anterior, dados), ou
    None quando não há sessão ou nada muda. Link, FIFO e JSON ruim levantam."""
    with pasta_travada(estado, sessao) as pasta:
        fd, nome = pasta.fd, sessao + '.json'
        try:
            dados = pasta_sessao.registro(pasta, sessao) if pasta.propria else ler_sessao(fd, nome)
        except FileNotFoundError:
            return None
        anterior = dados.get('estado')
        if mudar(dados) is False:
            return None
        gravar_sessao(fd, nome, dados)
        return anterior, dados


def agora():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def acao(*campos):
    sys.stdout.write('\x1f'.join(limpar(c) for c in campos) + '\n')


def conversa_valida(valor):
    return isinstance(valor, str) and bool(CONVERSA.fullmatch(valor))


def transicao(dados, evento, novo, mensagem='', motivo=''):
    # O hook dispara também para subagentes, com a conversa deles. A primeira da
    # sessão é a principal, que a restauração reabre: não se troca.
    if not conversa_valida(dados.get('conversa')) and conversa_valida(evento.get('conversationId')):
        dados['conversa'] = evento['conversationId']
    dados.pop('ferramenta_pendente', None)
    if com_pergunta_ao_coordenador(dados):
        return
    dados.pop('motivo_espera', None)
    dados.update(estado=novo, atualizado=agora())
    if motivo:
        dados['motivo_espera'] = motivo
    if mensagem:
        dados['mensagem'] = mensagem


def publicar(sessao, anterior, dados, mensagem=''):
    novo = dados['estado']
    if anterior != novo:
        raiz = dados.get('raiz') or dados.get('dir') or ''
        acao('evento', (raiz.split('/')[-1] if isinstance(raiz, str) else '') or sessao, novo)
    acao('interface')
    if novo == 'aguardando':
        acao('aviso', 'critical', 'Agente aguardando: ' + sessao, mensagem)
    elif novo == 'concluido':
        acao('aviso', 'normal', 'Agente concluiu: ' + sessao, mensagem)


def mudar_estado(estado, sessao, evento, novo, mensagem='', motivo=''):
    feito = alterar(estado, sessao, lambda d: transicao(d, evento, novo, mensagem, motivo))
    if feito and com_pergunta_ao_coordenador(feito[1]) and novo != 'aguardando':
        acao('interface')
    elif feito:
        publicar(sessao, *feito, mensagem)


# --- eventos ---------------------------------------------------------------

def pre_tool(evento, estado, sessao, dentro):
    """Resposta ao agy e a gravação de estado que a acompanha, se houver."""
    chamada = evento['toolCall']
    nome, args = chamada['name'], chamada.get('args') or {}
    if not isinstance(nome, str) or not isinstance(args, dict):
        raise ValueError('chamada de ferramenta inválida')
    if nome == 'ask_question':
        return PERGUNTAR, lambda: mudar_estado(estado, sessao, evento, 'aguardando',
                                               pergunta(args), 'ask_question')
    if nome != 'run_command':
        return PERGUNTAR, None
    comando = args.get('CommandLine')
    if not isinstance(comando, str):
        raise ValueError('comando ausente')
    recusado, legivel = proibido(comando)
    if dentro and verdadeiro(args.get('BypassSandbox')):
        return {'decision': 'deny', 'reason': 'BypassSandbox é exclusivo do dono fora do isolamento'}, None
    if dentro and recusado:
        return {'decision': 'deny', 'reason': 'operação exclusiva do dono'}, None
    pendente = {'nome': nome, 'resumo': limpar(comando)[:RESUMO_MAX], 'desde': agora(),
                'fora_da_lista': not (legivel and na_lista_p1(comando))}
    return PERGUNTAR, lambda: alterar(estado, sessao, lambda d: d.update(ferramenta_pendente=pendente))


def pergunta(args):
    try:
        texto = args['questions'][0]['question']
    except (KeyError, IndexError, TypeError):
        texto = ''
    resumo = limpar(texto)[:RESUMO_MAX] if isinstance(texto, str) else ''
    return 'pergunta na janela' + (': ' + resumo if resumo else '')


def pos_tool(evento, estado, sessao):
    chamada = evento.get('toolCall')
    nome = chamada.get('name') if isinstance(chamada, dict) else None

    def mudar(dados):
        if dados.get('estado') == 'aguardando' and 'ask_question' in (dados.get('motivo_espera'), nome):
            # Sem o evento: o fim de uma ferramenta não identifica a conversa principal.
            return transicao(dados, {}, 'trabalhando')
        return dados.pop('ferramenta_pendente', None) is not None

    feito = alterar(estado, sessao, mudar)
    if feito and feito[0] != feito[1].get('estado'):
        publicar(sessao, *feito)


def erro_do_turno(evento):
    erro = evento.get('error')
    if erro is None or erro is False:
        return ''
    texto = erro if isinstance(erro, str) else json.dumps(erro, ensure_ascii=False, separators=(',', ':'))
    return limpar(texto)[:RESUMO_MAX]


def coordenador(nome_evento, evento):
    if nome_evento == 'inicio':
        acao('coordenador', 'iniciado', '')
    elif nome_evento == 'trabalhando':
        acao('coordenador', 'trabalhando', '')
    elif nome_evento == 'concluido' and evento.get('fullyIdle') is True:
        erro = erro_do_turno(evento)
        mensagem = 'turno interrompido' if evento.get('terminationReason') == 'USER_CANCELED' \
            else 'erro: ' + erro if erro else 'turno concluído'
        acao('coordenador', 'concluido', mensagem)


def principal(nome_evento, estado):
    bruto = sys.stdin.buffer.read(LIMITE + 1)
    if len(bruto) > LIMITE:
        raise ValueError('evento excedeu 1 MiB')
    evento = json.loads(bruto)
    if not isinstance(evento, dict):
        raise ValueError('evento deve ser objeto JSON')
    sessao = os.environ.get('JANGADA_SESSAO', '')
    ligado = not os.environ.get('JANGADA_HOOK_DESLIGADO')
    valida = bool(ligado and os.path.isabs(estado) and SESSAO.fullmatch(sessao)
                  and sessao not in ('.', '..'))
    if nome_evento == 'pre-tool':
        resposta, gravar = pre_tool(evento, estado, sessao, isolado())
        print(json.dumps(resposta, ensure_ascii=False), flush=True)
        # A decisão já saiu: estado ilegível só perde a visibilidade.
        if gravar and valida:
            with contextlib.suppress(OSError, ValueError, RecursionError):
                gravar()
    elif not sessao:
        if ligado and os.environ.get('JANGADA_COORDENADOR') and os.environ.get('JANGADA_ATUACAO_ID') \
                and not os.environ.get('JANGADA_AGY_PAPEL') \
                and not os.environ.get('JANGADA_ISOLADO') and not isolado():
            coordenador(nome_evento, evento)
    elif valida and nome_evento == 'pos-tool':
        pos_tool(evento, estado, sessao)
    elif valida and nome_evento == 'trabalhando':
        mudar_estado(estado, sessao, evento, 'trabalhando')
    elif valida and nome_evento == 'concluido' and evento.get('fullyIdle') is not False:
        erro = erro_do_turno(evento)
        mudar_estado(estado, sessao, evento, 'concluido', 'erro: ' + erro if erro else 'turno concluído')


if __name__ == '__main__':
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        principal(sys.argv[1], sys.argv[2])
    except Exception as erro:  # o bash responde "deny" ao pre-tool que falha
        sys.exit(f'jangada-hook-agy: {type(erro).__name__}: {erro}')
