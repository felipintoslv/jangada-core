"""Atendente da sessão: roda fora do isolamento e atende os pedidos de dentro.

Uso: atendente.py PASTA SESSAO VALIDAR PID_DO_PAI ESTADO

O jangada-isolar o abre numa sessão de agente. Ele cria PASTA/soquete e escreve
"pronto" na saída padrão; se não puder abrir, escreve o motivo e sai com 1.
Cada conexão em PASTA/soquete traz um sha e a resposta ao parecer anterior,
dados do agente: são conferidos aqui e vão como argumentos, sem shell, a
"VALIDAR --atendido".

Se a cópia protegida ESTADO/revisoes/SESSAO.json traz regras em "executar",
cria também PASTA/rodar.sock, do jangada-rodar. Cada conexão ali pede uma regra
pelo id; o comando sai da política lida na partida e roda no
"jangada-isolar --p3", ao lado de VALIDAR.

Se a política da cópia liga a mediação, cria também PASTA/perguntar.sock, do
jangada-perguntar: grava a pergunta em revisoes/mensagens/ e espera a resposta,
que chega pelo jangada-agentes. A espera não toma a trava da revisão nem a do
jangada-rodar.

Sai quando o pai muda, com SIGTERM ou SIGHUP ou se a abertura falha, encerra o
que estiver em curso e apaga os soquetes que criou e a pasta, se ficar vazia.
"""

from datetime import datetime
import fcntl
import json
import os
import re
import select
import selectors
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import unicodedata

# O -I tira a pasta do módulo do caminho de importação. Vai no fim: a
# biblioteca padrão continua valendo primeiro.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import politica as politica_projeto  # noqa: E402

# O main o importa só com a mediação ligada: ele dobra o custo da partida.
mensagens = None

CONEXOES = 8
TETO = 512 * 1024
LIMITE = 41 + 8192
LIMITE_PEDIDO = 16 * 1024
# 8 KiB de texto dobram no JSON quando são só aspas ou quebras de linha.
LIMITE_PERGUNTA = 24 * 1024
LIMITE_REGISTRO = 1024 * 1024
TETO_EXECUCOES = 4 * 1024 * 1024
PRAZO_PEDIDO = 5
PRAZO_ENVIO = 30
PRAZO_TRAVA = 3
PRAZO_TERM = 3
ESPERA_MAX = 600
# Menos que CONEXOES: com todas as esperas tomadas, ainda se consulta.
ESPERAS = 4
PAUSA_ESPERA = 0.5
FORA_DA_EXECUCAO = ('JANGADA_SESSAO', 'JANGADA_ISOLADO', 'JANGADA_VALIDAR_SOQUETE', 'JANGADA_RODAR_SOQUETE',
                    'JANGADA_PERGUNTAR_SOQUETE')
ENTRAR_E_RODAR = 'unset CDPATH; cd -- "$1" && shift && exec -- "$@"'

revisao = threading.Lock()


class Encerrando(Exception):
    """O atendente já começou a sair e não abre outro processo."""


def resta_no_grupo(grupo):
    """Se há processo vivo no grupo, fora o líder que já saiu."""
    for nome in os.listdir('/proc'):
        if nome.isdigit():
            try:
                with open(f'/proc/{nome}/stat', 'rb') as arquivo:
                    estado, _, do_grupo = arquivo.read().rpartition(b')')[2].split()[:3]
            except (OSError, ValueError):
                continue
            if int(do_grupo) == grupo and estado not in (b'Z', b'X'):
                return True
    return False


