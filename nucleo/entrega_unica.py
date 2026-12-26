"""Conferências da entrega por um provedor só, sempre pelos objetos do espelho."""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata

CORE = Path(__file__).resolve().parents[1]
PROIBIDOS = {'agents.md', 'claude.md', 'gemini.md', '.claude', '.codex',
             '.gemini', '.agents', '.jangada'}
SHELL = {'menus/tarefas',
         'waybar',
         'bin', 'testes', 'install', 'migrations',
         'install.sh', 'jangada.sh', 'jangada-shell.sh'}
LIMITE_SAIDA = 64 * 1024
LIMITE_PULADOS = 200
LIMITE_LINHA = 2048
VISIVEIS_CASA = ('.cache', '.local/bin', '.local/lib', '.local/share/claude',
                 '.local/share/mise', '.config/mise', '.config/git', '.gitconfig', 'R')
PROVA_VISIBILIDADE = r'''
import json, os, stat, sys
dados = json.loads(sys.argv[1])
nulo = os.stat('/dev/null').st_rdev
for lugar in dados:
    nome, raiz, execucao = lugar
    pendentes, vistos = [raiz], set()
    try:
        while pendentes:
            caminho = pendentes.pop()
            try:
                info = os.stat(caminho)
            except FileNotFoundError:
                continue
            if stat.S_ISCHR(info.st_mode) and info.st_rdev == nulo:
                continue
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError()
            if execucao and caminho == execucao:
                continue
            chave = (info.st_dev, info.st_ino)
            if chave in vistos:
                continue
            vistos.add(chave)
            with os.scandir(caminho) as entradas:
                for entrada in entradas:
                    filho = os.path.join(caminho, entrada.name)
                    if execucao and not (execucao == filho or execucao.startswith(filho + '/')):
                        raise ValueError()
                    pendentes.append(filho)
    except (OSError, ValueError):
        print(json.dumps({'lugar': nome}))
        sys.exit(1)
print(json.dumps({'ok': True}))
'''


def resultado_vazio(comando):
    if comando == 'arquivos':
        return dict(projeto=None, recusado=True, recusados=[], destaques=[], arquivos=[])
    return dict(codigo=None, prazo_vencido=False, pulados=[], pulados_omitidos=0,
                pulados_cortados=0, sem_suite=False, recusado=True, recusados=[],
                saida='', saida_cortada=False)


def ambiente():
    return {'PATH': '/usr/bin:/bin', 'HOME': os.environ.get('HOME', '/nonexistent'),
            'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_NO_REPLACE_OBJECTS': '1',
            'GIT_GRAFT_FILE': '/dev/null/grafts', 'GIT_TERMINAL_PROMPT': '0'}


def limpo(texto):
    # Escapar, em vez de apagar, preserva a distinção entre nomes na confirmação.
    return ''.join('\\\\' if c == '\\' else
                   (f'\\u{ord(c):04x}' if ord(c) <= 0xffff else f'\\U{ord(c):08x}')
                   if unicodedata.category(c).startswith('C') or unicodedata.category(c) in {'Zl', 'Zp'}
                   or unicodedata.bidirectional(c) in {'R', 'AL', 'AN'} else c
                   for c in texto)


def sanitizar(valor):
    if isinstance(valor, str):
        return limpo(valor)
    if isinstance(valor, list):
        return [sanitizar(v) for v in valor]
    if isinstance(valor, dict):
        return {k: sanitizar(v) for k, v in valor.items()}
    return valor


