#!/usr/bin/env python3
"""Testa a sessão aberta e restaurada com o projeto num provedor só.

O jangada-agente e o jangada-agentes rodam de uma cópia do Core em que o
isolador, o jangada-projeto, o registro de início e o tmux são falsos: o tmux só
anota o que receberia. Sem o modo, o comando montado, os registros e o
"jangada-isolar --mostrar" têm de ser iguais aos do commit BASE. Os logins são
conferidos no bwrap de verdade, com credenciais falsas; onde ele não abre, esses
casos se pulam, e com JANGADA_TESTES_EXIGIR_ISOLAMENTO=1 pular vira falha.

Os avisos das consultas são comparados, sem o modo, com o commit BASE_AVISOS.

Cada caso tem configuração, estado e projeto próprios, e os casos de uma matriz
rodam em paralelo. JANGADA_TESTES_BASE troca a pasta dos casos reais (/var/tmp),
que não pode ficar em /tmp.

Uso: testes/modo-unico.py
"""
import ambiente
import itertools
import json
import os
import pathlib
import pty
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

REPO = pathlib.Path(__file__).resolve().parents[1]
EXIGIR = os.environ.get('JANGADA_TESTES_EXIGIR_ISOLAMENTO') == '1'
# Commit anterior à abertura obedecer ao modo.
BASE = 'ec73bd5'
# Commit anterior às consultas mostrarem o modo.
BASE_AVISOS = 'b3457e6'
PROVEDORES = ('agy', 'claude', 'codex')
PAR = {'agy': ('gemini-4-neon-high', 'gemini-4-hydrogen-high'), 'claude': ('sonnet', 'opus'),
       'codex': ('gpt-6-luna', 'gpt-6.1-sol')}
PROPRIA = {'agy': 'nativo', 'claude': 'claude', 'codex': 'local'}
UUID = '0123abcd-4567-89ab-cdef-0123456789ab'

FALSOS = {
    'core/bin/jangada-projeto': '#!/bin/sh\necho \'{"execucao":"exe-0123456789abcdef"}\'\n',
    'core/orquestracao/confianca.py': 'import sys\nsys.exit(0)\n',
    # Só a consulta do catálogo do agy passa por aqui: o tmux falso não executa.
    'core/bin/jangada-isolar': '''#!/usr/bin/env bash
printf '%s|%s\\n' "${JANGADA_ISOLAR_UNICO:-}" "$*" >>"$FALSO_DIR/isolar"
while [[ "$1" != -- ]]; do shift; done
shift
exec "$@"
''',
    'bin/tmux': '''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if 'has-session' in args:
    sys.exit(0 if os.path.exists(os.environ['FALSO_DIR'] + '/viva') else 1)
if 'new-session' in args:
    corte = args.index('--')
    antes, cmd = args[:corte], args[corte + 1:]
    fim = cmd.index(';') if ';' in cmd else len(cmd)
    json.dump({'pasta': antes[antes.index('-c') + 1],
               'ambiente': [antes[i + 1] for i, a in enumerate(antes) if a == '-e'],
               'comando': cmd[:fim], 'opcoes': cmd[fim:]}, open(os.environ['FALSO_DIR'] + '/tmux.json', 'w'))
    print('$99')
''',
    'bin/agy': '''#!/bin/sh
[ "$*" = models ] || exit 0
printf 'gemini-4-neon-high\\tNeon\\ngemini-4-hydrogen-high\\tHydrogen\\n'
''',
    'bin/claude': '#!/bin/sh\nexit 0\n',
    'bin/codex': '#!/bin/sh\nexit 0\n',
}


def git(*args, **opcoes):
    return subprocess.run(['git', *map(str, args)], check=True, capture_output=True, **opcoes).stdout


def em_paralelo(funcao, casos):
    with ThreadPoolExecutor(min(6, os.cpu_count() or 1)) as grupo:
        return list(zip(casos, grupo.map(lambda caso: funcao(*caso), casos)))


class Mundo:
    """Configuração, estado e projeto próprios de um caso."""

    def __init__(self, pasta, nucleo):
        self.tmp = pathlib.Path(tempfile.mkdtemp(dir=pasta))
        self.nucleo = nucleo
        self.config = self.tmp / 'config/jangada'
        self.estado = self.tmp / 'state/jangada'
        self.raiz = self.tmp / 'projetos/app'
        self.clone = self.tmp / 'home/.local/share/jangada-worktrees/app/t'
        for p in (self.config / 'agentes', self.estado, self.raiz, self.tmp / 'home'):
            p.mkdir(parents=True, mode=0o700)
        self.env = {
            'HOME': str(self.tmp / 'home'), 'XDG_CONFIG_HOME': str(self.tmp / 'config'),
            'XDG_STATE_HOME': str(self.tmp / 'state'), 'PATH': f'{nucleo.parent}/bin:/usr/bin:/bin',
            'LC_ALL': 'C.UTF-8', 'TZ': 'UTC', 'JANGADA_CORE_PATH': str(nucleo), 'FALSO_DIR': str(self.tmp),
            'JANGADA_AGENTE_ESCOLHER': '0', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
            **{f'GIT_{q}_{c}': v for q in ('AUTHOR', 'COMMITTER')
               for c, v in (('NAME', 't'), ('EMAIL', 't@t'), ('DATE', '2026-12-26T10:00:00Z'))}}
        git('init', '-q', '-b', 'main', self.raiz, env=self.env)
        git('-C', self.raiz, 'commit', '-q', '--allow-empty', '-m', 'inicio', env=self.env)

    def modo(self, provedor='agy', nome='app', texto=None, **campos):
        agora = int(time.time())
        modo = dict(dict(versao=1, raiz=str(self.raiz), provedor=provedor, desde=agora - 7200, ate=agora + 7200,
                         ativacao='a' * 32), **campos)
        arquivo = self.config / 'modos' / f'{nome}.json'
        arquivo.parent.mkdir(mode=0o700, exist_ok=True)
        arquivo.write_text(json.dumps(modo) if texto is None else texto)
        arquivo.chmod(0o600)
        return modo

    def situacao(self, nome):
        """Deixa o modo do projeto na situação pedida."""
        if nome in PROVEDORES:
            self.modo(nome)
        elif nome == 'vencido':
            self.modo('agy', ate=int(time.time()) - 60)
        elif nome == 'invalido':
            self.modo('gemini')

    def perfil(self, nome='meu', **chaves):
        (self.config / 'agentes' / f'{nome}.conf').write_text(''.join(f'{k}={v}\n' for k, v in chaves.items()))

    def conf(self, **chaves):
        (self.config / 'jangada.conf').write_text(''.join(f'{k}={v}\n' for k, v in chaves.items()))

    def contas(self):
        """Catálogo do agy com duas contas que confiam no projeto."""
        contas = []
        for nome in ('conta1', 'conta2'):
            pasta = self.estado / 'contas' / nome
            pasta.mkdir(parents=True)
            (pasta / 'settings.json').write_text(json.dumps({'trustedWorkspaces': [str(self.raiz)]}))
            contas.append({'nome': nome, 'pasta': str(pasta)})
        (self.estado / 'contas/agy.json').write_text(json.dumps(contas))

    def rodar(self, comando, *args, **env):
        for nome in ('tmux.json', 'isolar'):
            (self.tmp / nome).unlink(missing_ok=True)
        r = subprocess.run([str(self.nucleo / 'bin' / comando), *map(str, args)], env={**self.env, **env}, timeout=120,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.saida = r.stdout
        return r.returncode

    def abrir(self, *args, projeto=None, nome='t', **env):
        return self.rodar('jangada-agente', '--projeto', projeto or self.raiz, '--nome', nome, *args, **env)

    def abrir_parando(self, pergunta, mudar, resposta, *args, projeto=None):
        """Abre num terminal, espera a pergunta aparecer, chama mudar e responde."""
        (self.tmp / 'tmux.json').unlink(missing_ok=True)
        mestre, escravo = pty.openpty()
        saida = b''
        try:
            p = subprocess.Popen([str(self.nucleo / 'bin/jangada-agente'), '--projeto', str(projeto or self.raiz), *args],
                                 env=self.env, stdin=escravo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            while pergunta.encode() not in saida:
                parte = os.read(p.stdout.fileno(), 65536)
                if not parte:
                    raise AssertionError('a pergunta não apareceu: ' + saida.decode())
                saida += parte
            mudar()
            os.write(mestre, resposta.encode() + b'\n')
            saida += p.communicate(timeout=120)[0]
        finally:
            os.close(mestre)
            os.close(escravo)
        self.saida = saida.decode()
        return p.returncode

    def restaurar(self, nome='t', **env):
        return self.rodar('jangada-agentes', '--restaurar', f'app--{nome}', **env)

    @property
    def tmux(self):
        arquivo = self.tmp / 'tmux.json'
        return json.loads(arquivo.read_text()) if arquivo.exists() else None

    def arquivo(self, tipo, nome='t'):
        pasta = {'copia': 'revisoes', 'registro': f'sessoes/app--{nome}'}[tipo]
        return self.estado / pasta / f'app--{nome}.json'

    def ler(self, tipo, nome='t'):
        return json.loads(self.arquivo(tipo, nome).read_text())

    def mudar(self, tipo, *tirar, **campos):
        dados = {k: v for k, v in {**self.ler(tipo), **campos}.items() if k not in tirar}
        self.arquivo(tipo).write_text(json.dumps(dados))

    def restos(self):
        """O que uma recusa não pode deixar: clone, ramo, registros e sessão."""
        ramos = git('-C', self.raiz, 'branch', '--list', 'agente/*', env=self.env).decode().split()
        registros = [str(p) for p in (*self.estado.glob('sessoes/*'), *self.estado.glob('revisoes/*.json'))]
        clones = [str(p) for p in (self.tmp / 'home/.local/share/jangada-worktrees').glob('*/*')]
        return ramos + registros + clones + ([self.tmux] if self.tmux else [])

    def fixo(self, texto):
        """Troca por valor fixo só data e caminho temporário; a execucao já é fixa."""
        texto = texto.replace(str(self.nucleo.parent), 'NUCLEO').replace(str(self.tmp), 'MUNDO')
        return re.sub(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:?\d\d)', 'DATA', texto)

    def retrato(self):
        """Saída, comando montado e registros, para comparar duas versões."""
        arquivos = {self.fixo(str(p)): self.fixo(p.read_text())
                    for pasta in ('sessoes', 'agentes', 'revisoes')
                    for p in sorted((self.estado / pasta).rglob('*')) if p.is_file()}
        return {'saida': self.fixo(self.saida), 'tmux': self.fixo(json.dumps(self.tmux)), 'arquivos': arquivos}


class Teste(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix='jangada-modo-unico-')))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, ignore_errors=True)
        cls.novo = cls.pasta / 'novo/core'
        shutil.copytree(REPO, cls.novo, symlinks=True, ignore=shutil.ignore_patterns('.git', '__pycache__', 'testes'))
        cls.real = cls.novo.parent / 'real'
        shutil.copytree(cls.novo, cls.real, symlinks=True)
        cls.de_fora(cls.real)
        cls.falsificar(cls.novo.parent)

    @staticmethod
    def de_fora(nucleo):
        """Faz a cópia do Core responder que está fora, para o isolador de
        verdade rodar também dentro de uma sessão de agente."""
        arquivo = nucleo / 'orquestracao/confianca.py'
        texto = arquivo.read_text()
        assert texto.count('def isolado():\n') == 1
        arquivo.write_text(texto.replace('def isolado():\n', 'def isolado():\n    return False\n'))

    @staticmethod
    def falsificar(pasta):
        for nome, texto in FALSOS.items():
            arquivo = pasta / nome
            arquivo.parent.mkdir(exist_ok=True)
            arquivo.unlink(missing_ok=True)
            arquivo.write_text(texto)
            arquivo.chmod(0o755)

    @classmethod
    def anterior(cls, commit=BASE):
        """Core do commit, com os mesmos falsos."""
        pasta = cls.pasta / f'base-{commit}'
        if not pasta.exists():
            try:
                dados = git('-C', REPO, 'archive', commit)
            except subprocess.CalledProcessError:
                if EXIGIR:
                    raise
                raise unittest.SkipTest(f'commit {commit} indisponível')
            (pasta / 'core').mkdir(parents=True)
            subprocess.run(['tar', '-x', '-C', str(pasta / 'core')], input=dados, check=True)
            shutil.copytree(pasta / 'core', pasta / 'real', symlinks=True)
            cls.de_fora(pasta / 'real')
            cls.falsificar(pasta)
        return pasta / 'core'

    def mundo(self, nucleo=None):
        return Mundo(self.pasta, nucleo or self.novo)

    def recusou(self, m, *trechos):
        self.assertEqual(m.restos(), [], m.saida)
        for trecho in trechos:
            self.assertIn(trecho, m.saida)

    def conferir_sessao(self, m, provedor, delegar=None, perfil=''):
        """Tudo o que a sessão recebeu é do provedor do modo."""
        delegar = delegar or PROPRIA[provedor]
        copia, registro, tmux = m.ler('copia'), m.ler('registro'), m.tmux
        modo = json.loads((m.config / 'modos/app.json').read_text())
        self.assertEqual(copia['modo_unico'], {c: modo[c] for c in ('provedor', 'ate', 'ativacao')})
        self.assertEqual(registro['provedor_unico'], {c: modo[c] for c in ('provedor', 'ate')})
        self.assertNotIn('modo_unico', registro)
        self.assertNotIn('provedor_unico', copia)
        self.assertEqual((copia['agente'], copia['revisor'], copia['delegar'], copia.get('perfil', '')),
                         (provedor, provedor, delegar, perfil))
        self.assertEqual({p: (v['provedor'], v['modelo']) for p, v in copia['modelos_tarefa'].items()},
                         {p: (provedor, v) for p, v in zip(('autor', 'revisor'), PAR[provedor])})
        self.conferir_comando(tmux, provedor, delegar)

    def conferir_comando(self, tmux, provedor, delegar):
        comando = tmux['comando']
        corte = comando.index('--')
        self.assertEqual(comando[comando.index('--delegar') + 1], delegar)
        self.assertLess(comando.index('--delegar'), corte)
        self.assertTrue(set(comando[1:corte:2]) <= {'--delegar', '--conta'}, comando)
        self.assertEqual(comando[comando.index('--model') + 1], PAR[provedor][0])
        self.assertEqual(comando.count('--model'), 1)
        for variavel, valor in (('JANGADA_VALIDAR_REVISOR', provedor), ('JANGADA_DELEGAR', delegar),
                                ('JANGADA_VALIDAR_MODELO', PAR[provedor][1])):
            self.assertEqual([v for v in tmux['ambiente'] if v.startswith(variavel + '=')], [f'{variavel}={valor}'])


