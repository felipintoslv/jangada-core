"""Retenção dos dados de sessões encerradas: lista e, confirmado, apaga.

Entram só os dados que o encerramento deixa para trás e que não têm uso depois
dele ou já estão copiados em revisoes/arquivo. A prova de encerramento vem de
registros que o agente isolado não alcança: o arquivo da sessão em
revisoes/arquivo, a data `fim` da linha dela em consumo-tarefas.jsonl e a
ausência da cópia revisoes/SESSAO.json. Nada é seguido por link, nada fora de
JANGADA_ESTADO é aberto para escrita e nenhuma remoção atravessa montagem.

Uso: retencao.py ESTADO PROVEDORES [--dias N] [--aprovadas] [--aplicar] -- COMANDO_TMUX...
"""

from datetime import datetime, timedelta
import base64
import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True

from pasta_sessao import HISTORICOS, abrir_liberada, pastas
from sessoes import nome_valido

MARCA = '/tmp/.jangada-sem-autoridade'
LIMITE = 64 * 1024 * 1024
DIAS = 30
DIAS_MAX = 36500
CONFIRMACAO = 'apagar'
PREFIXO_REVISOR = 'revisao-codex-'
DUVIDA = 'codex de dono em dúvida'
SUFIXOS = ('.md', '.md.log', '.md.tmp', '.md.cobertura', '.md.incompleto',
           '.contexto.json', '.contexto.json.tmp', '.verificacoes.tsv')
SUFIXO = '(?:' + '|'.join(re.escape(s) for s in SUFIXOS) + ')'
RODADA = re.compile(r'validacao-(.+)-r[0-9]{1,9}' + SUFIXO)
FIM_LOG = re.compile(r'fim-(.+)\.log')
# Pasta de registros que o encerramento tirou de sessoes/: SESSAO.DATA-HORA-PID.
ENCERRADA = re.compile(r'(.+)\.[0-9]{8}-[0-9]{6}-[0-9]+')
ARQUIVO = re.compile(r'[0-9a-f]{64}\.json')
# Respostas do tmux 3.x sem servidor no socket: connect() com ECONNREFUSED (socket
# sem ouvinte ou que não é socket) ou ENOENT (socket ausente). Outro erro, como
# permissão negada ou servidor que caiu no meio da consulta, não prova nada.
SEM_SERVIDOR = re.compile(r'(?:no server running on [^\n]+'
                          r'|error connecting to [^\n]+ \(No such file or directory\))\n?')
PROVEDOR = re.compile(r'claude|agy-[A-Za-z0-9_-]+')
# O agente parado e o próprio encerramento ainda gravam depois da data `fim`
# do consumo; alteração além desta folga indica uso da pasta depois do fim.
FOLGA = 3600
ESPERA_TRAVA = 5
PROFUNDIDADE = 256
PASTA = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
CITACAO = re.compile(re.escape(PREFIXO_REVISOR.encode()))
ESCAPE = re.compile(rb'\\u([0-9a-fA-F]{4})|\\(.)', re.S)
ESCAPES = {b'b': b'\b', b'f': b'\f', b'n': b'\n', b'r': b'\r', b't': b'\t'}
SINAIS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

MOTIVOS = (('sem_prova', 'sem prova de encerramento'),
           ('aberta', 'sessão viva ou aberta'),
           ('recente', 'encerrada há menos de {dias}'),
           ('alterada', 'alterada depois do encerramento'),
           ('incerta', 'outro dado da sessão não pôde ser medido'),
           ('fora_da_lista', 'provedor fora do catálogo de contas'))


class Recusa(Exception):
    """Entrada que não pode ser medida nem apagada com segurança."""


class Ausente(Exception):
    """O alvo já não existia antes de qualquer exclusão: nada a registrar."""


class Interrompida(BaseException):
    """Sinal de interrupção entregue entre dois grupos."""

    def __init__(self, numero):
        super().__init__(signal.Signals(numero).name)


def interromper(numero, _quadro):
    raise Interrompida(numero)


class RegistroDanificado(Recusa):
    """limpezas.jsonl que não termina em linhas JSON completas: só o dono conserta."""

    def __init__(self, motivo):
        super().__init__(f'limpezas.jsonl danificado ({motivo}); '
                         'conserte o arquivo à mão antes de aplicar a limpeza')


def isolado(mountinfo='/proc/self/mountinfo'):
    if os.environ.get('JANGADA_ISOLADO'):
        return True
    try:
        with open(mountinfo, encoding='utf-8', errors='surrogateescape') as arquivo:
            return any(linha.split()[4] == MARCA for linha in arquivo)
    except (OSError, IndexError):
        return True


def revisao_codex(documento, sessao):
    """O arquivo da sessão traz o contexto de uma rodada feita fora do isolamento,
    gravado pelo controlador, com o Codex como revisor pedido ou executado."""
    documentos = documento.get('documentos')
    if not isinstance(documentos, dict):
        return False
    padrao = re.compile(r'revisoes/validacao-' + re.escape(sessao) + r'-r[0-9]+\.contexto\.json')
    for chave, item in documentos.items():
        if not (padrao.fullmatch(chave) and isinstance(item, dict) and item.get('confianca') == 'controlador'):
            continue
        try:
            conteudo = base64.b64decode(item['conteudo_base64'], validate=True)
            contexto = json.loads(conteudo)
        except (KeyError, TypeError, ValueError, RecursionError):
            continue
        if (hashlib.sha256(conteudo).hexdigest() == item.get('sha256') and isinstance(contexto, dict)
                and contexto.get('sessao') == sessao and contexto.get('protegido') is True
                and 'codex' in (contexto.get('revisor_solicitado'), contexto.get('revisor_executado'))):
            return True
    return False


def montagens():
    """Pontos de montagem do processo, decodificados do mountinfo."""
    pontos = []
    with open('/proc/self/mountinfo', encoding='utf-8', errors='surrogateescape') as arquivo:
        for linha in arquivo:
            ponto = linha.split(' ')[4]
            pontos.append(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), ponto))
    return pontos


def cruza_montagem(caminho, pontos):
    return any(p == caminho or p.startswith(caminho + '/') for p in pontos)


def real(fd):
    return os.readlink(f'/proc/self/fd/{fd}')


def abrir_pasta(base, partes):
    """Abre cada componente sem seguir link. None quando a pasta não existe."""
    atual = os.dup(base)
    try:
        for parte in partes:
            try:
                proximo = os.open(parte, PASTA, dir_fd=atual)
            except FileNotFoundError:
                return None
            os.close(atual)
            atual = proximo
        resultado, atual = atual, None
        return resultado
    finally:
        if atual is not None:
            os.close(atual)


def ler(fd, nome):
    arquivo_fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(arquivo_fd, 'rb') as arquivo:
        info = os.fstat(arquivo.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMITE:
            raise ValueError(f'{nome} deve ser arquivo regular, sem ligações, de até 64 MiB')
        bruto = arquivo.read(LIMITE + 1)
    if len(bruto) > LIMITE:
        raise ValueError(f'{nome} excedeu 64 MiB')
    return bruto


def ler_aprovadas(config):
    """A lista é autoridade do dono: abre sem seguir link e recusa tudo na dúvida."""
    nome = 'limpeza-aprovada.txt'
    try:
        pasta = os.open(config, PASTA)
        try:
            fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=pasta)
        finally:
            os.close(pasta)
        with os.fdopen(fd, 'rb') as arquivo:
            info = os.fstat(arquivo.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.getuid() or info.st_mode & 0o022 or info.st_size > 1024 * 1024):
                raise ValueError('exige arquivo regular, sem ligações, do usuário, '
                                 'sem escrita de grupo ou outros e de até 1 MiB')
            bruto = arquivo.read(1024 * 1024 + 1)
            if len(bruto) > 1024 * 1024:
                raise ValueError('excedeu 1 MiB')
        nomes = set()
        for numero, linha in enumerate(bruto.split(b'\n'), 1):
            if not linha or linha.startswith(b'#'):
                continue
            if not re.fullmatch(rb'[A-Za-z0-9_.-]+', linha) or linha in (b'.', b'..'):
                raise ValueError(f'linha {numero} inválida')
            nomes.add(linha.decode('ascii'))
        return nomes
    except (OSError, ValueError) as erro:
        raise Recusa(f'{nome}: {erro}') from erro