class Filhos:
    """Processos abertos pelo atendente, cada um líder do próprio grupo.

    Abrir e registrar, sinalizar, e colher e retirar são indivisíveis: não há
    filho vivo fora do registro, e o PID só fica livre para reuso depois de
    sair dele. Por isso ninguém chama wait, poll ou communicate por fora.
    """

    def __init__(self):
        self.trava = threading.Lock()
        self.vazio = threading.Condition(self.trava)
        self.vivos = {}
        self.fechado = self.matou = False

    def abrir(self, argumentos, **opcoes):
        with self.trava:
            if self.fechado:
                raise Encerrando()
            p = subprocess.Popen(argumentos, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=True, **opcoes)
            self.vivos[p.pid] = p
            return p

    def _sinalizar(self, p, sinal):
        if p.pid in self.vivos:
            try:
                os.killpg(p.pid, sinal)
            except OSError:
                pass

    def sinalizar(self, p, sinal):
        with self.trava:
            self._sinalizar(p, sinal)

    def colher(self, p):
        """Recolhe um filho que já saiu, sem esperar por outro.

        No encerramento, o líder só é recolhido com o grupo vazio ou depois do
        SIGKILL: recolhido antes, o que ignorou o SIGTERM ficaria sem ele.
        """
        with self.trava:
            while self.fechado and not self.matou and resta_no_grupo(p.pid):
                self.vazio.wait(0.05)
            p.wait()
            del self.vivos[p.pid]
            self.vazio.notify_all()
        return p.returncode

    def abortar(self, p):
        """Mata e recolhe um filho que deixou de ser acompanhado."""
        with self.trava:
            self._sinalizar(p, signal.SIGKILL)
        os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)
        self.colher(p)

    def encerrar(self):
        """SIGTERM em todos, até PRAZO_TERM para saírem, e SIGKILL no resto."""
        with self.trava:
            self.fechado = True
            for sinal, prazo in ((signal.SIGTERM, PRAZO_TERM), (signal.SIGKILL, 2)):
                for p in list(self.vivos.values()):
                    self._sinalizar(p, sinal)
                self.matou = sinal == signal.SIGKILL
                if self.vazio.wait_for(lambda: not self.vivos, prazo):
                    return


filhos = Filhos()


class Trecho:
    """Guarda até LIMITE bytes de um fluxo: os primeiros ou os últimos."""

    def __init__(self, limite, inicio=False):
        self.limite, self.inicio = limite, inicio
        self.dados, self.cortado = bytearray(), False

    def juntar(self, parte):
        self.dados += parte
        if len(self.dados) > self.limite:
            self.cortado = True
            if self.inicio:
                del self.dados[self.limite:]
            else:
                del self.dados[:-self.limite]

    def texto(self):
        return self.dados.decode('utf-8', 'replace')


def acompanhar(p, saida, erros, con=None, prazo=None):
    """Lê os dois fluxos até o filho acabar, o recolhe e devolve o código e se
    o prazo venceu.

    Com prazo, ele e a desistência de quem pediu (qualquer coisa que chegue em
    con, inclusive o fim da conexão) mandam SIGTERM ao grupo e, PRAZO_TERM
    depois, SIGKILL; e o que sobrar no grupo morre com o líder.
    """
    # Sinais ainda por mandar e a hora do próximo.
    sinais = [] if prazo is None else [signal.SIGTERM, signal.SIGKILL]
    hora = None if prazo is None else time.monotonic() + prazo
    vivo, abertos, venceu = True, 2, False
    fim = None
    try:
        fim = os.pidfd_open(p.pid)
        olhar = selectors.DefaultSelector()
        olhar.register(fim, selectors.EVENT_READ)
        olhar.register(p.stdout, selectors.EVENT_READ, saida)
        olhar.register(p.stderr, selectors.EVENT_READ, erros)
        if con is not None:
            olhar.register(con, selectors.EVENT_READ)
        while vivo or abertos:
            desistiu = False
            for chave, _ in olhar.select(None if hora is None else max(0, hora - time.monotonic())):
                if chave.data is not None:
                    parte = os.read(chave.fd, 65536)
                    if parte:
                        chave.data.juntar(parte)
                        continue
                    abertos -= 1
                elif chave.fileobj is con:
                    desistiu = True
                else:
                    vivo = False
                    if prazo is not None:
                        # O líder ainda não foi recolhido: o número do grupo é dele.
                        filhos.sinalizar(p, signal.SIGKILL)
                        sinais, hora = [], time.monotonic() + 1
                olhar.unregister(chave.fileobj)
            vencido = hora is not None and time.monotonic() >= hora
            if not vivo:
                if vencido:
                    break
            elif sinais and (vencido or (desistiu and len(sinais) == 2)):
                venceu = venceu or (len(sinais) == 2 and not desistiu)
                filhos.sinalizar(p, sinais.pop(0))
                hora = time.monotonic() + PRAZO_TERM if sinais else None
        olhar.close()
    except BaseException:
        filhos.abortar(p)
        raise
    finally:
        if fim is not None:
            os.close(fim)
        p.stdout.close()
        p.stderr.close()
    return filhos.colher(p), venceu


