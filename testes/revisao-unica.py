#!/usr/bin/env python3
"""Testa a revisão da sessão aberta com o projeto num provedor só.

O jangada-validar roda de uma cópia do Core com o isolador falso, que anota o que
recebeu, e com clientes falsos no PATH: nada vai para a rede nem toca o estado
real. Sem o modo, saída, código, pedido, chamada montada e registros têm de ser
iguais aos do commit BASE. O login único é conferido no bwrap de verdade, com
credenciais falsas; onde ele não abre, esses casos se pulam, e com
JANGADA_TESTES_EXIGIR_ISOLAMENTO=1 pular vira falha.

JANGADA_TESTES_BASE troca a pasta dos casos reais (/var/tmp), que não pode ficar
em /tmp.

Uso: testes/revisao-unica.py
"""
import ambiente
import itertools
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

REPO = pathlib.Path(__file__).resolve().parents[1]
EXIGIR = os.environ.get('JANGADA_TESTES_EXIGIR_ISOLAMENTO') == '1'
# Commit anterior à revisão com um provedor só.
BASE = '5e9788a'
PROVEDORES = ('agy', 'claude', 'codex')
PAR = {'agy': ('gemini-4-neon-high', 'gemini-4-hydrogen-high'), 'claude': ('sonnet', 'opus'),
       'codex': ('gpt-6-luna', 'gpt-6.1-sol')}
DELEGAR = {'agy': 'nativo', 'claude': 'claude', 'codex': 'local'}
UNICO = 'APROVADO_PROVEDOR_UNICO'
CAMPOS_DO_APROVADO = {'cabeca', 'num', 'limpo', 'base', 'base_sha', 'ponto', 'candidate_sha', 'candidate_tree',
                      'reviewer', 'model', 'author', 'local_verified', 'independent'}

COMUM = '''#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys
nome, args = pathlib.Path(sys.argv[0]).name, sys.argv[1:]
pasta = pathlib.Path(os.environ['FALSO_DIR'])
def anotar(**dados):
    with open(pasta / 'chamadas.jsonl', 'a') as f:
        f.write(json.dumps(dict(nome=nome, args=args, **dados)) + '\\n')
'''
FALSOS = {
    'core/bin/jangada-isolar': COMUM + '''
anotar(unico=os.environ.get('JANGADA_ISOLAR_UNICO'), conta=os.environ.get('JANGADA_AGY_CONTA'),
       sessao=os.environ.get('JANGADA_SESSAO'), perfil=os.environ.get('JANGADA_ISOLAR_PERFIL'))
resto = args[args.index('--') + 1:]
os.environ.update(JANGADA_ISOLADO='1', JANGADA_MARCA_ISOLADO='/')
os.execvp(resto[0], resto)
''',
    'bin/gitleaks': "#!/bin/sh\necho '[]'\n",
    **{f'bin/{nome}': COMUM + '''
if args == ['agents']:
    anotar()
    print('explorador\\nrevisor')
    sys.exit(0)
if args == ['--help']:
    print('--no-daemon')
    sys.exit(0)
pedido = args[args.index('-p') + 1] if nome == 'agy' else sys.stdin.read()
anotar(pedido=pedido)
durante = pasta / 'durante'
if durante.exists():
    subprocess.run(['sh', str(durante)], check=True)
if (pasta / f'falha-{nome}').exists():
    sys.exit(1)
resposta = (pasta / 'resposta').read_text()
if nome == 'agy':
    print(json.dumps({'status': 'SUCCESS', 'response': resposta, 'usage': {'total_tokens': 77}}))
elif nome == 'codex':
    pathlib.Path(args[args.index('--output-last-message') + 1]).write_text(resposta)
else:
    print(resposta)
''' for nome in PROVEDORES},
}


def git(*args, **opcoes):
    return subprocess.run(['git', *map(str, args)], check=True, capture_output=True, **opcoes).stdout.decode().strip()


def em_paralelo(funcao, casos):
    with ThreadPoolExecutor(min(6, os.cpu_count() or 1)) as grupo:
        return list(zip(casos, grupo.map(lambda caso: funcao(*caso), casos)))