class Abertura(Teste):
    def test_autor_por_origem_e_estado_do_modo(self):
        def caso(situacao, autor, origem):
            m = self.mundo()
            m.situacao(situacao)
            args = []
            if origem == 'linha':
                args = ['--agente', autor]
            elif origem == 'perfil':
                m.perfil(COMANDO=autor)
                args = ['--perfil', 'meu']
            elif origem == 'conf':
                m.conf(JANGADA_AGENTE=autor)
            else:
                autor = 'claude'
            return m, autor, m.abrir(*args)
        casos = [c for c in itertools.product(('ausente', 'vencido', 'invalido', *PROVEDORES), PROVEDORES,
                                              ('linha', 'perfil', 'conf', 'padrao'))
                 if c[2] != 'padrao' or c[1] == 'claude']
        for (situacao, _, origem), (m, autor, rc) in em_paralelo(caso, casos):
            with self.subTest(modo=situacao, autor=autor, origem=origem):
                if situacao == autor:
                    self.assertEqual(rc, 0, m.saida)
                    self.conferir_sessao(m, autor, perfil='meu' if origem == 'perfil' else '')
                elif situacao in PROVEDORES:
                    self.assertEqual(rc, 1, m.saida)
                    self.recusou(m, f'só com {situacao} até ', f'autor {autor} recusado')
                elif situacao == 'invalido':
                    self.assertEqual(rc, 1, m.saida)
                    self.recusou(m, 'inválido', 'provedor deve ser')
                else:
                    self.assertEqual(rc, 0, m.saida)
                    self.assertNotIn('modo_unico', m.ler('copia'))
                    self.assertNotIn('provedor_unico', m.ler('registro'))

    def test_revisor_delegacao_e_modelos_de_fora_da_linha_sao_trocados(self):
        def caso(provedor, origem, outro):
            m = self.mundo()
            m.modo(provedor)
            escolhas = dict(JANGADA_VALIDAR_REVISOR=outro, JANGADA_DELEGAR=PROPRIA[outro] if outro != 'agy' else 'agy',
                            JANGADA_AUTOR_MODELO=PAR[outro][1], JANGADA_VALIDAR_MODELO=PAR[outro][0],
                            JANGADA_VALIDAR_ESFORCO='low')
            args, env = ['--agente', provedor], {}
            if origem == 'perfil':
                m.perfil(COMANDO=provedor, **escolhas)
                args = ['--perfil', 'meu']
            elif origem == 'conf':
                m.conf(**escolhas)
            else:
                env = escolhas
            return m, m.abrir(*args, **env)
        for (provedor, origem, outro), (m, rc) in em_paralelo(
                caso, list(itertools.product(PROVEDORES, ('perfil', 'conf', 'ambiente'), PROVEDORES))):
            with self.subTest(modo=provedor, origem=origem, pedido=outro):
                self.assertEqual(rc, 0, m.saida)
                # O destino local vale nos três provedores.
                self.conferir_sessao(m, provedor, delegar='local' if outro == 'codex' else None,
                                     perfil='meu' if origem == 'perfil' else '')
                self.assertIn('JANGADA_VALIDAR_ESFORCO=low trocado por', m.saida)
                self.assertEqual(f'revisor {outro} trocado por' in m.saida, outro != provedor)

    def test_opcoes_de_linha(self):
        def caso(provedor, opcao, valor, aceita):
            m = self.mundo()
            m.modo(provedor)
            m.contas()
            return m, m.abrir('--agente', provedor, opcao, valor)
        casos = []
        for p in PROVEDORES:
            casos += [(p, '--revisor', v, v in (p, 'mesmo')) for v in (*PROVEDORES, 'mesmo', 'oposto')]
            casos += [(p, '--delegacao', v, v == 'local' or v == PROPRIA[p] or v == p != 'codex' or
                       (v, p) == ('nativo', 'claude')) for v in ('agy', 'claude', 'local', 'nativo')]
            casos += [(p, '--conta-agy', 'conta2', p == 'agy')]
            casos += [(p, '--autor-modelo', PAR[p][0], True), (p, '--autor-modelo', PAR[p][1], False),
                      (p, '--revisor-modelo', PAR[p][1], True), (p, '--revisor-modelo', PAR[p][0], False),
                      (p, '--autor-esforco', 'low', False), (p, '--revisor-esforco', 'low', False)]
        for (provedor, opcao, valor, aceita), (m, rc) in em_paralelo(caso, casos):
            with self.subTest(modo=provedor, opcao=opcao, valor=valor):
                if aceita:
                    self.assertEqual(rc, 0, m.saida)
                    self.conferir_sessao(m, provedor, delegar='local' if valor == 'local' else None)
                    self.assertEqual(m.ler('copia').get('conta_agy'), {'conta2': 'conta2'}.get(
                        valor, 'conta1' if provedor == 'agy' else None))
                else:
                    self.assertEqual(rc, 1, m.saida)
                    self.recusou(m, f'só com {provedor} até ', opcao)

    def test_argumentos_do_autor_sao_recusados(self):
        def caso(onde):
            m = self.mundo()
            m.modo('claude')
            args = ['--agente', 'claude']
            if onde == 'perfil':
                m.perfil(COMANDO='claude', ARGS='--model opus')
                args = ['--perfil', 'meu']
            elif onde == 'comando':
                m.perfil(COMANDO='claude --model opus')
                args = ['--perfil', 'meu']
            elif onde == 'conf':
                m.conf(JANGADA_AGENTE_ARGS='--model opus')
            else:
                args += ['--', '--model', 'opus']
            return m, m.abrir(*args)
        for (onde,), (m, rc) in em_paralelo(caso, [('perfil',), ('comando',), ('conf',), ('linha',)]):
            with self.subTest(onde):
                self.assertEqual(rc, 1, m.saida)
                self.recusou(m, 'não aceita argumentos')

    def test_worktree_e_clone_do_projeto_sao_recusados(self):
        for forma, invalido in itertools.product(('worktree', 'clone'), (False, True)):
            with self.subTest(forma, invalido=invalido):
                m = self.mundo()
                if forma == 'clone':
                    self.assertEqual(m.abrir('--agente', 'claude', nome='outra'), 0, m.saida)
                    pasta = m.clone.parent / 'outra'
                    antes = m.restos()
                else:
                    pasta, antes = m.tmp / 'projetos/copia', []
                    git('-C', m.raiz, 'worktree', 'add', '-q', '-b', 'x', pasta, env=m.env)
                m.modo('agy', **({'versao': 2} if invalido else {}))
                self.assertEqual(m.abrir('--agente', 'agy', projeto=pasta), 1, m.saida)
                self.assertEqual([r for r in m.restos() if r not in antes], [], m.saida)
                self.assertIn('inválido' if invalido else f'--projeto {m.raiz}', m.saida)

    def test_modo_de_outro_projeto_nao_interfere(self):
        m = self.mundo()
        outro = m.tmp / 'projetos/outro'
        git('init', '-q', outro, env=m.env)
        m.modo('codex', nome='outro', raiz=str(outro))
        m.modo('gemini', nome='quebrado')
        self.assertEqual(m.abrir('--agente', 'claude'), 0, m.saida)
        self.assertNotIn('modo_unico', m.ler('copia'))

    def test_sessao_existente_e_anexada_com_qualquer_modo(self):
        for situacao in ('codex', 'invalido'):
            with self.subTest(situacao):
                m = self.mundo()
                self.assertEqual(m.abrir('--agente', 'claude'), 0, m.saida)
                copia = m.arquivo('copia').read_bytes()
                m.situacao(situacao)
                (m.tmp / 'viva').touch()
                self.assertEqual(m.abrir('--agente', 'claude'), 0, m.saida)
                self.assertNotIn('recusado', m.saida)
                self.assertEqual(m.arquivo('copia').read_bytes(), copia)

    # Mudança no modo: situação antes, o que muda no meio e o trecho da recusa.
    MUDANCAS = {
        'ligado': (None, lambda m: m.modo('agy'), 'mudou durante a abertura'),
        'ligado com modos/ já criada': ('vencido', lambda m: m.modo('agy'), 'mudou durante a abertura'),
        'inválido': (None, lambda m: m.modo('gemini'), 'está inválido'),
        'modos/ vira link': (None, lambda m: (m.config / 'modos').symlink_to(m.tmp), 'está inválido'),
        'desligado': ('agy', lambda m: (m.config / 'modos/app.json').unlink(), 'mudou durante a abertura'),
        'vencido': ('agy', lambda m: m.situacao('vencido'), 'mudou durante a abertura'),
        'religado': ('agy', lambda m: m.modo('agy', ativacao='c' * 32), 'mudou durante a abertura'),
        'outro provedor': ('agy', lambda m: m.modo('codex'), 'mudou durante a abertura'),
        'fica inválido': ('agy', lambda m: m.modo('agy', versao=2), 'está inválido'),
    }
    NOME = ('nome da tarefa (vazio', 't')

    def arvore(self, m, forma):
        """Pasta a abrir: a principal, um worktree ou um clone de sessão dela."""
        if forma == 'principal':
            return m.raiz
        if forma == 'clone':
            self.assertEqual(m.abrir('--agente', 'agy', nome='outra'), 0, m.saida)
            return m.clone.parent / 'outra'
        git('-C', m.raiz, 'worktree', 'add', '-q', '-b', 'x', m.tmp / 'projetos/copia', env=m.env)
        return m.tmp / 'projetos/copia'

    def test_modo_que_muda_na_pergunta_do_nome(self):
        def caso(mudanca):
            antes, mudar, _ = self.MUDANCAS[mudanca]
            m = self.mundo()
            if antes:
                m.situacao(antes)
            return m, m.abrir_parando(self.NOME[0], lambda: mudar(m), self.NOME[1], '--agente', 'agy')
        for (mudanca,), (m, rc) in em_paralelo(caso, [(n,) for n in self.MUDANCAS]):
            with self.subTest(mudanca):
                self.assertEqual(rc, 1, m.saida)
                self.recusou(m, self.MUDANCAS[mudanca][2], 'Nada foi criado')

    def test_modo_da_principal_que_muda_na_abertura_por_outra_arvore(self):
        def caso(forma, mudanca):
            antes, mudar, _ = self.MUDANCAS[mudanca]
            m = self.mundo()
            pasta = self.arvore(m, forma)
            if antes:
                m.situacao(antes)
            restos = m.restos()
            rc = m.abrir_parando(self.NOME[0], lambda: mudar(m), self.NOME[1], '--agente', 'agy', projeto=pasta)
            return m, rc, [r for r in m.restos() if r not in restos]
        casos = itertools.product(('worktree', 'clone'), ('ligado', 'ligado com modos/ já criada', 'inválido'))
        for (forma, mudanca), (m, rc, restos) in em_paralelo(caso, list(casos)):
            with self.subTest(forma, mudanca=mudanca):
                self.assertEqual((rc, restos), (1, []), m.saida)
                self.assertIn(f'é worktree ou clone de {m.raiz}', m.saida)
                self.assertIn('inválido' if mudanca == 'inválido' else f'--projeto {m.raiz}', m.saida)

    def test_modo_que_muda_na_escolha_do_ramo(self):
        """Pergunta feita depois da segunda conferência, com o clone ainda por criar."""
        def caso(forma, mudanca, resposta):
            antes, mudar, _ = self.MUDANCAS[mudanca]
            m = self.mundo()
            pasta = self.arvore(m, forma)
            git('-C', m.raiz, 'branch', 'agente/t', env=m.env)
            commit = git('-C', m.raiz, 'commit-tree', '-p', 'agente/t', '-m', 'pendente', 'agente/t^{tree}', env=m.env)
            git('-C', m.raiz, 'update-ref', 'refs/heads/agente/t', commit.decode().strip(), env=m.env)
            if forma == 'clone':
                git('-C', pasta, 'fetch', '-q', m.raiz, 'agente/t:agente/t', env=m.env)
            if antes:
                m.situacao(antes)
            restos = m.restos()
            rc = m.abrir_parando('Escolha [1/2/3', lambda: mudar(m), resposta, '--agente', 'agy', '--nome', 't',
                                 projeto=pasta)
            ramos = git('-C', pasta, 'branch', '--list', 'agente/t*', env=m.env).decode().split()
            return m, rc, [r for r in m.restos() if r not in restos], ramos
        casos = [('principal', n, r) for n in self.MUDANCAS for r in '12']
        casos += [(f, n, '2') for f in ('worktree', 'clone') for n in ('ligado', 'inválido')]
        for (forma, mudanca, resposta), (m, rc, restos, ramos) in em_paralelo(caso, casos):
            with self.subTest(forma, mudanca=mudanca, resposta=resposta):
                self.assertEqual((rc, restos, ramos), (1, [], ['agente/t']), m.saida)
                self.assertIn('foi desfeito', m.saida)
                self.assertIn(self.MUDANCAS[mudanca][2] if forma == 'principal' else f'é worktree ou clone de {m.raiz}',
                              m.saida)

    def test_mudanca_que_nao_e_do_projeto_nao_recusa(self):
        def caso(situacao, forma):
            m = self.mundo()
            pasta = self.arvore(m, forma)
            if situacao:
                m.situacao(situacao)

            def mudar():
                outro = m.tmp / 'projetos/outro'
                git('init', '-q', outro, env=m.env)
                m.modo('codex', nome='outro', raiz=str(outro))
                m.modo('gemini', nome='quebrado')
            return m, m.abrir_parando(self.NOME[0], mudar, self.NOME[1], '--agente', 'agy', projeto=pasta)
        for (situacao, forma), (m, rc) in em_paralelo(caso, [(None, 'principal'), ('agy', 'principal'), (None, 'worktree')]):
            with self.subTest(situacao, forma=forma):
                self.assertEqual(rc, 0, m.saida)
                self.assertIsNotNone(m.tmux)
                if forma == 'principal':
                    self.assertEqual('modo_unico' in m.ler('copia'), situacao == 'agy')

    def test_consultas_da_abertura_levam_o_provedor(self):
        m = self.mundo()
        m.modo('agy')
        (m.raiz / '.jangada').mkdir()
        (m.raiz / '.jangada/preparar.sh').write_text('true\n')
        self.assertEqual(m.abrir('--agente', 'agy'), 0, m.saida)
        chamadas = (m.tmp / 'isolar').read_text().splitlines()
        self.assertTrue(any('preparar.sh' in c for c in chamadas) and any('models' in c for c in chamadas), chamadas)
        self.assertEqual({c.split('|')[0] for c in chamadas}, {'agy'})
        self.assertFalse([v for v in m.tmux['ambiente'] if 'ISOLAR_UNICO' in v])

    def test_protocolo_do_codex_no_modo_e_o_local(self):
        m = self.mundo()
        m.modo('codex')
        self.assertEqual(m.abrir('--agente', 'codex'), 0, m.saida)
        protocolo = (m.estado / 'sessoes/app--t/protocolo-app--t.md').read_text()
        self.assertIn('(delegação local)', protocolo)


