#!/usr/bin/env python3
"""Confere a lista da entrega e a suíte em bubblewrap real, sem provedores."""
import ambiente
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

CORE = Path(__file__).resolve().parents[1]
MODULO = CORE / 'nucleo/entrega_unica.py'
spec = importlib.util.spec_from_file_location('entrega_unica', MODULO)
entrega = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entrega)


class Entrega(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='entrega-unica-')
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.repo = self.raiz / 'projeto'
        self.repo.mkdir()
        self.home = self.raiz / 'home'
        self.home.mkdir()
        self.env = entrega.ambiente() | {'HOME': str(self.home),
                                       'GIT_AUTHOR_NAME': 'Teste', 'GIT_AUTHOR_EMAIL': 'teste@local',
                                       'GIT_COMMITTER_NAME': 'Teste', 'GIT_COMMITTER_EMAIL': 'teste@local'}
        self.git('init', '-q', '--template=')
        self.gravar('normal.txt', 'inicial\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD')
        self.estado = self.home / '.local/state/jangada'
        self.config = self.home / '.config/jangada'
        for p in (self.estado, self.config, self.home / '.codex'):
            p.mkdir(parents=True)
            (p / 'segredo').write_text('não pode ler nem alterar')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *map(str, args)], env=self.env,
                              check=True, capture_output=True).stdout.decode().strip()

    def gravar(self, nome, texto='conteúdo\n', modo=0o644):
        p = self.repo / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texto)
        p.chmod(modo)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'teste', '--allow-empty')
        return self.git('rev-parse', 'HEAD')

    def espelho(self):
        cabeca = self.commit()
        mirror = self.raiz / ('espelho-' + cabeca)
        if not mirror.exists():
            subprocess.run(['git', 'clone', '-q', '--mirror', '--no-local', str(self.repo), str(mirror)],
                           env=self.env, check=True, capture_output=True)
        return entrega.Espelho(mirror, self.base, cabeca)

    def conferir(self):
        return entrega.arquivos(self.espelho())

    def marcar(self, sinal):
        self.gravar(sinal)
        self.base = self.commit()

    def test_proibidos_em_toda_profundidade_e_caixa(self):
        for prefixo in ('', 'a/b/c/'):
            for nome in ('AGENTS.md', 'cLaUdE.mD', 'GEMINI.md', '.claude/a', '.CODEX/a',
                         '.gemini/a', '.agents/a', '.jangada/a'):
                with self.subTest(prefixo=prefixo, nome=nome):
                    self.gravar(prefixo + nome)
                    r = self.conferir()
                    self.assertTrue(any(v['caminho'] == prefixo + nome for v in r['recusados']))

    def test_renomeacoes_de_e_para_proibido(self):
        self.gravar('a/.claude/origem', 'origem\n' * 30)
        self.gravar('permitido', 'destino\n' * 30)
        self.base = self.commit()
        self.git('mv', 'a/.claude/origem', 'fora')
        self.git('mv', 'permitido', 'a/.claude/destino')
        r = self.conferir()
        self.assertEqual(len(r['arquivos']), 2)
        self.assertTrue(all(v['status'].startswith('R') for v in r['arquivos']))
        self.assertEqual({v['caminho'] for v in r['recusados']},
                         {'a/.claude/origem', 'a/.claude/destino'})
        self.assertTrue(all(v['modo_origem'] == v['modo_destino'] == '100644' for v in r['arquivos']))

    def test_core_reconhecido_so_pela_base(self):
        self.marcar('bin/jangada-isolar')
        (self.repo / 'bin/jangada-isolar').unlink()
        self.gravar('README.md')
        self.gravar('docs/fundo/a.md')
        self.gravar('docs/a.txt')
        self.gravar('novo.py')
        r = self.conferir()
        self.assertEqual(r['projeto'], 'core')
        self.assertEqual({v['caminho'] for v in r['recusados']},
                         {'bin/jangada-isolar', 'docs/a.txt', 'novo.py'})

    def test_sinais_na_cabeca_nao_trocam_projeto(self):
        self.gravar('bin/jangada-isolar')
        self.gravar('jangada-shell.sh')
        r = self.conferir()
        self.assertEqual(r['projeto'], 'comum')
        self.assertFalse(r['recusados'])

    def test_shell_com_cabeca_sem_sinal(self):
        self.marcar('jangada-shell.sh')
        (self.repo / 'jangada-shell.sh').unlink()
        self.gravar('bin/comando')
        r = self.conferir()
        self.assertEqual(r['projeto'], 'shell')
        self.assertEqual({v['caminho'] for v in r['recusados']}, {'jangada-shell.sh', 'bin/comando'})

    def test_shell_todos_sinais_e_areas(self):
        for sinal in ('menus/tarefas/sinal', 'jangada-shell.sh', 'bin/jangada-shell-config'):
            with self.subTest(sinal=sinal):
                self.gravar(sinal)
                self.base = self.commit()
                (self.repo / sinal).unlink()
                for area in entrega.SHELL:
                    self.gravar(area + '/a' if '.' not in area else area, 'alterado\n')
                r = self.conferir()
                self.assertEqual(r['projeto'], 'shell')
                self.assertTrue(entrega.SHELL <= {v['caminho'].removesuffix('/a') for v in r['recusados']})
                self.git('reset', '--hard', self.git('rev-list', '--max-parents=0', 'HEAD'))

    def test_links_destinos_encadeados_e_destaque(self):
        for nome, alvo in {'seguro': 'normal.txt', 'fora': '../fora', 'absoluto': '/etc/passwd',
                           'proibido': 'a/.CoDeX/token', 'ponte': '.agents',
                           'encadeado': 'ponte/token', 'ciclo': 'ciclo',
                           'apagado': 'a/.claude/../normal.txt'}.items():
            (self.repo / nome).symlink_to(alvo)
        r = self.conferir()
        self.assertEqual({v['caminho'] for v in r['destaques']}, {'seguro'})
        self.assertEqual(len({v['caminho'] for v in r['recusados']}), 7)

    def test_submodulo_seguro_proibido_e_externo(self):
        for nome, alvo in (('modulo', 'fontes'), ('externo', '../fora'),
                           ('remoto', 'https://exemplo.invalid/a'), ('proibido', '.codex/a')):
            self.gravar('.gitmodules', f'[submodule "m"]\npath = {nome}\nurl = {alvo}\n')
            self.git('add', '.gitmodules')
            self.git('update-index', '--add', '--cacheinfo', '160000,' + self.base + ',' + nome)
            self.git('commit', '-qm', 'submódulo')
            # Não passa por git add: ele removeria o gitlink sintético.
            esp = entrega.Espelho(self.repo / '.git', self.base, self.git('rev-parse', 'HEAD'))
            r = entrega.arquivos(esp)
            with self.subTest(nome=nome):
                self.assertEqual(bool(r['recusados']), nome != 'modulo')
                self.assertEqual(bool(r['destaques']), nome == 'modulo')
            self.git('reset', '--hard', self.base)

    def test_executavel_novo_e_modo_alterado(self):
        self.gravar('novo', modo=0o755)
        (self.repo / 'normal.txt').chmod(0o755)
        r = self.conferir()
        self.assertFalse(r['recusados'])
        self.assertEqual({v['caminho'] for v in r['destaques']}, {'novo', 'normal.txt'})

    def test_gitmodules_alterado_sem_mudar_gitlink(self):
        self.gravar('.gitmodules', '[submodule "m"]\npath = modulo\nurl = fontes\n')
        self.git('add', '.gitmodules')
        self.git('update-index', '--add', '--cacheinfo', '160000,' + self.base + ',modulo')
        self.git('commit', '-qm', 'submódulo')
        self.base = self.git('rev-parse', 'HEAD')
        self.gravar('.gitmodules', '[submodule "m"]\npath = modulo\nurl = .CoDeX/token\n')
        self.git('add', '.gitmodules')
        self.git('commit', '-qm', 'destino')
        esp = entrega.Espelho(self.repo / '.git', self.base, self.git('rev-parse', 'HEAD'))
        r = entrega.arquivos(esp)
        self.assertEqual({v['caminho'] for v in r['recusados']}, {'modulo'})
        self.assertEqual(len(r['arquivos']), 1)

    def test_core_recusa_modos_mesmo_em_documentacao(self):
        self.marcar('bin/jangada-isolar')
        self.gravar('docs/executavel.md', modo=0o755)
        (self.repo / 'docs/link.md').symlink_to('../README.md')
        self.git('add', '-A')
        self.git('update-index', '--add', '--cacheinfo', '160000,' + self.base + ',docs/modulo.md')
        self.git('commit', '-qm', 'modos')
        r = entrega.arquivos(entrega.Espelho(self.repo / '.git', self.base, self.git('rev-parse', 'HEAD')))
        self.assertEqual({v['caminho'] for v in r['recusados']},
                         {'docs/link.md', 'docs/executavel.md', 'docs/modulo.md'})

    def test_quebra_linha_e_controles_na_saida_json(self):
        self.gravar('a\nb')
        self.gravar('a\x1b\u202eb')
        esp = self.espelho()
        p = subprocess.run([sys.executable, '-I', '-B', str(MODULO), 'arquivos',
                            str(esp.caminho), esp.base, esp.cabeca], capture_output=True)
        self.assertEqual(p.returncode, 1)
        r = json.loads(p.stdout)
        self.assertTrue(r['recusados'])
        texto = str(r)
        self.assertNotIn('\x1b', texto)
        self.assertNotIn('\u202e', texto)

    def test_leitura_invalida_recusa(self):
        for sha in ('HEAD', 'a' * 40):
            with self.assertRaises(ValueError):
                entrega.Espelho(self.repo / '.git', self.base, sha)

    def test_arvore_trabalho_e_ramo_nao_influem(self):
        self.gravar('permitido')
        esp = self.espelho()
        self.gravar('AGENTS.md')
        self.commit()
        self.assertFalse(entrega.arquivos(esp)['recusados'])

    def test_sem_suite(self):
        r = entrega.suite(self.espelho(), self.estado, 20)
        self.assertTrue(r['sem_suite'])
        self.assertFalse(r['recusado'])
        self.assertFalse((self.estado / 'integracoes').exists())

    def exigir_bwrap(self):
        p = subprocess.run(['bwrap', '--ro-bind', '/', '/', '--unshare-net', '--', 'true'],
                           capture_output=True)
        if p.returncode:
            motivo = 'bwrap real não abre: ' + p.stderr.decode().strip()
            if os.environ.get('JANGADA_TESTES_EXIGIR_ISOLAMENTO') == '1':
                self.fail(motivo)
            self.skipTest(motivo)

    def executar_suite(self, script, prazo=20):
        self.gravar('testes/verificar.sh', script)
        esp = self.espelho()
        # Credenciais e aberturas herdadas não chegam ao executor.
        antigo = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(antigo)))
        os.environ.update(HOME=str(self.home), JANGADA_ESTADO=str(self.estado),
                          JANGADA_CONFIG=str(self.config), JANGADA_SESSAO='sessao-secreta',
                          JANGADA_ISOLAR_ESCRITA=str(self.home), JANGADA_ISOLAR_CASA='inteira',
                          TOKEN='segredo', PATH=str(self.estado) + ':' + antigo['PATH'])
        r = entrega.suite(esp, self.estado, prazo)
        self.assertEqual(list((self.estado / 'integracoes').iterdir()), [])
        return r

    def test_suite_passa_falha_prazo_e_pulados(self):
        self.exigir_bwrap()
        for script, codigo, venceu in (('echo pulado: opcional; exit 0', 0, False),
                                       ('exit 7', 7, False), ('sleep 30', 124, True)):
            with self.subTest(script=script):
                r = self.executar_suite(script, 3 if venceu else 20)
                self.assertEqual(r['codigo'], codigo, r)
                self.assertEqual(r['prazo_vencido'], venceu)
                self.assertEqual(r['recusado'], codigo != 0)
                self.assertEqual(bool(r['pulados']), 'pulado' in script)

    def test_suite_nao_alcanca_rede_login_estado_config_ou_sessao(self):
        proibidos = [self.estado, self.config, self.home / '.codex']
        script = '''set -eu
python3 - <<'PY'
import os, pathlib, socket
assert 'TOKEN' not in os.environ
assert 'JANGADA_SESSAO' not in os.environ
assert [nome for _, nome in socket.if_nameindex()] == ['lo']
s = socket.socket()
s.settimeout(1)
try:
    s.connect(('1.1.1.1', 443))
except OSError:
    pass
else:
    raise AssertionError('rede disponível')
for nome in @@PROIBIDOS@@:
    p = pathlib.Path(nome)
    assert not (p / 'segredo').exists(), nome
    try:
        (p / 'segredo').write_text('alterado')
    except OSError:
        pass
assert not pathlib.Path(@@SESSAO@@).exists()
assert not pathlib.Path(@@CORE_ORIGINAL@@, 'nucleo/entrega_unica.py').exists()
assert os.read(0, 1) == b''
pathlib.Path('criado').write_text('só na cópia')
PY
'''.replace('@@PROIBIDOS@@', repr(list(map(str, proibidos))))
        script = script.replace('@@SESSAO@@', repr(str(self.repo))).replace('@@CORE_ORIGINAL@@', repr(str(CORE)))
        self.assertNotIn('@@', script)
        compile(script.split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0], '<suíte isolada>', 'exec')
        self.exigir_bwrap()
        r = self.executar_suite(script)
        self.assertEqual(r['codigo'], 0, r)
        self.assertFalse((self.repo / 'criado').exists())
        for p in proibidos:
            self.assertEqual((p / 'segredo').read_text(), 'não pode ler nem alterar')

    def test_suite_export_ignore_nao_esconde_script(self):
        self.exigir_bwrap()
        self.gravar('.gitattributes', 'testes export-ignore\n')
        self.assertEqual(self.executar_suite('exit 8')['codigo'], 8)

    def test_suite_git_da_copia_vem_do_espelho(self):
        self.exigir_bwrap()
        r = self.executar_suite('git ls-files --error-unmatch testes/verificar.sh; git cat-file -e HEAD:testes/verificar.sh')
        self.assertEqual(r['codigo'], 0, r)

    def test_suite_limita_saida(self):
        self.exigir_bwrap()
        r = self.executar_suite("python3 -c 'print(\"x\" * 200000)'")
        self.assertEqual(r['codigo'], 0, r)
        self.assertTrue(r['saida_cortada'])
        self.assertLess(len(r['saida']), entrega.LIMITE_SAIDA + 150)
        self.assertIn('saída cortada', r['saida'])

    def test_prazo_inclui_montagem(self):
        self.gravar('testes/verificar.sh', 'exit 0')
        esp = self.espelho()
        original = esp.git

        def lento(*args):
            time.sleep(0.02)
            return original(*args)

        esp.git = lento
        r = entrega.suite(esp, self.estado, 0.001)
        self.assertEqual(r['codigo'], 124)
        self.assertTrue(r['prazo_vencido'])
        self.assertFalse(r['sem_suite'])

    def test_isolamento_que_nao_abre_recusa(self):
        # A configuração real é só dado; um HOME impossível impede a montagem.
        self.gravar('testes/verificar.sh', 'echo NAO_EXECUTAR')
        antigo = os.environ.get('HOME')
        os.environ['HOME'] = '/dev/null/impossivel'
        try:
            r = entrega.suite(self.espelho(), self.estado, 20)
        finally:
            os.environ['HOME'] = antigo
        self.assertTrue(r['recusado'])
        self.assertNotIn('NAO_EXECUTAR', r.get('saida', ''))
        self.assertFalse(list((self.estado / 'integracoes').iterdir()))

    def test_sinal_apaga_temporarios(self):
        self.exigir_bwrap()
        self.gravar('testes/verificar.sh', 'echo iniciou; sleep 30')
        esp = self.espelho()
        env = self.env | {'HOME': str(self.home)}
        p = subprocess.Popen([sys.executable, '-I', '-B', str(MODULO), 'suite', str(esp.caminho),
                              esp.base, esp.cabeca, '--estado', str(self.estado)], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            limite = time.monotonic() + 15
            while not list(self.estado.glob('integracoes/suite-*/copia/testes/verificar.sh')):
                if p.poll() is not None or time.monotonic() > limite:
                    self.fail('a cópia não abriu')
                time.sleep(0.05)
            time.sleep(1)
            p.send_signal(signal.SIGTERM)
            p.communicate(timeout=15)
            self.assertEqual(p.returncode, 1)
            self.assertFalse(list((self.estado / 'integracoes').iterdir()))
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


if __name__ == '__main__':
    unittest.main()