class Mundo:
    """Configuração, estado, projeto e sessão próprios de um caso."""

    def __init__(self, pasta, nucleo):
        self.tmp = pathlib.Path(tempfile.mkdtemp(dir=pasta))
        self.nucleo = nucleo
        self.config = self.tmp / 'config/jangada'
        self.estado = self.tmp / 'state/jangada'
        self.revisoes = self.estado / 'revisoes'
        self.raiz, self.wt = self.tmp / 'app', self.tmp / 'home/.local/share/jangada-worktrees/app/t'
        for p in (self.config, self.revisoes, self.estado / 'agentes', self.tmp / 'home', self.raiz):
            p.mkdir(parents=True, mode=0o700)
        self.env = {
            'HOME': str(self.tmp / 'home'), 'XDG_CONFIG_HOME': str(self.tmp / 'config'),
            'XDG_STATE_HOME': str(self.tmp / 'state'), 'PATH': f'{nucleo.parent}/bin:/usr/bin:/bin',
            'LC_ALL': 'C.UTF-8', 'TZ': 'UTC', 'JANGADA_CORE_PATH': str(nucleo), 'FALSO_DIR': str(self.tmp),
            'JANGADA_SESSAO': 'app--t', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
            **{f'GIT_{q}_{c}': v for q in ('AUTHOR', 'COMMITTER')
               for c, v in (('NAME', 't'), ('EMAIL', 't@t'), ('DATE', '2026-12-26T10:00:00Z'))}}
        git('init', '-q', '-b', 'main', self.raiz, env=self.env)
        git('-C', self.raiz, 'commit', '-q', '--allow-empty', '-m', 'inicio', env=self.env)
        git('-C', self.raiz, 'worktree', 'add', '-q', '-b', 'agente/t', self.wt, env=self.env)
        self.commitar('um')
        self.responder('STATUS: APROVADO')

    def commitar(self, texto):
        with open(self.wt / 'arquivo.txt', 'a') as f:
            f.write(texto + '\n')
        git('-C', self.wt, 'add', '-A', env=self.env)
        git('-C', self.wt, 'commit', '-q', '-m', f'feat: {texto}', env=self.env)
        return self.cabeca

    @property
    def cabeca(self):
        return git('-C', self.wt, 'rev-parse', 'HEAD', env=self.env)

    def responder(self, texto):
        (self.tmp / 'resposta').write_text(texto)

    def durante(self, comando):
        (self.tmp / 'durante').write_text(comando)

    def sessao(self, autor, revisor=None, unico=False, **campos):
        copia = dict(sessao='app--t', raiz=str(self.raiz), worktree=str(self.wt), ramo='agente/t', base='main',
                     agente=autor, tarefa='tarefa de teste', execucao='exe-1', desde='2026-12-26T10:00:00Z')
        if revisor:
            copia['revisor'] = revisor
        if unico:
            agora = int(time.time())
            modo = dict(provedor=autor, ate=agora + 7200, ativacao='a' * 32)
            self.ligar(desde=agora - 60, **modo)
            esforco = {'gpt-6-luna': 'medium'}
            copia.update(revisor=revisor or autor, delegar=DELEGAR[autor], modo_unico=modo, modelos_tarefa={
                papel: dict(provedor=autor, modelo=m, esforco=esforco.get(m, 'high'))
                for papel, m in zip(('autor', 'revisor'), PAR[autor])})
        copia.update(campos)
        self.copia.write_text(json.dumps({k: v for k, v in copia.items() if v is not None}))
        (self.estado / 'agentes/app--t.json').write_text(json.dumps(dict(copia, estado='trabalhando')))
        return self

    @property
    def copia(self):
        return self.revisoes / 'app--t.json'

    @property
    def modo(self):
        return self.config / 'modos/app.json'

    def ligar(self, **campos):
        self.modo.parent.mkdir(mode=0o700, exist_ok=True)
        antes = json.loads(self.modo.read_text()) if self.modo.exists() else dict(versao=1, raiz=str(self.raiz))
        self.modo.write_text(json.dumps({**antes, **campos}))
        self.modo.chmod(0o600)

    def rodar(self, *args, comando='jangada-validar', pasta=None, **env):
        (self.tmp / 'chamadas.jsonl').unlink(missing_ok=True)
        r = subprocess.run([str(self.nucleo / 'bin' / comando), *map(str, args)], cwd=pasta or self.wt,
                           env={k: v for k, v in {**self.env, **env}.items() if v is not None}, timeout=180,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.rc, self.saida, self.erros = r.returncode, r.stdout, r.stderr
        return r.returncode

    def pedir(self, *args, **env):
        """O pedido como o atendente o repassa."""
        return self.rodar('--atendido', self.cabeca, *args, pasta='/', **env)

    @property
    def chamadas(self):
        arquivo = self.tmp / 'chamadas.jsonl'
        return [json.loads(x) for x in arquivo.read_text().splitlines()] if arquivo.exists() else []

    def clientes(self):
        """Chamadas de revisão feitas aos clientes, sem a consulta do agy."""
        return [c for c in self.chamadas if 'pedido' in c]

    @property
    def unica(self):
        return self.revisoes / 'validacao-app--t.unico'

    @property
    def aprovada(self):
        return self.revisoes / 'validacao-app--t.aprovado'

    def parecer(self, n=1):
        return (self.revisoes / f'validacao-app--t-r{n}.md').read_text()

    def contexto(self, n=1):
        return json.loads((self.revisoes / f'validacao-app--t-r{n}.contexto.json').read_text())

    def linhas(self):
        arquivo = self.revisoes / 'validar.jsonl'
        return [json.loads(x) for x in arquivo.read_text().splitlines()] if arquivo.exists() else []

    def registro(self):
        return json.loads((self.estado / 'agentes/app--t.json').read_text()).get('validacao')

    def fixo(self, texto):
        """Troca por valor fixo só data, duração e caminho temporário; a execucao já é fixa."""
        for real, nome in ((self.nucleo.parent, 'NUCLEO'), (self.tmp, 'MUNDO')):
            texto = texto.replace(str(real), nome)
        texto = re.sub(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:?\d\d)', 'DATA', texto)
        texto = re.sub(r'(MUNDO/state/jangada/fotos/)\w+', r'\1FOTO', texto)
        texto = re.sub(r'/tmp/tmp\.\w+', 'TEMPORARIO', texto)
        texto = re.sub(r'("segundos": ?)\d+', r'\1N', texto)
        return re.sub(r'[\d.]+ s em média', 'N s em média', texto)

    def retrato(self):
        arquivos = {str(p.relative_to(self.estado)): self.fixo(p.read_text())
                    for pasta in ('agentes', 'revisoes') for p in sorted((self.estado / pasta).rglob('*'))
                    if p.is_file() and 'espelhos' not in p.parts}
        return dict(rc=self.rc, saida=self.fixo(self.saida), erros=self.fixo(self.erros), arquivos=arquivos,
                    chamadas=[self.fixo(json.dumps(c)) for c in self.chamadas])


class Teste(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix='jangada-revisao-unica-')))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, ignore_errors=True)
        cls.novo = cls.pasta / 'novo/core'
        shutil.copytree(REPO, cls.novo, symlinks=True, ignore=shutil.ignore_patterns('.git', '__pycache__', 'testes'))
        cls.falsificar(cls.novo.parent)

    @staticmethod
    def falsificar(pasta):
        """Põe os falsos e faz a cópia do Core responder que está fora do isolamento."""
        for nome, texto in FALSOS.items():
            arquivo = pasta / nome
            arquivo.parent.mkdir(exist_ok=True)
            arquivo.unlink(missing_ok=True)
            arquivo.write_text(texto)
            arquivo.chmod(0o755)
        arquivo = pasta / 'core/orquestracao/confianca.py'
        texto = arquivo.read_text()
        assert texto.count('def isolado():\n') == 1
        arquivo.write_text(texto.replace('def isolado():\n', 'def isolado():\n    return False\n'))

    def mundo(self, nucleo=None):
        return Mundo(self.pasta, nucleo or self.novo)

    def unico(self, provedor='agy', **campos):
        return self.mundo().sessao(provedor, unico=True, **campos)

    def recusada(self, m, motivo):
        """Nada rodou, nada foi gravado e nenhuma aprovação saiu."""
        self.assertEqual(m.rc, 1, m.erros)
        self.assertIn(motivo, m.erros)
        self.assertNotIn('APROVADO', m.saida)
        self.assertEqual(m.chamadas, [])
        self.assertFalse(m.unica.exists() or m.aprovada.exists())