def fechar_descritores():
    for nome in os.listdir('/proc/self/fd'):
        if int(nome) > 2:
            try:
                os.close(int(nome))
            except OSError:
                pass


def abrir_soquete(caminho, criados):
    """Anota em CRIADOS o que o encerramento apaga: o soquete que já estava ali
    é de outro."""
    servidor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    servidor.bind(caminho)
    criados.append(caminho)
    servidor.listen(CONEXOES)
    servidor.setblocking(False)
    return servidor


def enviar(con, texto):
    try:
        con.settimeout(PRAZO_ENVIO)
        con.sendall(texto.encode())
    except OSError:
        pass


def ler_pedido(con):
    """Lê até o fim do envio ou um byte além do limite; None se não acabou em 5 s."""
    con.settimeout(PRAZO_PEDIDO)
    dados = b''
    try:
        while len(dados) <= LIMITE:
            parte = con.recv(LIMITE + 1 - len(dados))
            if not parte:
                break
            dados += parte
    except OSError:
        return None
    return dados


def descartar_excedente(con):
    # Fechar com bytes por ler manda RST, e a recusa se perde no cliente.
    try:
        con.settimeout(PRAZO_PEDIDO)
        for _ in range(64):
            if not con.recv(1024):
                break
    except OSError:
        pass


def revisar(con, sessao, argumentos):
    """Roda o jangada-validar e devolve o código, a saída e os erros."""
    enviar(con, 'ACEITO\n')
    p = filhos.abrir(argumentos, env=dict(os.environ, JANGADA_SESSAO=sessao), cwd='/')
    saida, erros = Trecho(TETO, inicio=True), Trecho(TETO)
    codigo, _ = acompanhar(p, saida, erros)
    return codigo, saida.texto(), erros.texto()


def responder(con, sessao, validar):
    dados = ler_pedido(con)
    if dados is None:
        return enviar(con, 'RECUSADO pedido incompleto em 5 s\n')
    if len(dados) > LIMITE:
        enviar(con, 'RECUSADO a resposta passa de 8 KiB\n')
        return descartar_excedente(con)
    sha, _, resposta = dados.partition(b'\n')
    if not re.fullmatch(rb'[0-9a-f]{40}', sha):
        return enviar(con, 'RECUSADO o pedido não é um sha de 40 caracteres hexadecimais\n')
    try:
        resposta = resposta.decode('utf-8')
    except UnicodeDecodeError:
        return enviar(con, 'RECUSADO a resposta não é UTF-8 válido\n')
    if any(c != '\n' and unicodedata.category(c) == 'Cc' for c in resposta):
        return enviar(con, 'RECUSADO a resposta tem caracteres de controle além da quebra de linha\n')
    argumentos = [validar, '--atendido', sha.decode()]
    if resposta.strip():
        argumentos += ['--resposta', resposta]
    if not revisao.acquire(blocking=False):
        return enviar(con, 'OCUPADO\n')
    try:
        codigo, saida, erros = revisar(con, sessao, argumentos)
    finally:
        revisao.release()
    enviar(con, json.dumps({'codigo': codigo if 0 <= codigo <= 255 else 1, 'saida': saida, 'erros': erros},
                           ensure_ascii=False) + '\n')


class Recusa(Exception):
    """Pedido que não é atendido; o texto volta a quem pediu."""