class Espelho:
    def __init__(self, caminho, base, cabeca):
        self.caminho = Path(caminho).resolve(strict=True)
        self.base, self.cabeca = base, cabeca
        self.limite = None
        for sha in (base, cabeca):
            if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', sha):
                raise ValueError('exige SHA completo')
            if self.git('cat-file', '-t', sha).strip() != b'commit':
                raise ValueError('objeto não é commit')

    def git(self, *args):
        p = subprocess.run(['git', '--no-replace-objects', '-c', 'core.hooksPath=/dev/null',
                            '-c', 'core.fsmonitor=false', '-c', 'core.commitGraph=false',
                            '-c', 'safe.bareRepository=explicit', '--git-dir=' + str(self.caminho),
                            *args], cwd='/', env=ambiente(), stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=self.restante(60))
        if p.returncode:
            raise ValueError('erro de leitura do espelho: ' + p.stderr.decode('utf-8', 'replace'))
        return p.stdout

    def restante(self, teto=3600):
        if self.limite is None:
            return teto
        restante = self.limite - time.monotonic()
        if restante <= 0:
            raise TimeoutError('prazo da conferência vencido')
        return min(teto, restante)

    def arvore(self, sha):
        saida = {}
        for registro in self.git('ls-tree', '-r', '-z', '--full-tree', sha).split(b'\0'):
            if registro:
                meta, nome = registro.split(b'\t', 1)
                modo, tipo, objeto = meta.decode('ascii').split()
                saida[nome.decode('utf-8', 'surrogateescape')] = (modo, tipo, objeto)
        return saida


def motivo_nome(nome, projeto, *, diretorio=False):
    if '\n' in nome or '\r' in nome:
        return 'nome com quebra de linha'
    partes = PurePosixPath(nome).parts
    if any(p.casefold() in PROIBIDOS for p in partes):
        return 'arquivo ou pasta exige dois provedores'
    if projeto == 'core':
        if diretorio and (nome == 'docs' or nome.startswith('docs/')):
            return ''
        if nome != 'README.md' and not (nome.startswith('docs/') and nome.endswith('.md')):
            return 'Core aceita somente README.md e docs/**/*.md'
    if projeto == 'shell' and any(nome == p or nome.startswith(p + '/') for p in SHELL):
        return 'código do Shell exige dois provedores'
    return ''


def destino_seguro(nome, alvo, arvore, espelho, projeto, *, resolvidos=None, conferir_nome=True):
    if alvo.startswith('/') or '\n' in alvo or '\r' in alvo:
        return 'destino absoluto ou com quebra de linha'
    pendente = list(PurePosixPath(posixpath.dirname(nome)).parts) + alvo.split('/')
    partes, vistos = [], set()
    for _ in range(1024):
        if not pendente:
            if resolvidos is not None:
                resolvidos.append('/'.join(partes))
            return ''
        parte = pendente.pop(0)
        if parte in ('', '.'):
            continue
        if parte == '..':
            if not partes:
                return 'destino fora do repositório'
            partes.pop()
            continue
        partes.append(parte)
        atual = '/'.join(partes)
        motivo = motivo_nome(atual, projeto) if conferir_nome else ''
        if motivo:
            return 'destino proibido: ' + motivo
        entrada = arvore.get(atual)
        if entrada and entrada[0] == '120000':
            if resolvidos is not None:
                resolvidos.append(atual)
            if atual in vistos:
                return 'ciclo de links no destino'
            vistos.add(atual)
            texto = espelho.git('cat-file', 'blob', entrada[2]).decode('utf-8', 'surrogateescape')
            if texto.startswith('/') or '\n' in texto or '\r' in texto:
                return 'destino de link absoluto ou com quebra de linha'
            partes.pop()
            pendente = texto.split('/') + pendente
    return 'destino excede limite de links'


def alvo_submodulo(espelho, sha, nome, arvore):
    if '.gitmodules' not in arvore or arvore['.gitmodules'][0] != '100644':
        raise ValueError('submódulo sem .gitmodules regular')
    dados = espelho.git('config', '--null', '--blob=' + sha + ':.gitmodules',
                        '--get-regexp', r'^submodule\..*\.(path|url)$')
    secoes = {}
    for item in dados.split(b'\0'):
        if item:
            chave, valor = item.decode('utf-8', 'surrogateescape').split('\n', 1)
            secao, campo = chave.rsplit('.', 1)
            if campo in secoes.setdefault(secao, {}):
                raise ValueError('submódulo com campo repetido')
            secoes[secao][campo] = valor
    encontrados = [v for v in secoes.values() if v.get('path') == nome]
    if len(encontrados) != 1 or not encontrados[0].get('url'):
        raise ValueError('destino do submódulo indeterminado')
    alvo = encontrados[0]['url']
    if ':' in alvo or alvo.startswith('/'):
        raise ValueError('destino do submódulo fora do repositório')
    return alvo


