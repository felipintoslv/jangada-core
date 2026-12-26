"""Consulta de apresentação de sessões, sem escrita nem dependência gráfica."""

from datetime import datetime
import html
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time

LIMITE = 1024 * 1024
TEXTO_MAX = 16000
MARCA_CORTE = '\n[tarefa cortada na consulta]'
NOME = re.compile(r'[A-Za-z0-9_.-]+')
CAMPOS = ('estado', 'dir', 'atualizado', 'ramo', 'tarefa', 'agente',
          'raiz', 'mensagem', 'desde', 'coordenador', 'revisor')
# Controles C0 e C1, que cobrem as sequências ANSI, e marcas de direção.
INSEGURO = re.compile('[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c]')
PERMISSAO_ESPERA = 5


def nome_valido(nome):
    return bool(NOME.fullmatch(nome)) and nome not in ('.', '..') and len(nome) <= 255


def eh_sessao(nome):
    return (nome.endswith('.json') and not nome.startswith(('revisao-', 'delegacao-'))
            and not re.fullmatch(r'validacao-.+-r[0-9]+\.contexto\.json', nome))


def texto_curto(valor, limite):
    return isinstance(valor, str) and len(valor) <= limite and not INSEGURO.search(valor)


def espera(dados):
    """Campos da espera do agy, gravados pelo hook numa pasta que o agente
    alcança: fora do formato, a consulta recusa."""
    campos = {}
    motivo = dados.get('motivo_espera')
    if motivo is not None:
        if not texto_curto(motivo, 100):
            raise ValueError('Motivo de espera inválido.')
        campos['motivo_espera'] = motivo
    pendente = dados.get('ferramenta_pendente')
    if pendente is not None:
        if (not isinstance(pendente, dict) or set(pendente) != {'nome', 'resumo', 'desde', 'fora_da_lista'}
                or not texto_curto(pendente['nome'], 64) or not texto_curto(pendente['resumo'], 200)
                or not texto_curto(pendente['desde'], 64) or type(pendente['fora_da_lista']) is not bool):
            raise ValueError('Ferramenta pendente inválida.')
        desde = datetime.fromisoformat(pendente['desde'])
        if desde.tzinfo is None:
            raise ValueError('Data da ferramenta pendente sem fuso.')
        parada = (datetime.now().astimezone() - desde).total_seconds()
        campos['ferramenta_pendente'] = pendente
        campos['alerta_permissao'] = pendente['fora_da_lista'] and parada > PERMISSAO_ESPERA
    return campos


def conferir_apresentacao(dados):
    """Recusa, na consulta estrita, o registro com campo fora do contrato."""
    tarefa = dados.get('tarefa')
    if isinstance(tarefa, str) and len(tarefa) > TEXTO_MAX:
        # O pedido inteiro fica no registro; só a cópia em memória da consulta é cortada.
        dados['tarefa'] = tarefa[:TEXTO_MAX - len(MARCA_CORTE)] + MARCA_CORTE
    for campo in CAMPOS:
        valor = dados.get(campo)
        if valor is not None and (not isinstance(valor, str) or len(valor) > TEXTO_MAX):
            raise ValueError('Campo de apresentação inválido: ' + campo)
    pid = dados.get('pid')
    if pid is not None and (type(pid) is not int or pid <= 0 or pid > 2147483647):
        raise ValueError('PID inválido.')
    espera(dados)


def registros_proprios(raiz, estrito):
    """{sessão: registro} das entradas de sessoes/, vazio na pasta sem registro.

    Toda entrada conta, mesmo ilegível: ela tira a sessão de agentes/, como em
    pasta_sessao.listar(). A pasta sessoes inválida levanta OSError.
    """
    if raiz is None:
        return {}
    try:
        os.lstat(Path(raiz) / 'sessoes')
    except FileNotFoundError:
        return {}
    # Importado só aqui: o pasta_sessao importa este módulo.
    from pasta_sessao import proprias
    achados = {}
    for sessao in proprias(raiz):
        if estrito and len(achados) >= 4096:
            raise ValueError('Consulta excedeu 4096 registros.')
        if sessao.erro is not None:
            if estrito:
                raise sessao.erro
            sys.stderr.write('Registro inseguro ou ilegível em sessoes/ ignorado na consulta TSV.\n')
        dados = sessao.registro or {}
        if estrito:
            conferir_apresentacao(dados)
        achados[sessao.nome] = dados
    return achados


def registro(pasta_fd, nome, estrito):
    try:
        try:
            fd = os.open(nome + '.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=pasta_fd)
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, 'rb') as arquivo:
            info = os.fstat(arquivo.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > LIMITE:
                raise ValueError('Registro deve ser regular e ter no máximo 1 MiB.')
            bruto = arquivo.read(LIMITE + 1)
        if len(bruto) > LIMITE:
            raise ValueError('Registro excedeu 1 MiB.')
        dados = json.loads(bruto)
        if not isinstance(dados, dict):
            raise ValueError('Registro deve ser objeto JSON.')
        if estrito:
            conferir_apresentacao(dados)
        return dados
    except (OSError, ValueError, RecursionError):
        if estrito:
            raise
        sys.stderr.write('Registro inseguro ou ilegível ignorado na consulta TSV.\n')
        return {}


def texto_legado(valor, padrao=''):
    if valor is None or valor is False:
        valor = padrao
    return valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False, separators=(',', ':'))