def ler_linha(con, teto=LIMITE_PEDIDO):
    """O pedido em JSON: uma linha só, inteira em PRAZO_PEDIDO."""
    limite = time.monotonic() + PRAZO_PEDIDO
    dados = b''
    while b'\n' not in dados:
        if len(dados) >= teto:
            raise Recusa(f'o pedido passa de {teto // 1024} KiB')
        parte, resta = b'', limite - time.monotonic()
        if resta > 0:
            try:
                con.settimeout(resta)
                parte = con.recv(teto + 1 - len(dados))
            except OSError:
                pass
        # Também a linha completa que chegou depois do prazo é recusada.
        if not parte or time.monotonic() > limite:
            raise Recusa('pedido incompleto em 5 s')
        dados += parte
    linha, _, resto = dados.partition(b'\n')
    if len(linha) >= teto:
        raise Recusa(f'o pedido passa de {teto // 1024} KiB')
    if resto:
        raise Recusa('o pedido tem mais de uma linha')
    return linha


def argumento(valor):
    """Texto que vira argumento de processo: sem NUL nem substituto solto."""
    return isinstance(valor, str) and '\0' not in valor and not any('\ud800' <= c <= '\udfff' for c in valor)


def abrir_pedido(linha, campos):
    """O objeto do pedido, com uma das ações de CAMPOS e só os campos dela."""
    try:
        pedido = politica_projeto.decodificar(linha)
    except ValueError as erro:
        raise Recusa(f'o pedido não é JSON válido: {erro}') from erro
    if type(pedido) is not dict:
        raise Recusa('o pedido não é um objeto JSON')
    acao = pedido.get('acao')
    if not isinstance(acao, str) or acao not in campos:
        raise Recusa('acao precisa ser ' + ' ou '.join(campos))
    if pedido.keys() != campos[acao]:
        raise Recusa(f'campos do pedido {acao}: ' + ', '.join(sorted(campos[acao])))
    return pedido


def conferir_pedido(linha):
    """Devolve o pedido conferido na forma; as regras ficam para preparar."""
    pedido = abrir_pedido(linha, {'listar': {'acao'}, 'executar': {'acao', 'id', 'args', 'cwd_rel', 'timeout_s'}})
    if pedido['acao'] == 'listar':
        return pedido
    if not isinstance(pedido['id'], str):
        raise Recusa('id precisa ser texto')
    if type(pedido['args']) is not list or not all(argumento(a) for a in pedido['args']):
        raise Recusa('args precisa ser lista de textos sem NUL')
    # "cd -- -" iria para o OLDPWD, e não para uma pasta chamada "-".
    sub = pedido['cwd_rel']
    if not argumento(sub) or sub == '-' or (sub and any(c in ('', '.', '..') for c in sub.split('/'))):
        raise Recusa('cwd_rel precisa ser vazio ou uma subpasta relativa, sem ".", ".." nem barra sobrando')
    if type(pedido['timeout_s']) is not int or pedido['timeout_s'] < 1:
        raise Recusa('timeout_s precisa ser inteiro a partir de 1')
    return pedido


def flag_proibida(arg, proibidas):
    """A entrada de proibir_flags que ARG usa, ou None. Na dúvida, usa.

    Evita engano; não é fronteira: quem contém o comando é o isolamento.
    """
    for p in proibidas:
        if arg == p:
            return p
        nome = p.lstrip('-').split('=')[0].replace('_', '-')
        if not nome or not arg.startswith('-'):
            if nome and not p.startswith('-') and arg.startswith(p + '='):
                return p
            continue
        dado = arg.lstrip('-').split('=')[0].replace('_', '-')
        longo = arg.startswith('--')
        if dado == nome:
            return p
        if len(nome) == 1:
            # Agrupada (-xvf) ou com o valor colado (-ofora).
            if not longo and nome in arg[1:]:
                return p
        elif dado and nome.startswith(dado) and (longo or len(dado) > 1):
            return p
        elif not longo and not p.startswith('--') and dado.startswith(nome):
            return p
    return None