def sob_protecao(nome, protegidos):
    return any(not p or nome == p or nome.startswith(p + '/') for p in protegidos)


def fechar_protegidos(arvore, espelho, projeto):
    protegidos = {nome for nome in arvore if motivo_nome(nome, projeto)}
    for nome in arvore:
        protegidos.update(str(p) for p in PurePosixPath(nome).parents
                          if str(p) != '.' and motivo_nome(str(p), projeto, diretorio=True))
    links = {n: objeto for n, (modo, _, objeto) in arvore.items() if modo == '120000'}
    expandidos = set()
    # Cada link entra uma vez; o fechamento termina também quando há ciclos.
    while True:
        pendentes = {n for n in links.keys() - expandidos if sob_protecao(n, protegidos)}
        if not pendentes:
            return protegidos
        for nome in sorted(pendentes):
            destinos = []
            alvo = os.fsdecode(espelho.git('cat-file', 'blob', links[nome]))
            motivo = destino_seguro(nome, alvo, arvore, espelho, projeto,
                                    resolvidos=destinos, conferir_nome=False)
            if motivo and motivo != 'ciclo de links no destino':
                raise ValueError(f'link protegido {nome} não pôde ser resolvido: {motivo}')
            protegidos.update(destinos)
            expandidos.add(nome)


def arquivos(espelho):
    antes, depois = espelho.arvore(espelho.base), espelho.arvore(espelho.cabeca)
    sinais = {os.fsdecode(r.split(b'\t', 1)[1]) for r in espelho.git(
        'ls-tree', '-z', '--full-tree', espelho.base, '--', 'bin/jangada-isolar',
        'menus/tarefas', 'jangada-shell.sh', 'bin/jangada-shell-config').split(b'\0') if r}
    projeto = ('core' if 'bin/jangada-isolar' in sinais else 'shell' if sinais else 'comum')
    resultado = resultado_vazio('arquivos')
    resultado['projeto'] = projeto
    for nome in antes.keys() | depois.keys():
        if '\n' in nome or '\r' in nome:
            resultado['recusados'].append(dict(caminho=nome, motivo='nome com quebra de linha'))
    # O formato bruto com NUL inclui modos e os dois nomes de renomeações.
    campos = espelho.git('diff-tree', '--no-commit-id', '-r', '--raw', '-z',
                         '--no-abbrev', '--no-ext-diff', '--no-textconv', '--no-relative',
                         '--ignore-submodules=none', '-M', '-l0',
                         espelho.base, espelho.cabeca, '--').split(b'\0')
    i = 0
    while i < len(campos) - 1:
        meta = campos[i].decode('ascii').split()
        if len(meta) != 5 or not meta[0].startswith(':') or meta[4][0] not in 'ADMRT':
            raise ValueError('formato de diff desconhecido')
        status = meta[4]
        origem = campos[i + 1].decode('utf-8', 'surrogateescape')
        i += 2
        destino = origem
        if status.startswith('R'):
            destino = campos[i].decode('utf-8', 'surrogateescape')
            i += 1
        item = dict(status=status, origem=origem if meta[0][1:] != '000000' else None,
                    destino=destino if meta[1] != '000000' else None,
                    modo_origem=meta[0][1:], modo_destino=meta[1])
        resultado['arquivos'].append(item)
        for nome, arvore, sha in ((item['origem'], antes, espelho.base),
                                 (item['destino'], depois, espelho.cabeca)):
            if nome is None:
                continue
            motivo = motivo_nome(nome, projeto)
            modo, _, objeto = arvore[nome]
            if projeto == 'core' and modo in ('120000', '160000', '100755'):
                motivo = 'Core recusa link, submódulo e executável'
            if modo in ('120000', '160000') and projeto != 'core':
                try:
                    alvo = (espelho.git('cat-file', 'blob', objeto).decode('utf-8', 'surrogateescape')
                            if modo == '120000' else alvo_submodulo(espelho, sha, nome, arvore))
                    # URL relativa de submódulo é conferida a partir da raiz.
                    motivo = motivo or destino_seguro(nome if modo == '120000' else '.',
                                                       alvo, arvore, espelho, projeto)
                    if not motivo:
                        resultado['destaques'].append(dict(caminho=nome, modo=modo, destino=alvo))
                except ValueError as erro:
                    motivo = motivo or str(erro)
            if motivo:
                resultado['recusados'].append(dict(caminho=nome, motivo=motivo))
        if meta[1] == '100755' and meta[0] != ':100755' and projeto != 'core':
            resultado['destaques'].append(dict(caminho=destino, modo='100755', motivo='executável novo'))
    esperados = {n for n in antes.keys() | depois.keys() if antes.get(n) != depois.get(n)}
    listados = {n for item in resultado['arquivos'] for n in (item['origem'], item['destino']) if n}
    if esperados != listados:
        raise ValueError('diff não corresponde à lista completa das árvores')
    for arvore, versao in ((antes, 'base'), (depois, 'cabeça')):
        protegidos = fechar_protegidos(arvore, espelho, projeto)
        for alterado in sorted(listados):
            if sob_protecao(alterado, protegidos):
                resultado['recusados'].append(dict(caminho=alterado,
                    motivo=f'caminho protegido pelo fechamento na {versao}'))
    # Alterar só .gitmodules também troca o destino de gitlinks inalterados.
    if projeto != 'core' and antes.get('.gitmodules') != depois.get('.gitmodules'):
        for arvore, sha in ((antes, espelho.base), (depois, espelho.cabeca)):
            for nome, entrada in arvore.items():
                if entrada[0] != '160000' or nome in listados:
                    continue
                try:
                    alvo = alvo_submodulo(espelho, sha, nome, arvore)
                    motivo = motivo_nome(nome, projeto) or destino_seguro('.', alvo, arvore, espelho, projeto)
                    if not motivo:
                        resultado['destaques'].append(dict(caminho=nome, modo='160000', destino=alvo))
                except ValueError as erro:
                    motivo = str(erro)
                if motivo:
                    resultado['recusados'].append(dict(caminho=nome, motivo=motivo))
    resultado['recusado'] = bool(resultado['recusados'])
    return resultado


