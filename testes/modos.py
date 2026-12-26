#!/usr/bin/env python3
"""Testa o jangada-modo num terminal simulado e a leitura do registro.

O comando recusa ligar dentro do isolamento e a partir de um agente, e a suíte
roda nos dois lugares. Por isso cada chamada vai num bwrap próprio, com outra
árvore de processos e sem as montagens de quem chamou: o comando testado é o
real, sem desvio para teste. Configuração e estado são temporários.

Uso: testes/modos.py
"""

import ambiente
import fcntl
import importlib.util
import json
import os
import pathlib
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest import mock

RAIZ = pathlib.Path(__file__).resolve().parents[1]
COMANDO = str(RAIZ / 'bin/jangada-modo')
PERGUNTA = 'digite o nome do projeto'

sys.dont_write_bytecode = True
# O nome do módulo é o deste arquivo; o import comum traria o próprio teste.
_spec = importlib.util.spec_from_file_location('nucleo_modos', RAIZ / 'nucleo/modos.py')
modos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(modos)


def base_do_bwrap():
    args = ['bwrap', '--ro-bind', '/usr', '/usr', '--ro-bind', '/etc', '/etc']
    for nome in ('/bin', '/sbin', '/lib', '/lib64'):
        if os.path.islink(nome):
            args += ['--symlink', os.readlink(nome), nome]
        elif os.path.isdir(nome):
            args += ['--ro-bind', nome, nome]
    return args + ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--unshare-pid', '--die-with-parent']


def tem_bwrap():
    try:
        return subprocess.run(base_do_bwrap() + ['true'], capture_output=True).returncode == 0
    except OSError:
        return False


class Pasta(unittest.TestCase):
    def setUp(self):
        temporaria = tempfile.TemporaryDirectory(prefix='jangada-modos-')
        self.addCleanup(temporaria.cleanup)
        self.tmp = pathlib.Path(os.path.realpath(temporaria.name))
        self.config = self.tmp / 'config/jangada'
        self.config.mkdir(parents=True, mode=0o700)
        self.projeto = self.tmp / 'Projetos/App'
        self.projeto.mkdir(parents=True)
        self.registro = self.config / 'modos/app.json'

    def modo(self, **campos):
        agora = int(time.time())
        return dict(dict(versao=1, raiz=str(self.projeto), provedor='claude', desde=agora - 10,
                         ate=agora + 3600, ativacao='0' * 32), **campos)

    def plantar(self, conteudo, nome='app.json'):
        pasta = self.config / 'modos'
        pasta.mkdir(mode=0o700, exist_ok=True)
        arquivo = pasta / nome
        arquivo.write_bytes(conteudo if isinstance(conteudo, bytes) else json.dumps(conteudo).encode())
        arquivo.chmod(0o600)
        return arquivo