class Execucoes:
    """revisoes/execucoes-SESSAO.jsonl e a trava que o prende a um atendente.

    A trava vale enquanto o processo vive e nunca é apagada: quem a obtém sabe
    que nenhum atendente da sessão grava mais.
    """

    def __init__(self, estado, sessao, execucao):
        self.sessao, self.execucao = sessao, execucao
        self.defeito = False
        pasta_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        revisoes = os.open(os.path.join(estado, 'revisoes'), pasta_flags)
        try:
            try:
                os.mkdir('travas-rodar', 0o700, dir_fd=revisoes)
            except FileExistsError:
                pass
            travas = os.open('travas-rodar', pasta_flags, dir_fd=revisoes)
            try:
                self.trava = self.abrir(sessao + '.lock', travas, 0)
            finally:
                os.close(travas)
            self.travar()
            self.fd = self.abrir(f'execucoes-{sessao}.jsonl', revisoes, os.O_APPEND)
        finally:
            os.close(revisoes)
        self.numero, self.emendar = self.retomar()

    @staticmethod
    def abrir(nome, pasta, modo):
        fd = os.open(nome, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | modo, 0o600, dir_fd=pasta)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            os.close(fd)
            raise ValueError(f'{nome} não é arquivo regular do usuário com uma só ligação')
        os.fchmod(fd, 0o600)
        return fd

    def travar(self):
        limite = time.monotonic() + PRAZO_TRAVA
        while True:
            try:
                return fcntl.flock(self.trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.monotonic() >= limite:
                    raise ValueError('outro atendente segura a trava de execuções da sessão') from None
                time.sleep(0.05)

    def retomar(self):
        """O último número gravado e se a última linha ficou sem quebra."""
        dados = os.pread(self.fd, TETO_EXECUCOES + 1, 0)
        numero = 0
        for linha in dados.splitlines():
            try:
                lido = json.loads(linha)['numero']
            except (ValueError, KeyError, TypeError):
                continue
            if type(lido) is int:
                numero = max(numero, lido)
        return numero, bool(dados) and not dados.endswith(b'\n')

    def montar(self, fase, pedido, argv, **fim):
        return (json.dumps({'data': datetime.now().astimezone().isoformat(timespec='seconds'),
                            'sessao': self.sessao, 'execucao': self.execucao, 'numero': self.numero,
                            'fase': fase, 'id': pedido['id'], 'argv': argv, 'cwd_rel': pedido['cwd_rel'], **fim},
                           ensure_ascii=False) + '\n').encode()

    def gravar(self, linha):
        """Grava a linha inteira e sincroniza, ou deixa o arquivo como estava."""
        antes = os.fstat(self.fd).st_size
        try:
            resto = linha
            while resto:
                resto = resto[os.write(self.fd, resto):]
            os.fsync(self.fd)
        except OSError:
            os.ftruncate(self.fd, antes)
            raise

    def iniciar(self, pedido, argv):
        if self.defeito:
            raise Recusa('o registro de execuções falhou; peça ao coordenador')
        self.numero += 1
        linha = (b'\n' if self.emendar else b'') + self.montar('inicio', pedido, argv)
        # O fim de quem começou tem de caber: conta o maior que ele pode ser.
        pior = self.montar('fim', pedido, argv, codigo=None, duracao_ms=10 ** 12, cortado=False, timeout=False)
        try:
            if os.fstat(self.fd).st_size + len(linha) + len(pior) > TETO_EXECUCOES:
                raise Recusa('o registro de execuções da sessão chegou a 4 MiB; peça ao coordenador')
            self.gravar(linha)
        except (OSError, Recusa) as erro:
            self.numero -= 1
            if isinstance(erro, Recusa):
                raise
            raise Recusa('o início não pôde ser registrado; nada foi executado') from erro
        self.emendar = False

    def terminar(self, pedido, argv, **fim):
        try:
            self.gravar(self.montar('fim', pedido, argv, **fim))
        except OSError:
            self.defeito = True
        return not self.defeito


class Executor:
    """Atende o jangada-rodar com a política e a pasta lidas na partida."""

    def __init__(self, isolar, politica, pasta, execucoes):
        self.isolar, self.politica, self.pasta, self.execucoes = isolar, politica, pasta, execucoes
        self.regras = {r['id']: r for r in politica['executar']}
        self.ativa = threading.Lock()

    def programa(self, regra):
        if 'binario' in regra:
            return [regra['binario'], *regra['prefixo_obrigatorio']]
        return [os.path.join(self.pasta, regra['script_relativo']), *regra['prefixo_obrigatorio']]

    def listar(self):
        return {'ok': True, 'timeout_max_s': self.politica['timeout_max_s'],
                'saida_max_bytes': self.politica['saida_max_bytes'],
                'regras': [{'id': r['id'], 'comando': self.programa(r), 'proibir_flags': r['proibir_flags']}
                           for r in self.politica['executar']]}

    def executar(self, con, pedido):
        regra = self.regras.get(pedido['id'])
        if regra is None:
            raise Recusa('id fora da política da sessão; veja jangada-rodar --listar')
        for arg in pedido['args']:
            proibida = flag_proibida(arg, regra['proibir_flags'])
            if proibida is not None:
                raise Recusa(f'a política proíbe {proibida} em {regra["id"]}, e {arg!r} a usa ou pode usá-la')
        if not self.ativa.acquire(blocking=False):
            return {'ok': False, 'erro': 'OCUPADO', 'motivo': 'outra execução desta sessão está em curso'}
        try:
            return self.rodar(con, pedido, self.programa(regra) + pedido['args'])
        finally:
            self.ativa.release()

    def rodar(self, con, pedido, argv):
        self.execucoes.iniciar(pedido, argv)
        inicio = time.monotonic()
        saida, erros = (Trecho(self.politica['saida_max_bytes']) for _ in range(2))
        codigo, venceu = None, False
        try:
            p = filhos.abrir([self.isolar, '--p3', '--', '/bin/sh', '-c', ENTRAR_E_RODAR, '_',
                              pedido['cwd_rel'] or '.', *argv], cwd=self.pasta,
                             env={k: v for k, v in os.environ.items() if k not in FORA_DA_EXECUCAO})
            codigo, venceu = acompanhar(p, saida, erros, con, min(pedido['timeout_s'], self.politica['timeout_max_s']))
            codigo = codigo if codigo >= 0 else 128 - codigo
        except OSError as erro:
            raise Recusa('o isolamento não pôde ser aberto') from erro
        finally:
            cortado = saida.cortado or erros.cortado
            registrado = self.execucoes.terminar(pedido, argv, codigo=codigo, cortado=cortado, timeout=venceu,
                                                 duracao_ms=round((time.monotonic() - inicio) * 1000))
        aviso = '' if registrado else '\natendente: o fim desta execução não pôde ser registrado\n'
        return {'ok': True, 'codigo': codigo, 'saida': saida.texto(), 'erros': erros.texto() + aviso,
                'cortado': cortado, 'timeout': venceu}

    def responder(self, con):
        try:
            pedido = conferir_pedido(ler_linha(con))
            resposta = self.listar() if pedido['acao'] == 'listar' else self.executar(con, pedido)
        except Recusa as recusa:
            resposta = {'ok': False, 'erro': 'RECUSADO', 'motivo': str(recusa)}
        devolver(con, resposta)


def devolver(con, resposta):
    enviar(con, json.dumps(resposta) + '\n')
    if not resposta['ok']:
        try:
            con.shutdown(socket.SHUT_WR)
        except OSError:
            return
        descartar_excedente(con)


class Perguntas:
    """Atende o jangada-perguntar: grava a pergunta e espera a resposta.

    A resposta chega pelo arquivo, gravada pelo jangada-agentes: nada que venha
    pelo soquete vira resposta."""

    def __init__(self, estado, sessao, provedor, registro):
        self.estado, self.sessao, self.provedor, self.registro = estado, sessao, provedor, registro
        self.esperas = threading.BoundedSemaphore(ESPERAS)

    def marcar(self, pedida='', texto=''):
        """O registro da sessão passa a dizer se há pergunta aberta. Falha só perde o aviso."""
        try:
            p = filhos.abrir(mensagens.comando_de_estado(self.estado, self.sessao, pedida, texto), cwd='/')
            return acompanhar(p, Trecho(4096), Trecho(4096), None, mensagens.PRAZO_ESTADO)[0] == 0
        except OSError:
            return False

    def retomar(self):
        """A restauração e a queda do atendente deixam o registro da sessão com o
        que havia antes."""
        try:
            self.marcar()
        except Encerrando:
            pass

    def conferir(self, linha):
        pedido = abrir_pedido(linha, {'perguntar': {'acao', 'tipo', 'texto', 'esperar_s'},
                                      'consultar': {'acao', 'id', 'esperar_s'}})
        if type(pedido['esperar_s']) is not int or not 0 <= pedido['esperar_s'] <= ESPERA_MAX:
            raise Recusa(f'esperar_s precisa ser inteiro de 0 a {ESPERA_MAX}')
        if pedido['acao'] == 'perguntar' and pedido['tipo'] not in mensagens.TIPOS:
            raise Recusa('tipo precisa ser ' + ', '.join(mensagens.TIPOS))
        if pedido['acao'] == 'consultar' and not isinstance(pedido['id'], str):
            raise Recusa('id precisa ser texto')
        return pedido

    def esperar(self, con, numero, prazo):
        """A resposta, ou None em 'resposta' se o prazo venceu com a pergunta
        aberta. Devolve None se quem pediu desistiu: não há a quem responder."""
        limite = time.monotonic() + prazo
        while True:
            _, resposta = self.registro.par(numero)
            if resposta is not None:
                # Quem respondeu já acertou o estado, salvo se falhou.
                self.marcar()
                return {'ok': True, 'id': numero, 'resposta': mensagens.mostrar_resposta(resposta)}
            falta = limite - time.monotonic()
            if falta <= 0:
                return {'ok': True, 'id': numero, 'resposta': None}
            if select.select([con], [], [], min(falta, PAUSA_ESPERA))[0]:
                return None

    def atender(self, con):
        pedido, marcada = self.conferir(ler_linha(con, LIMITE_PERGUNTA)), True
        if pedido['acao'] == 'perguntar':
            try:
                numero = self.registro.perguntar(self.provedor, pedido['tipo'], pedido['texto'])
            except OSError:
                self.marcar()
                raise
            marcada = self.marcar(numero, pedido['texto'])
        else:
            numero = pedido['id']
        # Sem vaga de espera, a resposta é a situação de agora.
        vaga = pedido['esperar_s'] > 0 and self.esperas.acquire(blocking=False)
        try:
            resposta = self.esperar(con, numero, pedido['esperar_s'] if vaga else 0)
        finally:
            if vaga:
                self.esperas.release()
        return resposta and dict(resposta, marcada=marcada)

    def responder(self, con):
        try:
            resposta = self.atender(con)
        except (Recusa, mensagens.Recusada) as recusa:
            resposta = {'ok': False, 'erro': 'RECUSADO', 'motivo': str(recusa)}
        except OSError:
            resposta = {'ok': False, 'erro': 'RECUSADO', 'motivo': 'o registro de mensagens falhou; pergunte na janela'}
        if resposta is not None:
            devolver(con, resposta)


def carregar(estado, sessao):
    """Política com regras ou mediação, pasta da tarefa, execução e provedor da
    cópia protegida.

    None se ela não é legível, não tem política ou a política não pede nada ao
    atendente. Política que não confere levanta ValueError: a sessão não pode
    abrir com ela.
    """
    try:
        fd = os.open(os.path.join(estado, 'revisoes', sessao + '.json'),
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as arquivo:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            dados = arquivo.read(LIMITE_REGISTRO + 1)
        if len(dados) > LIMITE_REGISTRO:
            return None
        registro = politica_projeto.decodificar(dados)
    except (OSError, ValueError):
        return None
    if type(registro) is not dict or not politica_projeto.conferir_congelada(registro):
        return None
    politica = registro['politica_sessao']
    if not politica['executar'] and not politica['mediacao']:
        return None
    pasta = registro.get('worktree') or registro['raiz']
    politica_projeto.exigir(argumento(pasta) and os.path.isabs(pasta) and os.path.isdir(pasta),
                            'a pasta da tarefa no registro protegido não existe')
    execucao = registro.get('execucao')
    agente = registro.get('agente')
    provedor = os.path.basename(agente.split(' ', 1)[0]) if isinstance(agente, str) else None
    return politica, pasta, execucao if isinstance(execucao, str) else None, provedor


def atender(con, vagas, funcao, *resto):
    try:
        funcao(con, *resto)
    except Encerrando:
        pass
    finally:
        con.close()
        vagas.release()


def servir(servidores, acordar, pai, marcado):
    """Aceita conexões até um sinal ser marcado ou o pai mudar."""
    with selectors.DefaultSelector() as olhar:
        olhar.register(acordar, selectors.EVENT_READ)
        for servidor, *resto in servidores:
            # Vagas por soquete: pedidos parados num não fecham o outro.
            olhar.register(servidor, selectors.EVENT_READ, (threading.BoundedSemaphore(CONEXOES), *resto))
        while not marcado and os.getppid() == pai:
            for chave, _ in olhar.select(1):
                if chave.data is None:
                    continue
                try:
                    con, _ = chave.fileobj.accept()
                except OSError:
                    continue
                vagas, funcao, *resto = chave.data
                if not vagas.acquire(blocking=False):
                    con.close()
                    continue
                try:
                    threading.Thread(target=atender, args=(con, vagas, funcao, *resto), daemon=True).start()
                except RuntimeError:
                    con.close()
                    vagas.release()


def encerrar(pasta, criados, executor, perguntas, codigo):
    try:
        filhos.encerrar()
        if executor is not None:
            # Quem executa só larga a vaga depois da linha do fim; tomada aqui,
            # ninguém começa outra. Sem prazo: a trava do registro cai com o
            # processo, e sair antes liberaria um registro incompleto.
            executor.ativa.acquire()
        if perguntas is not None:
            # As esperas caem com o processo; uma gravação em curso termina antes.
            perguntas.registro.fila.acquire(timeout=mensagens.PRAZO_TRAVA + 1)
    finally:
        for apagar, alvo in (*((os.unlink, caminho) for caminho in criados), (os.rmdir, pasta)):
            try:
                apagar(alvo)
            except OSError:
                pass
        os._exit(codigo)


def main(argumentos):
    global mensagens
    pasta, sessao, validar, pai, estado = argumentos[0], argumentos[1], argumentos[2], int(argumentos[3]), argumentos[4]
    fechar_descritores()
    # O tratador só marca. O encerramento toma travas que o código
    # interrompido pode estar segurando, e por isso fica com o laço.
    marcado = []
    acordar, sino = socket.socketpair()
    sino.setblocking(False)
    signal.set_wakeup_fd(sino.fileno(), warn_on_full_buffer=False)
    for sinal in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sinal, lambda numero, _: marcado.append(numero))
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    executor = perguntas = None
    criados, codigo = [], 1
    # Tudo o que segue sai pelo encerrar. Com o jangada-isolar morto por KILL
    # ninguém mais apaga a pasta, e escrever para ele também falha.
    try:
        try:
            achado = carregar(estado, sessao)
            if achado is not None:
                politica, tarefa, execucao, provedor = achado
                if politica['executar']:
                    executor = Executor(os.path.join(os.path.dirname(validar), 'jangada-isolar'), politica, tarefa,
                                        Execucoes(estado, sessao, execucao))
                if politica['mediacao']:
                    import mensagens
                    perguntas = Perguntas(estado, sessao, provedor,
                                          mensagens.Registro(estado, sessao, execucao, criar=True))
            servidores = [(abrir_soquete(os.path.join(pasta, 'soquete'), criados), responder, sessao, validar)]
            if executor is not None:
                servidores.append((abrir_soquete(os.path.join(pasta, 'rodar.sock'), criados), executor.responder))
            if perguntas is not None:
                servidores.append((abrir_soquete(os.path.join(pasta, 'perguntar.sock'), criados), perguntas.responder))
        except Exception as erro:
            print(str(erro).replace('\n', ' '), flush=True)
            return
        print('pronto', flush=True)
        sys.stdout.close()
        codigo = 0
        if perguntas is not None:
            threading.Thread(target=perguntas.retomar, daemon=True).start()
        servir(servidores, acordar, pai, marcado)
    finally:
        encerrar(pasta, criados, executor, perguntas, codigo)


if __name__ == '__main__':
    main(sys.argv[1:])