def campos_legados(dados):
    ramo = dados.get('ramo')
    tarefa = dados.get('tarefa')
    ramo = '' if ramo is None or ramo is False else ramo
    tarefa = '' if tarefa is None or tarefa is False else tarefa
    if isinstance(ramo, str) and isinstance(tarefa, str):
        s = {campo: texto_legado(dados.get(campo)) for campo in ('dir', 'atualizado')}
        s.update(estado=texto_legado(dados.get('estado'), 'ativo'), ramo=ramo, tarefa=tarefa)
    else:
        s = dict(estado='ativo', dir='', atualizado='', ramo='', tarefa='')
    s['agente'] = texto_legado(dados.get('agente'))
    return s


def vencido(quando, horas):
    if not quando:
        return True
    comando = shutil.which('gdate') or shutil.which('date')
    marca = None
    if comando:
        try:
            resultado = subprocess.run([comando, '-d', quando, '+%s'], capture_output=True,
                                       timeout=2, check=False)
            marca = int(resultado.stdout) if resultado.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if marca is None:
        try:
            marca = int(datetime.fromisoformat(quando).timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    return marca is None or int(time.time()) - marca > horas * 3600


def pid_vivo(pid):
    if pid is None:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False


def pode_ter_modo(revisoes, sessao):
    """A cópia protegida traz modo_unico, ou não se lê e ninguém sabe."""
    from pasta_sessao import ler
    try:
        copia = json.loads(ler(revisoes, sessao + '.json'))
    except FileNotFoundError:
        return False
    except (OSError, ValueError, RecursionError):
        return True
    return not isinstance(copia, dict) or 'modo_unico' in copia


def provedores_unicos(raiz, config, nomes):
    """{sessão: (situação, aviso)} das sessões abertas com um provedor só.

    Decidem a cópia em revisoes/ e o modo em CONFIG, que o agente não grava; o
    registro dele não é olhado. O modos.py só é carregado se alguma sessão
    precisa: as outras têm de aparecer também numa instalação incompleta.
    """
    if raiz is None or not config:
        return {}
    pasta = Path(raiz) / 'revisoes'
    try:
        os.lstat(pasta)
    except FileNotFoundError:
        return {}
    sys.dont_write_bytecode = True
    from pasta_sessao import pasta_leitura
    try:
        with pasta_leitura(pasta) as fd:
            suspeitas = [] if fd is None else [nome for nome in nomes if pode_ter_modo(fd, nome)]
    except OSError:
        suspeitas = nomes
    achadas = {}
    for nome in suspeitas:
        try:
            import modos
            situacao = modos.situacao(config, raiz, nome)
            if situacao:
                achadas[nome] = (situacao, modos.aviso(situacao))
        except ImportError as erro:
            achadas[nome] = (dict(provedor=None, ate=None, vale=None, motivo=str(erro)),
                             'provedor único: situação desconhecida')
    return achadas


def selecionar(pasta, vivas, horas, horas_interrompido, estrito, raiz=None, config=None):
    """Sessões a mostrar. A pasta é agentes/; com a raiz do estado, entram
    também as de sessoes/, que valem sobre as de agentes/. Com a configuração,
    a sessão de um provedor só leva a situação dela."""
    if any(not nome_valido(s) for s in vivas):
        sys.stderr.write('Nome tmux alheio ao contrato de sessões ignorado.\n')
    vivas = [s for s in vivas if nome_valido(s)]
    try:
        proprios = registros_proprios(raiz, estrito)
    except OSError:
        if estrito:
            raise
        # Sem saber o que vale em sessoes/, agentes/ também não é lida.
        sys.stderr.write('Pasta sessoes inacessível ou insegura; consulta TSV só com as sessões vivas.\n')
        proprios, pasta = {}, None
    try:
        pasta_fd = None if pasta is None else os.open(pasta, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        pasta_fd = None
    except OSError:
        if estrito:
            raise
        sys.stderr.write('Pasta de sessões inacessível ou insegura ignorada na consulta TSV.\n')
        pasta_fd = None
    try:
        nomes = []
        if pasta_fd is not None:
            try:
                with os.scandir(pasta_fd) as entradas:
                    for entrada in entradas:
                        if eh_sessao(entrada.name) and entrada.name[:-5] not in proprios:
                            nomes.append(entrada.name[:-5])
                            if estrito and len(nomes) > 4096:
                                raise ValueError('Consulta excedeu 4096 registros.')
            except OSError:
                if estrito:
                    raise
                sys.stderr.write('Varredura da pasta de sessões falhou na consulta TSV.\n')
                nomes = []
                os.close(pasta_fd)
                pasta_fd = None
        nomes = list(dict.fromkeys(vivas + sorted([*nomes, *proprios])))
        if estrito and len(nomes) > 4096:
            raise ValueError('Consulta excedeu 4096 sessões.')
        sessoes = []
        tamanho = 0
        for nome in nomes:
            if not nome_valido(nome):
                if estrito:
                    raise ValueError('Nome de sessão inválido.')
                sys.stderr.write('Nome de sessão inválido ignorado na consulta TSV.\n')
                continue
            if nome in proprios:
                dados = proprios[nome]
            else:
                dados = (registro(pasta_fd, nome, estrito)
                         if pasta_fd is not None and eh_sessao(nome + '.json') else {})
            s = ({campo: dados.get(campo) or '' for campo in CAMPOS}
                 if estrito else campos_legados(dados))
            if not estrito:
                try:
                    for valor in s.values():
                        valor.encode('utf-8')
                except UnicodeError:
                    sys.stderr.write('Texto inválido ignorado na consulta TSV.\n')
                    dados = {}
                    s = campos_legados(dados)
            s['nome'] = nome
            if estrito:
                s['estado'] = s['estado'] or 'ativo'
            estado = s['estado']
            pid = dados.get('pid')
            if pid is False or pid == '':
                pid = None
            if not estrito and pid is not None:
                pid = texto_legado(pid)
            dir_restaurar = s['dir'] if estrito else texto_legado(dados.get('dir'))
            final = estado in ('concluido', 'aguardando')
            if nome not in vivas and not pid_vivo(pid):
                guardado = ((final or estado == 'interrompido') and
                            not vencido(s['atualizado'], horas if final else horas_interrompido))
                if not guardado:
                    restauravel = (pid is None and estado != 'interrompido' and not final
                                   and s['agente'] and s['agente'] != 'par' and dir_restaurar
                                   and Path(dir_restaurar).is_dir())
                    if not restauravel:
                        continue
                    s['estado'] = 'interrompido'
            if estrito:
                s['raiz'] = s['raiz'] or s['dir']
                s['projeto'] = Path(s['raiz']).name or 'Sem projeto'
                s['agente'] = s['agente'] or 'Não informado'
                s['coordenador'] = s['coordenador'] or 'dono'
                s['revisor'] = s['revisor'] or 'Não informado'
                s.update(espera(dados))
                tamanho += len(json.dumps(s, ensure_ascii=False).encode('utf-8'))
                if tamanho > LIMITE:
                    raise ValueError('Resposta excedeu 1 MiB.')
            sessoes.append(s)
        unicos = provedores_unicos(raiz, config, [s['nome'] for s in sessoes])
        for s in sessoes:
            if s['nome'] in unicos:
                s['provedor_unico'] = unicos[s['nome']][0 if estrito else 1]
        return sessoes
    finally:
        if pasta_fd is not None:
            os.close(pasta_fd)


def emitir(sessoes, formato):
    if formato == 'json':
        saida = json.dumps({'versao': 1, 'sessoes': sessoes}, ensure_ascii=False) + '\n'
    else:
        linhas = []
        for s in sessoes:
            tarefa = html.escape(s['tarefa'].split('\n')[0], quote=False)
            if len(tarefa) > 50:
                tarefa = tarefa[:47] + '...'
            campos = [s['estado'], s['nome'], s['dir'], s['atualizado'],
                      html.escape(s['ramo'], quote=False), tarefa]
            if 'provedor_unico' in s:
                campos.append(html.escape(s['provedor_unico'], quote=False))
            linhas.append('\t'.join(re.sub(r'[\t\n\x1f]', ' ', c) for c in campos))
        saida = ''.join(linha + '\n' for linha in linhas)
    if formato == 'json' and len(saida.encode('utf-8')) > LIMITE:
        raise ValueError('Resposta excedeu 1 MiB.')
    sys.stdout.write(saida)


if __name__ == '__main__':
    try:
        bruto = sys.stdin.buffer.read(LIMITE + 1)
        if len(bruto) > LIMITE:
            raise ValueError('Lista de sessões vivas excedeu 1 MiB.')
        formato = sys.argv[4]
        nomes = bruto.decode('utf-8', 'strict' if formato == 'json' else 'replace')
        vivas = list(dict.fromkeys(s for s in nomes.splitlines() if s))
        horas = int(sys.argv[2])
        horas_interrompido = int(sys.argv[3])
        if horas < 0 or horas_interrompido < 0:
            raise ValueError('Retenção inválida.')
        raiz = sys.argv[5] if len(sys.argv) > 5 else None
        config = sys.argv[6] if len(sys.argv) > 6 else None
        emitir(selecionar(sys.argv[1], vivas, horas, horas_interrompido, formato == 'json', raiz, config), formato)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as erro:
        sys.stderr.write('Não foi possível consultar sessões: ' + str(erro) + '\n')
        sys.exit(1)