class SemModo(Teste):
    """Sem o modo, nada muda em relação ao commit BASE."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.antigo = cls.pasta / 'antigo/core'
        cls.antigo.mkdir(parents=True)
        dados = subprocess.run(['git', '-C', str(REPO), 'archive', BASE], capture_output=True)
        if dados.returncode:
            if EXIGIR:
                raise AssertionError(dados.stderr.decode())
            raise unittest.SkipTest(f'commit {BASE} indisponível')
        subprocess.run(['tar', '-x', '-C', str(cls.antigo)], input=dados.stdout, check=True)
        cls.falsificar(cls.antigo.parent)

    def test_iguais_ao_commit_de_partida(self):
        selecao = lambda a, r: dict(autor=dict(provedor=a, modelo=PAR[a][0], esforco='high' if a != 'codex' else 'medium'),
                                    revisor=dict(provedor=r, modelo=PAR[r][1], esforco='high'))
        ruim = 'STATUS: REVISAR\n1. arquivo.txt:1: erro'

        def falhar(*nomes):
            return lambda m: [(m.tmp / f'falha-{n}').touch() for n in nomes]

        def marcar(m):
            m.unica.write_text('{}')

        casos = {
            'aprovado e nova entrega': (('claude', 'agy'), {}, [
                lambda m: m.rodar(), lambda m: m.commitar('dois'), lambda m: m.rodar(), lambda m: m.rodar('--metricas')]),
            'revisar, resposta e guardado': (('codex', 'claude'), {}, [
                lambda m: m.responder(ruim), lambda m: m.pedir(), lambda m: m.pedir(),
                lambda m: m.pedir('--resposta', '1 rejeitado: motivo'), lambda m: m.responder('STATUS: APROVADO'),
                lambda m: m.commitar('dois'), lambda m: m.pedir('--resposta', '1 corrigido'), lambda m: m.pedir(),
                lambda m: m.rodar('--metricas')]),
            'autorrevisão': (('claude', 'claude'), {}, [lambda m: m.rodar(), lambda m: m.rodar('--revisor', 'mesmo')]),
            'autorrevisão do agy': (('agy', 'agy'), {}, [lambda m: m.rodar()]),
            'autor agy': (('agy', 'codex'), {}, [lambda m: m.rodar()]),
            'seleção': (('agy', 'claude'), dict(modelos_tarefa=selecao('agy', 'claude')), [
                lambda m: m.rodar(), lambda m: m.rodar('--modelo', 'sonnet'), lambda m: m.rodar('--esforco', 'low')]),
            'par do mesmo provedor': (('claude', 'claude'), dict(modelos_tarefa=selecao('claude', 'claude')), [
                lambda m: m.rodar()]),
            'reserva': (('codex', 'claude'), {}, [falhar('claude'), lambda m: m.rodar()]),
            'reserva até o autor': (('claude', 'codex'), {}, [falhar('codex', 'agy'), lambda m: m.rodar()]),
            'todos falham': (('codex', 'claude'), {}, [falhar(*PROVEDORES), lambda m: m.pedir()]),
            'variáveis': (('claude', None), {}, [
                lambda m: m.rodar(JANGADA_VALIDAR_REVISOR='agy', JANGADA_VALIDAR_MODELO='m', JANGADA_VALIDAR_ESFORCO='low'),
                lambda m: m.rodar('--revisor', 'codex', '--modelo', 'n', '--esforco', 'medium')]),
            'limite': (('claude', 'agy'), {}, [
                lambda m: m.responder('talvez'), lambda m: m.rodar(), lambda m: m.rodar(JANGADA_VALIDAR_RODADAS='1')]),
            'sem verificação local': (('claude', 'agy'), {}, [lambda m: m.rodar('--pular-local')]),
            'verificação local que falha': (('claude', 'agy'), {}, [
                lambda m: m.rodar(JANGADA_VALIDAR_EM_CURSO='1'), lambda m: m.rodar('--metricas')]),
            'fora de sessão': (('claude', 'agy'), {}, [lambda m: m.rodar(JANGADA_SESSAO=None)]),
            'sem cópia': (('claude', 'agy'), {}, [lambda m: m.copia.unlink(), lambda m: m.rodar()]),
            'marca do provedor único não é lida': (('claude', 'agy'), {}, [marcar, lambda m: m.rodar()]),
            'conta do ambiente': (('claude', 'agy'), {}, [lambda m: m.rodar(JANGADA_AGY_CONTA='outra')]),
            'modo ligado depois da abertura': (('claude', 'codex'), {}, [
                lambda m: m.ligar(provedor='agy', desde=1, ate=9, ativacao='b' * 32), lambda m: m.rodar()]),
        }

        def caso(nome):
            (autor, revisor), campos, passos = casos[nome]
            saidas = []
            for nucleo in (self.antigo, self.novo):
                m = self.mundo(nucleo).sessao(autor, revisor, **campos)
                retratos = []
                for passo in passos:
                    m.rc = None
                    passo(m)
                    if m.rc is not None:
                        retratos.append(m.retrato())
                saidas.append(retratos)
            return saidas
        codigos = set()
        for (nome,), (antes, depois) in em_paralelo(caso, [(n,) for n in casos]):
            with self.subTest(nome):
                self.maxDiff = None
                self.assertTrue(antes)
                self.assertEqual(antes, depois)
                codigos |= {r['rc'] for r in depois}
        self.assertEqual(codigos, {0, 1, 3, 4})

    def test_sessao_sem_o_modo_nao_depende_dos_arquivos_dele(self):
        for falta in ('nucleo/modos.py', 'delegacao/modelos.py'):
            with self.subTest(falta):
                nucleo = self.pasta / ('sem-' + falta.replace('/', '-')) / 'core'
                shutil.copytree(self.novo.parent, nucleo.parent, symlinks=True)
                (nucleo / falta).unlink()
                m = self.mundo(nucleo).sessao('claude', 'agy')
                self.assertEqual(m.rodar(), 0, m.erros)
                m = self.mundo(nucleo).sessao('claude', unico=True)
                m.rodar()
                self.recusada(m, falta.rsplit('/')[-1])


class ComModo(Teste):
    def conferir_chamada(self, m, provedor):
        """Uma revisão só, do modelo forte, só com o login do provedor."""
        chamada, = m.clientes()
        modelo = PAR[provedor][1]
        self.assertEqual(chamada['nome'], provedor)
        self.assertEqual(chamada['args'][chamada['args'].index('--model') + 1], modelo)
        if provedor == 'codex':
            self.assertIn('model_reasoning_effort="high"', chamada['args'])
        else:
            self.assertEqual(chamada['args'][chamada['args'].index('--effort') + 1], 'high')
        isoladas = [c for c in m.chamadas if c['nome'] == 'jangada-isolar']
        self.assertEqual({c['unico'] for c in isoladas}, {provedor})
        # Todo cliente, inclusive na consulta do agy, passou pelo isolador.
        self.assertEqual(len(isoladas), len([c for c in m.chamadas if c['nome'] in PROVEDORES]))
        return chamada

    def test_aprovacao_sai_so_na_marca_propria(self):
        def caso(provedor, entrada):
            m = self.unico(provedor)
            ganchos = m.config / 'ganchos'
            ganchos.mkdir()
            (ganchos / 'pos-validar').write_text('#!/bin/sh\necho "$@" >"$FALSO_DIR/gancho"\n')
            (ganchos / 'pos-validar').chmod(0o755)
            m.responder('\n## STATUS: APROVADO\n\nNada a apontar.')
            (m.rodar if entrada == 'fora' else m.pedir)(
                JANGADA_VALIDAR_REVISOR='claude' if provedor != 'claude' else 'agy', JANGADA_VALIDAR_MODELO='outro',
                JANGADA_VALIDAR_ESFORCO='low')
            return m
        for (provedor, entrada), m in em_paralelo(caso, list(itertools.product(PROVEDORES, ('fora', 'atendido')))):
            with self.subTest(provedor=provedor, entrada=entrada):
                self.assertEqual(m.rc, 6, m.erros)
                pedido = self.conferir_chamada(m, provedor)['pedido']
                for trecho in ('mesmo provedor', 'não haverá outra revisão', 'Procure a falha', 'Na dúvida, responda\nREVISAR'):
                    self.assertIn(trecho, pedido)
                self.assertNotIn('mesmo modelo', pedido)
                self.assertIn('STATUS: APROVADO\nou\nSTATUS: REVISAR\n', pedido)
                self.assertFalse(m.aprovada.exists())
                marca = json.loads(m.unica.read_text())
                modo = json.loads(m.copia.read_text())['modo_unico']
                self.assertEqual(set(marca), CAMPOS_DO_APROVADO | {'provedor', 'ativacao', 'ate'})
                self.assertEqual({k: marca[k] for k in modo}, modo)
                self.assertEqual((marca['independent'], marca['local_verified'], marca['reviewer'], marca['author'],
                                  marca['model'], marca['candidate_sha'], marca['num']),
                                 (False, True, provedor, provedor, PAR[provedor][1], m.cabeca, 1))
                self.assertEqual(m.parecer(), f'STATUS: {UNICO}\n\nNada a apontar.\n' if provedor != 'codex'
                                 else f'STATUS: {UNICO}\n\nNada a apontar.')
                self.assertEqual(m.saida.splitlines()[0], f'STATUS: {UNICO}')
                self.assertIn('só o próprio provedor', m.erros)
                self.assertIn('pare aqui', m.erros)
                contexto = m.contexto()
                self.assertEqual((contexto['resultado'], contexto['independente'], contexto['modelo_executado']),
                                 (UNICO, False, PAR[provedor][1]))
                linha, = m.linhas()
                self.assertEqual((linha['resultado'], linha['independente'], linha['etapa']),
                                 (UNICO.lower(), False, 'revisor'))
                self.assertIs(linha['provedor_unico'], True)
                self.assertIn('tokens_revisor', linha)
                self.assertEqual(m.registro(), f'r1: {UNICO} ({provedor})')
                self.assertEqual((m.tmp / 'gancho').read_text(), f'app--t {UNICO}\n')

    def test_guardado_sai_com_6_sem_chamar_o_revisor(self):
        m = self.unico()
        self.assertEqual(m.pedir(), 6, m.erros)
        self.assertEqual(m.pedir(), 6, m.erros)
        self.assertEqual(m.chamadas, [])
        self.assertTrue(m.saida.startswith(f'STATUS: {UNICO}\n'))
        self.assertIn('só o próprio provedor', m.erros)
        # Sem a marca da mesma rodada, o parecer guardado não aprova: volta ao revisor.
        for estrago in (m.unica.unlink, lambda: m.unica.write_text('{}'),
                        lambda: m.unica.write_text(m.unica.read_text().replace('a' * 32, 'b' * 32)),
                        lambda: m.unica.write_text(m.unica.read_text().replace('"independent": false', '"independent": true'))):
            estrago()
            m.responder('STATUS: REVISAR\n1. x')
            self.assertEqual(m.pedir(JANGADA_VALIDAR_RODADAS='99'), 3, m.erros)
            self.assertEqual(len(m.clientes()), 1)
            self.assertFalse(m.unica.exists())
            m.commitar('mais')
            m.responder('STATUS: APROVADO')
            self.assertEqual(m.pedir(JANGADA_VALIDAR_RODADAS='99'), 6, m.erros)

    def test_guardado_com_o_modo_desligado(self):
        for provedor in PROVEDORES:
            with self.subTest(provedor):
                m = self.unico(provedor)
                self.assertEqual(m.pedir(), 6, m.erros)
                m.modo.unlink()
                self.assertEqual(m.pedir(), 1)
                self.assertNotIn('APROVADO', m.saida + m.erros)
                self.assertIn('foi desligado', m.erros)
                self.assertEqual(m.chamadas, [])

    def test_pelo_atendente(self):
        m = self.unico()
        soquetes = pathlib.Path(tempfile.mkdtemp(prefix='s-', dir=self.pasta))
        p = subprocess.Popen([sys.executable, '-I', '-B', str(m.nucleo / 'nucleo/atendente.py'), str(soquetes), 'app--t',
                              str(m.nucleo / 'bin/jangada-validar'), str(os.getpid()), str(m.estado)],
                             stdout=subprocess.PIPE, text=True, env=m.env, stdin=subprocess.DEVNULL)
        try:
            self.assertEqual(p.stdout.readline(), 'pronto\n')
            dentro = dict(JANGADA_ISOLADO='1', JANGADA_VALIDAR_SOQUETE=str(soquetes / 'soquete'))
            for chamadas in (1, 0):
                self.assertEqual(m.rodar(**dentro), 6, m.erros)
                self.assertTrue(m.saida.startswith(f'STATUS: {UNICO}\n'))
                self.assertIn('só o próprio provedor', m.erros)
                self.assertEqual(len(m.clientes()), chamadas)
        finally:
            p.terminate()
            p.wait(15)
            p.stdout.close()

    def test_modo_que_nao_vale(self):
        def outra_ativacao(m):
            m.ligar(ativacao='b' * 32)

        def vencer(m):
            copia = json.loads(m.copia.read_text())
            copia['modo_unico']['ate'] = int(time.time()) - 5
            m.copia.write_text(json.dumps(copia))
        casos = {'vencido': (vencer, 'venceu'), 'desligado': (lambda m: m.modo.unlink(), 'foi desligado'),
                 'religado': (outra_ativacao, 'ligado de novo'),
                 'inválido': (lambda m: m.modo.write_text('{'), 'está inválido')}

        def caso(nome, entrada):
            m = self.unico()
            casos[nome][0](m)
            (m.rodar if entrada == 'fora' else m.pedir)()
            return m
        for (nome, entrada), m in em_paralelo(caso, list(itertools.product(casos, ('fora', 'atendido')))):
            with self.subTest(nome, entrada=entrada):
                self.recusada(m, casos[nome][1])
                self.assertEqual(m.linhas(), [])

    def test_copia_malformada(self):
        casos = ({'modo_unico': {}}, {'modo_unico': 1}, {'revisor': 'claude'}, {'agente': 'claude'},
                 {'modelos_tarefa': {}}, {'modelos_tarefa': None}, {'sessao': 'app--u'}, {'worktree': 'relativo'})
        for campos in casos:
            with self.subTest(campos):
                m = self.unico(**campos)
                m.rodar()
                self.recusada(m, 'a cópia protegida da sessão app--t não serve')
        for texto in ('{', '[]', '{"modo_unico": {}, "modo_unico": null}'):
            with self.subTest(texto):
                m = self.unico()
                m.copia.write_text(texto)
                m.rodar()
                self.recusada(m, 'a cópia protegida da sessão app--t não serve')

    def test_opcoes_divergentes(self):
        for opcao, valor, motivo in (('--revisor', 'claude', '--revisor claude não vale'),
                                     ('--revisor', 'oposto', '--revisor oposto não vale'),
                                     ('--modelo', PAR['agy'][0], '--modelo gemini-4-neon-high não vale'),
                                     ('--esforco', 'low', '--esforco low não vale')):
            with self.subTest(opcao, valor=valor):
                m = self.unico()
                m.rodar(opcao, valor)
                self.recusada(m, motivo)
        for args in (('--revisor', 'mesmo'), ('--revisor', 'agy', '--modelo', PAR['agy'][1], '--esforco', 'high')):
            with self.subTest(args):
                m = self.unico()
                self.assertEqual(m.rodar(*args), 6, m.erros)
                self.conferir_chamada(m, 'agy')

    def test_outra_pasta(self):
        m = self.unico()
        m.rodar(m.raiz)
        self.recusada(m, 'não é a pasta da sessão')
        (m.wt / 'sub').mkdir()
        self.assertEqual(m.rodar(m.wt / 'sub', pasta='/'), 6, m.erros)

    def test_modo_que_cai_durante_a_revisao(self):
        def caso(mudanca, resposta):
            m = self.unico()
            m.responder(f'STATUS: {resposta}')
            m.durante({'desligado': f'rm {m.modo}', 'religado': f"sed -i s/{'a' * 32}/{'b' * 32}/ {m.modo}",
                       'cópia trocada': f"sed -i 's/\"ramo\": \"agente.t\"/\"ramo\": \"agente\\/u\"/' {m.copia}",
                       'cópia apagada': f'rm {m.copia}'}[mudanca])
            m.rodar()
            return m
        casos = itertools.product(('desligado', 'religado', 'cópia trocada', 'cópia apagada'), ('APROVADO', 'REVISAR'))
        for (mudanca, resposta), m in em_paralelo(caso, list(casos)):
            with self.subTest(mudanca, resposta=resposta):
                self.assertEqual(m.rc, 1, m.erros)
                self.assertEqual(m.saida, '')
                self.assertFalse(m.unica.exists() or m.aprovada.exists())
                self.assertTrue(m.parecer().startswith('STATUS: REVISAR\n\nO modo de provedor único deixou de valer'))
                self.assertIn(f'STATUS: {resposta}', m.parecer())
                self.assertEqual(m.contexto()['resultado'], 'REVISAR')
                self.assertEqual([x['resultado'] for x in m.linhas()], ['erro'])

    def test_falha_do_revisor_para_sem_reserva(self):
        def caso(provedor):
            m = self.unico(provedor)
            (m.tmp / f'falha-{provedor}').touch()
            m.pedir()
            return m
        for (provedor,), m in em_paralelo(caso, [(p,) for p in PROVEDORES]):
            with self.subTest(provedor):
                self.assertEqual(m.rc, 1, m.erros)
                # O agy tem uma segunda tentativa, com o mesmo modelo e a mesma conta.
                self.assertEqual({(c['nome'], c['args'][c['args'].index('--model') + 1]) for c in m.clientes()},
                                 {(provedor, PAR[provedor][1])})
                self.assertFalse(m.unica.exists())
                self.assertEqual([(x['resultado'], x['revisor'], x['independente']) for x in m.linhas()],
                                 [('erro', provedor, False)])

    def test_prazo_vencido_para(self):
        m = self.unico('claude')
        m.durante('sleep 20')
        self.assertEqual(m.rodar(JANGADA_VALIDAR_PRAZO='1'), 1)
        self.assertEqual([c['nome'] for c in m.clientes()], ['claude'])

    def test_conta_congelada(self):
        for conta, esperada in (('conta2', 'conta2'), (None, 'do-ambiente')):
            with self.subTest(conta):
                m = self.unico(conta_agy=conta)
                self.assertEqual(m.rodar(JANGADA_AGY_CONTA='do-ambiente'), 6, m.erros)
                isoladas = [c for c in m.chamadas if c['nome'] == 'jangada-isolar']
                self.assertEqual([c['args'][-1] == 'agents' for c in isoladas], [True, False])
                self.assertEqual({c['conta'] for c in isoladas}, {esperada})

    def test_aprovacao_exige_verificacao_local(self):
        m = self.unico()
        self.assertEqual(m.rodar('--pular-local'), 3)
        self.assertFalse(m.unica.exists())
        self.assertTrue(m.parecer().startswith('STATUS: REVISAR\n'))

    def test_primeira_linha_do_revisor_nao_imita_a_aprovacao(self):
        for texto in (f'STATUS: {UNICO}', 'STATUS: APROVADO COM RESSALVAS', 'aprovado'):
            with self.subTest(texto):
                m = self.unico()
                m.responder(texto)
                self.assertEqual(m.pedir(), 3, m.erros)
                self.assertTrue(m.parecer().startswith('STATUS: REVISAR\n'))
                self.assertEqual(m.pedir(), 3, m.erros)
                self.assertFalse(m.unica.exists())

    def test_marcas_nao_encurtam_o_diff_nem_as_rodadas(self):
        m = self.unico()
        self.assertEqual(m.rodar(), 6, m.erros)
        # Um .aprovado íntegro do mesmo commit, como o de uma sessão anterior de mesmo nome.
        marca = {k: v for k, v in json.loads(m.unica.read_text()).items() if k in CAMPOS_DO_APROVADO}
        m.aprovada.write_text(json.dumps({**marca, 'independent': True}))
        m.commitar('dois')
        self.assertEqual(m.rodar(), 6, m.erros)
        pedido = m.clientes()[0]['pedido']
        self.assertIn('+um\n+dois\n', pedido)
        self.assertEqual([x['rodada'] for x in m.linhas()], [1, 2])
        self.assertEqual(m.rodar(JANGADA_VALIDAR_RODADAS='2'), 4)
        self.assertFalse(m.linhas()[-1]['independente'])

    def test_revisao_que_nao_aprova_retira_a_marca(self):
        def revisar(m):
            m.responder('STATUS: REVISAR\n1. x')
            self.assertEqual(m.rodar(), 3, m.erros)

        def falhar(m):
            (m.tmp / 'falha-agy').touch()
            self.assertEqual(m.rodar(), 1, m.erros)

        def reprovar_local(m):
            self.assertEqual(m.rodar(JANGADA_VALIDAR_EM_CURSO='1'), 3, m.erros)
        for passo in (revisar, falhar, reprovar_local):
            with self.subTest(passo.__name__):
                m = self.unico()
                self.assertEqual(m.rodar(), 6, m.erros)
                passo(m)
                self.assertFalse(m.unica.exists())
        # A de outro commit continua, e só ele a tem.
        m = self.unico()
        self.assertEqual(m.rodar(), 6, m.erros)
        antes = m.cabeca
        m.commitar('dois')
        revisar(m)
        self.assertEqual(json.loads(m.unica.read_text())['candidate_sha'], antes)
        # Malformada sai, seja de que commit for.
        for texto in ('{', '[]', json.dumps({**json.loads(m.unica.read_text()), 'extra': 1})):
            with self.subTest(texto[:5]):
                m.unica.write_text(texto)
                m.responder('STATUS: REVISAR\n1. x')
                self.assertEqual(m.rodar(JANGADA_VALIDAR_RODADAS='99'), 3, m.erros)
                self.assertFalse(m.unica.exists())

    def test_marca_em_cada_saida(self):
        """Malformada sai; a do mesmo candidato só fica com o parecer dela devolvido; a
        de outro candidato fica. Com o modo sem valer, nada é retirado."""
        ruim = 'STATUS: REVISAR\n1. x'

        def reprovado(m):
            m.responder(ruim)
            self.assertEqual(m.rodar(), 3, m.erros)

        def novo_commit(m):
            m.commitar('dois')
            m.responder(ruim)

        # Saída: preparo, chamada, código, trecho da mensagem, chamadas ao revisor e
        # marcas que ficam. O preparo parte de uma aprovação já gravada na r1.
        so_outra = {'outro'}
        casos = {
            'guardado que aprova': (lambda m: m.responder(ruim), lambda m: m.pedir(), 6, 'já revisado', 0,
                                    {'mesmo', 'outro'}),
            'guardado que reprova': (reprovado, lambda m: m.pedir(), 3, 'já revisado', 0, so_outra),
            'contestação': (reprovado, lambda m: m.pedir('--resposta', '1 rejeitado: y'), 3, 'a resposta nova vai', 1,
                            so_outra),
            # Para o pedido, a marca do HEAD é de outro candidato: o dele inclui o arquivo novo.
            'pasta com alteração': (lambda m: (m.wt / 'solto.txt').write_text('x'), lambda m: m.pedir(), 1,
                                    'alterações sem commit', 0, {'mesmo', 'outro'}),
            'três falhas seguidas': (lambda m: (novo_commit(m), (m.revisoes / 'validacao-app--t.erros').write_text('3\n')),
                                     lambda m: m.pedir(), 1, 'falhou 3 vezes', 0, so_outra),
            'nada a revisar': (lambda m: git('-C', m.wt, 'reset', '-q', '--hard', 'main', env=m.env),
                               lambda m: m.rodar(), 1, 'nada a revisar', 0, so_outra),
            'limite de rodadas': (novo_commit, lambda m: m.rodar(JANGADA_VALIDAR_RODADAS='1'), 4, 'limite de 1', 0,
                                  so_outra),
            'diff que o codex não leria': (novo_commit, lambda m: m.rodar(JANGADA_VALIDAR_DIFF_MAX='10'), 1,
                                           'revisa sem ferramentas', 0, so_outra),
            'verificação local que falha': (novo_commit, lambda m: m.rodar(JANGADA_VALIDAR_EM_CURSO='1'), 3,
                                            'verificação local determinística falhou', 0, so_outra),
            'falha do revisor': (lambda m: (novo_commit(m), (m.tmp / 'falha-codex').touch()), lambda m: m.rodar(), 1,
                                 'a chamada ao Codex', 1, so_outra),
            'revisor que reprova': (novo_commit, lambda m: m.rodar(), 3, 'REVISAR', 1, so_outra),
            'modo que cai durante a revisão': (lambda m: (novo_commit(m), m.durante(f'rm {m.modo}')),
                                               lambda m: m.rodar(), 1, 'deixou de valer', 1, so_outra),
            'modo que não vale': (lambda m: m.modo.unlink(), lambda m: m.rodar(), 1, 'foi desligado', 0,
                                  {'malformada', 'mesmo', 'outro'}),
            'modo que não vale, com guardado': (lambda m: (reprovado(m), m.modo.unlink()), lambda m: m.pedir(), 1,
                                                'foi desligado', 0, {'malformada', 'mesmo', 'outro'}),
        }

        def caso(nome, estado):
            m = self.unico('codex')
            self.assertEqual(m.rodar(), 6, m.erros)
            marca = json.loads(m.unica.read_text())
            casos[nome][0](m)
            alvo = m.cabeca if estado != 'outro' else '0' * 40
            texto = '{' if estado == 'malformada' else json.dumps(dict(marca, cabeca=alvo, candidate_sha=alvo))
            m.unica.write_text(texto)
            casos[nome][1](m)
            return m, texto
        for (nome, estado), (m, texto) in em_paralelo(caso, list(itertools.product(casos, ('malformada', 'mesmo', 'outro')))):
            _, _, codigo, trecho, chamadas, ficam = casos[nome]
            with self.subTest(nome, marca=estado):
                # Sem a marca dele, o guardado que aprova não é devolvido: volta ao revisor.
                if nome == 'guardado que aprova' and estado != 'mesmo':
                    codigo, trecho, chamadas = 3, 'REVISAR', 1
                self.assertEqual(m.rc, codigo, m.erros)
                self.assertIn(trecho, m.erros)
                self.assertEqual(len(m.clientes()), chamadas)
                self.assertEqual(m.unica.exists(), estado in ficam)
                if estado in ficam:
                    self.assertEqual(m.unica.read_text(), texto)

    def test_registros_do_agente_nao_mudam_a_revisao(self):
        m = self.unico()
        proprio = m.estado / 'sessoes/app--t'
        proprio.mkdir(parents=True, mode=0o700)
        (m.estado / 'agentes/app--t.json').unlink()
        hostil = dict(sessao='app--t', agente='claude', revisor='codex', base='agente/t', conta_agy='x',
                      modelos_tarefa={}, raiz='/', worktree='/', estado='trabalhando')
        (proprio / 'app--t.json').write_text(json.dumps(hostil))
        for sufixo in ('.aprovado', '.unico'):
            (proprio / f'validacao-app--t{sufixo}').write_text('{"independent": true}')
        self.assertEqual(m.pedir(), 6, m.erros)
        self.conferir_chamada(m, 'agy')
        self.assertEqual(json.loads(m.unica.read_text())['base'], 'main')
        self.assertFalse(m.aprovada.exists())

    def test_codex_com_diff_que_nao_cabe_nao_oferece_outro(self):
        m = self.unico('codex')
        self.assertEqual(m.rodar(JANGADA_VALIDAR_DIFF_MAX='10'), 1)
        self.assertNotIn('--revisor', m.erros)
        self.assertEqual(m.clientes(), [])

    def test_toda_linha_diz_o_modo_e_nenhum_leitor_a_conta_como_independente(self):
        """Sessão encerrada, sem a cópia: só a linha diz de quem é a rodada."""
        def ruim(m):
            m.responder('STATUS: REVISAR\n1. arquivo.txt:1: erro')
            return m.rodar()

        def falhar(m):
            (m.tmp / 'falha-agy').touch()
            return m.rodar()

        def limitar(m):
            ruim(m)
            (m.revisoes / 'validar.jsonl').unlink()
            return m.rodar(JANGADA_VALIDAR_RODADAS='1')
        casos = {('revisar', 'revisor'): (ruim, 3), ('erro', 'revisor'): (falhar, 1), ('limite', ''): (limitar, 4),
                 ('revisar', 'local'): (lambda m: m.rodar(JANGADA_VALIDAR_EM_CURSO='1'), 3)}

        def caso(resultado, etapa):
            passo, codigo = casos[resultado, etapa]
            m = self.unico()
            # O registro do agente nega o modo; quem decide é a cópia.
            registro = m.estado / 'agentes/app--t.json'
            registro.write_text(json.dumps({**json.loads(registro.read_text()), 'modo_unico': None, 'provedor_unico': False}))
            self.assertEqual(passo(m), codigo, m.erros)
            linha, = m.linhas()
            self.assertEqual((linha['resultado'], linha['etapa'], linha['provedor_unico']), (resultado, etapa, True))
            m.copia.unlink()
            registro.unlink()
            (m.estado / 'consumo-tarefas.jsonl').write_text(json.dumps(dict(sessao='app--t', execucao='exe-1')) + '\n')
            r = subprocess.run([sys.executable, str(m.nucleo / 'orquestracao/indicadores.py'), '--json', '--estado',
                                str(m.estado)], capture_output=True, text=True, check=True, env=m.env)
            dados = json.loads(r.stdout)
            com_parecer = (resultado, etapa) == ('revisar', 'revisor')
            self.assertEqual([x.get('provedor_unico') for x in dados['revisores']], [True] * com_parecer)
            tarefa, = dados['tarefas']
            self.assertEqual((tarefa['provedor_unico'], tarefa['rodadas']), (True, int(com_parecer)))
            self.assertEqual(m.rodar('--rodadas-json', 'app--t', comando='jangada-agentes'), 0, m.erros)
            self.assertEqual([x.get('provedor_unico') for x in json.loads(m.saida)['rodadas']], [True] * com_parecer)
            # Com uma revisão independente do mesmo revisor, as duas contas não se misturam.
            with open(m.revisoes / 'validar.jsonl', 'a') as f:
                f.write(json.dumps(dict(projeto='app', rotulo='app--u', rodada=1, etapa='revisor', resultado='aprovado',
                                        revisor='agy', modelo='', itens=0, segundos=5)) + '\n')
            self.assertEqual(m.rodar('--metricas', JANGADA_SESSAO=None), 0, m.erros)
            self.assertIn('  agy: 1 revisão(ões), 100% aprovadas, 5 s em média, - apontamento(s) por REVISAR\n', m.saida)
            self.assertEqual(m.saida.count('só do próprio provedor, sem revisão independente: 0 aprovada(s) por ele'),
                             int(etapa == 'revisor'))
        for _, erro in em_paralelo(caso, list(casos)):
            self.assertIsNone(erro)

    def test_leitores_contam_a_rodada_sem_aprovacao_independente(self):
        m = self.unico()
        self.assertEqual(m.rodar(), 6, m.erros)
        self.assertEqual(m.rodar('--metricas'), 0)
        self.assertIn('0 entrega(s) aprovada(s)', m.saida)
        self.assertIn('1 aprovada(s) só pelo próprio provedor', m.saida)
        self.assertIn('agy: 1 revisão(ões), 0% aprovadas', m.saida)
        self.assertEqual(m.rodar('--rodadas-json', 'app--t', comando='jangada-agentes'), 0, m.erros)
        rodada, = json.loads(m.saida)['rodadas']
        self.assertEqual((rodada['resultado'], rodada['tokens_revisor']['total']), (UNICO.lower(), 77))
        for script, args in (('indicadores.py', ['--json', '--estado', m.estado]),
                             ('consumo_tarefa.py', ['soma-revisor', m.estado, 'app--t', '--execucao', 'exe-1'])):
            r = subprocess.run([sys.executable, str(m.nucleo / 'orquestracao' / script), *map(str, args)],
                               capture_output=True, text=True, check=True, env=m.env)
            dados = json.loads(r.stdout)
            if script == 'indicadores.py':
                tarefa, = dados['tarefas']
                self.assertEqual((tarefa['rodadas'], tarefa['ultimo_resultado']), (1, UNICO.lower()))
                self.assertEqual(dados['revisores'][0]['pareceres'], 1)
            else:
                self.assertEqual((dados['total'], dados['rodadas']), (77, 1))

    def test_integrar_recusa_e_o_painel_nao_mostra_como_independente(self):
        m = self.unico()
        self.assertEqual(m.rodar(), 6, m.erros)
        antes = (git('-C', m.raiz, 'rev-parse', 'main', env=m.env), m.unica.read_bytes())
        r = subprocess.run([str(m.nucleo / 'bin/jangada-agente-fim'), '--integrar', 'app--t'],
                           cwd=m.raiz, env={k: v for k, v in m.env.items() if k != 'JANGADA_SESSAO'},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           start_new_session=True, timeout=180)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('sem confirmação do dono', r.stdout + r.stderr)
        self.assertEqual((git('-C', m.raiz, 'rev-parse', 'main', env=m.env), m.unica.read_bytes()), antes)
        m.rodar('--previa', 'app--t', comando='jangada-agentes', JANGADA_SESSAO=None)
        self.assertIn(UNICO, m.saida)
        self.assertNotIn('aprovação vale', m.saida)

    def test_arquivar_guarda_e_confere_a_marca(self):
        def arquivar(m):
            r = subprocess.run([sys.executable, '-B', str(m.nucleo / 'orquestracao/confianca.py'), 'arquivar',
                                str(m.estado), 'app--t'], capture_output=True, text=True, env=m.env)
            arquivo, = (m.revisoes / 'arquivo').glob('*.json')
            return r.returncode, json.loads(arquivo.read_text())
        m = self.unico()
        self.assertEqual(m.rodar(), 6, m.erros)
        rc, historico = arquivar(m)
        self.assertEqual((rc, historico['pendencias']), (0, []))
        self.assertIn('revisoes/validacao-app--t.unico', historico['documentos'])
        for estrago in (lambda m: (m.revisoes / 'validacao-app--t-r1.md').unlink(),
                        lambda m: (m.revisoes / 'validacao-app--t-r1.contexto.json').unlink(),
                        lambda m: m.unica.write_text(m.unica.read_text().replace(m.cabeca, '0' * 40))):
            m = self.unico()
            self.assertEqual(m.rodar(), 6, m.erros)
            estrago(m)
            rc, historico = arquivar(m)
            self.assertEqual(rc, 1)
            self.assertTrue(historico['pendencias'])


SONDA = '''#!/usr/bin/env python3
import json, os, pathlib, sys
if sys.argv[1:] == ['--help']:
    print('--no-daemon'); sys.exit(0)
def ler(caminho):
    try:
        return pathlib.Path(caminho).read_text()
    except OSError:
        return None
nome = pathlib.Path(sys.argv[0]).name
achado = dict(etapa='agents' if sys.argv[1:] == ['agents'] else 'revisao',
              logins=sorted(n for n, c in json.loads(os.environ['JANGADA_SONDA']).items() if ler(c)),
              variaveis=sorted(v for v in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY') if v in os.environ))
with open(os.environ['JANGADA_SONDA_SAIDA'], 'a') as f:
    f.write(json.dumps(achado) + '\\n')
if achado['etapa'] == 'agents':
    print('revisor')
elif nome == 'agy':
    print(json.dumps({'status': 'SUCCESS', 'response': 'STATUS: APROVADO'}))
elif nome == 'codex':
    pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1]).write_text('STATUS: APROVADO')
else:
    print('STATUS: APROVADO')
'''


class Logins(Teste):
    """O que o revisor lê dentro do bwrap de verdade."""

    def setUp(self):
        motivo = ''
        if subprocess.run(['bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc', 'true'],
                          capture_output=True).returncode:
            motivo = 'bwrap não cria namespace aqui'
        base = os.environ.get('JANGADA_TESTES_BASE', '/var/tmp')
        if not motivo and not os.access(base, os.W_OK):
            motivo = f'{base} sem escrita'
        if motivo:
            if EXIGIR:
                self.fail(motivo)
            self.skipTest(motivo)
        self.fora = pathlib.Path(os.path.realpath(tempfile.mkdtemp(dir=base, prefix='jangada-revisao-unica-')))
        self.addCleanup(shutil.rmtree, self.fora, ignore_errors=True)
        shutil.copytree(self.novo.parent, self.fora / 'nucleo', symlinks=True)
        self.nucleo = self.fora / 'nucleo/core'
        shutil.copy2(REPO / 'bin/jangada-isolar', self.nucleo / 'bin/jangada-isolar')
        for nome in PROVEDORES:
            (self.fora / 'nucleo/bin' / nome).write_text(SONDA)

    def test_so_o_login_do_provedor(self):
        esperado = {'agy': ({'agy'}, ['GEMINI_API_KEY']), 'claude': ({'claude', 'claude.json'}, ['ANTHROPIC_API_KEY']),
                    'codex': ({'codex'}, ['OPENAI_API_KEY'])}
        for provedor in PROVEDORES:
            with self.subTest(provedor):
                m = Mundo(self.fora, self.nucleo).sessao(provedor, unico=True)
                casa, saida = m.tmp / 'home', m.tmp / 'sonda'
                saida.mkdir()
                logins = {'claude': '.claude/.credentials.json', 'claude.json': '.claude.json', 'codex': '.codex/auth.json',
                          'agy': '.gemini/antigravity-cli/antigravity-oauth-token'}
                logins = {nome: casa / caminho for nome, caminho in logins.items()}
                for nome, caminho in logins.items():
                    caminho.parent.mkdir(parents=True, exist_ok=True)
                    caminho.write_text('falso-' + nome)
                rc = m.rodar(JANGADA_SONDA=json.dumps({n: str(c) for n, c in logins.items()}),
                             JANGADA_SONDA_SAIDA=str(saida / 'achados'), JANGADA_ISOLAR_ESCRITA=str(saida),
                             JANGADA_ISOLAR_AMBIENTE_MANTER='JANGADA_SONDA:JANGADA_SONDA_SAIDA',
                             JANGADA_ISOLAR_PROVEDORES='claude:codex:agy',
                             JANGADA_MARCA_ISOLADO=f'/tmp/.jangada-isolado-revisao-{os.getpid()}',
                             ANTHROPIC_API_KEY='f', OPENAI_API_KEY='f', GEMINI_API_KEY='f')
                self.assertEqual(rc, 6, m.erros)
                achados = [json.loads(x) for x in (saida / 'achados').read_text().splitlines()]
                self.assertEqual([a['etapa'] for a in achados], ['agents', 'revisao'] if provedor == 'agy' else ['revisao'])
                for achado in achados:
                    self.assertEqual((set(achado['logins']), achado['variaveis']), esperado[provedor])


if __name__ == '__main__':
    unittest.main()