def conferir_casa(estado, *, prova=None):
    if not os.environ.get('HOME'):
        raise ValueError('HOME ausente')
    casa = Path(os.environ['HOME']).resolve(strict=True)
    if not casa.is_dir():
        raise ValueError('HOME não é pasta')
    estado = Path(estado).absolute()
    # A tabela concentra origem e regra: confinados à casa ou ocultos do dono.
    caminhos = [
        ('ESTADO', estado, True),
        ('JANGADA_CONFIG', os.environ.get('JANGADA_CONFIG') or
         str(Path(os.environ.get('XDG_CONFIG_HOME', str(casa / '.config'))) / 'jangada'), True),
        ('JANGADA_WORKTREES', os.environ.get('JANGADA_WORKTREES') or
         casa / '.local/share/jangada-worktrees', True),
        ('JANGADA_SESSOES', os.environ.get('JANGADA_SESSOES') or Path(estado) / 'agentes', True),
        ('JANGADA_ASSINATURA_CHAVE', os.environ.get('JANGADA_ASSINATURA_CHAVE') or
         casa / '.ssh/id_ed25519', True),
        ('CODEX_HOME', os.environ.get('CODEX_HOME') or casa / '.codex', True),
        ('CLAUDE_CONFIG_DIR', os.environ.get('CLAUDE_CONFIG_DIR') or casa / '.claude', True),
        ('JANGADA_AGY_SETTINGS', os.environ.get('JANGADA_AGY_SETTINGS') or
         casa / '.gemini/antigravity-cli/settings.json', True),
        ('Core em execução', CORE, False),
    ]
    for relativo in ('.claude', '.claude.json', '.config/claude', '.codex', '.gemini',
                     '.gemini/antigravity-cli', '.gemini/config', '.local/share/claude'):
        p = casa / relativo
        if p.exists() or p.is_symlink():
            caminhos.append((relativo, p, True))
    for variavel in ('JANGADA_ISOLAR_OCULTAR', 'JANGADA_ISOLAR_OCULTAR_EXTRA'):
        for i, caminho in enumerate(os.environ.get(variavel, '').split(':')):
            if caminho:
                caminhos.append((f'{variavel}[{i}]', caminho, False))
    reais = {}
    visiveis = [casa / p for p in VISIVEIS_CASA]
    ocultos = set()
    estado_real = Path(estado).resolve()
    for nome, caminho, confinado in caminhos:
        texto = str(caminho)
        if texto == '~' or texto.startswith('~/'):
            texto = str(casa) + texto[1:]
        original = Path(texto)
        if not original.is_absolute():
            original = casa / original
        try:
            real = original.resolve()
        except RuntimeError as erro:
            raise ValueError(f'{nome} não pode ser resolvido: {original}') from erro
        if confinado and (real == casa or not real.is_relative_to(casa)):
            raise ValueError(f'{nome} fora da pasta pessoal real: {real}')
        reais[nome] = real
        acessos = {real, original}
        esconder = set() if confinado else {real, original}
        for p in visiveis:
            mostrado = p.resolve()
            alias_original = original.is_relative_to(p)
            if alias_original or real.is_relative_to(mostrado) or mostrado.is_relative_to(real):
                if confinado and estado_real.is_relative_to(real):
                    raise ValueError(f'{nome} aparece na casa mínima e contém a pasta da cópia: {real}')
                alias = (original if alias_original else
                         p / real.relative_to(mostrado) if real.is_relative_to(mostrado) else p)
                esconder.update((real, alias))
                acessos.add(alias)
        if any(':' in str(p) for p in esconder):
            raise ValueError(f'{nome} não cabe na lista de ocultos: {original}')
        ocultos.update(map(str, esconder))
        if confinado and prova is not None:
            prova[nome] = sorted(map(str, acessos))
    return casa, reais, ':'.join(sorted(ocultos))


