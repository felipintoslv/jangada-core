"""Prazos dos demais comandos, sem provedores nem servidor tmux reais."""

import ambiente
import ast
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import statistics
import stat
import subprocess
import sys
import tarfile
import time
import unittest
from unittest import mock

CORE = Path(__file__).resolve().parents[1]
BASE = 'de879411f0d7dcd4da92fb747e68ac0a2f288534'  # fim da ISO-06a, independente dos commits desta tarefa
sys.path.insert(0, str(CORE))
from nucleo import git_seguro as seguro

spec = importlib.util.spec_from_file_location('git_prazo', CORE / 'testes/git-prazo.py')
git_prazo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(git_prazo)


def vivo(pid):
    try:
        return Path(f'/proc/{pid}/stat').read_text().split(') ', 1)[1][0] != 'Z'
    except FileNotFoundError:
        return False


class Demais(unittest.TestCase):
    def setUp(self):
        self.a = git_prazo.Ambiente()
        self.addCleanup(self.a.fechar)
        self.a.env.update(JANGADA_ESTADO=str(self.a.estado), JANGADA_CONFIG=str(self.a.config))

    def codigo(self, codigo, *args, prazo=8, entrada=None):
        return self.a.rodar([sys.executable, '-I', '-B', '-c',
                             'import sys; sys.path.insert(0,sys.argv.pop(1)); ' + codigo,
                             str(CORE), *map(str, args)], prazo=prazo, entrada=entrada)

    def base(self):
        destino = self.a.pasta / 'base-core'
        if not destino.exists():
            dados = subprocess.check_output(['git', '-C', str(CORE), 'archive', BASE])
            destino.mkdir()
            with tarfile.open(fileobj=io.BytesIO(dados)) as arquivo:
                arquivo.extractall(destino, filter='data')
        return destino

    def git_falso(self, codigo):
        arquivo = self.a.pasta / 'bin/git'
        arquivo.write_text('#!/usr/bin/python3\n' + codigo)
        arquivo.chmod(0o700)
        return arquivo

    def test_politica_shell_python_igual(self):
        shell = (CORE / 'bin/jangada-config').read_text()
        blindagem = re.search(r'_jangada_git_blindagem=\((.*?)\)', shell, re.S)[1]
        self.assertEqual(tuple(shlex.split(blindagem)), seguro.BLINDAGEM)
        leves = re.search(r'case "\$comando" in\s+(.*?)\) prazo=60', shell, re.S)[1]
        self.assertEqual(set(leves.split('|')), seguro.CONSULTAS_LEVES)
        self.assertIn('limite > 4194304', shell)
        self.assertEqual(seguro.MEMORIA, 4194304 * 1024)
        self.assertIn('_jangada_git_sem_grafts=' + seguro.SEM_GRAFTS, shell)
        self.assertIn('GIT_NO_REPLACE_OBJECTS=1', shell)
        for valor, esperado in [('17', 17), ('0', 600), ('-1', 600), ('x', 600),
                                ('1.5', 600), ('9999999999', 600)]:
            with self.subTest(valor=valor):
                self.a.configurar(valor)
                env = dict(self.a.env, JANGADA_GIT_PRAZO='2')
                p = self.a.shell('printf "%s" "$JANGADA_GIT_PRAZO"')
                self.assertEqual(int(p.stdout), esperado)
                self.assertEqual(seguro.prazo_git(('status',), env), esperado)
                for leve in seguro.CONSULTAS_LEVES:
                    self.assertEqual(seguro.prazo_git(('-c', 'x.y=z', '--git-dir=/tmp', leve), env), 60)
                self.assertEqual(seguro.prazo_git(('comando-novo',), env), esperado)

    def test_python_blindagem_e_memoria_no_filho(self):
        self.git_falso('import json, os, resource, sys\n'
                       'print(json.dumps(dict(args=sys.argv[1:], sem_replace=os.getenv("GIT_NO_REPLACE_OBJECTS"),'
                       'grafts=os.getenv("GIT_GRAFT_FILE"), memoria=resource.getrlimit(resource.RLIMIT_DATA))))\n')
        p = seguro.git(self.a.raiz, 'version', env=self.a.env, text=True)
        dados = json.loads(p.stdout)
        for opcao in seguro.BLINDAGEM:
            self.assertIn(opcao, dados['args'])
        self.assertEqual(dados['sem_replace'], '1')
        self.assertEqual(dados['grafts'], seguro.SEM_GRAFTS)
        self.assertLessEqual(max(dados['memoria']), seguro.MEMORIA)

    def test_python_prazo_mata_grupo_e_respeita_restante(self):
        self.git_falso('import os, signal, time\n'
                       'signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                       'filho=os.fork()\n'
                       'with open(os.environ["HOME"] + "/pids", "a") as f: f.write(str(os.getpid()) + "\\n")\n'
                       'time.sleep(300)\n')
        inicio = time.monotonic()
        with self.assertRaisesRegex(TimeoutError, str(self.a.raiz)):
            seguro.git(self.a.raiz, 'version', prazo=.2, env=self.a.env)
        self.assertLess(time.monotonic() - inicio, 3)
        for pid in (self.a.pasta / 'casa/pids').read_text().splitlines():
            self.assertFalse(vivo(int(pid)), pid)

    def test_python_sinal_limpa_filhos(self):
        self.git_falso('import os, time\n'
                       'filho=os.fork()\n'
                       'with open(os.environ["HOME"] + "/pids", "a") as f: f.write(str(os.getpid()) + "\\n")\n'
                       'time.sleep(300)\n')
        codigo = ('import sys; sys.path.insert(0,sys.argv[1]); from nucleo.git_seguro import git; '
                  'git(sys.argv[2], "version")')
        p = subprocess.Popen([sys.executable, '-I', '-B', '-c', codigo, str(CORE), str(self.a.raiz)],
                             env=self.a.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
        try:
            fim = time.monotonic() + 3
            arquivo = self.a.pasta / 'casa/pids'
            while (not arquivo.exists() or len(arquivo.read_text().splitlines()) < 2) and time.monotonic() < fim:
                time.sleep(.01)
            self.assertTrue(arquivo.exists())
            p.send_signal(signal.SIGTERM)
            p.communicate(timeout=4)
            self.assertNotEqual(p.returncode, 0)
            for pid in arquivo.read_text().splitlines():
                self.assertFalse(vivo(int(pid)), pid)
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()

    def test_erro_comum_visivel_e_consulta_calada(self):
        self.git_falso('import sys\nsys.stderr.write("erro real\\n"); sys.exit(128)\n')
        for consulta in (False, True):
            p = self.codigo('from nucleo.git_seguro import git; '
                            f'p=git(sys.argv[1], "version", consulta={consulta}); sys.exit(p.returncode)',
                            self.a.raiz)
            self.assertEqual(p.returncode, 128)
            self.assertEqual(p.stderr, b'' if consulta else b'erro real\n')

    def test_mapa_fora_do_git_igual_a_base(self):
        alvo = self.a.pasta / 'sem-git'
        alvo.mkdir()
        (alvo / 'nota.md').write_text('nota\n')
        resultados = []
        for core in (self.base(), CORE):
            p = self.a.rodar([str(core / 'bin/jangada-mapa'), '--apenas-arvore', str(alvo)])
            resultados.append((p.returncode, p.stdout, p.stderr))
        self.assertEqual(resultados[0], resultados[1])
        self.assertEqual(resultados[1][2], b'')

    def test_cli_sem_git_cala_erro_como_base(self):
        alvo = self.a.pasta / 'sem-git'
        alvo.mkdir()
        codigo = '''import sys
sys.path.insert(0, sys.argv[1] + "/orquestracao")
import cli
class Estado:
    def __init__(self, *args, **kw):
        print("consulta concluída")
        raise ValueError("fim sintético antes de gravar")
cli.Estado = Estado
sys.argv = ["cli", "fila"]
try:
    cli.main()
except ValueError:
    pass
'''
        resultados = []
        for core in (self.base(), CORE):
            p = self.a.rodar([sys.executable, '-I', '-B', '-c', codigo, str(core)], cwd=alvo)
            resultados.append((p.returncode, p.stdout, p.stderr))
        self.assertEqual(resultados[0], resultados[1])
        self.assertEqual(resultados[1][2], b'')

    def test_plano_segue_link_interno_e_recusa_link_externo(self):
        plano = self.a.raiz / 'plano.json'
        plano.write_text(json.dumps([dict(fontes=['CLAUDE.md'])]))
        (self.a.raiz / 'AGENTS.md').write_text('regras\n')
        (self.a.raiz / 'CLAUDE.md').symlink_to('AGENTS.md')
        codigo = '''import sys, json
sys.path.insert(0, sys.argv[1] + "/orquestracao")
from pathlib import Path
from cli import especificacoes
print(json.dumps(especificacoes(sys.argv[2], Path(sys.argv[3]))))
'''
        resultados = [self.a.rodar([sys.executable, '-I', '-B', '-c', codigo, str(core), str(plano), str(self.a.raiz)])
                      for core in (self.base(), CORE)]
        self.assertEqual(resultados[0].stdout, resultados[1].stdout)
        self.assertEqual(resultados[1].returncode, 0, resultados[1].stderr)
        self.assertIn(str(self.a.raiz / 'AGENTS.md').encode(), resultados[1].stdout)
        (self.a.raiz / 'CLAUDE.md').unlink()
        (self.a.raiz / 'CLAUDE.md').symlink_to(self.a.pasta / 'fora')
        p = self.a.rodar([sys.executable, '-I', '-B', '-c', codigo, str(CORE), str(plano), str(self.a.raiz)])
        self.assertNotEqual(p.returncode, 0)

    def test_versao_grava_sem_timeout_e_le_com_timeout(self):
        real = shutil.which('git')
        self.git_falso('import json, os, sys\n'
                       'p=os.getppid()\n'
                       'args=open(f"/proc/{p}/cmdline", "rb").read().decode().replace("\\0", " ")\n'
                       'with open(os.environ["HOME"] + "/execucoes", "a") as f: f.write(json.dumps([sys.argv[1:], args]) + "\\n")\n'
                       f'os.execv({real!r}, [{real!r}] + sys.argv[1:])\n')
        p = self.a.rodar([str(CORE / 'bin/jangada-versao'), '-C', str(self.a.raiz), '--lancar', '0.1.0'])
        self.assertEqual(p.returncode, 0, p.stderr)
        escritas = set()
        for args, pai in map(json.loads, (self.a.pasta / 'casa/execucoes').read_text().splitlines()):
            if any(c in args for c in ('add', 'commit')) or 'tag' in args and '-a' in args:
                self.assertNotIn('--kill-after', pai)
                escritas.add('tag' if 'tag' in args else 'commit' if 'commit' in args else 'add')
            else:
                self.assertIn('--kill-after', pai)
        self.assertEqual(escritas, {'add', 'commit', 'tag'})

    def test_leitores_recusam_fifo_e_link(self):
        arquivo = self.a.raiz / 'plantado'
        os.mkfifo(arquivo)
        for chamada in ('jangada_ler_regular "$2"',
                        'jangada_ler_da_sessao "$2" teste plantado',
                        'jangada_regravar_registro "$2" teste .'):
            with self.subTest(chamada=chamada):
                if 'sessao' in chamada:
                    args = (self.a.raiz,)
                elif 'regravar' in chamada:
                    (self.a.raiz / 'teste.json').unlink(missing_ok=True)
                    os.mkfifo(self.a.raiz / 'teste.json')
                    args = (self.a.raiz,)
                else:
                    args = (arquivo,)
                p = self.a.shell(chamada, *args, prazo=3)
                self.assertNotEqual(p.returncode, 0)
        with self.assertRaises(ValueError):
            seguro.ler_regular(None, arquivo)
        arquivo.unlink()
        arquivo.symlink_to(self.a.raiz / 'dado')
        with self.assertRaises(OSError):
            seguro.ler_regular(None, arquivo)

    def test_planos_e_fontes_fifo(self):
        sys.path.insert(0, str(CORE / 'orquestracao'))
        from cli import especificacoes
        arquivo = self.a.raiz / 'plano'
        os.mkfifo(arquivo)
        with self.assertRaises(ValueError):
            especificacoes(arquivo, self.a.raiz)
        arquivo.unlink()
        arquivo.write_text(json.dumps([dict(fontes=['plantado'])]))
        os.mkfifo(self.a.raiz / 'plantado')
        with self.assertRaises(ValueError):
            especificacoes(arquivo, self.a.raiz)

    @staticmethod
    def comando(caso, core, a):
        if caso == 'delegar':
            return [str(core / 'bin/jangada-delegar'), 'leitor', 'ler', '--destino', 'local', '--arquivos', 'dado']
        if caso == 'coordenador':
            return [str(core / 'bin/jangada-coordenador'), '--projeto', str(a.raiz)]
        if caso == 'preparar':
            return [str(core / 'bin/jangada-worktree-preparar'), '--simular', '--sem-confianca',
                    str(a.raiz), str(a.pasta / 'destino')]
        if caso in {'mapa', 'versao'}:
            return [str(core / ('bin/jangada-' + caso)), *(['-C'] if caso == 'versao' else []), str(a.raiz)]
        codigo = 'import sys; sys.path.insert(0,sys.argv.pop(1)); '
        codigo += 'sys.path.insert(0,sys.argv[1]+"/orquestracao"); '
        if core == CORE:
            codigo += 'from nucleo import git_seguro as g; g.PRAZO_LEVE=.2; '
        if caso == 'cli':
            codigo += 'import runpy; core=sys.argv.pop(1); sys.argv=["cli", "fila"]; runpy.run_path(core+"/orquestracao/cli.py",run_name="__main__")'
        elif caso == 'cotas':
            codigo += ('from cotas import LISTAR_CONTAS; import subprocess; '
                       'sys.exit(subprocess.call(["bash","-c",LISTAR_CONTAS,"teste",sys.argv[1]+"/bin/jangada-config"]))')
        else:
            codigo += 'from delegacao.implementacao import git; print(git(sys.argv[2], "rev-parse", "HEAD").decode().strip())'
        return [sys.executable, '-I', '-B', '-c', codigo, str(core), str(core), str(a.raiz)]

    def test_fifo_por_comando_prende_na_base_sem_deixar_processos(self):
        base = self.base()
        real_git = shutil.which('git')
        casos = ('delegar', 'coordenador', 'cli', 'cotas', 'preparar', 'implementacao', 'mapa', 'versao')
        for caso in casos:
            with self.subTest(caso=caso):
                a = git_prazo.Ambiente()
                try:
                    a.prazo_curto()
                    a.env.update(JANGADA_ESTADO=str(a.estado), JANGADA_CONFIG=str(a.config))
                    arquivo = a.raiz / '.git' / ('index' if caso in {'preparar', 'mapa'} else 'config')
                    arquivo.unlink(missing_ok=True)
                    os.mkfifo(arquivo)
                    (a.raiz / '.worktreeinclude').write_text('*.tmp\n')
                    (a.pasta / 'destino').mkdir()
                    git = a.pasta / 'bin/git'
                    git.write_text('#!/usr/bin/python3\nimport os, sys\n'
                                   'with open(os.environ["HOME"]+"/pids", "a") as f: f.write(str(os.getpid())+"\\n")\n'
                                   f'os.execv({real_git!r}, [{real_git!r}]+sys.argv[1:])\n')
                    git.chmod(0o700)
                    curl = a.pasta / 'bin/curl'
                    curl.write_text('#!/bin/sh\nexit 93\n')
                    curl.chmod(0o700)
                    with self.assertRaises(subprocess.TimeoutExpired):
                        a.rodar(self.comando(caso, base, a), prazo=.8)
                    p = a.rodar(self.comando(caso, CORE, a), prazo=8)
                    self.assertNotEqual(p.returncode, 0, (caso, p.stdout, p.stderr))
                    self.assertIn(str(a.raiz).encode(), p.stderr)
                    self.assertFalse((a.pasta / 'casa/provedor-chamado').exists())
                    for pid in (a.pasta / 'casa/pids').read_text().splitlines():
                        self.assertFalse(vivo(int(pid)), (caso, pid))
                finally:
                    a.fechar()

    def test_saida_sem_fifo_igual_a_base(self):
        base = self.base()
        (self.a.pasta / 'destino').mkdir()
        curl = self.a.pasta / 'bin/curl'
        curl.write_text('#!/bin/sh\nexit 93\n')
        curl.chmod(0o700)
        for caso in ('delegar', 'coordenador', 'cotas', 'preparar', 'implementacao', 'mapa', 'versao'):
            with self.subTest(caso=caso):
                resultados = []
                for core in (base, CORE):
                    p = self.a.rodar(self.comando(caso, core, self.a), prazo=8)
                    resultados.append((p.returncode, p.stdout, p.stderr))
                self.assertEqual(resultados[0], resultados[1])

    def test_parecer_antigo_fifo_prende_na_base(self):
        sessao, _ = self.a.sessao('parecer')
        parecer = self.a.estado / 'agentes' / ('validacao-' + sessao + '-r1.md')
        os.mkfifo(parecer)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.a.rodar([str(self.base() / 'bin/jangada-agentes'), '--previa', sessao], prazo=2)
        p = self.a.rodar([str(CORE / 'bin/jangada-agentes'), '--previa', sessao], prazo=3)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('parecer ilegível'.encode(), p.stdout)

    def test_fontes_trocadas_por_fifo_apos_conferencia(self):
        plano = self.a.raiz / 'plano.json'
        plano.write_text(json.dumps([dict(fontes=['fonte'])]))
        fonte = self.a.raiz / 'fonte'
        codigo = r'''import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/orquestracao")
from cli import especificacoes
import os
original = Path.is_file
def trocar(p):
    resultado = original(p)
    if p.name == "fonte":
        p.unlink()
        os.mkfifo(p)
    return resultado
Path.is_file = trocar
especificacoes(sys.argv[2], Path(sys.argv[3]))
'''
        fonte.write_text('fonte')
        with self.assertRaises(subprocess.TimeoutExpired):
            self.a.rodar([sys.executable, '-I', '-B', '-c', codigo, str(self.base()),
                          str(plano), str(self.a.raiz)], prazo=1)
        fonte.unlink()
        fonte.write_text('fonte')
        p = self.a.rodar([sys.executable, '-I', '-B', '-c', codigo, str(CORE), str(plano), str(self.a.raiz)], prazo=2)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'regular', p.stderr)

    def test_versao_prazo_nao_vira_repositorio_limpo(self):
        real = shutil.which('git')
        self.git_falso('import os, sys\n'
                       'if "status" in sys.argv: sys.exit(124)\n'
                       f'os.execv({real!r}, [{real!r}] + sys.argv[1:])\n')
        p = self.a.rodar([str(CORE / 'bin/jangada-versao'), '-C', str(self.a.raiz), '--lancar', '0.1.0'])
        self.assertEqual(p.returncode, 124, p.stderr)
        self.assertIn(str(self.a.raiz).encode(), p.stderr)
        self.assertFalse((self.a.raiz / 'CHANGELOG.md').exists())

    def test_head_trocado_entre_lstat_e_open(self):
        fonte = (CORE / 'bin/jangada-config').read_text()
        trecho = fonte[fonte.index('def head_valido('):fonte.index('\ndef usaria(')]
        escopo = dict(os=os, stat=stat, re=re)
        exec(compile(ast.parse(trecho), 'head_valido', 'exec'), escopo)
        arquivo = self.a.raiz / '.git/HEAD'
        original = os.open

        def trocar(nome, flags):
            arquivo.unlink()
            os.mkfifo(arquivo)
            return original(nome, flags)

        with mock.patch('os.open', side_effect=trocar):
            self.assertIsNone(escopo['head_valido'](os.fsencode(arquivo)))

    def test_hook_troca_por_fifo_prende_na_base(self):
        arquivo = self.a.raiz / 'teste.py'
        arquivo.write_text('print("teste")\n')
        stat_falso = self.a.pasta / 'bin/stat'
        real = shutil.which('stat')
        stat_falso.write_text('#!/bin/bash\n' + shlex.quote(real) + ' "$@"\n'
                              'if [[ "${@: -1}" == ' + shlex.quote(str(arquivo)) + ' ]]; then\n'
                              ' rm -f -- ' + shlex.quote(str(arquivo)) + '\n'
                              ' mkfifo -- ' + shlex.quote(str(arquivo)) + '\nfi\n')
        stat_falso.chmod(0o700)
        self.a.env['JANGADA_SESSAO'] = 'teste'
        entrada = json.dumps(dict(cwd=str(self.a.raiz), tool_input=dict(file_path=str(arquivo)))).encode()
        with self.assertRaises(subprocess.TimeoutExpired):
            self.a.rodar([str(self.base() / 'bin/jangada-hook-regras'), 'gravacao'],
                         entrada=entrada, prazo=7)
        self.assertTrue(stat.S_ISFIFO(arquivo.lstat().st_mode))
        p = self.a.rodar([str(CORE / 'bin/jangada-hook-regras'), 'gravacao'], entrada=entrada, prazo=2)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'', b''))

    @unittest.skipUnless(shutil.which('shellcheck'), 'shellcheck ausente')
    def test_hook_shellcheck_igual_a_base(self):
        casos = {
            'sem-shebang': 'printf "%s\\n" $variavel\n',
            'source-relativo': '#!/bin/bash\n# shellcheck source-path=SCRIPTDIR\nsource lib.sh\nprintf "%s\\n" "$variavel"\n',
            'com-shellcheckrc': '#!/bin/bash\nprintf "%s\\n" "$variavel"\n',
        }
        self.a.env['JANGADA_SESSAO'] = 'teste'
        for caso, conteudo in casos.items():
            with self.subTest(caso=caso):
                pasta = self.a.raiz / caso
                pasta.mkdir()
                arquivo = pasta / 'teste.sh'
                arquivo.write_text(conteudo)
                if caso == 'source-relativo':
                    (pasta / 'lib.sh').write_text('variavel="texto"\n')
                if caso == 'com-shellcheckrc':
                    (pasta / '.shellcheckrc').write_text('disable=SC2154\n')
                entrada = json.dumps(dict(cwd=str(self.a.raiz), tool_input=dict(file_path=str(arquivo)))).encode()
                resultados = []
                for core in (self.base(), CORE):
                    p = self.a.rodar([str(core / 'bin/jangada-hook-regras'), 'gravacao'], entrada=entrada)
                    resultados.append((p.returncode, p.stdout, p.stderr))
                self.assertEqual(resultados[0], resultados[1])
                if caso == 'sem-shebang':
                    self.assertIn(b'SC2148', resultados[0][1])
                else:
                    self.assertEqual(resultados[0], (0, b'', b''))
                if caso == 'com-shellcheckrc':
                    (pasta / '.shellcheckrc').unlink()
                    p = self.a.rodar([str(self.base() / 'bin/jangada-hook-regras'), 'gravacao'], entrada=entrada)
                    self.assertIn(b'SC2154', p.stdout)

    def bloco_git_isolar(self, core=CORE):
        texto = (core / 'bin/jangada-isolar').read_text()
        inicio = texto.index('if [[ -n "$JANGADA_GIT_DIR" ]]; then\n', texto.index('# Git.'))
        return texto[inicio:texto.index('\nlistar_ocultos\n', inicio)]

    def test_isolar_tres_consultas_recusam_fifo_e_interrupcao(self):
        real_git = shutil.which('git')
        for chave in ('extensions.worktreeConfig', 'extensions.refStorage', 'core.bare'):
            for modo in ('fifo', 'sinal', 'ausente'):
                with self.subTest(chave=chave, modo=modo):
                    a = git_prazo.Ambiente()
                    try:
                        pasta = a.raiz
                        comum = a.raiz / '.git'
                        gitdir = comum
                        if chave == 'extensions.refStorage':
                            pasta = a.pasta / 'antigo'
                            a.git(a.raiz, 'worktree', 'add', '-q', '--detach', str(pasta))
                            gitdir = Path(a.git(pasta, 'rev-parse', '--absolute-git-dir'))
                        elif chave == 'core.bare':
                            comum = a.raiz / '.bare'
                            (a.raiz / '.git').rename(comum)
                            (a.raiz / '.git').write_text('gitdir: .bare\n')
                            gitdir = comum
                        a.prazo_curto()
                        script = a.pasta / 'bin/git'
                        script.write_text('#!/usr/bin/python3\nimport os, sys\n'
                                          f'if {chave!r} in sys.argv:\n'
                                          ' with open(os.environ["HOME"]+"/pids", "a") as f: f.write(str(os.getpid())+"\\n")\n'
                                          + (' sys.exit(143)\n' if modo == 'sinal' else
                                             ' sys.exit(1)\n' if modo == 'ausente' else
                                             ' alvo=sys.argv[sys.argv.index("--file")+1]\n os.unlink(alvo)\n os.mkfifo(alvo)\n')
                                          + f'os.execv({real_git!r}, [{real_git!r}]+sys.argv[1:])\n')
                        script.chmod(0o700)
                        prefixo = ('set -o pipefail; pasta="$2"; '
                                   'jangada_git_conferir "$pasta" || exit "$?"; '
                                   'JANGADA_GIT_DIR="$3"; JANGADA_GIT_COMUM="$4"; '
                                   'JANGADA_GIT_RAIZ="$5"; JANGADA_GIT_RAMO=""; clone_sessao=0; '
                                   'somente_leitura() { printf "ro:%s\\n" "$1"; }; gravavel() { :; }; ')
                        p = a.shell(prefixo + self.bloco_git_isolar() + '\necho isolamento-liberado',
                                    pasta, gitdir, comum, a.raiz, prazo=5)
                        if modo == 'ausente':
                            anterior = a.shell(prefixo + self.bloco_git_isolar(self.base())
                                               + '\necho isolamento-liberado',
                                               pasta, gitdir, comum, a.raiz, prazo=5)
                            self.assertEqual((p.returncode, p.stdout, p.stderr),
                                             (anterior.returncode, anterior.stdout, anterior.stderr))
                            self.assertEqual(p.returncode, 0, p.stderr)
                            self.assertIn(b'isolamento-liberado', p.stdout)
                            self.assertEqual(p.stderr, b'')
                        else:
                            self.assertIn(p.returncode, (124, 137, 143), p.stderr)
                            self.assertNotIn(b'isolamento-liberado', p.stdout)
                            self.assertIn(str(pasta).encode(), p.stderr)
                        for pid in (a.pasta / 'casa/pids').read_text().splitlines():
                            self.assertFalse(vivo(int(pid)), pid)
                    finally:
                        a.fechar()


    def test_estado_sem_python_preserva_gravacao_e_recusa_fontes_especiais(self):
        minimo = self.a.pasta / 'minimo'
        minimo.mkdir()
        for nome in ('bash', 'jq', 'dirname', 'mkdir', 'rmdir', 'mv', 'sleep', 'date'):
            (minimo / nome).symlink_to(shutil.which(nome))
        self.a.env['PATH'] = str(minimo)
        arquivo = self.a.estado / 'agentes/estado.json'
        arquivo.write_text('{"estado":"iniciado"}')
        comando = 'jangada_alterar_estado "$2" "$2.tmp" \'.estado = "concluido"\''
        p = self.a.shell(comando, arquivo)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(arquivo.read_text())['estado'], 'concluido')
        for tipo in ('fifo', 'link'):
            arquivo.unlink()
            if tipo == 'fifo':
                os.mkfifo(arquivo)
            else:
                arquivo.symlink_to(self.a.raiz / 'dado')
            p = self.a.shell(comando, arquivo, prazo=2)
            self.assertNotEqual(p.returncode, 0)

    def test_preparar_clone_novo_dispensa_so_copia_protegida(self):
        sessao, clone = self.a.sessao('novo')
        copia = self.a.estado / 'revisoes' / (sessao + '.json')
        copia.unlink()
        copia.symlink_to(self.a.raiz / 'dado')
        comando = [str(CORE / 'bin/jangada-worktree-preparar'), '--sem-confianca', '--simular',
                   str(self.a.raiz), str(clone)]
        p = self.a.rodar(comando)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'protegida', p.stderr)
        comando.insert(1, '--clone-novo')
        p = self.a.rodar(comando)
        self.assertEqual(p.returncode, 0, p.stderr)
        alternates = clone / '.git/objects/info/alternates'
        alternates.unlink()
        os.mkfifo(alternates)
        p = self.a.rodar(comando, prazo=3)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'regular', p.stderr)

    def test_core_sem_config_continua_recusado(self):
        incompleto = self.a.pasta / 'core-incompleto'
        incompleto.mkdir()
        with mock.patch.object(seguro, 'CORE', incompleto), self.assertRaisesRegex(ValueError, 'jangada-config'):
            seguro.conferir_pasta(self.a.raiz, env=self.a.env)

    def test_core_reduzido_do_executor_copia_config(self):
        spec = importlib.util.spec_from_file_location('fixture_executor_config', CORE / 'testes/executor.py')
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        teste = fixture.Execucao('test_principais_entregam_sem_aprovar_ou_chamar_outro_modelo')
        try:
            with mock.patch.object(fixture, 'Estado'):
                teste.setUp()
            self.assertEqual((teste.raiz / 'bin/jangada-config').read_bytes(),
                             (CORE / 'bin/jangada-config').read_bytes())
        finally:
            teste.doCleanups()

    def test_regra_estatica_recusa_git_antigo_em_shell_e_python(self):
        raiz = self.a.pasta / 'fontes-estaticas'
        (raiz / 'bin').mkdir(parents=True)
        (raiz / 'orquestracao').mkdir()
        shell = raiz / 'bin/jangada-delegar'
        python = raiz / 'orquestracao/cotas.py'
        antigas = [
            'pasta="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"',
            'projeto="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"',
            'raiz_clone="$(git config --local --get jangada.raiz 2>/dev/null || true)"',
            'repo="$(git rev-parse --show-toplevel 2>/dev/null || echo "$JANGADA_CORE_PATH")"',
            'pasta="$(git -c core.fsmonitor=false -c core.hooksPath=/dev/null rev-parse --show-toplevel 2>/dev/null || pwd)"',
            'git status', 'echo x | git diff', 'true && git log', 'true; git show',
            'timeout 5 git status', 'printf "%s" "$(git version)"',
            'while read -r x; do :; done < <(git ls-files)',
            'case x in x) git status;; esac',
        ]
        regra = git_prazo.Prazos('test_demais_git_passam_pelos_executores')
        for linha in antigas:
            for linguagem in ('shell', 'python'):
                with self.subTest(linha=linha, linguagem=linguagem):
                    shell.write_text(linha if linguagem == 'shell' else '# sem Git\n')
                    python.write_text('LISTAR_CONTAS = ' + repr(linha) if linguagem == 'python' else '')
                    with mock.patch.object(git_prazo, 'CORE', raiz), self.assertRaises(AssertionError):
                        regra.test_demais_git_passam_pelos_executores()
        for expressao in ("['git', 'status']", "('git', 'status')"):
            for fonte in ('comando = ' + expressao,
                          'def chamar():\n    return ' + expressao,
                          'config = {"comando": ' + expressao + '}'):
                with self.subTest(fonte=fonte):
                    shell.write_text('# sem Git\n')
                    python.write_text(fonte)
                    with mock.patch.object(git_prazo, 'CORE', raiz), self.assertRaises(AssertionError):
                        regra.test_demais_git_passam_pelos_executores()
        for linha in ('echo "git status"', 'printf "%s" \'git rev-parse HEAD\'', 'find . -name .git -prune', 'command -v git'):
            self.assertEqual(git_prazo.git_em_shell(linha), [], linha)

    def test_aceitar_confere_fifo_antes_do_git_e_preserva_destino(self):
        spec = importlib.util.spec_from_file_location('implementacao_aceite', CORE / 'delegacao/implementacao.py')
        implementacao = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(implementacao)
        base = self.a.git(self.a.raiz, 'rev-parse', 'HEAD')
        identificador = '00000000-0000-0000-0000-000000000001'
        with mock.patch.dict(os.environ, JANGADA_ESTADO=str(self.a.estado)):
            execucao = implementacao.pasta_execucoes(self.a.raiz) / identificador
        (execucao / 'arquivos').mkdir(parents=True)
        original = (self.a.raiz / 'dado').read_bytes()
        contrato = dict(id=identificador, raiz=str(self.a.raiz), base=base, fontes=['dado'],
                        permitidos=['dado'], novos=[], hashes_fontes={'dado': implementacao.resumo(original)})
        (execucao / 'contrato.json').write_bytes(implementacao.codificar(contrato))
        (execucao / 'estado.json').write_text('{"estado":"aguarda_autor"}')
        proposta = execucao / 'arquivos/dado'
        proposta.write_text('alteração proposta\n')
        proposta.chmod(0o600)
        entrega = implementacao.conferir_entrega(execucao, contrato)
        (execucao / 'entrega.json').write_bytes(implementacao.codificar(entrega))
        real = shutil.which('git')
        self.git_falso('import os, sys\n'
                       'open(os.environ["HOME"]+"/git.pid", "w").write(str(os.getpid()))\n'
                       f'os.execv({real!r}, [{real!r}]+sys.argv[1:])\n')
        os.mkfifo(self.a.raiz / '.git/objects/info/alternates')
        comando = [sys.executable, '-I', '-B', str(CORE / 'delegacao/implementacao.py'), '--base', base]
        pid = self.a.pasta / 'casa/git.pid'
        try:
            p = self.a.rodar([*comando, '--aceitar', identificador, '--entrega',
                              implementacao.resumo(implementacao.codificar(entrega))], prazo=3)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(b'regular', p.stderr)
            self.assertEqual((self.a.raiz / 'dado').read_bytes(), original)
            self.assertEqual(json.loads((execucao / 'estado.json').read_text())['estado'], 'aguarda_autor')
            self.assertFalse(pid.exists(), 'o Git não deve ser iniciado antes da conferência')
            p = self.a.rodar([*comando, '--devolver', identificador, '--motivo', 'não aceitar'], prazo=3)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertFalse(pid.exists(), 'devolver não consulta o Git')
        finally:
            if pid.exists() and vivo(int(pid.read_text())):
                try:
                    os.killpg(os.getpgid(int(pid.read_text())), signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_mapa_nome_latin1_igual_a_base(self):
        nome = os.fsencode(self.a.raiz) + b'/caf\xe9.txt'
        fd = os.open(nome, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
        self.a.git(self.a.raiz, 'config', 'core.quotePath', 'false')
        self.a.git(self.a.raiz, 'add', '-A')
        resultados = []
        for core in (self.base(), CORE):
            p = self.a.rodar([str(core / 'bin/jangada-mapa'), '--apenas-arvore', str(self.a.raiz)])
            resultados.append((p.returncode, p.stdout, p.stderr))
        self.assertEqual(resultados[0], resultados[1])
        self.assertEqual(resultados[1][0], 0)

    def test_config_link_e_ilegivel_mantem_paridade(self):
        arquivo = self.a.config / 'jangada.conf'
        externo = self.a.pasta / 'dotfiles.conf'
        externo.write_text('JANGADA_GIT_PRAZO=17\n')
        arquivo.unlink()
        arquivo.symlink_to(externo)
        self.assertEqual(seguro.prazo_pesado(self.a.env), 17)
        p = self.a.shell('printf "%s" "$JANGADA_GIT_PRAZO"')
        self.assertEqual(p.stdout, b'17')
        for tipo in ('ausente', 'fifo', 'pasta'):
            with self.subTest(tipo=tipo):
                arquivo.unlink(missing_ok=True)
                if tipo == 'fifo':
                    os.mkfifo(arquivo)
                elif tipo == 'pasta':
                    arquivo.mkdir()
                self.assertEqual(seguro.prazo_pesado(self.a.env), 600)
                p = self.a.shell('printf "%s" "$JANGADA_GIT_PRAZO"')
                self.assertEqual(p.stdout, b'600')
                if tipo == 'pasta':
                    arquivo.rmdir()
        with mock.patch.object(seguro, 'ler_regular', side_effect=PermissionError('ilegível')):
            self.assertEqual(seguro.prazo_pesado(self.a.env), 600)

    def test_mapa_recusa_sinal_nas_duas_consultas(self):
        real = shutil.which('git')
        for comando in ('rev-parse', 'ls-files'):
            for codigo in (128, 124, 137, 143):
                with self.subTest(comando=comando, codigo=codigo):
                    self.git_falso('import os, sys\n'
                                   f'if {comando!r} in sys.argv: sys.exit({codigo})\n'
                                   f'os.execv({real!r}, [{real!r}]+sys.argv[1:])\n')
                    p = self.a.rodar([str(CORE / 'bin/jangada-mapa'), str(self.a.raiz)])
                    if codigo == 128:
                        self.assertEqual(p.returncode, 0, p.stderr)
                        self.assertEqual(p.stderr, b'')
                    else:
                        self.assertNotEqual(p.returncode, 0)
                        self.assertEqual(p.stdout, b'')
                        self.assertIn(str(self.a.raiz).encode(), p.stderr)

    def test_versao_sem_commits_igual_a_base(self):
        vazio = self.a.pasta / 'vazio'
        self.a.git(self.a.raiz, 'init', '-q', str(vazio))
        resultados = []
        for core in (self.base(), CORE):
            p = self.a.rodar([str(core / 'bin/jangada-versao'), '-C', str(vazio)])
            resultados.append((p.returncode, p.stdout, p.stderr))
        self.assertEqual(resultados[0], resultados[1])
        self.assertEqual(resultados[1][0], 0)
        self.assertIn(b'sem vers', resultados[1][1])

    def test_versao_toda_leitura_recusa_sinal_e_preserva_falha_comum(self):
        casos = [
            (('describe',), ()),
            (('rev-parse', '--short'), ()),
            (('tag',), ('--novidades',)),
            (('tag',), ('--registro',)),
            (('log',), ('--novidades',)),
            (('log',), ('--registro',)),
            (('for-each-ref',), ('--registro',)),
            (('status',), ('--lancar', '0.2.0')),
            (('log',), ('--lancar', '0.2.0')),
            (('for-each-ref',), ('--lancar', '0.2.0')),
            (('rev-parse', '--short'), ('--lancar', '0.2.0')),
        ]
        real = shutil.which('git')
        base = self.base()
        for alvo, args in casos:
            for codigo in (128, 124, 143):
                with self.subTest(alvo=alvo, args=args, codigo=codigo):
                    resultados = []
                    for core in ((base, CORE) if codigo == 128 else (CORE,)):
                        a = git_prazo.Ambiente()
                        try:
                            (a.raiz / 'CHANGELOG.md').write_text('registro anterior\n')
                            a.git(a.raiz, 'add', '-A')
                            a.git(a.raiz, 'commit', '-qm', 'registro anterior')
                            if alvo != ('describe',) and not (alvo == ('rev-parse', '--short') and not args):
                                a.git(a.raiz, 'tag', 'v0.1.0')
                            (a.raiz / 'novo').write_text('novo\n')
                            a.git(a.raiz, 'add', '-A')
                            a.git(a.raiz, 'commit', '-qm', 'feat: novo')
                            antes = a.git(a.raiz, 'rev-parse', 'HEAD')
                            script = a.pasta / 'bin/git'
                            script.write_text('#!/usr/bin/python3\nimport os, sys\n'
                                              f'if all(x in sys.argv for x in {alvo!r}): sys.exit({codigo})\n'
                                              f'os.execv({real!r}, [{real!r}]+sys.argv[1:])\n')
                            script.chmod(0o700)
                            p = a.rodar([str(core / 'bin/jangada-versao'), '-C', str(a.raiz), *args])
                            if codigo == 128:
                                saida = re.sub(rb'commit [0-9a-f]+', b'commit HASH', p.stdout).replace(str(a.raiz).encode(), b'REPO')
                                saida = re.sub(rb'\([0-9a-f]{7,}\)', b'(HASH)', saida)
                                erros = p.stderr.replace(str(a.raiz).encode(), b'REPO')
                                resultados.append((p.returncode, saida, erros))
                            else:
                                self.assertEqual(p.returncode, codigo, p.stderr)
                                self.assertIn(str(a.raiz).encode(), p.stderr)
                                if args and args[0] == '--lancar' and alvo != ('rev-parse', '--short'):
                                    self.assertEqual((a.raiz / 'CHANGELOG.md').read_text(), 'registro anterior\n')
                                    self.assertEqual(a.git(a.raiz, 'rev-parse', 'HEAD'), antes)
                                    self.assertEqual(a.git(a.raiz, 'tag', '-l', 'v0.2.0'), '')
                        finally:
                            a.fechar()
                    if codigo == 128:
                        self.assertEqual(resultados[0], resultados[1])

    def test_hook_shellcheck_lento_preserva_avisos(self):
        arquivo = self.a.raiz / 'teste.md'
        arquivo.write_text('#!/bin/bash\n# ' + self.a.env['HOME'] + ' e travessão —\necho teste\n')
        script = self.a.pasta / 'bin/shellcheck'
        script.write_text('#!/usr/bin/python3\nimport os, time\n'
                          'open(os.environ["HOME"]+"/shellcheck.pid", "w").write(str(os.getpid()))\n'
                          'time.sleep(300)\n')
        script.chmod(0o700)
        self.a.env['JANGADA_SESSAO'] = 'teste'
        entrada = json.dumps(dict(cwd=str(self.a.raiz), tool_input=dict(file_path=str(arquivo)))).encode()
        p = self.a.rodar([str(CORE / 'bin/jangada-hook-regras'), 'gravacao'], entrada=entrada, prazo=7)
        self.assertEqual(p.returncode, 0, p.stderr)
        contexto = json.loads(p.stdout)['hookSpecificOutput']['additionalContext']
        self.assertIn('caminho pessoal', contexto)
        self.assertIn('travessão', contexto)
        pid = int((self.a.pasta / 'casa/shellcheck.pid').read_text())
        self.assertFalse(vivo(pid))

    def test_delegar_registra_recusas_do_git_sem_caminhos_no_motivo(self):
        real = shutil.which('git')
        for alvo in (('rev-parse', '--show-toplevel'), ('rev-parse', '--git-common-dir'), ('config', '--local'), ()):
            for codigo in ((124, 143) if alvo else (1,)):
                with self.subTest(alvo=alvo, codigo=codigo):
                    a = git_prazo.Ambiente()
                    try:
                        if alvo:
                            script = a.pasta / 'bin/git'
                            script.write_text('#!/usr/bin/python3\nimport os, sys\n'
                                              f'if all(x in sys.argv for x in {alvo!r}): sys.exit({codigo})\n'
                                              f'os.execv({real!r}, [{real!r}]+sys.argv[1:])\n')
                            script.chmod(0o700)
                        else:
                            (a.raiz / '.git/objects/info').mkdir(exist_ok=True)
                            os.mkfifo(a.raiz / '.git/objects/info/alternates')
                        p = a.rodar([str(CORE / 'bin/jangada-delegar'), 'leitor', 'ler', '--destino', 'local', '--arquivos', 'dado'])
                        self.assertEqual(p.returncode, 4, p.stderr)
                        registros = (a.estado / 'delegacoes.jsonl').read_text().splitlines()
                        self.assertEqual(len(registros), 1)
                        registro = json.loads(registros[0])
                        self.assertEqual(registro['codigo_saida'], 4)
                        self.assertTrue(registro['recusa'])
                        self.assertEqual(registro['pasta'], str(a.raiz))
                        self.assertIn(registro['motivo_codigo'], ('git_interrompido', 'git_recusado'))
                        self.assertTrue(registro['motivo'])
                        self.assertNotIn(str(a.raiz), registro['motivo'])
                        self.assertNotIn(a.env['HOME'], registro['motivo'])
                        self.assertFalse((a.pasta / 'casa/provedor-chamado').exists())
                    finally:
                        a.fechar()

    def test_contas_agy_prazo_externo_limpa_grupo_e_publica_motivo(self):
        self.git_falso('import os, time\n'
                       'os.fork()\n'
                       'with open(os.environ["HOME"]+"/pids", "a") as f: f.write(str(os.getpid())+"\\n")\n'
                       'time.sleep(300)\n')
        codigo = '''import os, sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[1]+"/orquestracao")
import cotas
from pathlib import Path
cotas.PRAZO_CONTAS=.2
os.chdir(sys.argv[2])
try:
    cotas.contas_agy(Path(sys.argv[1]))
except TimeoutError:
    sys.exit(4)
'''
        try:
            p = self.a.rodar([sys.executable, '-I', '-B', '-c', codigo, str(CORE), str(self.a.raiz)], prazo=6)
            self.assertEqual(p.returncode, 4, p.stderr)
            self.assertIn(str(self.a.raiz).encode(), p.stderr)
            self.assertIn(b'prazo', p.stderr)
            pids = (self.a.pasta / 'casa/pids').read_text().splitlines()
            self.assertGreaterEqual(len(pids), 2)
            for pid in pids:
                self.assertFalse(vivo(int(pid)), pid)
        finally:
            arquivo = self.a.pasta / 'casa/pids'
            if arquivo.exists():
                for pid in arquivo.read_text().splitlines():
                    if vivo(int(pid)):
                        try:
                            os.killpg(os.getpgid(int(pid)), signal.SIGKILL)
                        except ProcessLookupError:
                            pass

    def test_contas_agy_repassa_erro_interrompido(self):
        self.git_falso('import sys\nsys.exit(143)\n')
        p = self.codigo('sys.path.insert(0,sys.argv[1]+"/orquestracao"); from cotas import contas_agy; '
                        'from pathlib import Path; contas_agy(Path(sys.argv[1]))', CORE)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(str(self.a.raiz).encode(), p.stderr)
        self.assertIn(b'interrompido', p.stderr)


def medir():
    teste = Demais()
    teste.setUp()
    try:
        a = teste.a
        arquivo = a.raiz / 'teste.py'
        arquivo.write_text('print("teste")\n')
        a.env['JANGADA_SESSAO'] = 'teste'
        cenarios = [('gravacao', dict(cwd=str(a.raiz), tool_input=dict(file_path=str(arquivo)))),
                    ('coordenacao', dict(cwd=str(a.raiz), source='startup'))]
        for modo, evento in cenarios:
            tempos = {str(core): [] for core in (teste.base(), CORE)}
            for _ in range(31):
                for core, valores in tempos.items():
                    env = dict(a.env)
                    if modo == 'coordenacao':
                        env.pop('JANGADA_SESSAO', None)
                    inicio = time.perf_counter()
                    p = subprocess.run([core + '/bin/jangada-hook-regras', modo], env=env,
                                       input=json.dumps(evento).encode(), capture_output=True, timeout=8)
                    if p.returncode:
                        raise AssertionError(p.stderr)
                    valores.append(1000 * (time.perf_counter() - inicio))
            base, atual = (statistics.median(v) for v in tempos.values())
            print(f'hook {modo}: base {base:.3f} ms; atual {atual:.3f} ms; diferença {atual-base:+.3f} ms')
        tempos = []
        for comando in (lambda: subprocess.run(['git', 'version'], capture_output=True, env=a.env),
                        lambda: seguro.git(a.raiz, 'version', env=a.env)):
            valores = []
            for _ in range(101):
                inicio = time.perf_counter()
                comando()
                valores.append(1000 * (time.perf_counter() - inicio))
            tempos.append(statistics.median(valores))
        print(f'git: puro {tempos[0]:.3f} ms; executor {tempos[1]:.3f} ms; diferença {tempos[1]-tempos[0]:+.3f} ms')
    finally:
        teste.doCleanups()


if __name__ == '__main__':
    if '--medir' in sys.argv:
        medir()
    else:
        unittest.main()