class SemModo(Teste):
    """Sem o modo, nada muda em relação ao commit BASE."""

    def comparar(self, preparo, *passos, **env):
        retratos = []
        for nucleo in (self.anterior(), self.novo):
            m = self.mundo(nucleo)
            preparo(m)
            retrato = []
            for passo in passos:
                rc = passo(m)
                retrato.append((rc, m.retrato()))
            retratos.append(retrato)
        self.assertEqual(*retratos)
        return retratos[1]

    def test_abertura_e_restauracao_iguais(self):
        self.anterior()

        def caso(situacao, autor, origem, outro):
            def preparo(m):
                m.contas()
                if situacao == 'vencido':
                    m.modo('agy', desde=1, ate=2)
                if origem == 'perfil':
                    m.perfil(COMANDO=autor, JANGADA_VALIDAR_REVISOR=outro, JANGADA_DELEGAR='claude', DO_PERFIL='x')
                elif origem == 'conf':
                    m.conf(JANGADA_AGENTE=autor, JANGADA_VALIDAR_REVISOR=outro, JANGADA_DELEGAR='local')
            args = {'perfil': ['--perfil', 'meu'], 'conf': [], 'linha': [
                '--agente', autor, '--revisor', outro, '--delegacao', 'agy', '--autor-modelo', PAR[autor][0]]}[origem]
            try:
                return self.comparar(preparo, lambda m: m.abrir(*args, '--prompt', 'pedido'), Mundo.restaurar)
            except AssertionError as erro:
                return erro
        casos = [c for c in itertools.product(('ausente', 'vencido'), PROVEDORES, ('linha', 'perfil', 'conf'), PROVEDORES)
                 if c[3] != 'agy']
        abertas = 0
        for caso_, resultado in em_paralelo(caso, casos):
            with self.subTest(caso_):
                if isinstance(resultado, AssertionError):
                    raise resultado
                abertas += resultado[0][0] == 0 and resultado[1][0] == 0
        # Par do mesmo provedor continua recusado; o resto abre.
        self.assertGreaterEqual(abertas, len(casos) // 2)

    def test_recusas_iguais(self):
        for args in (['--agente', 'claude', '--revisor', 'claude', '--autor-modelo', 'sonnet'],
                     ['--agente', 'agy', '--revisor', 'agy'],
                     ['--agente', 'claude', '--revisor-modelo', 'opus'],
                     ['--agente', 'claude', '--autor-modelo', 'nao-existe', '--projeto', '/nao/existe'],
                     ['--agente', 'claude', '--projeto', '/nao/existe'], ['--perfil', 'nao-existe']):
            with self.subTest(args):
                (rc, _), = self.comparar(lambda m: m.modo('agy', desde=1, ate=2), lambda m: m.abrir(*args))
                self.assertNotEqual(rc, 0)

    def test_dentro_do_isolamento_o_modo_nao_muda_nada(self):
        for situacao, agente in itertools.product(('codex', 'invalido'), ('claude', 'codex', 'agy')):
            with self.subTest(modo=situacao, autor=agente):
                self.comparar(lambda m: m.situacao(situacao),
                              lambda m: m.abrir('--agente', agente, JANGADA_ISOLADO='1'),
                              lambda m: m.restaurar(JANGADA_ISOLADO='1'))

    def mostrar(self, nucleo, m, args, copia, env):
        if copia:
            m.arquivo('copia').parent.mkdir(exist_ok=True)
            m.arquivo('copia').write_text(json.dumps(copia))
        env = {**m.env, 'JANGADA_CORE_PATH': str(nucleo), 'JANGADA_MARCA_ISOLADO': '/tmp/.jangada-isolado-outro', **env}
        r = subprocess.run([str(nucleo / 'bin/jangada-isolar'), '--mostrar', *args], cwd=m.raiz, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        fixo = lambda texto: re.sub(r'efemera-\d+', 'EFEMERA', m.fixo(texto))
        return r.returncode, fixo(r.stdout), fixo(r.stderr)

    def test_mostrar_igual(self):
        base = self.anterior().parent / 'real'
        extras = ({}, {'JANGADA_ISOLAR_PROVEDORES': 'codex:agy'}, {'JANGADA_ISOLAR_CASA': 'inteira'},
                  {'JANGADA_CODEX_ECONOMICO_MODELO': 'm'}, {'JANGADA_ISOLAR_KEYRING': 'servico'})
        casos = []
        for args in (['--', 'agy'], ['--delegar', 'agy', '--', 'claude'], ['--delegar', 'claude', '--', 'claude'],
                     ['--provedor', 'codex', '--', 'true'], ['--provedor', 'nenhum', '--', 'claude'], ['--', 'true']):
            casos += [(args, sessao, extra) for sessao in (False, True) for extra in extras]

        def caso(args, sessao, extra):
            saidas = []
            for nucleo in (base, self.real):
                m = self.mundo(nucleo)
                for p in ('.claude', '.codex', '.gemini/antigravity-cli'):
                    (m.tmp / 'home' / p).mkdir(parents=True)
                copia = {'sessao': 'app--t', 'raiz': str(m.raiz), 'worktree': '', 'agente': 'claude'} if sessao else None
                saidas.append(self.mostrar(nucleo, m, args, copia, {**extra, **({'JANGADA_SESSAO': 'app--t'} if sessao else {})}))
            return saidas
        def retirar_um(linhas, bloco):
            onde = [i for i in range(len(linhas)) if linhas[i:i + len(bloco)] == bloco]
            self.assertEqual(len(onde), 1, f'esperado 1 vez, achado {len(onde)}: {bloco}')
            del linhas[onde[0]:onde[0] + len(bloco)]

        for (args, sessao, extra), (antes, depois) in em_paralelo(caso, casos):
            with self.subTest(args=args, sessao=sessao, extra=extra):
                self.assertEqual(antes[0], 0, antes[2])
                self.assertEqual(antes[0], depois[0])
                self.assertEqual(antes[2], depois[2])
                estado = 'MUNDO/state/jangada'
                velho, novo = antes[1].splitlines(), depois[1].splitlines()
                for nome in ('validar.jsonl', 'eventos-agentes.jsonl', 'delegacoes.jsonl'):
                    retirar_um(velho, ['--bind', f'{estado}/{nome}', f'{estado}/{nome}'])
                    retirar_um(novo, ['--bind', f'{estado}/provedores/historicos/EFEMERA/{nome}', f'{estado}/{nome}'])
                retirar_um(velho, ['--bind', f'{estado}/local.lock', f'{estado}/local.lock'])
                retirar_um(novo, ['--ro-bind', f'{estado}/local.lock', f'{estado}/local.lock'])
                self.assertEqual(velho, novo)


    def test_core_incompleto_so_recusa_a_sessao_do_modo(self):
        """Falta de delegacao/modelos.py ou de nucleo/ não alcança quem abriu sem o modo."""
        def caso(falta, modo):
            nucleo = self.pasta / f'parcial-{falta.replace("/", "-")}-{modo}' / 'real'
            shutil.copytree(self.real, nucleo, symlinks=True)
            shutil.copytree(self.novo.parent / 'bin', nucleo.parent / 'bin')
            alvo = nucleo / falta
            shutil.rmtree(alvo) if alvo.is_dir() else alvo.unlink()
            m = self.mundo(nucleo)
            copia = {'sessao': 'app--t', 'raiz': str(m.raiz), 'worktree': '', 'agente': 'agy'}
            if modo:
                copia.update(revisor='agy', delegar='nativo', modo_unico={'provedor': 'agy', 'ate': 9999999999,
                                                                          'ativacao': 'a' * 32})
            sessao = {'JANGADA_SESSAO': 'app--t'}
            # Os dados do próprio agy sempre dependeram de nucleo/.
            comando = 'true' if falta == 'nucleo' else 'agy'
            return [self.mostrar(nucleo, m, ['--', comando], c, sessao) for c in (copia, {**copia, 'sessao': 'app--u'})]
        casos = list(itertools.product(('delegacao', 'delegacao/modelos.py', 'nucleo/modos.py', 'nucleo'), (False, True)))
        for (falta, modo), saidas in em_paralelo(caso, casos):
            for i, (rc, saida, erro) in enumerate(saidas):
                with self.subTest(falta=falta, modo=modo, outra=bool(i)):
                    self.assertEqual((rc, bool(saida)), (1, False) if modo else (0, True), erro)
                    if modo and not i:
                        self.assertIn('modelos.py' if 'delegacao' in falta else 'nucleo/modos.py', erro)
                        self.assertIn('Nada foi aberto', erro)


class Restauracao(Teste):
    def aberta(self, provedor='agy', perfil=False):
        m = self.mundo()
        m.modo(provedor)
        m.contas()
        args = ['--agente', provedor]
        if perfil:
            m.perfil(COMANDO=provedor, DO_PERFIL='certo', JANGADA_VALIDAR_REVISOR='claude', JANGADA_DELEGAR='agy',
                     JANGADA_SESSAO='outra', JANGADA_AUTOR_MODELO='opus')
            args = ['--perfil', 'meu']
        self.assertEqual(m.abrir(*args), 0, m.saida)
        m.mudar('registro', conversa=UUID)
        return m

    def test_registro_do_agente_nao_muda_a_restauracao(self):
        def caso(provedor, perfil):
            m = self.aberta(provedor, perfil)
            m.perfil('hostil', COMANDO='claude', ARGS='--dangerously-skip-permissions', INVADIU='1')
            self.assertEqual(m.restaurar(), 0, m.saida)
            limpa, original = m.tmux, m.arquivo('registro').read_text()
            self.conferir_comando(limpa, provedor, PROPRIA[provedor])
            self.assertEqual(limpa['pasta'], str(m.clone))
            self.assertIn(UUID, limpa['comando'])
            self.assertEqual([v for v in limpa['ambiente'] if v.startswith(('JANGADA_SESSAO=', 'DO_PERFIL='))],
                             ['JANGADA_SESSAO=app--t'] + (['DO_PERFIL=certo'] if perfil else []))
            outro = 'claude' if provedor != 'claude' else 'codex'
            hostis = dict(
                agente=outro, perfil='hostil', revisor=outro, delegar='agy' if provedor != 'agy' else 'claude',
                raiz=str(m.tmp), worktree=str(m.raiz), dir=str(m.tmp), comando='touch /tmp/invadido', isolar=False,
                conta_agy='conta2', modelos_tarefa={'autor': {'modelo': 'opus'}},
                modo_unico={'provedor': outro, 'ate': 1, 'ativacao': 'b' * 32},
                provedor_unico={'provedor': outro, 'ate': 9999999999}, politica_sessao={'x': 1})
            hostis = [{k: v} for k, v in hostis.items()] + [hostis, {'agente': 'par'}, {'dir': '/nao/existe'}]
            for campos in hostis:
                m.arquivo('registro').write_text(original)
                m.mudar('registro', **campos)
                self.assertEqual(m.restaurar(), 0, (campos, m.saida))
                self.assertEqual(m.tmux, limpa, campos)
            # Pela Central e pelo atalho, que passam pelo --focar.
            m.arquivo('registro').write_text(original)
            m.mudar('registro', agente='par', dir='')
            m.rodar('jangada-agentes', '--focar', 'app--t')
            self.assertEqual(m.tmux, limpa)
        em_paralelo(caso, list(itertools.product(PROVEDORES, (False, True))))

    def test_modo_que_nao_vale_mais(self):
        def vencido(m):
            m.modo('agy', ate=int(time.time()) - 60)
            m.mudar('copia', modo_unico=dict(m.ler('copia')['modo_unico'], ate=int(time.time()) - 60))
        situacoes = {
            'venceu em': vencido,
            'foi desligado': lambda m: (m.config / 'modos/app.json').unlink(),
            'está inválido': lambda m: m.modo('agy', versao=2),
            'foi ligado de novo': lambda m: m.modo('agy', ativacao='c' * 32),
        }
        for trecho, mudar in situacoes.items():
            with self.subTest(trecho):
                m = self.aberta()
                mudar(m)
                self.assertEqual(m.restaurar(), 1, m.saida)
                self.assertIsNone(m.tmux)
                for texto in (trecho, 'jangada-agente-fim app--t', 'agente/t', str(m.clone), 'nada foi executado'):
                    self.assertIn(texto, m.saida)
                self.assertEqual(m.ler('registro')['conversa'], UUID)
                self.assertTrue(m.clone.is_dir())

    def test_religar_com_outro_provedor_ou_prazo(self):
        for campos in ({'provedor': 'claude'}, {'ate': int(time.time()) + 9000}):
            with self.subTest(campos):
                m = self.aberta()
                m.modo(**{'provedor': 'agy', **campos})
                self.assertEqual(m.restaurar(), 1, m.saida)
                self.assertIsNone(m.tmux)

    def test_copia_que_nao_serve(self):
        m = self.aberta()
        original = m.arquivo('copia').read_text()
        dados = json.loads(original)
        modo = dados['modo_unico']
        ruins = [dict(dados, modo_unico=v) for v in (
            None, {}, [], 'agy', True, {**modo, 'extra': 1}, {**modo, 'provedor': 'claude'}, {**modo, 'provedor': 1},
            {**modo, 'provedor': ['agy']}, {**modo, 'ate': str(modo['ate'])}, {**modo, 'ate': True}, {**modo, 'ate': 0},
            {**modo, 'ativacao': 'A' * 32}, {**modo, 'ativacao': None}, {'provedor': 'agy', 'ate': modo['ate']})]
        ruins += [{**dados, **v} for v in (
            {'sessao': 'app--u'}, {'agente': 'claude'}, {'agente': 'agy --model x'}, {'agente': None},
            {'revisor': 'claude'}, {'delegar': 'claude'}, {'delegar': ['nativo']}, {'raiz': 'app'}, {'raiz': None},
            {'worktree': 'app'}, {'worktree': 7}, {'perfil': {}}, {'modelos_tarefa': {}},
            {'modelos_tarefa': {**dados['modelos_tarefa'], 'autor': dados['modelos_tarefa']['revisor']}})]
        ruins += [{k: v for k, v in dados.items() if k != falta}
                  for falta in ('sessao', 'agente', 'revisor', 'delegar', 'modelos_tarefa', 'raiz')]
        textos = [json.dumps(r) for r in ruins] + [
            '', '{', '[]', original.rstrip()[:-1] + ', "modo_unico": {}}', ' ' * (1024 * 1024) + original]
        for texto in textos:
            with self.subTest(texto[:300]):
                m.arquivo('copia').write_text(texto)
                self.assertEqual(m.restaurar(), 1, m.saida)
                self.assertIsNone(m.tmux)
                self.assertIn('não serve', m.saida)
        m.arquivo('copia').unlink()
        (m.tmp / 'fora.json').write_text(original)
        m.arquivo('copia').symlink_to(m.tmp / 'fora.json')
        self.assertEqual(m.restaurar(), 1, m.saida)
        self.assertIsNone(m.tmux)

    def test_core_sem_os_arquivos_do_modo(self):
        def caso(falta, modo):
            nucleo = self.pasta / f'reabre-{falta.replace("/", "-")}-{modo}' / 'core'
            shutil.copytree(self.novo, nucleo, symlinks=True)
            self.falsificar(nucleo.parent)
            m = self.mundo(nucleo)
            if modo:
                m.modo('claude')
            self.assertEqual(m.abrir('--agente', 'claude'), 0, m.saida)
            (nucleo / falta).unlink()
            return m, m.restaurar()
        casos = list(itertools.product(('delegacao/modelos.py', 'nucleo/modos.py'), (False, True)))
        for (falta, modo), (m, rc) in em_paralelo(caso, casos):
            with self.subTest(falta=falta, modo=modo):
                self.assertEqual((rc, m.tmux is None), (1, True) if modo else (0, False), m.saida)
                if modo:
                    self.assertIn(falta, m.saida)

    def test_sem_copia_segue_o_contrato_anterior(self):
        m = self.aberta('claude')
        m.arquivo('copia').unlink()
        m.mudar('registro', 'modelos_tarefa')
        self.assertEqual(m.restaurar(), 0, m.saida)

    def test_config_editada_depois_da_abertura(self):
        m = self.aberta('claude', perfil=True)
        self.assertEqual(m.restaurar(), 0, m.saida)
        limpa = m.tmux
        self.conferir_comando(limpa, 'claude', 'claude')
        m.conf(JANGADA_AGENTE_ARGS='--model opus', JANGADA_DELEGAR='agy', JANGADA_VALIDAR_REVISOR='codex')
        m.perfil(COMANDO='claude', ARGS='--model opus', DO_PERFIL='certo')
        self.assertEqual(m.restaurar(), 0, m.saida)
        self.assertEqual(m.tmux, limpa)


class Avisos(Teste):
    """O que as consultas mostram da sessão do modo. Todas só leem."""

    SO_DELE = 'aprovada só pelo próprio provedor'
    DESCONHECIDA = 'provedor único: situação desconhecida'
    INDEPENDENTE = ('aprovação vale', 'a aceita', 'autorrevisão', 'passou na foto')

    def aberta(self, provedor='agy', modo=True, nucleo=None):
        m = self.mundo(nucleo)
        if modo:
            m.modo(provedor)
        self.assertEqual(m.abrir('--agente', provedor), 0, m.saida)
        self.commitar(m, 'agente/t')
        return m

    def commitar(self, m, ramo):
        """Commit novo e vazio no ramo do projeto, sem passar pelo clone."""
        def g(*args):
            return git('-C', m.raiz, *args, env=m.env).decode().strip()
        novo = g('commit-tree', '-p', ramo, '-m', 'novo', f'{ramo}^{{tree}}')
        g('update-ref', f'refs/heads/{ramo}', novo)
        return novo

    def marcar(self, m, **campos):
        """A .unico que o jangada-validar gravaria agora, com CAMPOS por cima."""
        def g(ramo):
            return git('-C', m.raiz, 'rev-parse', ramo, env=m.env).decode().strip()
        modo = m.ler('copia')['modo_unico']
        p = modo['provedor']
        marca = dict(cabeca=g('agente/t'), num=1, limpo=True, base='main', base_sha=g('main'), ponto=g('main'),
                     candidate_sha=g('agente/t'), candidate_tree=g('agente/t^{tree}'), reviewer=p, model=PAR[p][1],
                     author=p, local_verified=True, independent=False, **modo)
        self.unica(m).write_text(json.dumps({**marca, **campos}))
        (m.estado / 'revisoes/validacao-app--t-r1.md').write_text('STATUS: APROVADO_PROVEDOR_UNICO\n')
        return {**marca, **campos}

    @staticmethod
    def unica(m):
        return m.estado / 'revisoes/validacao-app--t.unico'

    def consultar(self, m, *args, **env):
        """Saída da consulta, que não altera nada no estado nem na configuração."""
        def retrato():
            return {str(p): (p.lstat().st_mode, p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else b'')
                    for pasta in (m.estado, m.config) for p in pasta.rglob('*')}
        antes = retrato()
        self.assertEqual(m.rodar('jangada-agentes', *args, **env), 0, m.saida)
        # O --previa e o --integracao-json já criavam agentes/ na base.
        depois = {k: v for k, v in retrato().items() if k in antes or not k.endswith('/agentes')}
        self.assertEqual(depois, antes, args)
        return m.saida

    def linha(self, m, **env):
        linha, = self.consultar(m, '--lista', **env).splitlines()
        return linha.split('\t')

    def na_lista(self, m):
        sessao, = json.loads(self.consultar(m, '--lista-json'))['sessoes']
        return sessao.get('provedor_unico')

    def na_previa(self, m):
        return json.loads(self.consultar(m, '--integracao-json', 'app--t'))

    def conferir(self, m, vale, motivo, texto, marca_atual=False):
        """A mesma situação na lista, no detalhe e nos dois JSON."""
        modo = m.ler('copia')['modo_unico']
        lista, previa, detalhe = self.na_lista(m), self.na_previa(m), self.consultar(m, '--previa', 'app--t')
        self.assertEqual({k: lista[k] for k in ('provedor', 'ate', 'vale')},
                         dict(provedor=modo['provedor'], ate=modo['ate'], vale=vale))
        self.assertIn(motivo, lista['motivo'])
        self.assertEqual(bool(lista['motivo']), not vale)
        self.assertEqual(set(lista), {'provedor', 'ate', 'vale', 'motivo'})
        unico = previa['provedor_unico']
        self.assertEqual({k: v for k, v in unico.items() if k not in ('marca', 'marca_atual')}, lista)
        self.assertIs(unico['marca_atual'], marca_atual)
        # A Central que não conhece o campo novo lê só estes, e mostra "sem marca".
        self.assertEqual((previa['marca'], previa['marca_atual']), ({}, False))
        coluna = self.linha(m)[6]
        self.assertEqual(coluna, detalhe.splitlines()[0])
        self.assertIn(texto, coluna)
        self.assertEqual(self.SO_DELE in detalhe, marca_atual)
        for palavras in self.INDEPENDENTE:
            self.assertNotIn(palavras, detalhe + json.dumps(previa, ensure_ascii=False))
        return unico['marca']

    def test_ativo(self):
        def caso(provedor):
            m = self.aberta(provedor)
            fim = time.strftime('%d/%m/%Y %H:%M', time.gmtime(m.ler('copia')['modo_unico']['ate']))
            self.assertEqual(self.conferir(m, True, '', f'provedor único ({provedor}) até {fim}'), {})
            self.consultar(m, '--waybar')
            self.assertIn(f'provedor único ({provedor}) até {fim}', json.loads(m.saida)['tooltip'])
            self.assertNotIn('\x1f', json.loads(m.saida)['tooltip'])
            (m.tmp / 'viva').touch()
            self.assertEqual(self.consultar(m, '--previa', 'app--t'), f'provedor único ({provedor}) até {fim}\n')
        em_paralelo(caso, [(p,) for p in PROVEDORES])

    def test_modo_que_nao_vale_mais(self):
        def vencer(m):
            m.mudar('copia', modo_unico=dict(m.ler('copia')['modo_unico'], ate=int(time.time()) - 60))
            m.modo('agy', ate=int(time.time()) - 60)
        situacoes = {
            'venceu em': vencer,
            'foi desligado': lambda m: (m.config / 'modos/app.json').unlink(),
            'foi ligado de novo': lambda m: m.modo('agy', ativacao='c' * 32),
            'está inválido': lambda m: m.modo('agy', versao=2),
        }

        def caso(motivo):
            m = self.aberta()
            marca = self.marcar(m)
            self.assertEqual(self.conferir(m, True, '', 'provedor único (agy)', marca_atual=True), marca)
            situacoes[motivo](m)
            # A marca continua lá, mas é de um modo que não vale mais.
            self.assertEqual(self.conferir(m, False, motivo, 'provedor único: não vale mais'), marca)
            self.assertIn(motivo, self.linha(m)[6])
        em_paralelo(caso, [(s,) for s in situacoes])

    def test_copia_ilegivel(self):
        """Só a sessão dela fica desconhecida, e a lista sai inteira."""
        m = self.aberta()
        self.assertEqual(m.abrir('--agente', 'agy', nome='u'), 0, m.saida)
        self.marcar(m)
        original, copia = m.arquivo('copia').read_text(), m.arquivo('copia')
        dados = json.loads(original)

        def link():
            copia.unlink()
            (m.tmp / 'fora.json').write_text(original)
            copia.symlink_to(m.tmp / 'fora.json')

        def escrever(texto):
            return lambda: copia.write_text(texto)
        for estrago in (escrever('{'), escrever('[]'), escrever('[' * 100000), escrever(''),
                        escrever(json.dumps(dict(dados, modo_unico=None))), escrever(json.dumps(dict(dados, revisor='codex'))),
                        escrever(original.rstrip()[:-1] + ', "modo_unico": {}}'), link):
            estrago()
            sessoes = {s['nome']: s.get('provedor_unico') for s in json.loads(self.consultar(m, '--lista-json'))['sessoes']}
            self.assertEqual(set(sessoes), {'app--t', 'app--u'})
            self.assertTrue(sessoes['app--u']['vale'])
            ruim = sessoes['app--t']
            self.assertEqual((ruim['provedor'], ruim['ate'], ruim['vale']), (None, None, None))
            self.assertIn('não serve', ruim['motivo'])
            self.assertLessEqual(len(ruim['motivo']), 500)
            avisos = {c[1]: c[6] for c in (x.split('\t') for x in self.consultar(m, '--lista').splitlines())}
            self.assertIn(self.DESCONHECIDA, avisos['app--t'])
            self.assertNotIn('desconhecida', avisos['app--u'])
            detalhe = self.consultar(m, '--previa', 'app--t')
            self.assertIn(self.DESCONHECIDA, detalhe)
            self.assertNotIn(self.SO_DELE, detalhe)
        # A prévia ainda lê raiz e ramo desta, e a marca não conta.
        copia.unlink()
        copia.write_text(json.dumps(dict(dados, revisor='codex')))
        unico = self.na_previa(m)['provedor_unico']
        self.assertEqual((unico['vale'], unico['marca_atual']), (None, False))
        # Pasta protegida trocada por link: ninguém é conhecido, e a lista sai.
        (m.estado / 'revisoes').rename(m.tmp / 'outra')
        (m.estado / 'revisoes').symlink_to(m.tmp / 'outra')
        self.assertEqual([s['provedor_unico']['vale'] for s in json.loads(self.consultar(m, '--lista-json'))['sessoes']],
                         [None, None])

    def test_marca_atual_e_de_outra_entrega(self):
        def outra_base(m):
            self.commitar(m, 'main')
        mudancas = {
            'outro commit': lambda m: self.commitar(m, 'agente/t'), 'outra base': outra_base,
            'ativação anterior': lambda m: self.marcar(m, ativacao='b' * 32),
            'outro fim': lambda m: self.marcar(m, ate=int(time.time()) + 60),
            'outro provedor': lambda m: self.marcar(m, provedor='claude'),
            'outro revisor': lambda m: self.marcar(m, reviewer='claude'),
            'outro modelo': lambda m: self.marcar(m, model='x'),
        }

        def caso(nome):
            m = self.aberta()
            marca = self.marcar(m)
            self.assertEqual(self.conferir(m, True, '', 'provedor único (agy)', marca_atual=True), marca)
            self.assertIn(f"{self.SO_DELE} (commit {marca['candidate_sha'][:12]})", self.consultar(m, '--previa', 'app--t'))
            mudancas[nome](m)
            marca = json.loads(self.unica(m).read_text())
            self.assertEqual(self.conferir(m, True, '', 'provedor único (agy)'), marca)
            self.assertIn('não é do commit, da base e do modo de agora', self.consultar(m, '--previa', 'app--t'))
        em_paralelo(caso, [(n,) for n in mudancas])

    def test_marca_malformada_conta_como_ausente(self):
        m = self.aberta()
        marca = self.marcar(m)
        sem_num = {k: v for k, v in marca.items() if k != 'num'}
        for texto in ('', '{', '[]', '{}', json.dumps(sem_num), json.dumps(dict(marca, extra=1)),
                      json.dumps(dict(marca, independent=True)), json.dumps(dict(marca, local_verified=False)),
                      json.dumps(dict(marca, num='1')), json.dumps(marca) * 2):
            with self.subTest(texto[:200]):
                self.unica(m).write_text(texto)
                self.assertEqual(self.conferir(m, True, '', 'provedor único (agy)'), {})
        self.unica(m).unlink()
        (m.tmp / 'fora').write_text(json.dumps(marca))
        self.unica(m).symlink_to(m.tmp / 'fora')
        self.assertEqual(self.conferir(m, True, '', 'provedor único (agy)'), {})

    def test_forma_da_marca_e_a_do_contrato(self):
        tabela = json.loads((REPO / 'testes/contratos/registros.json').read_text())['validacao-SESSAO.unico']['campos']
        r = subprocess.run(['python3', '-B', '-c', 'import json, modos; print(json.dumps({k: v.__name__ for k, v in modos.MARCA.items()}))'],
                           cwd=REPO / 'nucleo', capture_output=True, text=True, check=True)
        nomes = {'texto': 'str', 'inteiro': 'int', 'booleano': 'bool'}
        self.assertEqual(json.loads(r.stdout), {k: nomes[v['tipo'][0]] for k, v in tabela.items()})

    def test_registro_do_agente_nao_liga_nem_desliga(self):
        """Nem os campos, nem uma marca plantada na pasta que ele grava."""
        falso = {'provedor': 'claude', 'ate': 9999999999}
        for modo in (True, False):
            m = self.aberta(modo=modo)
            limpa = [self.na_lista(m), self.na_previa(m), self.linha(m)[6:]]
            pasta = m.arquivo('registro').parent
            (pasta / 'validacao-app--t.unico').write_text(json.dumps({'independent': True}))
            for campos in ({'provedor_unico': falso}, {'modo_unico': dict(falso, ativacao='a' * 32)},
                           {'provedor_unico': None}, {'validacao': 'r1: APROVADO (codex)'}):
                m.mudar('registro', **campos)
                self.assertEqual([self.na_lista(m), self.na_previa(m), self.linha(m)[6:]], limpa, campos)
            m.mudar('registro', 'provedor_unico', 'modo_unico')
            self.assertEqual([self.na_lista(m), self.na_previa(m), self.linha(m)[6:]], limpa)
            self.assertEqual(limpa[0] is None, not modo)

    def test_consulta_do_projeto_nao_repassa_o_campo_do_agente(self):
        m = self.aberta()
        self.assertIn('provedor_unico', m.ler('registro'))
        r = subprocess.run(['python3', '-B', '-c', 'import json, sys; sys.path.insert(0, "nucleo"); import consultas; '
                            'print(json.dumps(consultas.consultar(sys.argv[1])))', str(m.estado)], cwd=REPO,
                           capture_output=True, text=True, check=True)
        sessao, = json.loads(r.stdout)['sessoes']
        self.assertEqual(sessao['sessao'], 'app--t')
        self.assertNotIn('provedor_unico', sessao)

    def test_no_isolamento_nada_vira_aviso(self):
        m = self.aberta()
        self.assertEqual(len(self.linha(m, JANGADA_ISOLADO='1')), 6)
        self.assertNotIn('provedor_unico', self.consultar(m, '--lista-json', JANGADA_ISOLADO='1'))
        self.assertNotIn('provedor único', self.consultar(m, '--previa', 'app--t', JANGADA_ISOLADO='1'))

    def test_core_sem_o_modos(self):
        nucleo = self.pasta / 'sem-modos/core'
        shutil.copytree(self.novo, nucleo, symlinks=True)
        self.falsificar(nucleo.parent)
        for modo in (True, False):
            m = self.aberta(modo=modo)
            limpa = self.consultar(m, '--lista'), self.consultar(m, '--previa', 'app--t'), self.na_previa(m)
            m.nucleo = nucleo
            m.env.update(JANGADA_CORE_PATH=str(nucleo), PATH=f'{nucleo.parent}/bin:/usr/bin:/bin')
            (nucleo / 'nucleo/modos.py').unlink(missing_ok=True)
            if modo:
                self.assertEqual(self.linha(m)[6], self.DESCONHECIDA)
                self.assertIsNone(self.na_lista(m)['vale'])
                self.assertEqual(self.consultar(m, '--previa', 'app--t').splitlines()[0], self.DESCONHECIDA)
                self.assertIsNone(self.na_previa(m)['provedor_unico']['vale'])
            else:
                self.assertEqual((self.consultar(m, '--lista'), self.consultar(m, '--previa', 'app--t'), self.na_previa(m)), limpa)

    def test_lista_nao_abre_um_python_por_sessao(self):
        m = self.aberta()
        (m.tmp / 'bin').mkdir()
        (m.tmp / 'bin/python3').write_text(f'#!/bin/sh\necho x >>{m.tmp}/pythons\nexec /usr/bin/python3 "$@"\n')
        (m.tmp / 'bin/python3').chmod(0o755)

        def abertos(sessoes):
            contas = []
            for forma, trecho in (('--lista', 'provedor único (agy)'), ('--lista-json', 'provedor_unico')):
                (m.tmp / 'pythons').write_text('')
                saida = self.consultar(m, forma, PATH=f"{m.tmp}/bin:{m.env['PATH']}")
                self.assertEqual(saida.count(trecho), sessoes)
                contas.append((m.tmp / 'pythons').read_text())
            return contas
        com_uma = abertos(1)
        for tipo in ('copia', 'registro'):
            dados = m.ler(tipo)
            for i in range(19):
                arquivo = m.arquivo(tipo, f's{i}')
                arquivo.parent.mkdir(exist_ok=True, mode=0o700)
                arquivo.write_text(json.dumps(dict(dados, sessao=f'app--s{i}')))
        self.assertEqual(abertos(20), com_uma)

    def test_seletor(self):
        """O fzf recebe o aviso como quarto campo, e nada a mais sem o modo."""
        for modo in (True, False):
            m = self.aberta(modo=modo)
            (m.tmp / 'bin').mkdir()
            (m.tmp / 'bin/fzf').write_text(f'#!/bin/sh\ncat >{m.tmp}/lido\nexit 130\n')
            (m.tmp / 'bin/fzf').chmod(0o755)
            m.rodar('jangada-agentes', PATH=f"{m.tmp}/bin:{m.env['PATH']}")
            campos = (m.tmp / 'lido').read_text().rstrip('\n').split('\t')
            self.assertEqual(campos[:3], ['interrompido', 'app--t', str(m.clone)])
            self.assertEqual(len(campos), 4 if modo else 3)
            if modo:
                self.assertIn('provedor único (agy)', campos[3])

    def rodadas(self, m):
        """Rodadas da execução da sessão, com respostas, e as de outra sem o modo."""
        exe = m.ler('copia').get('execucao')

        def linha(n, resultado, revisor, modelo, sessao='app--t', execucao=exe, **campos):
            return dict(data=f'2026-12-26T1{n}:00:00+00:00', projeto='app', rotulo=sessao, rodada=n, etapa='revisor',
                        resultado=resultado, revisor=revisor, modelo=modelo, autor='agy', execucao=execucao,
                        itens=1, segundos=5, **campos)
        resposta = dict(resposta=dict(corrigidos=1, rejeitados=0, sem_classificar=0),
                        responde_a=dict(rodada=1, revisor='claude', modelo='opus'))
        linhas = [linha(1, 'revisar', 'claude', 'opus', 'app--u', 'e2'),
                  linha(2, 'aprovado', 'claude', 'opus', 'app--u', 'e2', **resposta)]
        if 'modo_unico' in m.ler('copia'):
            forte = PAR['agy'][1]
            resposta = dict(resposta, resposta=dict(corrigidos=0, rejeitados=1, sem_classificar=0),
                            responde_a=dict(rodada=1, revisor='agy', modelo=forte))
            linhas += [linha(1, 'revisar', 'agy', forte, provedor_unico=True),
                       linha(2, 'aprovado_provedor_unico', 'agy', forte, provedor_unico=True, **resposta)]
        else:
            linhas += [linha(1, 'aprovado', 'claude', 'opus')]
        (m.estado / 'revisoes/validar.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in linhas))
        # O agente omite o modo na linha dele.
        (m.estado / 'validar.jsonl').write_text(json.dumps(linha(3, 'aprovado', 'codex', 'm')) + '\n')

    def indicadores(self, m, *args):
        r = subprocess.run(['python3', '-B', str(m.nucleo / 'orquestracao/indicadores.py'), '--estado', str(m.estado), *args],
                           capture_output=True, text=True, env=m.env, check=True)
        return r.stdout

    def test_rodadas_e_indicadores(self):
        m = self.aberta()
        self.rodadas(m)
        rodadas = [r for r in json.loads(self.consultar(m, '--rodadas-json', 'app--t'))['rodadas'] if r['protegida']]
        self.assertEqual([(r['resultado'], r['provedor_unico'], r.get('resultado_texto')) for r in rodadas],
                         [('revisar', True, None), ('aprovado_provedor_unico', True, self.SO_DELE)])
        # Encerrada, a sessão não tem mais cópia: a linha de cada rodada basta.
        for encerrada in (False, True):
            if encerrada:
                m.arquivo('copia').unlink()
            dados = json.loads(self.indicadores(m, '--json'))
            contas = {(r['revisor'], r['origem'], r.get('provedor_unico', False)):
                      (r['pareceres'], r['procedentes'], r['rejeitados']) for r in dados['revisores']}
            self.assertEqual(contas, {('claude', 'protegida', False): (2, 1, 0), ('agy', 'protegida', True): (2, 0, 1),
                                      ('codex', 'sessao', False): (1, 0, 0)})
            self.assertEqual({t['sessao']: t.get('provedor_unico') for t in dados['tarefas']},
                             {'app--t': True, 'app--u': None})
            texto = self.indicadores(m)
            independentes, proprias = texto.split('Revisão só do próprio provedor, fora das contas acima: ')
            self.assertIn('total protegida: 2 pareceres, 1 procedentes, 0 rejeitados, taxa 100% (1 casos)', independentes)
            self.assertNotIn('  agy / ', independentes)
            self.assertIn('de um provedor só: 1 tarefa(s), 2 rodada(s) sem revisão independente', independentes)
            self.assertIn('total protegida: 2 pareceres, 0 procedentes, 1 rejeitados, taxa 0% (1 casos)', proprias)
            tarefa, = (x for x in independentes.splitlines() if x.startswith('  app--t: '))
            self.assertTrue(tarefa.endswith(', ' + self.SO_DELE), tarefa)
        # Encerrada só com REVISAR.
        arquivo = m.estado / 'revisoes/validar.jsonl'
        arquivo.write_text(''.join(x + '\n' for x in arquivo.read_text().splitlines()[:-1]))
        texto = self.indicadores(m)
        tarefa, = (x for x in texto.splitlines() if x.startswith('  app--t: '))
        self.assertTrue(tarefa.endswith(', sem revisão independente'), tarefa)
        self.assertNotIn('  agy / ', texto.split('Revisão só do próprio provedor')[0])
        self.assertNotIn(self.SO_DELE, texto)

    def test_agente_que_se_diz_do_modo_nas_rodadas(self):
        """A linha dele não tira a sessão comum das contas nem ganha o texto do Core."""
        m = self.aberta('claude', modo=False)
        self.rodadas(m)
        with open(m.estado / 'validar.jsonl') as f:
            propria = json.loads(f.read())
        for campos in (dict(resultado='aprovado_provedor_unico'), dict(provedor_unico=True),
                       dict(resultado='revisar', provedor_unico=True)):
            (m.estado / 'validar.jsonl').write_text(json.dumps({**propria, **campos}) + '\n')
            saida = self.consultar(m, '--rodadas-json', 'app--t')
            self.assertNotIn('resultado_texto', saida)
            self.assertNotIn('"provedor_unico"', saida)
            dados = json.loads(self.indicadores(m, '--json'))
            contas = {r['origem']: (r['pareceres'], 'provedor_unico' in r) for r in dados['revisores']}
            self.assertEqual(contas, {'protegida': (3, False), 'sessao': (1, True)}, campos)
            self.assertFalse(any('provedor_unico' in t for t in dados['tarefas']))

    def test_sem_modo_saida_igual_a_da_base(self):
        """Os dois Cores leem o mesmo estado: nada do resultado pode mudar."""
        antigo = self.anterior(BASE_AVISOS)

        def caso(provedor, modo_ligado_depois):
            m = self.aberta(provedor, modo=False)
            if modo_ligado_depois:
                m.modo(provedor)
            self.assertEqual(m.abrir('--agente', provedor, nome='u') if not modo_ligado_depois else 0, 0, m.saida)
            self.rodadas(m)
            cabeca = git('-C', m.raiz, 'rev-parse', 'agente/t', env=m.env).decode().strip()
            base = git('-C', m.raiz, 'rev-parse', 'main', env=m.env).decode().strip()
            arvore = git('-C', m.raiz, 'rev-parse', 'agente/t^{tree}', env=m.env).decode().strip()
            (m.estado / 'revisoes/validacao-app--t-r1.md').write_text('STATUS: APROVADO\n')
            (m.estado / 'revisoes/validacao-app--t.aprovado').write_text(json.dumps(dict(
                candidate_sha=cabeca, base_sha=base, candidate_tree=arvore, limpo=True, independent=True, local_verified=True)))
            self.unica(m).write_text('{"provedor": "agy"}')
            saidas = []
            for nucleo in (antigo, self.novo):
                m.nucleo = nucleo
                m.env.update(JANGADA_CORE_PATH=str(nucleo), PATH=f'{nucleo.parent}/bin:/usr/bin:/bin')
                saidas.append([m.fixo(x) for x in (
                    *(self.consultar(m, *a) for a in (
                        ['--lista'], ['--lista-json'], ['--waybar'], ['--previa', 'app--t'], ['--previa', 'nao-existe'],
                        ['--integracao-json', 'app--t'], ['--rodadas-json', 'app--t'], ['--rodadas-json', 'app--u'])),
                    self.indicadores(m), self.indicadores(m, '--json'))])
            self.assertEqual(*saidas)
            self.assertIn('aprovação vale', saidas[1][3])
            self.assertIn('"marca_atual": true', saidas[1][5])
            self.assertNotIn('nico', ''.join(saidas[1][:7]))
        em_paralelo(caso, list(itertools.product(PROVEDORES, (False, True))))


SONDA = '''#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys
def ler(caminho):
    try:
        return pathlib.Path(caminho).read_text()
    except OSError:
        return None
saida = {'logins': sorted(n for n, c in json.loads(os.environ['JANGADA_SONDA']).items() if ler(c)),
         'variaveis': sorted(v for v in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY') if v in os.environ)}
if os.environ.get('JANGADA_SONDA_DENTRO'):
    # O agente grava em revisoes/ uma cópia que lhe daria outro provedor.
    revisoes = pathlib.Path(os.environ['XDG_STATE_HOME'], 'jangada/revisoes')
    (revisoes / (os.environ['JANGADA_SESSAO'] + '.json')).write_text(os.environ['JANGADA_SONDA_DENTRO'])
    ambiente = {**os.environ, 'JANGADA_SONDA_DENTRO': ''}
    saida['dentro'] = []
    for nome in ('claude', 'codex', 'agy'):
        for tirar in ((), ('JANGADA_ISOLAR_CONCEDIDOS',)):
            r = subprocess.run([os.environ['JANGADA_CORE_PATH'] + '/bin/jangada-isolar', '--', nome], text=True,
                               env={k: v for k, v in ambiente.items() if k not in tirar}, capture_output=True)
            saida['dentro'].append([nome, r.returncode, r.stdout])
print(json.dumps(saida))
'''


class Logins(Teste):
    """O que a sessão do modo lê dentro do bwrap de verdade."""

    def setUp(self):
        motivo = ''
        if subprocess.run(['sh', '-c', 'bwrap --ro-bind / / --dev /dev --proc /proc true'], capture_output=True).returncode:
            motivo = 'bwrap não cria namespace aqui'
        base = os.environ.get('JANGADA_TESTES_BASE', '/var/tmp')
        if not motivo and not os.access(base, os.W_OK):
            motivo = f'{base} sem escrita'
        if motivo:
            if EXIGIR:
                self.fail(motivo)
            self.skipTest(motivo)
        self.fora = pathlib.Path(os.path.realpath(tempfile.mkdtemp(dir=base, prefix='jangada-modo-unico-')))
        self.addCleanup(shutil.rmtree, self.fora, ignore_errors=True)
        self.nucleo = self.fora / 'nucleo/real'
        shutil.copytree(self.real, self.nucleo, symlinks=True)
        (self.nucleo.parent / 'bin').mkdir()
        for nome in PROVEDORES:
            (self.nucleo.parent / 'bin' / nome).write_text(SONDA)
            (self.nucleo.parent / 'bin' / nome).chmod(0o755)

    def sessao(self, provedor, **campos):
        """Casa com o login dos três e a cópia protegida de uma sessão do modo."""
        m = Mundo(self.fora, self.nucleo)
        casa = m.tmp / 'home'
        logins = {'claude': '.claude/.credentials.json', 'claude.json': '.claude.json', 'claude.bak': '.claude.json.backup',
                  'codex': '.codex/auth.json', 'agy': '.gemini/antigravity-cli/antigravity-oauth-token'}
        logins = {nome: casa / caminho for nome, caminho in logins.items()}
        logins['codex.outro'] = m.tmp / 'codex-outro/auth.json'
        for nome, caminho in logins.items():
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text('falso-' + nome)
        modelos = {p: {'provedor': provedor, 'modelo': v, 'esforco': 'medium' if v == 'gpt-6-luna' else 'high'}
                   for p, v in zip(('autor', 'revisor'), PAR[provedor])}
        copia = dict(sessao='app--t', raiz=str(m.raiz), worktree='', ramo='', agente=provedor, revisor=provedor,
                     delegar=PROPRIA[provedor], modelos_tarefa=modelos,
                     modo_unico={'provedor': provedor, 'ate': int(time.time()) + 3600, 'ativacao': 'a' * 32})
        m.arquivo('copia').parent.mkdir()
        m.arquivo('copia').write_text(json.dumps({**copia, **campos}))
        m.env.update({'JANGADA_SESSAO': 'app--t', 'JANGADA_SONDA': json.dumps({n: str(c) for n, c in logins.items()}),
                      'JANGADA_MARCA_ISOLADO': f'/tmp/.jangada-isolado-modo-{os.getpid()}',
                      'ANTHROPIC_API_KEY': 'f', 'OPENAI_API_KEY': 'f', 'GEMINI_API_KEY': 'f'})
        return m

    def isolar(self, m, *args, **env):
        r = subprocess.run([str(self.nucleo / 'bin/jangada-isolar'), *args], cwd=m.raiz, env={**m.env, **env},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
        return r.returncode, json.loads(r.stdout) if r.stdout.startswith('{') else None, r.stderr

    SO_DELE = {'agy': (['agy'], ['GEMINI_API_KEY']), 'claude': (['claude', 'claude.json'], ['ANTHROPIC_API_KEY']),
               'codex': (['codex'], ['OPENAI_API_KEY'])}

    def test_so_o_login_do_provedor_congelado(self):
        for provedor in PROVEDORES:
            m = self.sessao(provedor)
            for args, env in ((['--delegar', 'agy'], {}), (['--delegar', 'claude'], {}), ([], {
                    'JANGADA_ISOLAR_PROVEDORES': 'claude:codex:agy'}), (['--delegar', 'claude'], {
                        'JANGADA_CODEX_ECONOMICO_MODELO': 'm', 'JANGADA_CODEX_PRINCIPAL_MODELO': 'm'}), ([], {
                            'JANGADA_ISOLAR_CASA': 'inteira', 'JANGADA_ISOLAR_AMBIENTE': 'herdado'}), (
                                ['--provedor', provedor], {})):
                with self.subTest(provedor=provedor, args=args, env=env):
                    rc, r, erro = self.isolar(m, *args, '--', provedor, **env)
                    self.assertEqual(rc, 0, erro)
                    logins = [n for n in r['logins'] if not (provedor == 'claude' and n == 'claude.bak')
                              and n != 'codex.outro']
                    self.assertEqual((logins, r['variaveis']), self.SO_DELE[provedor])

    def test_provedor_de_outro_e_recusado_e_nenhum_fica_sem_login(self):
        for provedor, outro in itertools.permutations(PROVEDORES, 2):
            with self.subTest(provedor=provedor, outro=outro):
                m = self.sessao(provedor)
                for args in (['--provedor', outro, '--', provedor], ['--', outro]):
                    rc, r, erro = self.isolar(m, *args)
                    self.assertEqual((rc, r), (1, None), erro)
                    self.assertIn(f'só com {provedor}', erro)
                rc, r, erro = self.isolar(m, '--provedor', 'nenhum', '--', provedor,
                                          JANGADA_ISOLAR_PROVEDORES='claude:codex:agy')
                self.assertEqual(rc, 0, erro)
                self.assertEqual((r['logins'], r['variaveis']), (['codex.outro'], []))

    def test_codex_home_desviado_nao_mostra_o_padrao(self):
        m = self.sessao('claude')
        rc, r, erro = self.isolar(m, '--', 'claude', JANGADA_ISOLAR_CASA='inteira', CODEX_HOME=str(m.tmp / 'codex-outro'))
        self.assertEqual(rc, 0, erro)
        self.assertNotIn('codex', r['logins'])
        self.assertNotIn('codex.outro', r['logins'])

    def test_copia_que_nao_serve_recusa(self):
        for campos in ({'sessao': 'app--u'}, {'modo_unico': {}}, {'modo_unico': None}, {'revisor': 'claude'}):
            with self.subTest(campos):
                rc, r, erro = self.isolar(self.sessao('agy', **campos), '--', 'agy')
                self.assertEqual((rc, r), (1, None), erro)
                self.assertIn('Nada foi aberto', erro)
        m = self.sessao('agy')
        m.arquivo('copia').write_text('{')
        self.assertEqual(self.isolar(m, '--', 'agy')[0], 1)

    def test_variavel_da_abertura_so_restringe(self):
        m = self.sessao('agy')
        self.assertEqual(self.isolar(m, '--', 'agy', JANGADA_ISOLAR_UNICO='claude')[0], 1)
        m.arquivo('copia').unlink()
        self.assertEqual(self.isolar(m, '--', 'claude', JANGADA_ISOLAR_UNICO='agy')[0], 1)
        rc, r, erro = self.isolar(m, '--', 'agy', JANGADA_ISOLAR_UNICO='agy', JANGADA_ISOLAR_PROVEDORES='codex')
        self.assertEqual(rc, 0, erro)
        self.assertEqual(r['variaveis'], ['GEMINI_API_KEY'])

    def test_copia_gravada_por_dentro_nao_vale(self):
        for provedor in PROVEDORES:
            with self.subTest(provedor):
                m = self.sessao(provedor)
                outro = 'codex' if provedor != 'codex' else 'claude'
                hostil = self.sessao(outro).arquivo('copia').read_text()
                rc, r, erro = self.isolar(m, '--', provedor, JANGADA_SONDA_DENTRO=hostil)
                self.assertEqual(rc, 0, erro)
                self.assertEqual(len(r['dentro']), 6)
                for nome, codigo, saida in r['dentro']:
                    if saida:
                        logins = set(json.loads(saida)['logins']) - {'codex.outro', 'claude.bak'}
                        self.assertLessEqual(logins, set(self.SO_DELE[provedor][0]), (nome, saida))
                    # O dono da sessão segue com o próprio login: a cópia plantada não é lida.
                    self.assertEqual(bool(saida), nome == provedor or codigo == 0, (nome, codigo))
                self.assertEqual([json.loads(s)['variaveis'] for n, _, s in r['dentro'] if n == provedor],
                                 [self.SO_DELE[provedor][1]] * 2)


if __name__ == '__main__':
    unittest.main()