def ler_saida(arquivo):
    tamanho = arquivo.seek(0, os.SEEK_END)
    arquivo.seek(0)
    metade = LIMITE_SAIDA // 2
    inicio = arquivo.read(min(tamanho, LIMITE_SAIDA))
    cortada = tamanho > LIMITE_SAIDA
    if cortada:
        arquivo.seek(-metade, os.SEEK_END)
        texto = inicio[:metade].decode('utf-8', 'replace') + '\n[saída cortada]\n'
        texto += arquivo.read(metade).decode('utf-8', 'replace')
    else:
        texto = inicio.decode('utf-8', 'replace')
    arquivo.seek(0)
    pulados, omitidos, cortados = [], 0, 0
    prefixo = bytearray()
    linha_cortada = False
    achou = False
    cauda = b''

    def fechar():
        nonlocal omitidos, cortados
        if achou:
            if len(pulados) == LIMITE_PULADOS:
                omitidos += 1
            else:
                linha = prefixo.decode('utf-8', 'replace')
                pulados.append(linha + (' [linha cortada]' if linha_cortada else ''))
                cortados += int(linha_cortada)

    while bloco := arquivo.read(8192):
        partes = bloco.split(b'\n')
        for i, parte in enumerate(partes):
            if i:
                fechar()
                prefixo.clear()
                linha_cortada, achou, cauda = False, False, b''
            amostra = cauda + parte
            achou = achou or bool(re.search(rb'pulado|skipped|skip:', amostra, re.I))
            cauda = amostra[-7:]
            disponivel = LIMITE_LINHA - len(prefixo)
            prefixo.extend(parte[:disponivel])
            linha_cortada = linha_cortada or len(parte) > disponivel
    fechar()
    return dict(saida=texto, saida_cortada=cortada, pulados=pulados,
                pulados_omitidos=omitidos, pulados_cortados=cortados)


def suite(espelho, estado, prazo):
    espelho.limite = time.monotonic() + prazo
    try:
        return suite_com_prazo(espelho, estado)
    except (TimeoutError, subprocess.TimeoutExpired):
        return resultado_vazio('suite') | dict(codigo=124, prazo_vencido=True,
                        recusados=[dict(motivo='prazo da conferência vencido')])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as erro:
        return resultado_vazio('suite') | dict(recusados=[dict(motivo=str(erro))])
    finally:
        espelho.limite = None