def ler_registro(fd, nome):
    """Conteúdo; None se o arquivo não existe; o erro se não se lê."""
    try:
        return ler(fd, nome)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as erro:
        return erro


def sem_escapes(bruto):
    """Desfaz os escapes de JSON, também em linha inválida, para a busca do nome."""
    if b'\\' not in bruto:
        return bruto
    return ESCAPE.sub(lambda m: (chr(int(m[1], 16)).encode('utf-8', 'surrogatepass') if m[1]
                                 else ESCAPES.get(m[2], m[2])), bruto)


def citacoes(texto):
    """Trecho que começa em cada ocorrência do prefixo do revisor."""
    return {texto[m.start():m.start() + 255] for m in CITACAO.finditer(texto)}


def data(texto):
    if not isinstance(texto, str) or len(texto) > 64:
        return None
    try:
        valor = datetime.fromisoformat(texto)
    except ValueError:
        return None
    return valor if valor.tzinfo is not None else None


def tamanho(n):
    for unidade, fator in (('GB', 1024 ** 3), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= fator:
            return f'{n / fator:.1f} {unidade}'.replace('.', ',')
    return f'{n} B'


def plural(n, um, varios):
    return f'{n} {um if n == 1 else varios}'


class Estado:
    """Provas e áreas de dados de uma pasta de estado do jangada."""

    def __init__(self, raiz, provedores, dias, tmux, config=None):
        self.config = config
        self.aprovadas = ler_aprovadas(config) if config is not None else set()
        self.raiz = os.path.realpath(raiz)
        self.fd = os.open(self.raiz, os.O_RDONLY | os.O_DIRECTORY)
        self.provedores = provedores
        self.dias = dias
        self.tmux = tmux
        self.agora = datetime.now().astimezone()
        self.limite = self.agora - timedelta(days=dias)
        self.avisos = []
        try:
            self.atualizar()
        except BaseException:
            os.close(self.fd)
            raise

    def fechar(self):
        os.close(self.fd)

    def atualizar(self):
        """Lê de novo todas as provas. Impedimento recusa a aplicação inteira."""
        self.impedimentos, self.arquivo_ilegivel, self.revisadas_codex = set(), False, set()
        self.vistos, self.no_consumo = set(), set()
        self.vivas = self.sessoes_vivas()
        self.pastas_sessao = self.ler_pastas_sessao()
        self.arquivados = self.ler_arquivos()
        brutos = self.ler_registros()
        self.fins = self.ler_consumo(brutos.get('consumo-tarefas.jsonl'))
        self.citados = self.citados_nos_registros(brutos)
        if self.citados is not None:
            citados_sessoes = self.citados_nos_historicos_sessoes()
            if citados_sessoes is None:
                self.citados = None
            else:
                self.citados |= citados_sessoes
        # A aprovação exige fontes íntegras; o caminho legado preserva suas decisões.
        if self.config is not None:
            self.aprovadas = ler_aprovadas(self.config)
            if self.arquivo_ilegivel:
                self.impedimentos.add('arquivo de revisoes/arquivo ilegível ou adulterado')
            for nome, bruto in brutos.items():
                if isinstance(bruto, Exception):
                    self.impedimentos.add(f'{nome} ilegível')
            self.conferir_registro()

    def conferir_registro(self):
        """O limpezas.jsonl, se existe, tem de estar íntegro; senão é impedimento."""
        try:
            fd = os.open('limpezas.jsonl', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        except FileNotFoundError:
            return
        except OSError as erro:
            problema = RegistroDanificado(f'não abre: {erro}')
        else:
            try:
                registro_integro(fd)
                return
            except RegistroDanificado as erro:
                problema = erro
            finally:
                os.close(fd)
        self.avisar(str(problema))
        self.impedimentos.add(str(problema))

    def avisar(self, texto):
        if texto not in self.avisos:
            self.avisos.append(texto)

    def sessoes_vivas(self):
        """Sessões do tmux. Só a falta comprovada de servidor vale como nenhuma sessão."""
        if not self.tmux:
            raise Recusa('falta o comando do tmux')
        try:
            feito = subprocess.run([*self.tmux, 'list-sessions', '-F', '#S'], capture_output=True,
                                   stdin=subprocess.DEVNULL, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError) as erro:
            raise Recusa(f'não foi possível listar as sessões do tmux: {erro}') from erro
        if feito.returncode == 0:
            return set(feito.stdout.decode('utf-8', 'replace').splitlines())
        mensagem = feito.stderr.decode('utf-8', 'replace')
        if feito.returncode == 1 and not feito.stdout and SEM_SERVIDOR.fullmatch(mensagem):
            return set()
        raise Recusa(f'não foi possível listar as sessões do tmux (código {feito.returncode}): '
                     f'{mensagem.strip()[:200]}')

    def ler_pastas_sessao(self):
        """Nomes em sessoes/, com ou sem registro; None quando ela não se lê."""
        try:
            return {nome for nome, _ in pastas(self.fd)}
        except OSError:
            self.avisar('sessoes/ é link ou não se lê; toda sessão conta como aberta')
            return None

    def ler_arquivos(self):
        """Sessão -> nomes dos arquivos íntegros e sem pendência em revisoes/arquivo."""
        arquivados = {}
        fd = abrir_pasta(self.fd, ('revisoes', 'arquivo'))
        if fd is None:
            return arquivados
        try:
            with os.scandir(fd) as entradas:
                nomes = [e.name for e in entradas if ARQUIVO.fullmatch(e.name)]
            for nome in nomes:
                sessao = self.conferir_arquivo(fd, nome)
                if sessao:
                    arquivados.setdefault(sessao, []).append(nome)
        finally:
            os.close(fd)
        return arquivados

    def conferir_arquivo(self, fd, nome):
        try:
            conteudo = ler(fd, nome)
            if hashlib.sha256(conteudo).hexdigest() != nome[:-5]:
                raise ValueError('conteúdo não confere com o nome')
            documento = json.loads(conteudo)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError):
            self.avisar('arquivo de revisoes/arquivo ilegível ou adulterado não conta como prova')
            self.arquivo_ilegivel = True
            return None
        sessao = documento.get('sessao') if isinstance(documento, dict) else None
        if isinstance(sessao, str):
            self.vistos.add(sessao)
        if not isinstance(documento, dict) or documento.get('versao') != 1:
            return None
        if not isinstance(sessao, str) or not nome_valido(sessao) or documento.get('pendencias', []) != []:
            return None
        if revisao_codex(documento, sessao):
            self.revisadas_codex.add(sessao)
        return sessao

    def ler_registros(self):
        """Nome -> conteúdo, ou erro de leitura, de cada .jsonl da raiz e do
        revisoes/validar.jsonl. Cada um é lido uma vez por atualização."""
        brutos = {}
        nomes = self.nomes(())
        if nomes is None:
            brutos['.'] = OSError('raiz do estado não se lista')
            nomes = ()
        for nome in sorted({n for n in nomes if n.endswith('.jsonl')} | {'consumo-tarefas.jsonl'}):
            brutos[nome] = ler_registro(self.fd, nome)
        try:
            fd = abrir_pasta(self.fd, ('revisoes',))
        except OSError as erro:
            fd, brutos['revisoes/validar.jsonl'] = None, erro
        if fd is not None:
            try:
                brutos['revisoes/validar.jsonl'] = ler_registro(fd, 'validar.jsonl')
            finally:
                os.close(fd)
        return {nome: bruto for nome, bruto in brutos.items() if bruto is not None}

    @staticmethod
    def citados_nos_registros(brutos):
        """Trechos que começam com o prefixo do revisor em qualquer linha, válida
        ou não; None quando algum registro não se lê. No limpezas.jsonl só conta o
        campo `sessao`: o caminho de uma pasta já atribuída a X não é rastro."""
        citados = set()
        for nome, bruto in brutos.items():
            if isinstance(bruto, Exception):
                return None
            textos = [bruto]
            if nome == 'limpezas.jsonl':
                textos = []
                for linha in bruto.split(b'\n'):
                    try:
                        registro = json.loads(linha.decode('utf-8')) if linha.strip() else {}
                    except (ValueError, RecursionError):
                        registro = None
                    if not isinstance(registro, dict):
                        textos.append(linha)
                    elif isinstance(registro.get('sessao'), str):
                        textos.append(registro['sessao'].encode('utf-8', 'surrogatepass'))
            for texto in textos:
                citados |= citacoes(texto) | citacoes(sem_escapes(texto))
        return citados

    def citados_nos_historicos_sessoes(self):
        """Trechos com o prefixo do revisor nos históricos de sessoes/ e encerradas/.

        Na dúvida (pasta ou arquivo ilegível, link, outra ligação ou acima do
        limite), devolve None para preservar a pasta do revisor Codex.
        """
        citados = set()
        for area in ('sessoes', 'encerradas'):
            try:
                fd_area = abrir_pasta(self.fd, (area,))
            except OSError:
                return None
            if fd_area is None:
                continue
            try:
                try:
                    with os.scandir(fd_area) as entradas:
                        nomes = sorted(e.name for e in entradas)
                except OSError:
                    return None
                for nome_pasta in nomes:
                    try:
                        fd_pasta = abrir_pasta(fd_area, (nome_pasta,))
                    except OSError:
                        return None
                    if fd_pasta is None:
                        continue
                    try:
                        for nome_hist in HISTORICOS:
                            bruto = ler_registro(fd_pasta, nome_hist)
                            if bruto is None:
                                continue
                            if isinstance(bruto, Exception):
                                return None
                            citados |= citacoes(bruto) | citacoes(sem_escapes(bruto))
                    finally:
                        os.close(fd_pasta)
            finally:
                os.close(fd_area)
        return citados

    def ler_consumo(self, bruto):
        """Sessão -> data `fim` mais recente do consumo-tarefas.jsonl.

        Uma linha não vazia que não seja registro válido pode esconder um `fim`
        mais novo de qualquer sessão: nenhuma sessão tem prova e nada é apagado."""
        fins, invalida = {}, None
        if bruto is None:
            return fins
        if isinstance(bruto, Exception):
            return self.consumo_invalido('ilegível')
        for numero, linha in enumerate(bruto.split(b'\n'), 1):
            if not linha.strip():
                continue
            try:
                registro = json.loads(linha.decode('utf-8'))
            except (ValueError, RecursionError):
                invalida = invalida or f'linha {numero} inválida'
                continue
            sessao = registro.get('sessao') if isinstance(registro, dict) else None
            fim = data(registro.get('fim')) if isinstance(registro, dict) else None
            if isinstance(sessao, str):
                self.no_consumo.add(sessao)
            if not isinstance(sessao, str) or not nome_valido(sessao) or fim is None:
                invalida = invalida or f'linha {numero} sem sessão ou fim válidos'
            elif sessao not in fins or fim > fins[sessao]:
                fins[sessao] = fim
        return self.consumo_invalido(invalida) if invalida else fins

    def consumo_invalido(self, motivo):
        texto = f'consumo-tarefas.jsonl {motivo}; nenhuma sessão tem prova de encerramento'
        self.avisar(texto)
        self.impedimentos.add(texto)
        return {}

    def existe(self, partes, nome):
        """Presença sem seguir link. Na dúvida, diz que existe."""
        try:
            fd = abrir_pasta(self.fd, partes)
        except OSError:
            return True
        if fd is None:
            return False
        try:
            os.stat(nome, dir_fd=fd, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return True
        finally:
            os.close(fd)

    def situacao(self, sessao):
        """(motivo, fim): motivo 'elegivel', 'aberta', 'sem_prova' ou 'recente'."""
        if sessao in self.vivas:
            return 'aberta', None
        if self.pastas_sessao is None or sessao in self.pastas_sessao:
            return 'aberta', None
        if self.existe(('agentes',), sessao + '.json') or self.existe(('revisoes',), sessao + '.json'):
            return 'aberta', None
        fim = self.fins.get(sessao)
        if sessao not in self.arquivados or fim is None:
            return 'sem_prova', None
        if fim > self.limite:
            return 'recente', fim
        return 'elegivel', fim

    def conhecida(self, sessao):
        """Nome com rastro de sessão. Com arquivo ilegível, todo nome conta como rastro."""
        return (self.arquivo_ilegivel or sessao in self.arquivados or sessao in self.vistos
                or sessao in self.fins or sessao in self.no_consumo or self.situacao(sessao)[0] == 'aberta')

    def rastro(self, sessao):
        """Qualquer evidência do nome no estado, só para decidir o dono da pasta do
        revisor: arquivo com ou sem pendência, linha do consumo, cópia de estado,
        tmux, rodada, registro do fim, início, mensagens, dado de provedor ou o nome em qualquer
        linha de registro .jsonl. Na dúvida, há rastro."""
        if self.conhecida(sessao):
            return True
        alvo = sessao.encode('utf-8', 'surrogatepass')
        if self.citados is None or any(c.startswith(alvo) for c in self.citados):
            return True
        rodada = re.compile('validacao-' + re.escape(sessao) + r'-r[0-9]+(?:\..*)?', re.S)
        for partes in (('agentes',), ('revisoes',)):
            nomes = self.nomes(partes)
            if nomes is None or any(rodada.fullmatch(n) for n in nomes):
                return True
        if (self.existe(('agentes',), f'fim-{sessao}.log') or self.existe(('revisoes', 'inicios'), sessao)
                or self.existe(('revisoes', 'mensagens'), f'{sessao}.jsonl')):
            return True
        encerradas = self.nomes(('encerradas',))
        if encerradas is None or any(self.dono_encerrada(n) == [(sessao, None)] for n in encerradas):
            return True
        provedores = self.nomes(('provedores',))
        return provedores is None or any(self.existe(('provedores', p), sessao) for p in provedores)

    def nomes(self, partes):
        """Nomes da pasta; vazio se ela não existe, None se não se lê."""
        try:
            fd = abrir_pasta(self.fd, partes)
        except OSError:
            return None
        if fd is None:
            return set()
        try:
            with os.scandir(fd) as entradas:
                return {e.name for e in entradas}
        except OSError:
            return None
        finally:
            os.close(fd)

    def decidir(self, donos):
        """Todos os donos elegíveis, salvo nome sem rastro de sessão.

        Devolve (motivo, sessão, tipo, fim, nomes das sessões elegíveis). Quando
        nada é elegível, a sessão e o tipo são os do dono que mantém a entrada;
        sem rastro de nenhum, os do último dono, o mais específico."""
        if any(tipo == DUVIDA for _, tipo in donos):
            return 'sem_prova', donos[0][0], DUVIDA, None, ()
        elegiveis, motivos = [], {}
        for sessao, tipo in donos:
            motivo, fim = self.situacao(sessao)
            if motivo == 'elegivel':
                elegiveis.append((sessao, tipo, fim))
            elif motivo != 'sem_prova' or self.conhecida(sessao):
                motivos.setdefault(motivo, (sessao, tipo))
        for motivo in ('aberta', 'recente', 'sem_prova'):
            if motivo in motivos:
                return (motivo, *motivos[motivo], None, ())
        if not elegiveis:
            return 'sem_prova', donos[-1][0], donos[-1][1], None, ()
        sessao, tipo, _ = elegiveis[0]
        return 'elegivel', sessao, tipo, max(f for _, _, f in elegiveis), tuple(s for s, _, _ in elegiveis)

    def areas(self):
        """(partes da pasta, tipo, espera pasta, dono do nome, pode apagar) de cada área com dados.

        Toda pasta de provedor presente entra na conferência; só as da lista são apagadas."""
        proprio = lambda nome: [(nome, None)]
        provedores = sorted(set(self.provedores) | self.provedores_presentes())
        return ([(('codex',), None, True, self.donos_codex, True)]
                + [(('provedores', p), 'provedor ' + p, True, proprio, p in self.provedores) for p in provedores]
                + [(('revisoes', 'inicios'), 'inicios', True, proprio, True),
                   (('agentes',), 'rodadas em agentes', False, self.dono_rodada, True),
                   (('revisoes',), 'rodadas em revisoes', False, self.dono_rodada, True),
                   (('revisoes', 'mensagens'), 'mensagens', False, self.dono_mensagens, True),
                   (('agentes',), 'registro do fim', False, self.dono_fim, True),
                   (('encerradas',), 'registros da sessão', True, self.dono_encerrada, True)])

    def provedores_presentes(self):
        fd = abrir_pasta(self.fd, ('provedores',))
        if fd is None:
            return set()
        try:
            with os.scandir(fd) as entradas:
                return {e.name for e in entradas if PROVEDOR.fullmatch(e.name)}
        finally:
            os.close(fd)

    def donos_codex(self, nome):
        """A pasta só é do revisor de X com prova protegida da revisão do Codex
        de X e sem rastro da sessão de nome inteiro; com os dois, fica em dúvida."""
        revisada = nome[len(PREFIXO_REVISOR):]
        if not (nome.startswith(PREFIXO_REVISOR) and nome_valido(revisada)) or revisada not in self.revisadas_codex:
            return [(nome, 'codex')]
        if self.rastro(nome):
            return [(revisada, DUVIDA), (nome, DUVIDA)]
        return [(revisada, 'codex do revisor')]

    @staticmethod
    def dono_rodada(nome):
        achado = RODADA.fullmatch(nome)
        if not achado:
            return []
        sessao = achado[1]
        # O nome exato da sessão, nunca prefixo: tarefa não leva os de tarefa-2.
        if not nome_valido(sessao) or not re.fullmatch(
                'validacao-' + re.escape(sessao) + r'-r[0-9]{1,9}' + SUFIXO, nome):
            return []
        return [(sessao, None)]

    @staticmethod
    def dono_fim(nome):
        achado = FIM_LOG.fullmatch(nome)
        return [(achado[1], None)] if achado and nome_valido(achado[1]) else []

    @staticmethod
    def dono_mensagens(nome):
        sessao = nome.removesuffix('.jsonl')
        return [(sessao, None)] if sessao != nome and nome_valido(sessao) else []

    @staticmethod
    def dono_encerrada(nome):
        achado = ENCERRADA.fullmatch(nome)
        return [(achado[1], None)] if achado and nome_valido(achado[1]) else []

    def unidades(self, sessoes=None):
        """Cada entrada das áreas, medida e decidida; com sessoes, só as que citam alguma delas."""
        pontos = montagens()
        for partes, tipo, espera_pasta, dono, apaga in self.areas():
            try:
                fd, base = self.abrir_area(partes, pontos)
            except (Recusa, OSError):
                texto = '/'.join(partes) + '/ é link, montagem, não abre ou está fora do caminho esperado'
                self.avisar(texto + '; nada é apagado enquanto isso')
                self.impedimentos.add(texto)
                continue
            if fd is None:
                continue
            try:
                with os.scandir(fd) as entradas:
                    nomes = sorted(e.name for e in entradas)
                for nome in nomes:
                    if not nome_valido(nome):
                        if espera_pasta and sessoes is None:
                            yield dict(motivo='recusada', partes=partes, nome=nome, donos=())
                        continue
                    donos = dono(nome)
                    if not donos or (sessoes is not None and not {s for s, _ in donos} & sessoes):
                        continue
                    yield self.unidade(fd, base, partes, nome, tipo, espera_pasta, donos, pontos, apaga)
            finally:
                os.close(fd)

    def abrir_area(self, partes, pontos):
        """(fd, caminho real) da área, ou (None, None) quando ela não existe.

        Nenhum componente abaixo da raiz até a área pode ser ponto de montagem
        nem estar em outro dispositivo: uma pasta de fora montada ali teria o
        mesmo caminho real.
        """
        fd = abrir_pasta(self.fd, partes)
        if fd is None:
            return None, None
        try:
            base = real(fd)
            if base != os.path.join(self.raiz, *partes):
                raise Recusa('área fora do caminho esperado')
            dispositivo = os.fstat(self.fd).st_dev
            for fim in range(1, len(partes) + 1):
                relativo = '/'.join(partes[:fim])
                if (os.path.join(self.raiz, relativo) in pontos
                        or os.stat(relativo, dir_fd=self.fd, follow_symlinks=False).st_dev != dispositivo):
                    raise Recusa(f'{relativo}/ é ponto de montagem ou está em outro dispositivo')
        except BaseException:
            os.close(fd)
            raise
        return fd, base

    def unidade(self, fd, base, partes, nome, tipo, espera_pasta, donos, pontos, apaga):
        # Entrada que não se mede deixa as sessões donas sem a conferência de alteração.
        unidade = dict(partes=partes, nome=nome, donos=tuple(s for s, _ in donos))
        try:
            unidade['bytes'], maior, unidade['parcial'] = medir(fd, base, nome, espera_pasta, pontos, partes == ('encerradas',))
        except FileNotFoundError:
            unidade['motivo'] = 'sumiu'
            return unidade
        except (Recusa, OSError):
            unidade['motivo'] = 'recusada'
            return unidade
        unidade.update(maior=maior, apaga=apaga)
        motivo, sessao, tipo_dono, fim, travas = self.decidir(donos)
        unidade.update(motivo=motivo, sessao=sessao, tipo=tipo or tipo_dono, fim=fim, travas=travas,
                       provedor=partes[1] if partes[0] == 'provedores' else None)
        if motivo == 'elegivel' and maior / 1e9 > fim.timestamp() + FOLGA:
            unidade['motivo'] = 'alterada'
        elif motivo == 'elegivel' and not apaga:
            unidade['motivo'] = 'fora_da_lista'
        return unidade


def medir(fd, base, nome, espera_pasta, pontos, fechadas=False):
    """(bytes ocupados, maior mtime em ns, medida parcial) sem seguir link nem atravessar montagem.

    Com fechadas, a subpasta que não abre por falta de permissão conta só por
    ela mesma, e a medida é parcial: serve para listar, não para apagar."""
    caminho = os.path.join(base, nome)
    info = os.stat(nome, dir_fd=fd, follow_symlinks=False)
    if os.path.realpath(caminho) != caminho or os.path.dirname(caminho) != base:
        raise Recusa('fora da pasta esperada')
    if espera_pasta:
        if not stat.S_ISDIR(info.st_mode):
            raise Recusa('esperada pasta')
        if cruza_montagem(caminho, pontos):
            raise Recusa('ponto de montagem')
        filho = os.open(nome, PASTA, dir_fd=fd)
        try:
            conferir_mesma(filho, info)
            total, maior, parcial = percorrer(filho, info.st_dev, 0, fechadas)
        finally:
            os.close(filho)
        return total + info.st_blocks * 512, max(maior, info.st_mtime_ns), parcial
    if not stat.S_ISREG(info.st_mode):
        raise Recusa('esperado arquivo regular')
    return info.st_blocks * 512, info.st_mtime_ns, False


def conferir_mesma(fd, info):
    aberto = os.fstat(fd)
    if (aberto.st_dev, aberto.st_ino) != (info.st_dev, info.st_ino):
        raise Recusa('entrada trocada durante a leitura')


def percorrer(fd, dispositivo, profundidade, fechadas=False):
    if profundidade > PROFUNDIDADE:
        raise Recusa('profundidade excedida')
    total, maior, parcial = 0, 0, False
    with os.scandir(fd) as entradas:
        for entrada in entradas:
            info = entrada.stat(follow_symlinks=False)
            total += info.st_blocks * 512
            maior = max(maior, info.st_mtime_ns)
            if stat.S_ISDIR(info.st_mode):
                if info.st_dev != dispositivo:
                    raise Recusa('ponto de montagem')
                if fechadas and info.st_mode & 0o500 != 0o500:
                    parcial = True
                    continue
                filho = os.open(entrada.name, PASTA, dir_fd=fd)
                try:
                    conferir_mesma(filho, info)
                    ocupados, mtime, faltou = percorrer(filho, dispositivo, profundidade + 1, fechadas)
                finally:
                    os.close(filho)
                total += ocupados
                maior = max(maior, mtime)
                parcial = parcial or faltou
    return total, maior, parcial


def abrir_fechadas(estado, nome):
    """Devolve ao dono a permissão da árvore encerradas/NOME, pelo descritor de cada pasta.

    A data de modificação não muda. O que não abre fica como está: quem chama
    mede de novo e decide."""
    def descer(fd, dispositivo, profundidade):
        if profundidade > PROFUNDIDADE:
            raise Recusa('profundidade excedida')
        with os.scandir(fd) as entradas:
            pastas = [(e.name, e.stat(follow_symlinks=False)) for e in entradas if e.is_dir(follow_symlinks=False)]
        for filha, info in pastas:
            if info.st_dev != dispositivo:
                raise Recusa('ponto de montagem')
            filho = abrir_liberada(fd, filha)
            try:
                conferir_mesma(filho, info)
                descer(filho, dispositivo, profundidade + 1)
            finally:
                os.close(filho)

    try:
        fd, _ = estado.abrir_area(('encerradas',), montagens())
        if fd is None:
            return
        try:
            pasta = abrir_liberada(fd, nome)
        finally:
            os.close(fd)
        try:
            descer(pasta, os.fstat(pasta).st_dev, 0)
        finally:
            os.close(pasta)
    except (Recusa, OSError):
        pass


def abrir_filha(fd, nome):
    return os.open(nome, PASTA, dir_fd=fd)


def apagar_arvore(fd, dispositivo, profundidade, feitas, abrir=abrir_filha):
    """Descendente que some no meio já foi removido por outro: segue sem erro."""
    if profundidade > PROFUNDIDADE:
        raise Recusa('profundidade excedida')
    filhos = []
    with os.scandir(fd) as entradas:
        for entrada in entradas:
            try:
                filhos.append((entrada.name, entrada.stat(follow_symlinks=False)))
            except FileNotFoundError:
                pass
    for nome, info in filhos:
        try:
            if stat.S_ISDIR(info.st_mode):
                if info.st_dev != dispositivo:
                    raise Recusa('ponto de montagem')
                filho = abrir(fd, nome)
                try:
                    conferir_mesma(filho, info)
                    apagar_arvore(filho, dispositivo, profundidade + 1, feitas, abrir)
                finally:
                    os.close(filho)
                os.rmdir(nome, dir_fd=fd)
            else:
                # Link é apagado como entrada; o destino não é aberto.
                os.unlink(nome, dir_fd=fd)
        except FileNotFoundError:
            continue
        feitas[0] += 1


def apagar(estado, partes, nome, feitas):
    """Apaga uma entrada direta da área, conferida de novo pelo caminho real.

    `feitas[0]` conta as exclusões já feitas. Ausente só sai antes da primeira;
    qualquer outra exceção, com feitas[0] > 0, é remoção parcial."""
    pontos = montagens()
    fd, base = estado.abrir_area(partes, pontos)
    if fd is None:
        raise Ausente(nome)
    try:
        caminho = os.path.join(base, nome)
        if os.path.realpath(caminho) != caminho:
            raise Recusa('fora da pasta esperada')
        try:
            info = os.stat(nome, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            raise Ausente(nome) from None
        if not stat.S_ISDIR(info.st_mode):
            if not stat.S_ISREG(info.st_mode):
                raise Recusa('esperado arquivo regular')
            try:
                os.unlink(nome, dir_fd=fd)
            except FileNotFoundError:
                raise Ausente(nome) from None
            feitas[0] += 1
            return
        if cruza_montagem(caminho, pontos):
            raise Recusa('ponto de montagem')
        # Só em encerradas/ a permissão é devolvida: o agente gravou ali.
        abrir = abrir_liberada if partes == ('encerradas',) else abrir_filha
        try:
            filho = abrir(fd, nome)
        except FileNotFoundError:
            raise Ausente(nome) from None
        try:
            conferir_mesma(filho, info)
            apagar_arvore(filho, info.st_dev, 0, feitas, abrir)
        finally:
            os.close(filho)
        try:
            os.rmdir(nome, dir_fd=fd)
        except FileNotFoundError:
            if not feitas[0]:
                raise Ausente(nome) from None
            return
        feitas[0] += 1
    finally:
        os.close(fd)


def pasta_filha(fd, nome):
    try:
        os.mkdir(nome, 0o700, dir_fd=fd)
    except FileExistsError:
        pass
    return os.open(nome, PASTA, dir_fd=fd)


def esperar_trava(fd, descricao):
    prazo = time.monotonic() + ESPERA_TRAVA
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= prazo:
                raise Recusa(descricao + ' em uso')
            time.sleep(0.1)


def travar_revisao(estado, sessao):
    """revisoes/travas/SESSAO, a mesma do jangada-agente-fim e do jangada-validar."""
    revisoes = abrir_pasta(estado.fd, ('revisoes',))
    if revisoes is None:
        revisoes = pasta_filha(estado.fd, 'revisoes')
    try:
        travas = pasta_filha(revisoes, 'travas')
    finally:
        os.close(revisoes)
    try:
        fd = pasta_filha(travas, sessao)
    finally:
        os.close(travas)
    try:
        esperar_trava(fd, 'revisão da sessão')
    except BaseException:
        os.close(fd)
        raise
    return fd


def travar_provedor(estado, provedor, sessao):
    """provedores/.travas/PROVEDOR/SESSAO, a mesma do jangada-isolar."""
    raiz = abrir_pasta(estado.fd, ('provedores',))
    if raiz is None:
        raise FileNotFoundError('provedores')
    try:
        travas = pasta_filha(raiz, '.travas')
    finally:
        os.close(raiz)
    try:
        pasta = pasta_filha(travas, provedor)
    finally:
        os.close(travas)
    try:
        fd = os.open(sessao, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=pasta)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Recusa('trava do provedor não é arquivo regular')
            esperar_trava(fd, 'dados do provedor')
            # Uma limpeza do isolar pode ter trocado o arquivo durante a espera.
            conferir_mesma(fd, os.stat(sessao, dir_fd=pasta, follow_symlinks=False))
        except BaseException:
            os.close(fd)
            raise
        return fd
    finally:
        os.close(pasta)


def medir_todas(estado, sessoes=None):
    """As unidades das áreas. Dado alterado depois do fim, ou que não se mede, mantém a sessão inteira."""
    unidades = list(estado.unidades(sessoes))
    alteradas = {s for u in unidades if u.get('motivo') == 'alterada' for s in u['travas']}
    incertas = {s for u in unidades if u.get('motivo') == 'recusada' for s in u['donos']}
    for unidade in unidades:
        if unidade.get('motivo') in ('elegivel', 'fora_da_lista'):
            if set(unidade['travas']) & alteradas:
                unidade['motivo'] = 'alterada'
            elif set(unidade['travas']) & incertas:
                unidade['motivo'] = 'incerta'
    if estado.config is not None:
        aprovar_unidades(estado, unidades)
    return unidades


def aprovar_unidades(estado, unidades):
    recentes = {s for u in unidades if u.get('maior', 0) / 1e9 > estado.limite.timestamp()
                for s in u['donos']}
    incertas = {s for u in unidades if u.get('motivo') == 'recusada' for s in u['donos']}
    textos = dict(MOTIVOS, recusada='dado não pôde ser medido',
                  modificada='dado modificado há menos de {dias}', duvida=DUVIDA,
                  impedimento='; '.join(sorted(estado.impedimentos)))
    encontrados = set()
    for u in unidades:
        nomes = set(u['donos']) & estado.aprovadas
        encontrados |= nomes
        if not nomes:
            continue
        motivo = u['motivo']
        if u.get('tipo') == DUVIDA:
            motivo = 'duvida'
        elif motivo == 'sem_prova':
            if u['sessao'] in recentes:
                motivo = 'modificada'
            elif u['sessao'] in incertas:
                motivo = 'incerta'
            elif estado.impedimentos:
                motivo = 'impedimento'
            elif not u['apaga']:
                motivo = 'fora_da_lista'
            elif u['sessao'] in estado.aprovadas and len(u['donos']) == 1:
                u.update(motivo='elegivel', base='aprovacao_do_dono', travas=(u['sessao'],))
                continue
        if motivo != 'elegivel':
            caminho = '/'.join(u['partes'] + (u['nome'],))
            for nome in sorted(nomes):
                estado.avisar(f'aprovada {nome}: {caminho} mantido: '
                              + textos.get(motivo, motivo).format(dias=plural(estado.dias, 'dia', 'dias')))
    for nome in sorted(estado.aprovadas - encontrados):
        estado.avisar(f'aprovada {nome}: nenhum dado corresponde ao nome exato')


def agrupar(unidades):
    grupos = {}
    for unidade in unidades:
        if unidade.get('motivo') != 'elegivel':
            continue
        chave = (unidade['sessao'], unidade['tipo'], unidade['partes'], unidade.get('base'))
        grupo = grupos.setdefault(chave, dict(sessao=unidade['sessao'], tipo=unidade['tipo'],
                                              partes=unidade['partes'], fim=unidade['fim'],
                                              base=unidade.get('base'), unidades=[], bytes=0))
        grupo['unidades'].append(unidade)
        grupo['bytes'] += unidade['bytes']
        if unidade['fim'] is not None:
            grupo['fim'] = max(grupo['fim'], unidade['fim'])
    return sorted(grupos.values(), key=lambda g: (g['sessao'], g['tipo'], g['partes']))


def medida(unidades):
    """Soma para o dono; com subpasta que não abriu, é só o mínimo."""
    texto = tamanho(sum(u['bytes'] for u in unidades))
    return 'pelo menos ' + texto if any(u.get('parcial') for u in unidades) else texto


def marca_parcial(unidades):
    return '  (parcial)' if any(u.get('parcial') for u in unidades) else ''


def listar(estado, unidades, saida):
    todos = agrupar(unidades)
    grupos = [g for g in todos if not g['base']]
    aprovados = [g for g in todos if g['base']]
    escrever = saida.write
    if grupos:
        escrever(f'Dados de sessões encerradas há mais de {plural(estado.dias, "dia", "dias")}, com prova de encerramento:\n')
        largura = max(len(g['sessao']) for g in grupos)
        largura_tipo = max(len(g['tipo']) for g in grupos)
        escrever(f'  {"SESSÃO":<{largura}}  {"TIPO":<{largura_tipo}}  {"TAMANHO":>9}  ENCERRADA EM\n')
        for g in grupos:
            escrever(f'  {g["sessao"]:<{largura}}  {g["tipo"]:<{largura_tipo}}  {tamanho(g["bytes"]):>9}  '
                     f'{g["fim"].strftime("%d/%m/%Y")}{marca_parcial(g["unidades"])}\n')
        sessoes = len({g['sessao'] for g in grupos})
        escrever(f'Total: {plural(len(grupos), "item", "itens")} de {plural(sessoes, "sessão", "sessões")}, '
                 f'{medida([u for g in grupos for u in g["unidades"]])}.\n')
    else:
        escrever(f'Nenhum dado de sessão encerrada há mais de {plural(estado.dias, "dia", "dias")} com prova de encerramento.\n')
    if estado.config is not None:
        escrever('\nAprovadas pelo dono, sem prova de encerramento:\n')
        entradas = [u for g in aprovados for u in g['unidades']]
        if entradas:
            listar_entradas(entradas, escrever)
        escrever(f'Total: {plural(len(aprovados), "item", "itens")} de '
                 f'{plural(len({g["sessao"] for g in aprovados}), "sessão", "sessões")}, '
                 f'{medida(entradas)}.\n')
    escrever('\nMantidos, só para informação:\n')
    for motivo, texto in MOTIVOS:
        lista = [u for u in unidades if u.get('motivo') == motivo]
        if lista or motivo == 'sem_prova':
            escrever(f'  {texto.format(dias=plural(estado.dias, "dia", "dias"))}: {plural(len(lista), "item", "itens")}, '
                     f'{medida(lista)}\n')
            if motivo == 'sem_prova' and lista:
                listar_entradas(lista, escrever)
    recusadas = sum(1 for u in unidades if u.get('motivo') == 'recusada')
    if recusadas:
        escrever(f'  recusados (link, montagem, tipo ou nome fora do padrão): {plural(recusadas, "item", "itens")}\n')
    if any(u.get('parcial') for u in unidades):
        escrever('\n(parcial): há subpasta sem permissão de leitura, fora do tamanho e das datas. Antes de apagar, '
                 'ela é aberta e medida, e o que mudou depois do prazo fica.\n')
    return todos



def listar_entradas(unidades, escrever):
    """Uma linha por entrada, com o caminho relativo à raiz do estado."""
    linhas = sorted((u['sessao'], u['tipo'], '/'.join(u['partes'] + (u['nome'],)), tamanho(u['bytes']), marca_parcial([u]))
                    for u in unidades)
    largura = [max(len(linha[i]) for linha in linhas + [('SESSÃO', 'TIPO', 'CAMINHO')]) for i in range(3)]
    for linha in [('SESSÃO', 'TIPO', 'CAMINHO', 'TAMANHO', '')] + linhas:
        escrever(f'    {linha[0]:<{largura[0]}}  {linha[1]:<{largura[1]}}  {linha[2]:<{largura[2]}}  {linha[3]:>9}{linha[4]}\n')


def abrir_registro(estado):
    fd = os.open('limpezas.jsonl', os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                 0o600, dir_fd=estado.fd)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise Recusa('limpezas.jsonl deve ser arquivo regular sem ligações')
    return fd


def registro_integro(fd):
    """Vazio, ou só linhas com objeto JSON e quebra de linha no fim. Não conserta nada."""
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RegistroDanificado('não é arquivo regular sem ligações')
        blocos, lidos = [], 0
        while lidos <= LIMITE:
            bloco = os.pread(fd, 1 << 20, lidos)
            if not bloco:
                break
            blocos.append(bloco)
            lidos += len(bloco)
    except OSError as erro:
        raise RegistroDanificado(f'leitura falhou: {erro}') from erro
    if lidos > LIMITE:
        raise RegistroDanificado('passa de 64 MiB e não pode ser conferido')
    bruto = b''.join(blocos)
    if bruto and not bruto.endswith(b'\n'):
        raise RegistroDanificado('última linha sem quebra de linha')
    for numero, linha in enumerate(bruto.split(b'\n'), 1):
        if not linha.strip():
            continue
        try:
            objeto = json.loads(linha.decode('utf-8'))
        except (ValueError, RecursionError):
            objeto = None
        if not isinstance(objeto, dict):
            raise RegistroDanificado(f'linha {numero} não é objeto JSON')


def registrar(fd, linha):
    """Grava a linha inteira; quem chama já tem a trava do registro."""
    dados = (json.dumps(linha, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
    while dados:
        escritos = os.write(fd, dados)
        if escritos <= 0:
            raise OSError(f'escrita parou com {len(dados)} bytes da linha por gravar')
        dados = dados[escritos:]


def reconferir(estado, unidade, grupo, travadas):
    """A unidade lida agora pelo mesmo caminho da listagem, para todas as áreas das sessões travadas.

    Medida parcial não autoriza apagar: as subpastas fechadas das sessões são
    abertas, e tudo é medido de novo. Devolve (unidade, None) se continua
    elegível, ou (None, motivo). Impedimento levanta Recusa."""
    for abertas in (False, True):
        estado.atualizar()
        atuais = medir_todas(estado, travadas)
        if estado.impedimentos:
            raise Recusa('; '.join(sorted(estado.impedimentos)))
        atual = next((u for u in atuais if u['partes'] == unidade['partes'] and u['nome'] == unidade['nome']), None)
        if atual is None:
            return None, 'sumiu'
        if atual['motivo'] != 'elegivel':
            # A aprovada volta a "sem prova"; o motivo é o que apareceu nas subpastas.
            recente = any(u.get('maior', 0) / 1e9 > estado.limite.timestamp() for u in atuais)
            return None, 'modificada' if abertas and grupo.get('base') and recente else atual['motivo']
        if atual.get('base') != grupo.get('base'):
            return None, 'aprovação ou prova mudou'
        if atual['sessao'] != grupo['sessao'] or atual['tipo'] != grupo['tipo'] or not set(atual['travas']) <= travadas:
            return None, 'dono'
        parciais = [u for u in atuais if u.get('parcial')]
        if not parciais:
            return atual, None
        if not abertas:
            for parcial in parciais:
                abrir_fechadas(estado, parcial['nome'])
    return None, 'fechada'


def aplicar(estado, grupos, registro, erro=sys.stderr):
    """Apaga cada grupo sob a trava do registro e as da sessão, reconferindo cada entrada logo antes.

    O que foi apagado, inteiro ou em parte, sempre recebe a linha no registro;
    se a gravação falha, o erro sai com a lista e nada mais é apagado."""
    mascara = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    # Sinal ignorado por quem chamou continua ignorado.
    anteriores = {n: signal.getsignal(n) for n in SINAIS if signal.getsignal(n) is not signal.SIG_IGN}
    try:
        for numero in anteriores:
            signal.signal(numero, interromper)
        return aplicar_grupos(estado, grupos, registro, erro, mascara)
    finally:
        # Bloqueado durante a troca: sinal que chegar agora vai ao tratador anterior.
        signal.pthread_sigmask(signal.SIG_BLOCK, SINAIS)
        try:
            for numero, tratador in anteriores.items():
                signal.signal(numero, signal.SIG_DFL if tratador is None else tratador)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mascara)


def aplicar_grupos(estado, grupos, registro, erro, mascara):
    """Os sinais de interrupção ficam bloqueados das travas de cada grupo até a
    linha gravada e as travas soltas; o pendente é entregue entre dois grupos."""
    apagados = falhas = 0
    textos = dict(MOTIVOS, sumiu='não existe mais', recusada='link, montagem, tipo ou nome fora do padrão',
                  dono='donos diferentes dos listados', modificada='dado modificado há menos de {dias}',
                  fechada='subpasta sem permissão que não pôde ser aberta e medida')
    prazo = plural(estado.dias, 'dia', 'dias')
    rotulo = None
    try:
        for grupo in grupos:
            try:
                signal.pthread_sigmask(signal.SIG_BLOCK, SINAIS)
                apagado, falhou, parar = aplicar_grupo(estado, grupo, registro, erro, textos, prazo)
                apagados, falhas, rotulo = apagados + apagado, falhas + falhou, f'{grupo["sessao"]} ({grupo["tipo"]})'
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, mascara)
            if parar:
                break
    except (Interrompida, KeyboardInterrupt) as sinal:
        depois = f' depois de {rotulo}' if rotulo else ''
        erro.write(f'erro: limpeza interrompida ({sinal or "SIGINT"}){depois}; os grupos seguintes ficam mantidos\n')
        falhas += 1
    return apagados, falhas


def aplicar_grupo(estado, grupo, registro, erro, textos, prazo):
    """Devolve (apagados, falhas, parar). Quem chama bloqueia os sinais de interrupção."""
    apagados = falhas = 0
    parar = False
    travas, registro_travado, interrupcao = [], False, None
    rotulo = f'{grupo["sessao"]} ({grupo["tipo"]})'
    removidos, total, resultado = [], 0, 'removido'
    try:
        try:
            # O registro primeiro: sem ele, nada do grupo é apagado.
            esperar_trava(registro, 'limpezas.jsonl')
            registro_travado = True
            registro_integro(registro)
            travadas = {s for u in grupo['unidades'] for s in u['travas']}
            for sessao in sorted(travadas):
                travas.append(travar_revisao(estado, sessao))
                for provedor in sorted({u['provedor'] for u in grupo['unidades'] if u['provedor']}):
                    travas.append(travar_provedor(estado, provedor, sessao))
            for unidade in grupo['unidades']:
                caminho = '/'.join(unidade['partes'] + (unidade['nome'],))
                try:
                    atual, motivo = reconferir(estado, unidade, grupo, travadas)
                except Exception as falha:
                    # Sem a consulta de agora, nenhuma entrada restante do grupo é apagada.
                    erro.write(f'aviso: {caminho} mantido na reconferência, com o resto do grupo: {falha}\n')
                    falhas += 1
                    break
                if atual is None:
                    erro.write(f'aviso: {caminho} mantido na reconferência: '
                               f'{textos.get(motivo, motivo).format(dias=prazo)}\n')
                    continue
                feitas = [0]
                try:
                    apagar(estado, atual['partes'], atual['nome'], feitas)
                except Ausente:
                    continue
                except BaseException as falha:
                    if not feitas[0]:
                        if not isinstance(falha, Exception):
                            raise
                        erro.write(f'aviso: {caminho} mantido: {falha}\n')
                        falhas += 1
                        continue
                    erro.write(f'erro: {caminho} não foi apagado por inteiro: {falha}\n')
                    resultado = 'parcial'
                    falhas += 1
                    removidos.append(caminho)
                    total += atual['bytes']
                    if not isinstance(falha, Exception):
                        raise
                    continue
                removidos.append(caminho)
                total += atual['bytes']
        except Exception as falha:
            if removidos:
                erro.write(f'aviso: {rotulo}: resto do grupo mantido: {falha}\n')
            elif isinstance(falha, RegistroDanificado):
                erro.write(f'erro: {falha}; {rotulo} e os grupos seguintes ficam mantidos\n')
                parar = True
            else:
                erro.write(f'aviso: {rotulo} mantido: {falha}\n')
            falhas += 1
        except BaseException as falha:
            # Como um sinal que chegou logo antes do bloqueio: o já apagado ainda
            # recebe a linha antes de parar.
            interrupcao = falha
        if removidos:
            try:
                linha = {'sessao': grupo['sessao'], 'tipo': grupo['tipo'], 'caminhos': removidos,
                         'bytes': total, 'encerrada': grupo['fim'].isoformat(timespec='seconds') if grupo['fim'] else None,
                         'quando': datetime.now().astimezone().isoformat(timespec='seconds'),
                         'resultado': resultado}
                if grupo.get('base'):
                    linha['base'] = grupo['base']
                registrar(registro, linha)
                apagados += 1
            except Exception as falha:
                erro.write(f'erro: {rotulo}: apagado sem registro completo em limpezas.jsonl ({falha}): '
                           f'{", ".join(removidos)}\n')
                erro.write('erro: registro com falha; os grupos seguintes ficam mantidos\n')
                falhas += 1
                parar = True
    finally:
        for fd in travas:
            os.close(fd)
        if registro_travado:
            fcntl.flock(registro, fcntl.LOCK_UN)
    if interrupcao is not None:
        erro.write(f'erro: limpeza interrompida em {rotulo}; os grupos seguintes ficam mantidos\n')
        falhas += 1
        parar = True
    return apagados, falhas, parar


def opcoes(argumentos):
    if '--' not in argumentos:
        raise ValueError('falta o comando do tmux depois de --')
    corte = argumentos.index('--')
    proprios, tmux = argumentos[:corte], argumentos[corte + 1:]
    if not tmux:
        raise ValueError('falta o comando do tmux depois de --')
    if len(proprios) < 2:
        raise ValueError('informe a pasta de estado e os provedores')
    raiz, provedores, resto = proprios[0], proprios[1].split(), proprios[2:]
    if not os.path.isabs(raiz):
        raise ValueError('a pasta de estado deve ser caminho absoluto')
    if any(not PROVEDOR.fullmatch(p) for p in provedores):
        raise ValueError('provedor fora da lista fixa')
    dias, aplica, aprovadas = DIAS, False, False
    while resto:
        opcao = resto.pop(0)
        if opcao == '--aprovadas':
            aprovadas = True
        elif opcao == '--aplicar':
            aplica = True
        elif opcao == '--dias':
            valor = resto.pop(0) if resto else ''
            if not re.fullmatch(r'[0-9]{1,5}', valor) or not 1 <= int(valor) <= DIAS_MAX:
                raise ValueError(f'--dias aceita inteiro de 1 a {DIAS_MAX}')
            dias = int(valor)
        else:
            raise ValueError('opção desconhecida: ' + opcao)
    return raiz, sorted(set(provedores)), dias, aplica, aprovadas, tmux


def main(argumentos):
    try:
        raiz, provedores, dias, aplica, aprovadas, tmux = opcoes(argumentos)
    except ValueError as erro:
        sys.stderr.write(f'jangada-agentes --limpar-antigos: {erro}\n'
                         'uso: jangada-agentes --limpar-antigos [--dias N] [--aprovadas] [--aplicar]\n')
        return 2
    simular = aplica and os.environ.get('JANGADA_SIMULAR') == '1'
    if aplica and not simular:
        if isolado():
            sys.stderr.write('AUTORIZACAO_RECUSADA: executor isolado não possui autoridade; '
                             '--aplicar exige controlador fora do isolamento\n')
            return 1
        if not os.isatty(0):
            sys.stderr.write('--aplicar exige terminal para a confirmação; nada foi apagado\n')
            return 1
    try:
        config = os.environ.get('JANGADA_CONFIG', os.path.expanduser('~/.config/jangada')) if aprovadas else None
        estado = Estado(raiz, provedores, dias, tmux, config)
    except FileNotFoundError:
        print(f'Nenhum estado em {raiz}; nada a limpar.')
        return 0
    except (Recusa, OSError) as erro:
        sys.stderr.write(f'jangada-agentes --limpar-antigos: {erro}\n')
        return 1
    try:
        unidades = medir_todas(estado)
        estado.conferir_registro()
        grupos = listar(estado, unidades, sys.stdout)
        for aviso in estado.avisos:
            sys.stderr.write(f'aviso: {aviso}\n')
        if aplica and not simular and estado.impedimentos:
            sys.stderr.write('jangada-agentes --limpar-antigos: nada foi apagado: '
                             + '; '.join(sorted(estado.impedimentos)) + '\n')
            return 1
        if not aplica or simular:
            if simular:
                print('JANGADA_SIMULAR=1: --aplicar só lista; nada foi apagado.')
            else:
                opcao = '' if dias == DIAS else f' --dias {dias}'
                if aprovadas:
                    opcao += ' --aprovadas'
                print(f'Nada foi apagado. Para apagar, rode jangada-agentes --limpar-antigos{opcao} --aplicar.')
            return 0
        if not grupos:
            print('Nada a apagar.')
            return 0
        total = medida([u for g in grupos for u in g['unidades']])
        sys.stdout.write(f'\nPara apagar {plural(len(grupos), "item", "itens")} ({total}) '
                         f'sem cópia de segurança, digite {CONFIRMACAO}: ')
        sys.stdout.flush()
        if sys.stdin.readline().strip() != CONFIRMACAO:
            print('Nada foi apagado.')
            return 0
        # Aberto antes da primeira remoção: sem registro, nada é apagado.
        registro = abrir_registro(estado)
        try:
            apagados, falhas = aplicar(estado, grupos, registro, sys.stderr)
        finally:
            os.close(registro)
        print(f'Apagados: {plural(apagados, "item", "itens")}; registro em {raiz}/limpezas.jsonl.')
        return 1 if falhas else 0
    except (Recusa, OSError) as erro:
        sys.stderr.write(f'jangada-agentes --limpar-antigos: {erro}\n')
        return 1
    finally:
        estado.fechar()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