@unittest.skipUnless(tem_bwrap(), 'bwrap ausente ou sem namespaces')
class Comando(Pasta):
    def setUp(self):
        super().setUp()
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.projeto)], check=True)
        self.variaveis = dict(HOME=str(self.tmp), PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', TZ='UTC',
                              XDG_CONFIG_HOME=str(self.tmp / 'config'), XDG_STATE_HOME=str(self.tmp / 'estado'))

    def isolado_de_quem_chama(self, argv, montagens=(), **variaveis):
        args = base_do_bwrap() + ['--ro-bind', str(RAIZ), str(RAIZ), '--bind', str(self.tmp), str(self.tmp),
                                  *montagens, '--clearenv', '--chdir', str(self.tmp)]
        for nome, valor in dict(self.variaveis, **variaveis).items():
            args += ['--setenv', nome, valor]
        return args + ['--', *argv]

    def rodar(self, *args, resposta=None, terminal=True, entrada=b'', antes=(), montagens=(), sinal=None, **variaveis):
        """Roda o comando e devolve código, saída e o que apareceu no terminal.

        A resposta só é digitada depois da pergunta. A entrada padrão é sempre
        um cano, separado do terminal."""
        argv = self.isolado_de_quem_chama([*antes, COMANDO, *args], montagens, **variaveis)
        mestre, escravo = pty.openpty()

        def ligar_terminal():
            os.setsid()
            # Suíte iniciada com & por um script chega aqui com SIGINT ignorado.
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            if terminal:
                fcntl.ioctl(escravo, termios.TIOCSCTTY, 0)

        processo = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    pass_fds=(escravo,), preexec_fn=ligar_terminal)
        os.close(escravo)
        tela, saida, respondeu, prazo = b'', b'', False, time.monotonic() + 30
        try:
            processo.stdin.write(entrada)
            processo.stdin.close()
            abertos = {mestre, processo.stdout.fileno()}
            while abertos:
                self.assertLess(time.monotonic(), prazo, (saida, tela))
                for fd in select.select(abertos, [], [], 1)[0]:
                    try:
                        dados = os.read(fd, 65536)
                    except OSError:
                        dados = b''
                    if not dados:
                        abertos.discard(fd)
                    elif fd == mestre:
                        tela += dados
                    else:
                        saida += dados
                if PERGUNTA.encode() in tela and tela.endswith(b': ') and not respondeu:
                    respondeu = True
                    if sinal:
                        os.write(mestre, sinal)
                    elif resposta is None:
                        self.fail('pergunta não esperada')
                    else:
                        os.write(mestre, resposta.encode() + b'\n')
            codigo = processo.wait(timeout=10)
        finally:
            if processo.poll() is None:
                processo.send_signal(signal.SIGKILL)
                processo.wait()
            processo.stdout.close()
            os.close(mestre)
        return codigo, saida.decode(), tela.decode()

    def ligar(self, *args, provedor='claude', projeto=None, resposta='app', **opcoes):
        return self.rodar('unico', provedor, '--projeto', str(projeto or self.projeto), *args,
                          resposta=resposta, **opcoes)

    def test_ciclo_ligar_renovar_listar_desligar(self):
        inicio = int(time.time())
        codigo, saida, tela = self.ligar()
        self.assertEqual(codigo, 0, saida)
        modo = json.loads(self.registro.read_text())
        self.assertEqual(set(modo), {'versao', 'raiz', 'provedor', 'desde', 'ate', 'ativacao'})
        self.assertEqual((modo['versao'], modo['raiz'], modo['provedor']), (1, str(self.projeto), 'claude'))
        self.assertGreaterEqual(modo['desde'], inicio)
        self.assertEqual(modo['ate'] - modo['desde'], 24 * 3600)
        self.assertEqual(self.registro.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.registro.parent.stat().st_mode & 0o777, 0o700)
        fim = time.strftime('%d/%m/%Y %H:%M', time.gmtime(modo['ate']))
        for trecho in ('app', str(self.projeto), 'claude', fim, 'deixará de ser independente'):
            self.assertIn(trecho, tela)
        self.assertEqual(modos.ler(self.config, 'app', self.projeto), modo)

        self.assertEqual(self.ligar('--ate', '3d', provedor='codex')[0], 0)
        novo = json.loads(self.registro.read_text())
        self.assertNotEqual(novo['ativacao'], modo['ativacao'])
        self.assertGreaterEqual(novo['desde'], modo['desde'])
        self.assertEqual((novo['ate'] - novo['desde'], novo['provedor']), (3 * 86400, 'codex'))
        self.assertEqual(sorted(os.listdir(self.registro.parent)), ['app.json', 'app.json.anterior'])

        codigo, saida, _ = self.rodar('--lista')
        self.assertEqual(codigo, 0, saida)
        self.assertRegex(saida, rf'app +codex +\S+ \S+ +ativo +{self.projeto}')

        codigo, saida, _ = self.rodar('dois', '--projeto', str(self.projeto))
        self.assertEqual((codigo, self.registro.exists()), (0, False), saida)
        self.assertIn('voltou a dois provedores', saida)
        codigo, saida, _ = self.rodar('dois', '--projeto', str(self.projeto))
        self.assertEqual(codigo, 0)
        self.assertIn('já está com dois provedores', saida)
        self.assertIn('nenhum projeto', self.rodar('--lista')[1])

    def test_nome_errado_nao_liga(self):
        for resposta in ('ap', 'App', '', 's'):
            with self.subTest(resposta):
                codigo, saida, _ = self.ligar(resposta=resposta)
                self.assertEqual(codigo, 1)
                self.assertIn('não confere', saida)
                self.assertFalse(self.registro.exists())

    def test_nome_errado_preserva_o_modo_ligado(self):
        self.plantar(self.modo())
        antes = self.registro.read_bytes()
        self.assertEqual(self.ligar(provedor='agy', resposta='outro')[0], 1)
        self.assertEqual(self.registro.read_bytes(), antes)

    def test_interrupcao_e_fim_da_entrada_nao_ligam(self):
        for sinal in (b'\x03', b'\x04'):
            with self.subTest(sinal):
                self.assertNotEqual(self.ligar(sinal=sinal)[0], 0)
                self.assertFalse(self.registro.exists())

    def test_entrada_padrao_nao_confirma(self):
        codigo, _, tela = self.ligar(entrada=b'app\napp\n', resposta='nao')
        self.assertEqual(codigo, 1)
        self.assertIn(PERGUNTA, tela)
        self.assertFalse(self.registro.exists())

    def recusa(self, trecho, **opcoes):
        codigo, saida, tela = self.ligar(resposta=None, entrada=b'app\n', **opcoes)
        self.assertEqual(codigo, 1, saida)
        self.assertIn(trecho, saida)
        self.assertNotIn(PERGUNTA, tela)
        self.assertFalse((self.config / 'modos').exists())

    def test_recusa_sem_terminal(self):
        self.recusa('sem terminal', terminal=False)

    def test_recusa_no_isolamento_pela_variavel(self):
        self.recusa('dentro do isolamento', JANGADA_ISOLADO='1')

    def test_recusa_no_isolamento_pela_montagem(self):
        for marca in ('/tmp/.jangada-isolado', '/tmp/.jangada-sem-autoridade'):
            with self.subTest(marca):
                self.recusa('dentro do isolamento', montagens=('--tmpfs', marca))

    def test_recusa_com_sessao(self):
        self.recusa('JANGADA_SESSAO', JANGADA_SESSAO='app--x')

    def test_recusa_com_coordenador(self):
        self.recusa('JANGADA_COORDENADOR', JANGADA_COORDENADOR='app--coordenador')

    def test_recusa_no_tmux_do_jangada(self):
        self.recusa('tmux do jangada', TMUX='/tmp/tmux-1000/jangada,12,0')
        self.recusa('tmux do jangada', antes=(self.falso('tmux', 'shift 2'), '-L', 'jangada'))

    def test_outro_tmux_nao_recusa(self):
        self.assertEqual(self.ligar(TMUX='/tmp/tmux-1000/default,12,0')[0], 0)

    def falso(self, nome, preparo=':'):
        """Programa com o nome dado que roda os argumentos como filho."""
        arquivo = self.tmp / nome
        arquivo.write_text(f'#!/bin/bash\n{preparo}\n"$@"\nexit $?\n')
        arquivo.chmod(0o755)
        return str(arquivo)

    def nativo(self, caminho):
        """Cópia do bash com o nome de um agente: o /proc/PID/exe é o dela."""
        destino = self.tmp / 'nativos' / caminho
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy('/usr/bin/bash', destino)
        return str(destino)

    # Faz o nativo rodar os argumentos como filho, como a ferramenta de um agente.
    FILHO = ('-c', '"$@"; exit $?', '_')

    def test_recusa_descendente_de_agente(self):
        for agente, caminho in (('claude', 'claude'), ('codex', 'codex'), ('agy', 'agy'),
                                ('claude', 'claude/versions/2.1.0')):
            with self.subTest(caminho):
                shutil.rmtree(self.tmp / 'nativos', ignore_errors=True)
                self.recusa(f'processo do {agente}', antes=(self.nativo(caminho), *self.FILHO))

    def test_recusa_agente_aberto_por_bash_com_e(self):
        abrir = self.tmp / 'abrir.sh'
        abrir.write_text('"$@"\nexit $?\n')
        for agente in modos.PROVEDORES:
            with self.subTest(agente):
                self.recusa(f'processo do {agente}',
                            antes=('/bin/bash', '-e', str(abrir), self.nativo(agente), *self.FILHO))

    @unittest.skipUnless(os.path.exists('/usr/bin/node'), 'node ausente')
    def test_recusa_agente_aberto_por_node_com_require(self):
        # As duas formas com que o codex.js instalado abre o nativo.
        previo = self.tmp / 'previo.js'
        previo.write_text('')
        formas = {
            'filho': "process.exit(require('child_process').spawnSync(a[0], a.slice(1), {stdio: 'inherit'}).status);",
            'execve': "process.execve(a[0], a, process.env);"}
        for forma, corpo in formas.items():
            script = self.tmp / forma / 'codex.js'
            script.parent.mkdir()
            script.write_text(f'const a = process.argv.slice(2);\n{corpo}\n')
            if forma == 'execve' and subprocess.run(['/usr/bin/node', '-e', 'process.exit(process.execve ? 0 : 1)'],
                                                    capture_output=True).returncode:
                continue
            for agente in modos.PROVEDORES:
                with self.subTest(forma=forma, agente=agente):
                    self.recusa(f'processo do {agente}',
                                antes=('/usr/bin/node', '--require', str(previo), str(script),
                                       self.nativo(agente), *self.FILHO))

    def test_nome_de_agente_so_em_argumento_nao_recusa(self):
        projeto = self.tmp / 'Projetos/claude'
        projeto.mkdir()
        self.assertEqual(self.ligar(projeto=projeto, resposta='claude')[0], 0)
        # O segundo script só tem o nome do agente, sem o executável nativo.
        for nome, argumento in (('ligar.sh', str(projeto)), ('claude', 'x')):
            with self.subTest(nome):
                script = self.tmp / nome
                script.write_text('shift\n"$@"\nexit $?\n')
                codigo, saida, _ = self.ligar(projeto=projeto, resposta='claude',
                                              antes=('/bin/bash', str(script), argumento))
                self.assertEqual(codigo, 0, saida)

    def test_recusa_processo_solto_pelo_claude(self):
        self.recusa('processo do claude', CLAUDECODE='1')

    def com_worktree(self, principal, *init):
        """Cria o repositório e um worktree dele; devolve o worktree."""
        git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run(git + ['init', '-q', '-b', 'main', *init, str(principal)], check=True)
        arvore = subprocess.run(git + ['-C', str(principal), 'mktree'], input='', check=True, capture_output=True,
                                text=True).stdout.strip()
        commit = subprocess.run(git + ['-C', str(principal), 'commit-tree', '-m', 'x', arvore], check=True,
                                capture_output=True, text=True).stdout.strip()
        outra = self.tmp / 'outra-pasta'
        subprocess.run(git + ['-C', str(principal), 'worktree', 'add', '-q', '-b', 'x', str(outra), commit],
                       check=True, capture_output=True)
        return outra

    def test_worktree_e_recusado_e_a_principal_vale(self):
        for forma, separada in (('comum', None), ('separado', 'dados/app-git'), ('separado-git', 'dados-git/.git')):
            with self.subTest(forma):
                principal = self.tmp / 'Projetos' / forma
                init = []
                if separada:
                    separada = self.tmp / separada
                    separada.parent.mkdir()
                    init = [f'--separate-git-dir={separada}']
                outra = self.com_worktree(principal, *init)
                if separada:
                    # Sem este registro o jangada recusa a própria pasta principal.
                    subprocess.run(['git', 'config', '--file', str(separada / 'config'), 'core.worktree',
                                    str(principal)], check=True)
                sub = principal / 'a/b'
                sub.mkdir(parents=True)
                (outra / 'a').mkdir()
                registro = self.config / 'modos' / f'{forma}.json'

                def recusado():
                    for args in (('unico', 'claude'), ('dois',)):
                        for pasta in (outra, outra / 'a'):
                            codigo, saida, tela = self.rodar(*args, '--projeto', str(pasta))
                            self.assertEqual(codigo, 1, saida)
                            self.assertIn('informe em --projeto a pasta principal', saida)
                            self.assertNotIn(PERGUNTA, tela)
                recusado()
                self.assertFalse((self.config / 'modos').exists())
                for pasta in (principal, sub):
                    codigo, saida, _ = self.ligar(projeto=pasta, resposta=forma)
                    self.assertEqual(codigo, 0, saida)
                    self.assertEqual(json.loads(registro.read_text())['raiz'], str(principal))
                    antes = registro.read_bytes()
                    recusado()
                    self.assertEqual(registro.read_bytes(), antes)
                    self.assertEqual(self.rodar('dois', '--projeto', str(pasta))[0], 0)
                    self.assertFalse(registro.exists())
                shutil.rmtree(self.config / 'modos')
                shutil.rmtree(outra)

    def test_worktree_de_bare_fica_com_a_propria_raiz(self):
        outra = self.com_worktree(self.tmp / 'app.git', '--bare')
        codigo, saida, _ = self.ligar(projeto=outra, resposta='outra-pasta')
        self.assertEqual(codigo, 0, saida)
        registro = self.config / 'modos/outra-pasta.json'
        self.assertEqual(json.loads(registro.read_text())['raiz'], str(outra))
        self.assertEqual(self.rodar('dois', '--projeto', str(outra))[0], 0)
        self.assertFalse(registro.exists())

    def test_slug_igual_ao_do_jangada_agente(self):
        def funcao(arquivo):
            linhas = (RAIZ / 'bin' / arquivo).read_text().splitlines()
            inicio = linhas.index('slug() {')
            return linhas[inicio:linhas.index('}', inicio)]
        self.assertEqual(funcao('jangada-modo'), funcao('jangada-agente'))
        acento = self.tmp / 'Ação São.2'
        acento.mkdir()
        self.assertEqual(self.ligar(projeto=acento, resposta='acao-sao-2')[0], 0)
        self.assertTrue((self.config / 'modos/acao-sao-2.json').exists())

    def test_prazos(self):
        for prazo, horas in (('1h', 1), ('12h', 12), ('7d', 168), ('168h', 168)):
            with self.subTest(prazo):
                self.assertEqual(self.ligar('--ate', prazo)[0], 0)
                modo = json.loads(self.registro.read_text())
                self.assertEqual(modo['ate'] - modo['desde'], horas * 3600)
        self.registro.unlink()
        for prazo in ('0h', '8d', '169h', '30m', '12', 'h', '1.5h', '-1h', '12h ', '٣d'):
            with self.subTest(prazo):
                self.assertEqual(self.ligar('--ate', prazo, resposta=None)[0], 2)
        self.assertFalse(self.registro.exists())

    def test_uso_invalido(self):
        p = str(self.projeto)
        for args in ((), ('unico',), ('unico', 'claude'), ('unico', 'gpt', '--projeto', p), ('dois',),
                     ('dois', '--projeto', p, '--ate', '2h'), ('--lista', '--projeto', p),
                     ('dois', 'unico', 'claude', '--projeto', p), ('--forcar',)):
            with self.subTest(args):
                self.assertEqual(self.rodar(*args)[0], 2)
        self.assertEqual(self.rodar('dois', '--projeto', p + '/nao-existe')[0], 1)

    def test_ligar_troca_o_link_sem_tocar_o_destino(self):
        alvo = self.tmp / 'alvo'
        alvo.write_text('do dono')
        (self.config / 'modos').mkdir(mode=0o755)
        self.registro.symlink_to(alvo)
        self.assertEqual(self.ligar()[0], 0)
        self.assertFalse(self.registro.is_symlink())
        self.assertEqual(alvo.read_text(), 'do dono')
        self.assertEqual(self.registro.parent.stat().st_mode & 0o777, 0o700)

    def test_copia_do_registro_anterior(self):
        copia = self.registro.with_name('app.json.anterior')
        alvo = self.tmp / 'alvo'
        alvo.write_text('do dono')
        self.assertEqual(self.ligar()[0], 0)
        self.assertFalse(copia.exists())
        copia.symlink_to(alvo)
        for acao in ('renovar', 'renovar', 'dois'):
            with self.subTest(acao):
                antes = self.registro.read_bytes()
                if acao == 'dois':
                    self.assertEqual(self.rodar('dois', '--projeto', str(self.projeto))[0], 0)
                else:
                    self.assertEqual(self.ligar()[0], 0)
                self.assertFalse(copia.is_symlink())
                self.assertEqual(copia.read_bytes(), antes)
                self.assertEqual(copia.stat().st_mode & 0o777, 0o600)
                self.assertLessEqual(set(os.listdir(copia.parent)), {'app.json', copia.name})
        self.assertEqual(alvo.read_text(), 'do dono')
        # A cópia é de um modo ainda no prazo, e mesmo assim não vale.
        self.assertGreater(json.loads(copia.read_text())['ate'], time.time())
        self.assertEqual(modos.ler(self.config, 'app', self.projeto), {})
        self.assertIn('nenhum projeto', self.rodar('--lista')[1])
        for slug in ('app.json.anterior', 'app.json', 'app.anterior'):
            self.assertEqual(modos.ler(self.config, slug, self.projeto), {})

        # Link não é copiado: a cópia continua a do último registro regular.
        guardada = copia.read_bytes()
        self.registro.symlink_to(alvo)
        self.assertEqual(self.ligar()[0], 0)
        self.assertEqual(copia.read_bytes(), guardada)
        self.registro.unlink()
        self.registro.symlink_to(alvo)
        self.assertEqual(self.rodar('dois', '--projeto', str(self.projeto))[0], 0)
        self.assertEqual(copia.read_bytes(), guardada)
        self.assertEqual(os.listdir(copia.parent), [copia.name])

    def test_desligar_com_registro_ilegivel(self):
        self.plantar(self.modo()).chmod(0)
        self.assertEqual(self.rodar('dois', '--projeto', str(self.projeto))[0], 0)
        self.assertEqual(os.listdir(self.registro.parent), ['app.json.anterior'])

    def test_pasta_modos_link_e_recusada(self):
        alvo = self.tmp / 'alvo'
        alvo.mkdir()
        (alvo / 'app.json').write_text('do dono')
        (self.config / 'modos').symlink_to(alvo)
        self.assertEqual(self.ligar(resposta='app')[0], 1)
        self.assertEqual(self.rodar('dois', '--projeto', str(self.projeto))[0], 1)
        self.assertEqual(self.rodar('--lista')[0], 1)
        self.assertEqual(os.listdir(alvo), ['app.json'])
        self.assertEqual((alvo / 'app.json').read_text(), 'do dono')

    def test_ligar_recusa_configuracao_que_outros_gravam(self):
        self.config.chmod(0o770)
        self.assertEqual(self.ligar()[0], 1)
        self.assertFalse(self.registro.exists())

    def test_desligar_em_qualquer_estado(self):
        agora = int(time.time())
        for nome, conteudo in (('vencido', self.modo(desde=agora - 7200, ate=agora - 3600)), ('invalido', b'{'),
                               ('de outra raiz', self.modo(raiz='/outra/app'))):
            with self.subTest(nome):
                self.plantar(conteudo)
                codigo, saida, _ = self.rodar('dois', '--projeto', str(self.projeto), terminal=False,
                                              JANGADA_SESSAO='app--x', TMUX='/tmp/tmux-1000/jangada,1,0')
                self.assertEqual((codigo, self.registro.exists()), (0, False), saida)
                self.assertEqual('/outra/app' in saida, nome == 'de outra raiz')
        alvo = self.tmp / 'alvo'
        for existe in (True, False):
            with self.subTest(link_com_destino=existe):
                if existe:
                    alvo.write_text('do dono')
                self.registro.symlink_to(alvo)
                self.assertEqual(self.rodar('dois', '--projeto', str(self.projeto))[0], 0)
                self.assertFalse(self.registro.is_symlink())
                if existe:
                    self.assertEqual(alvo.read_text(), 'do dono')
                    alvo.unlink()

    def test_desligar_recusa_no_isolamento(self):
        self.plantar(self.modo())
        self.assertEqual(self.rodar('dois', '--projeto', str(self.projeto), JANGADA_ISOLADO='1')[0], 1)
        self.assertTrue(self.registro.exists())

    def test_homonimo_ativo_nao_e_apagado_ao_ligar(self):
        outra = self.modo(raiz=str(self.tmp / 'outra/App'))
        self.plantar(outra)
        codigo, saida, _ = self.ligar(resposta=None)
        self.assertEqual(codigo, 1)
        self.assertIn('mesmo nome', saida)
        self.assertEqual(json.loads(self.registro.read_text()), outra)
        self.plantar(dict(outra, desde=100, ate=4000))
        self.assertEqual(self.ligar()[0], 0)

    def test_lista_marca_vencidos_e_invalidos_sem_alterar(self):
        agora = int(time.time())
        self.plantar(self.modo())
        self.plantar(self.modo(desde=agora - 7200, ate=agora - 3600), 'velho.json')
        self.plantar(b'{"versao":1,"versao":1}', 'ruim.json')
        (self.config / 'modos/link.json').symlink_to('app.json')

        def foto():
            return {p.name: (p.lstat().st_mtime_ns, p.lstat().st_ino) for p in (self.config / 'modos').iterdir()}
        antes = foto()
        codigo, saida, _ = self.rodar('--lista', terminal=False, JANGADA_ISOLADO='1', JANGADA_SESSAO='app--x')
        self.assertEqual(codigo, 0, saida)
        for padrao in (r'(?m)^app .* ativo ', r'(?m)^velho .* vencido ', r'(?m)^ruim .* inválido: chave repetida',
                       r'(?m)^link .* inválido: .*link'):
            self.assertRegex(saida, padrao)
        self.assertEqual(foto(), antes)

    def test_simulacao_nao_grava_nem_remove(self):
        codigo, saida, tela = self.ligar(resposta=None, JANGADA_SIMULAR='1')
        self.assertEqual(codigo, 0, saida)
        self.assertIn('nada foi gravado', saida)
        self.assertFalse((self.config / 'modos').exists())
        self.plantar(self.modo())
        codigo, saida, _ = self.rodar('dois', '--projeto', str(self.projeto), JANGADA_SIMULAR='1')
        self.assertEqual(codigo, 0, saida)
        self.assertTrue(self.registro.exists())

    def test_outros_comandos_nao_mudam_com_o_modo_ligado(self):
        agentes = self.tmp / 'estado/jangada/agentes'
        agentes.mkdir(parents=True)
        (agentes / 'app--x.json').write_text(json.dumps(dict(
            sessao='app--x', raiz=str(self.projeto), agente='claude', estado='concluido',
            atualizado='2026-01-01T00:00:00+00:00')))

        # A lista só mostra sessão viva; este tmux falso conhece uma e não abre servidor.
        falsos = self.tmp / 'bin'
        falsos.mkdir()
        (falsos / 'tmux').write_text('#!/bin/sh\ncase "$*" in *list-sessions*) echo app--x ;; esac\n')
        (falsos / 'tmux').chmod(0o755)

        def saidas():
            resultado = []
            for argv in (['jangada-agentes', '--lista-json'], ['jangada-isolar', '--mostrar', '--', 'true']):
                r = subprocess.run(self.isolado_de_quem_chama(
                    ['/bin/bash', '-c', 'cd "$1"; shift; "$@"', '_', str(self.projeto), str(RAIZ / 'bin' / argv[0]),
                     *argv[1:]], PATH=f'{falsos}:/usr/bin:/bin'), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(r.stdout.strip())
                resultado.append((r.stdout, r.stderr))
            return resultado
        antes = saidas()
        self.assertIn('app--x', antes[0][0])
        self.assertEqual(self.ligar()[0], 0)
        self.assertEqual(saidas(), antes)


class Leitura(Pasta):
    def ler(self, slug='app', raiz=None):
        r = subprocess.run([sys.executable, '-I', '-B', str(RAIZ / 'nucleo/modos.py'), 'ler', str(self.config), slug,
                            str(raiz or self.projeto)], capture_output=True, text=True, timeout=10)
        return r.returncode, r.stdout, r.stderr

    def invalido(self, motivo, **opcoes):
        codigo, saida, erro = self.ler(**opcoes)
        self.assertEqual((codigo, saida), (1, ''), erro)
        self.assertIn(motivo, erro)

    def test_ativo_ausente_e_vencido(self):
        self.assertEqual(self.ler()[:2], (0, '{}\n'))
        modo = self.modo()
        self.plantar(modo)
        codigo, saida, _ = self.ler()
        self.assertEqual((codigo, json.loads(saida)), (0, modo))
        agora = int(time.time())
        self.plantar(self.modo(desde=agora - 3600, ate=agora - 1))
        self.assertEqual(self.ler()[:2], (0, '{}\n'))
        self.config = self.tmp / 'nao-existe'
        self.assertEqual(self.ler()[:2], (0, '{}\n'))

    def test_limite_do_vencimento(self):
        self.plantar(self.modo(desde=1000, ate=4600))
        self.assertTrue(modos.ler(self.config, 'app', self.projeto, 4599))
        self.assertEqual(modos.ler(self.config, 'app', self.projeto, 4600), {})
        self.assertTrue(modos.ler(self.config, 'app', self.projeto, 940))
        with self.assertRaisesRegex(ValueError, 'futuro'):
            modos.ler(self.config, 'app', self.projeto, 939)

    def test_campos_invalidos(self):
        agora = int(time.time())
        semana = 7 * 86400
        for campos, motivo in (
                (dict(versao=2), 'versao'), (dict(versao=True), 'versao'), (dict(raiz='app'), 'raiz'),
                (dict(raiz=str(self.tmp)), 'raízes diferentes'), (dict(raiz=f'{self.projeto}/'), 'raízes diferentes'),
                (dict(provedor='gpt'), 'provedor'), (dict(provedor=['claude']), 'provedor'),
                (dict(desde=str(agora)), 'desde'), (dict(ate=agora + 0.5), 'ate'), (dict(desde=True), 'desde|prazo'),
                (dict(desde=agora + 120, ate=agora + 3600), 'futuro'),
                (dict(desde=agora, ate=agora + semana + 1), '7 dias'), (dict(desde=agora, ate=agora), 'prazo'),
                (dict(ativacao=''), 'ativacao'), (dict(ativacao=7), 'ativacao'), (dict(extra=1), 'desconhecido')):
            with self.subTest(campos):
                self.plantar(self.modo(**campos))
                codigo, saida, erro = self.ler()
                self.assertEqual((codigo, saida), (1, ''))
                self.assertRegex(erro, motivo)
        for campo in modos.CAMPOS:
            with self.subTest(falta=campo):
                modo = self.modo()
                del modo[campo]
                self.plantar(modo)
                self.invalido('ausente')

    def test_json_invalido(self):
        self.plantar(json.dumps(self.modo()).replace('{', '{"versao": 1, ', 1).encode())
        self.invalido('chave repetida')
        for conteudo in (b'', b'{', b'[]', b'null', b'\xff', b'NaN'):
            with self.subTest(conteudo):
                self.plantar(conteudo)
                self.invalido('')

    def test_tamanho(self):
        self.plantar(json.dumps(self.modo()).encode() + b' ' * 65536)
        self.invalido('64 KiB')

    def test_links(self):
        real = self.plantar(self.modo(), 'real.json')
        self.registro.symlink_to(real)
        self.invalido('link')
        self.registro.unlink()
        os.link(real, self.registro)
        self.invalido('ligações')
        self.registro.unlink()
        real.rename(self.registro)
        self.registro.parent.rename(self.tmp / 'modos')
        (self.config / 'modos').symlink_to(self.tmp / 'modos')
        self.invalido('link')

    def test_fifo_nao_trava(self):
        (self.config / 'modos').mkdir(mode=0o700)
        os.mkfifo(self.registro, 0o600)
        self.invalido('tipo de arquivo')

    def test_permissoes(self):
        self.plantar(self.modo())
        for alvo, ruim, bom in ((self.registro, 0o620, 0o600), (self.registro.parent, 0o702, 0o700),
                                (self.config, 0o770, 0o700)):
            with self.subTest(alvo.name):
                alvo.chmod(ruim)
                self.invalido('permissões')
                alvo.chmod(bom)
        self.assertEqual(self.ler()[0], 0)

    def test_dono(self):
        self.plantar(self.modo())
        with mock.patch('os.getuid', return_value=os.getuid() + 1), self.assertRaisesRegex(ValueError, 'dono'):
            modos.ler(self.config, 'app', self.projeto)

    def test_slug_invalido(self):
        for slug in ('..', '../app', 'a/b', 'app\n'):
            with self.subTest(slug):
                self.invalido('slug', slug=slug)


class Congelado(Pasta):
    """A decisão sobre a sessão do modo, que a restauração e a entrega usam."""

    def setUp(self):
        super().setUp()
        self.estado = self.tmp / 'estado'
        (self.estado / 'revisoes').mkdir(parents=True)

    def copia(self, sessao='app--x', modo=None, **campos):
        modo = modo or self.modo()
        dados = dict(sessao=sessao, raiz=str(self.projeto), worktree='/w', ramo='agente/x', agente='claude',
                     revisor='claude', delegar='claude', modelos_tarefa=modos.par_do_modo('claude'),
                     modo_unico={c: modo[c] for c in ('provedor', 'ate', 'ativacao')})
        dados.update(campos)
        (self.estado / f'revisoes/{sessao}.json').write_text(json.dumps(dados))
        return modo

    def test_vale_com_o_modo_da_abertura_e_so_com_ele(self):
        modo = self.plantar(self.copia())
        fixo = modos.valer(self.config, self.estado, 'app--x')
        self.assertEqual((fixo['provedor'], fixo['dir'], fixo['perfil'], fixo['delegar']), ('claude', '/w', '', 'claude'))
        registro = json.loads(modo.read_text())
        for campos, trecho in ((dict(ativacao='1' * 32), 'ligado de novo'), (dict(ate=registro['ate'] + 1), 'ligado de novo'),
                               (dict(versao=2), 'inválido'), (dict(raiz=str(self.tmp)), 'inválido')):
            with self.subTest(campos):
                self.plantar(dict(registro, **campos))
                with self.assertRaisesRegex(ValueError, trecho):
                    modos.valer(self.config, self.estado, 'app--x')
        self.plantar(registro)
        with self.assertRaisesRegex(ValueError, 'venceu'):
            modos.valer(self.config, self.estado, 'app--x', agora=registro['ate'])
        modo.unlink()
        with self.assertRaisesRegex(ValueError, 'desligado'):
            modos.valer(self.config, self.estado, 'app--x')

    def test_nome_do_projeto_com_dois_hifens_e_sessao_direta(self):
        for projeto, sessao in (('app--web', 'app--web--x--y'), ('app--web', 'app--web'), ('app', 'app--x--y')):
            with self.subTest(sessao):
                arquivo = self.plantar(self.copia(sessao), f'{projeto}.json')
                self.assertEqual(modos.valer(self.config, self.estado, sessao)['sessao'], sessao)
                arquivo.unlink()

    def test_sem_copia_ou_sem_modo_nao_decide_nada(self):
        self.assertEqual(modos.valer(self.config, self.estado, 'app--x'), {})
        self.assertEqual(modos.valer(self.config, self.tmp / 'nada', 'app--x'), {})
        (self.estado / 'revisoes/app--x.json').write_text('{"raiz": "/r"}')
        self.assertEqual(modos.valer(self.config, self.estado, 'app--x'), {})

    def test_copia_que_nao_serve(self):
        self.copia()
        for sessao in ('../x', '', 'app--x/..'):
            with self.subTest(sessao), self.assertRaises(ValueError):
                modos.congelado(self.estado, sessao)
        for campos in (dict(delegar='agy'), dict(revisor='codex'), dict(conta_agy='c'), dict(perfil=1),
                       dict(modelos_tarefa=modos.par_do_modo('agy'))):
            with self.subTest(campos):
                self.copia(**campos)
                with self.assertRaisesRegex(ValueError, 'não serve'):
                    modos.congelado(self.estado, 'app--x')

    def test_ativos(self):
        def saida():
            r = subprocess.run([sys.executable, '-I', '-B', RAIZ / 'nucleo/modos.py', 'ativos', self.config],
                               capture_output=True, text=True, check=True)
            return r.stdout.splitlines()
        self.assertEqual(saida(), [])
        self.plantar(self.modo())
        self.plantar(self.modo(desde=1, ate=2), 'vencido.json')
        self.assertEqual(saida(), [str(self.projeto)])
        self.plantar('{', 'ruim.json')
        self.assertEqual(saida(), [str(self.projeto), '-'])
        shutil.rmtree(self.config / 'modos')
        (self.config / 'modos').symlink_to(self.tmp)
        self.assertEqual(saida(), ['-'])


class Ancestrais(unittest.TestCase):
    def test_reconhece_as_formas_de_cada_agente(self):
        versao = '/home/x/.local/share/claude/versions/2.1.358'
        for processo, esperado in (
                (('claude', versao, ['claude', '-p']), 'claude'), (('2.1.358', versao, [versao]), 'claude'),
                (('codex', '/x/vendor/codex', ['/x/vendor/codex']), 'codex'), (('agy', '', ['agy']), 'agy'),
                (('x', '/x/agy', ['x']), 'agy'), (('x', '/x/y', ['/x/agy', '-p']), 'agy'),
                (('bash', '/usr/bin/bash', ['-bash']), ''), (('vim', '/usr/bin/vim', ['vim', 'claude']), ''),
                (('bash', '/usr/bin/bash', ['bash', '/tmp/ligar.sh', '/projetos/claude']), ''),
                (('kthreadd', '', []), '')):
            with self.subTest(processo):
                self.assertEqual(modos.agente_do_processo(*processo), esperado)

    def test_ancestral_ilegivel_recusa(self):
        with tempfile.TemporaryDirectory() as vazio, self.assertRaises(OSError):
            modos.ancestrais(vazio)
        with (mock.patch.object(modos, 'isolado', return_value=False), mock.patch.dict(os.environ, clear=True),
              mock.patch.object(modos, 'ancestrais', side_effect=OSError),
              self.assertRaisesRegex(ValueError, 'não foi possível conferir')):
            modos.recusar_agente()


if __name__ == '__main__':
    unittest.main()