def executar_isolado(executor, copia, env, comando, saida, espelho):
    espelho.restante()
    processo = subprocess.Popen(['/bin/bash', str(executor / 'bin/jangada-isolar'),
                                  '--', *comando], env=env, cwd=copia, stdin=subprocess.DEVNULL,
                                 stdout=saida, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        return processo.wait(timeout=espelho.restante()), False
    except (TimeoutError, subprocess.TimeoutExpired):
        return 124, True
    finally:
        # A prova e a suíte usam a mesma montagem e encerram também os filhos.
        try:
            os.killpg(processo.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        processo.wait()


def suite_com_prazo(espelho, estado):
    resultado = resultado_vazio('suite')
    arvore = espelho.arvore(espelho.cabeca)
    if 'testes/verificar.sh' not in arvore:
        if 'testes/verificar.sh' in espelho.arvore(espelho.base):
            raise ValueError('testes/verificar.sh da base foi apagado, renomeado ou encoberto por link')
        resultado.update(codigo=0, sem_suite=True, recusado=False)
        return resultado
    if arvore['testes/verificar.sh'][0] not in ('100644', '100755'):
        raise ValueError('testes/verificar.sh precisa ser arquivo regular')
    prova = {}
    casa, reais, ocultos = conferir_casa(estado, prova=prova)
    pasta = subprocess.run(['/usr/bin/python3', '-I', '-B', str(CORE / 'orquestracao/confianca.py'),
                            'pasta-entrega', str(reais['ESTADO']), 'integracoes'],
                           env=ambiente(), cwd='/', stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=espelho.restante(30))
    if pasta.returncode:
        raise ValueError('não foi possível abrir pasta de entregas: ' + pasta.stderr.decode(errors='replace'))

    def interromper(numero, _quadro):
        raise InterruptedError(f'interrompido pelo sinal {numero}')

    anteriores = {s: signal.signal(s, interromper) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        with tempfile.TemporaryDirectory(prefix='suite-', dir=os.fsdecode(pasta.stdout).strip()) as tmp:
            raiz = Path(tmp)
            copia, config, state = (raiz / p for p in ('copia', 'config', 'estado'))
            for p in (copia, config, state):
                p.mkdir(mode=0o700)
            # Só o executor confiável é remontado; a pasta da sessão não aparece.
            executor = config / 'core'
            for relativo in ('bin/jangada-isolar', 'bin/jangada-config',
                             'orquestracao/confianca.py', 'nucleo/pasta_sessao.py'):
                destino = executor / relativo
                destino.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(CORE / relativo, destino)
            env = ambiente()
            env.update(HOME=str(casa), XDG_STATE_HOME=str(state), XDG_CONFIG_HOME=str(config),
                       JANGADA_CORE_PATH=str(executor), JANGADA_ISOLAR_PERFIL='verificacao',
                       JANGADA_ISOLAR_CASA='minima', JANGADA_ISOLAR_AMBIENTE='minimo',
                       JANGADA_ISOLAR_OCULTAR_EXTRA=ocultos,
                       CODEX_HOME=str(reais['CODEX_HOME']),
                       CLAUDE_CONFIG_DIR=str(reais['CLAUDE_CONFIG_DIR']))
            # Materializa blobs sem filtros, hooks ou regras export-ignore do projeto.
            for nome, (modo, tipo, objeto) in arvore.items():
                espelho.restante()
                destino = copia / nome
                if destino.is_absolute() and not destino.is_relative_to(copia):
                    raise ValueError('caminho fora da cópia')
                if any(p in ('.', '..', '.git') for p in PurePosixPath(nome).parts):
                    raise ValueError('caminho inválido na árvore')
                destino.parent.mkdir(parents=True, exist_ok=True)
                if modo == '160000':
                    destino.mkdir(exist_ok=True)
                elif tipo == 'blob' and modo in ('100644', '100755'):
                    destino.write_bytes(espelho.git('cat-file', 'blob', objeto))
                    destino.chmod(0o755 if modo == '100755' else 0o644)
            # Os links vêm depois: nenhum blob é escrito através deles.
            for nome, (modo, _, objeto) in arvore.items():
                if modo == '120000':
                    os.symlink(os.fsdecode(espelho.git('cat-file', 'blob', objeto)), copia / nome)
            # Histórico e índice também vêm do espelho, sem configuração do clone.
            for args in (('init', '-q', '--template='),
                         ('fetch', '-q', '--no-tags', '--no-write-fetch-head',
                          str(espelho.caminho), espelho.base, espelho.cabeca),
                         ('update-ref', '--no-deref', 'HEAD', espelho.cabeca),
                         ('read-tree', espelho.cabeca)):
                git = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null',
                                      '-c', 'core.fsmonitor=false', *args],
                                     env=env, cwd=copia, stdin=subprocess.DEVNULL,
                                     capture_output=True, timeout=espelho.restante())
                if git.returncode:
                    raise ValueError('não foi possível preparar o Git da cópia')
            locais = [(nome, p, str(Path(p) / raiz.relative_to(reais['ESTADO']))
                       if nome == 'ESTADO' else None)
                      for nome, paths in prova.items() for p in paths]
            with tempfile.TemporaryFile() as saida_prova:
                codigo, venceu = executar_isolado(executor, copia, env,
                    ['/usr/bin/python3', '-I', '-c', PROVA_VISIBILIDADE, json.dumps(locais)],
                    saida_prova, espelho)
                saida_prova.seek(0)
                try:
                    confirmado = json.loads(saida_prova.read(4096))
                except (ValueError, UnicodeError):
                    confirmado = {}
            if codigo or confirmado != {'ok': True}:
                nome = confirmado.get('lugar') if isinstance(confirmado, dict) else None
                motivo = (f'prova de visibilidade recusou {nome}' if isinstance(nome, str) and nome in prova else
                          'isolamento da prova de visibilidade não confirmou os caminhos ocultos')
                resultado.update(codigo=codigo or 1, prazo_vencido=venceu)
                resultado['recusados'].append(dict(motivo=motivo))
                return resultado
            with tempfile.TemporaryFile() as saida:
                codigo, venceu = executar_isolado(executor, copia, env,
                    ['/bin/bash', 'testes/verificar.sh'], saida, espelho)
                resultado['prazo_vencido'] = venceu
                resultado.update(ler_saida(saida))
            resultado.update(codigo=codigo, recusado=codigo != 0)
            if codigo:
                resultado['recusados'].append(dict(motivo=f'suíte ou isolamento terminou com código {codigo}'))
        return resultado
    finally:
        for s, anterior in anteriores.items():
            signal.signal(s, anterior)


def main():
    class Parser(argparse.ArgumentParser):
        def error(self, mensagem):
            raise ValueError(mensagem)

    parser = Parser(description=__doc__)
    parser.add_argument('comando', choices=('arquivos', 'suite'))
    parser.add_argument('espelho')
    parser.add_argument('base')
    parser.add_argument('cabeca')
    parser.add_argument('--estado')
    parser.add_argument('--prazo', type=float, default=300)
    comando = 'suite' if sys.argv[1:2] == ['suite'] else 'arquivos'
    try:
        args = parser.parse_args()
        espelho = Espelho(args.espelho, args.base, args.cabeca)
        if args.comando == 'arquivos':
            resultado = arquivos(espelho)
            recusado = bool(resultado['recusados'])
        else:
            if not args.estado or not 0 < args.prazo <= 3600:
                raise ValueError('suite exige --estado e prazo entre 0 e 3600 segundos')
            resultado = suite(espelho, args.estado, args.prazo)
            recusado = resultado['recusado']
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, subprocess.SubprocessError, InterruptedError) as erro:
        resultado = resultado_vazio(comando)
        resultado['recusados'].append(dict(motivo=str(erro)))
        recusado = True
    print(json.dumps(sanitizar(resultado), ensure_ascii=True))
    return int(recusado)


if __name__ == '__main__':
    raise SystemExit(main())
