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
from unittest import mock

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
        exigir = os.environ.get('JANGADA_TESTES_EXIGIR_ISOLAMENTO', '0')
        self.ambiente_teste = mock.patch.dict(os.environ, {
            'HOME': str(self.home), 'PATH': '/usr/bin:/bin',
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'XDG_STATE_HOME': str(self.home / '.local/state'),
            'JANGADA_TESTES_EXIGIR_ISOLAMENTO': exigir}, clear=True)
        self.ambiente_teste.start()
        self.addCleanup(self.ambiente_teste.stop)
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

    def test_suite_removida_na_cabeca_recusa(self):
        self.gravar('testes/verificar.sh', 'exit 0')
        self.base = self.commit()
        for alteracao in ('apagado', 'renomeado', 'link'):
            with self.subTest(alteracao=alteracao):
                self.git('reset', '--hard', self.base)
                (self.repo / 'testes/verificar.sh').unlink()
                if alteracao == 'renomeado':
                    self.gravar('outro.sh', 'exit 0')
                elif alteracao == 'link':
                    (self.repo / 'testes').rmdir()
                    (self.repo / 'testes').symlink_to('outro')
                r = entrega.suite(self.espelho(), self.estado, 20)
                self.assertTrue(r['recusado'])
                self.assertFalse(r['sem_suite'])

    def test_recusa_login_config_e_estado_fora_da_casa_inclusive_links(self):
        self.gravar('testes/verificar.sh', 'exit 0')
        esp = self.espelho()
        externo = self.raiz / 'externo'
        externo.mkdir()
        for campo in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'JANGADA_CONFIG',
                      'JANGADA_WORKTREES', 'JANGADA_SESSOES', 'JANGADA_ASSINATURA_CHAVE',
                      'JANGADA_AGY_SETTINGS', 'ESTADO', '.gemini'):
            for link in (False, True):
                with self.subTest(campo=campo, link=link):
                    alvo = externo
                    if link:
                        alvo = self.home / 'atalho'
                        alvo.symlink_to(externo)
                    estado = str(alvo) if campo == 'ESTADO' else str(self.estado)
                    env = {} if campo in ('ESTADO', '.gemini') else {campo: str(alvo)}
                    if campo == '.gemini':
                        (self.home / '.gemini').symlink_to(alvo)
                    with mock.patch.dict(os.environ, env):
                        r = entrega.suite(esp, estado, 20)
                    self.assertTrue(r['recusado'])
                    self.assertIn('fora da pasta pessoal real', r['recusados'][0]['motivo'])
                    self.assertIn(campo if campo != '.gemini' else str(externo),
                                  r['recusados'][0]['motivo'])
                    self.assertFalse((self.estado / 'integracoes').exists())
                    if campo == '.gemini':
                        (self.home / '.gemini').unlink()
                    if link:
                        alvo.unlink()

    def test_login_em_pasta_visivel_e_ocultos_recebidos(self):
        segredo = self.home / '.local/lib/login'
        segredo.mkdir(parents=True)
        (segredo / 'segredo').write_text('credencial')
        extra = self.home / '.local/bin/oculto'
        extra.mkdir(parents=True)
        (extra / 'segredo').write_text('oculto')
        with mock.patch.dict(os.environ, {'CODEX_HOME': str(segredo),
                                         'CLAUDE_CONFIG_DIR': str(segredo),
                                         'JANGADA_ISOLAR_OCULTAR_EXTRA': str(extra)}):
            _, reais, ocultos = entrega.conferir_casa(self.estado)
            self.assertEqual(reais['CODEX_HOME'], segredo)
            self.assertIn(str(segredo), ocultos.split(':'))
            self.assertIn(str(extra), ocultos.split(':'))
            self.exigir_bwrap()
            script = ('set -eu\n' + '\n'.join(f'test ! -e {str(p)!r}/segredo'
                      for p in (segredo, extra)))
            r = self.executar_suite(script)
            self.assertEqual(r['codigo'], 0, r)

    def test_alias_visivel_de_login_tambem_e_ocultado(self):
        segredo = self.home / 'login'
        segredo.mkdir()
        (self.home / '.local/lib').mkdir(parents=True)
        (self.home / '.local/lib/alias').symlink_to(segredo)
        # A montagem da pasta inteira precisa preservar o destino oculto.
        with mock.patch.dict(os.environ, {'CODEX_HOME': str(self.home / '.local/lib/alias')}):
            prova = {}
            _, reais, ocultos = entrega.conferir_casa(self.estado, prova=prova)
            self.assertEqual(reais['CODEX_HOME'], segredo)
            self.assertIn(str(self.home / '.local/lib/alias'), ocultos.split(':'))
            self.assertTrue({str(segredo), str(self.home / '.local/lib/alias')} <= set(prova['CODEX_HOME']))

    def test_pulados_no_meio_da_saida_e_limites(self):
        with tempfile.TemporaryFile() as f:
            f.write(b'INICIO\n' + b'x' * 70000 + b'\n')
            f.write(b'pulado: ' + b'l' * 4000 + b'\n')
            for i in range(205):
                f.write(f'skipped: caso {i}\n'.encode())
            f.write(b'y' * 70000 + b'\nFIM\n')
            r = entrega.ler_saida(f)
        self.assertTrue(r['saida_cortada'])
        self.assertTrue(r['saida'].startswith('INICIO'))
        self.assertTrue(r['saida'].endswith('FIM\n'))
        self.assertLess(len(r['saida']), 65536 + 100)
        self.assertEqual(len(r['pulados']), 200)
        self.assertEqual(r['pulados_omitidos'], 6)
        self.assertEqual(r['pulados_cortados'], 1)
        self.assertLess(len(r['pulados'][0]), 2100)

    def test_pulado_apos_prefixo_longo_e_entre_blocos(self):
        with tempfile.TemporaryFile() as f:
            f.write(b'x' * 8190 + b'skipped: caso\n')
            r = entrega.ler_saida(f)
        self.assertEqual(len(r['pulados']), 1)
        self.assertEqual(r['pulados_cortados'], 1)

    def test_destino_de_link_protegido_nas_duas_arvores(self):
        (self.repo / '.codex').symlink_to('ponte')
        (self.repo / 'ponte').symlink_to('config/real')
        self.gravar('config/real/token')
        self.base = self.commit()
        (self.repo / '.codex').unlink()
        self.gravar('config/real/token', 'alterado')
        r = self.conferir()
        self.assertTrue(any(v['caminho'] == 'config/real/token' for v in r['recusados']))
        self.git('reset', '--hard', self.base)
        self.gravar('outro/token')
        (self.repo / '.codex').unlink()
        (self.repo / '.codex').symlink_to('outro')
        r = self.conferir()
        self.assertTrue(any(v['caminho'] == 'outro/token' for v in r['recusados']))

    def test_fechamento_protegido_abrange_links_abaixo_do_destino(self):
        self.gravar('docs/skill.md')
        self.gravar('docs/final.md')
        (self.repo / '.claude/skills').mkdir(parents=True)
        (self.repo / '.claude/skills/x').symlink_to('../../ferramentas/x')
        (self.repo / 'ferramentas/x').mkdir(parents=True)
        (self.repo / 'ferramentas/x/SKILL.md').symlink_to('../../docs/skill.md')
        (self.repo / 'ferramentas/x/terceiro').symlink_to('../../terceira')
        (self.repo / 'terceira').mkdir()
        (self.repo / 'terceira/fim').symlink_to('../docs/final.md')
        self.base = self.commit()
        self.gravar('docs/skill.md', 'alterado')
        self.gravar('docs/final.md', 'alterado')
        r = self.conferir()
        self.assertTrue({'docs/skill.md', 'docs/final.md'} <=
                        {v['caminho'] for v in r['recusados']})

    def test_worktrees_fora_da_casa_recusa_antes_da_copia(self):
        self.gravar('testes/verificar.sh', 'exit 0')
        with mock.patch.dict(os.environ, {'JANGADA_WORKTREES': str(self.raiz / 'fora')}):
            r = entrega.suite(self.espelho(), self.estado, 20)
        self.assertTrue(r['recusado'])
        self.assertIn('JANGADA_WORKTREES', r['recusados'][0]['motivo'])
        self.assertFalse((self.estado / 'integracoes').exists())

    def test_fechamento_com_ciclo_termina_e_preserva_fora(self):
        (self.repo / '.agents').symlink_to('inicio')
        (self.repo / 'inicio').mkdir()
        (self.repo / 'inicio/volta').symlink_to('../inicio')
        (self.repo / 'inicio/passo').symlink_to('../outro')
        (self.repo / 'outro').mkdir()
        (self.repo / 'outro/volta').symlink_to('../inicio')
        self.gravar('outro/dado')
        self.base = self.commit()
        self.gravar('outro/dado', 'alterado')
        self.gravar('fora', 'permitido')
        esp = self.espelho()
        p = subprocess.run([sys.executable, '-I', '-B', str(MODULO), 'arquivos',
                            str(esp.caminho), esp.base, esp.cabeca], capture_output=True, timeout=5)
        r = json.loads(p.stdout)
        self.assertEqual({v['caminho'] for v in r['recusados']}, {'outro/dado'})
        arvore = esp.arvore(esp.base)
        fechado = entrega.fechar_protegidos(arvore, esp, 'comum')
        self.assertEqual(fechado, entrega.fechar_protegidos(dict(reversed(list(arvore.items()))), esp, 'comum'))

    def test_fechamento_com_ciclo_de_links_diretos(self):
        (self.repo / '.claude').symlink_to('a')
        (self.repo / 'a').symlink_to('b')
        (self.repo / 'b').symlink_to('a')
        esp = self.espelho()
        self.assertEqual(entrega.fechar_protegidos(esp.arvore(esp.cabeca), esp, 'comum'),
                         {'.claude', 'a', 'b'})

    def test_ambas_listas_de_ocultos_somam_sem_substituir_padrao(self):
        locais = [self.home / '.local/lib/segredo', self.home / '.local/bin/oculto',
                  self.raiz / 'escolhido-fora-da-casa']
        for p in locais:
            p.mkdir(parents=True)
            (p / 'segredo').write_text('oculto')
        with mock.patch.dict(os.environ, {
                'JANGADA_ISOLAR_OCULTAR': '.local/lib/segredo:' + str(locais[2]),
                'JANGADA_ISOLAR_OCULTAR_EXTRA': '~/.local/bin/oculto'}):
            _, _, ocultos = entrega.conferir_casa(self.estado)
            self.assertTrue(set(map(str, locais)) <= set(ocultos.split(':')))
            self.exigir_bwrap()
            script = 'set -eu\n' + '\n'.join(f'test ! -e {str(p)!r}/segredo' for p in locais)
            script += '\ntest ! -e "$HOME/.codex/segredo"\n'
            self.assertEqual(self.executar_suite(script)['codigo'], 0)

    def test_lugares_confinados_em_pasta_visivel_ficam_ocultos(self):
        variaveis = ('JANGADA_WORKTREES', 'JANGADA_CONFIG', 'JANGADA_SESSOES',
                     'JANGADA_ASSINATURA_CHAVE', 'JANGADA_AGY_SETTINGS',
                     'CODEX_HOME', 'CLAUDE_CONFIG_DIR')
        paths = {n: self.home / '.local/lib' / n.lower() for n in variaveis}
        for p in paths.values():
            p.mkdir(parents=True)
            (p / 'segredo').write_text('oculto')
        with mock.patch.dict(os.environ, {n: str(p) for n, p in paths.items()}):
            _, reais, ocultos = entrega.conferir_casa(self.estado)
            self.assertTrue(set(map(str, paths.values())) <= set(ocultos.split(':')))
            self.assertTrue(all(reais[n] == p for n, p in paths.items()))
            self.exigir_bwrap()
            self.gravar('testes/verificar.sh', 'set -eu\n' + '\n'.join(
                f'test ! -e {str(p)!r}/segredo' for p in paths.values()))
            r = entrega.suite(self.espelho(), self.estado, 20)
            self.assertEqual(r['codigo'], 0, r)

    def test_variaveis_excluidas_nao_sao_herdadas_pela_suite(self):
        campos = ('JANGADA_CORE_PATH', 'JANGADA_CORE_PY', 'JANGADA_PROJETOS',
                  'JANGADA_REPO', 'JANGADA_ISOLAR_ESCRITA')
        with mock.patch.dict(os.environ, {n: str(self.raiz / 'nao-herdar') for n in campos}):
            _, reais, _ = entrega.conferir_casa(self.estado)
            self.assertFalse(set(campos) & reais.keys())
            self.exigir_bwrap()
            script = "python3 - <<'PY'\nimport os\n"
            script += f'assert all("nao-herdar" not in os.environ.get(n, "") for n in {campos!r})\nPY\n'
            self.assertEqual(self.executar_suite(script)['codigo'], 0)

    def test_lugares_confinados_no_cache_ficam_ocultos(self):
        campos = ('JANGADA_WORKTREES', 'JANGADA_CONFIG', 'JANGADA_SESSOES',
                  'JANGADA_ASSINATURA_CHAVE', 'JANGADA_AGY_SETTINGS',
                  'CODEX_HOME', 'CLAUDE_CONFIG_DIR')
        paths = {n: self.home / '.cache' / n.lower() for n in campos}
        for p in paths.values():
            (p / 'fundo/mais').mkdir(parents=True)
            (p / 'fundo/mais/segredo').write_text('NUNCA_DEVOLVER_CONTEUDO')
        with mock.patch.dict(os.environ, {n: str(p) for n, p in paths.items()}):
            _, _, ocultos = entrega.conferir_casa(self.estado)
            self.assertTrue(set(map(str, paths.values())) <= set(ocultos.split(':')))
            self.exigir_bwrap()
            self.gravar('testes/verificar.sh', 'set -eu\n' + '\n'.join(
                f'test ! -e {str(p)!r}/fundo/mais/segredo' for p in paths.values()))
            r = entrega.suite(self.espelho(), self.estado, 20)
        self.assertEqual(r['codigo'], 0, r)
        self.assertFalse(list(self.estado.glob('integracoes/*')))
        self.assertTrue(all((p / 'fundo/mais/segredo').read_text() == 'NUNCA_DEVOLVER_CONTEUDO'
                            for p in paths.values()))

    def test_estado_no_cache_recusa_antes_da_copia(self):
        estado = self.home / '.cache/estado'
        estado.mkdir(parents=True)
        self.gravar('testes/verificar.sh', 'echo SUITE_NAO_DEVE_RODAR')
        r = entrega.suite(self.espelho(), estado, 20)
        self.assertTrue(r['recusado'])
        self.assertIn('ESTADO', r['recusados'][0]['motivo'])
        self.assertFalse((estado / 'integracoes').exists())
        self.assertNotIn('SUITE_NAO_DEVE_RODAR', json.dumps(r))

    def test_prova_pega_omissao_dos_visiveis_antes_da_suite(self):
        self.exigir_bwrap()
        config = self.home / '.local/lib/config'
        (config / 'fundo/mais').mkdir(parents=True)
        (config / 'fundo/mais/segredo').write_text('NUNCA_DEVOLVER_CONTEUDO')
        self.gravar('testes/verificar.sh', 'echo SUITE_NAO_DEVE_RODAR')
        estado_visivel = self.home / '.local/lib/estado'
        estado_visivel.mkdir()
        (estado_visivel / 'segredo').write_text('NUNCA_DEVOLVER_CONTEUDO')
        for nome, estado, env in (('JANGADA_CONFIG', self.estado, {'JANGADA_CONFIG': str(config)}),
                                  ('ESTADO', estado_visivel, {})):
            with self.subTest(nome=nome), mock.patch.object(entrega, 'VISIVEIS_CASA', ()), \
                    mock.patch.dict(os.environ, env):
                r = entrega.suite(self.espelho(), estado, 20)
                self.assertTrue(r['recusado'])
                self.assertIn(nome, r['recusados'][0]['motivo'])
                self.assertNotIn('SUITE_NAO_DEVE_RODAR', json.dumps(r))
                self.assertNotIn('NUNCA_DEVOLVER_CONTEUDO', json.dumps(r))
                self.assertFalse(list(estado.glob('integracoes/*')))

    def provar(self, locais):
        p = subprocess.run([sys.executable, '-I', '-c', entrega.PROVA_VISIBILIDADE,
                            json.dumps(locais)], capture_output=True, timeout=5)
        return p.returncode, json.loads(p.stdout)

    def test_prova_recursiva_so_aceita_pastas_vazias_e_dev_null(self):
        raiz = self.raiz / 'prova'
        fundo = raiz.joinpath(*('d' for _ in range(80)))
        fundo.mkdir(parents=True)
        (fundo / 'nulo').symlink_to('/dev/null')
        self.assertEqual(self.provar([('LOGIN', str(raiz), None)]), (0, {'ok': True}))
        (fundo / 'arquivo').write_text('NUNCA_DEVOLVER_CONTEUDO')
        self.assertEqual(self.provar([('LOGIN', str(raiz), None)]), (1, {'lugar': 'LOGIN'}))
        self.assertEqual(self.provar([('LOGIN', str(raiz / 'ausente'), None)]), (0, {'ok': True}))

    def test_prova_do_estado_so_aceita_caminho_ate_execucao(self):
        estado = self.raiz / 'prova-estado'
        execucao = estado / 'integracoes/execucao'
        execucao.mkdir(parents=True)
        (execucao / 'conteudo-da-copia').write_text('permitido')
        locais = [('ESTADO', str(estado), str(execucao))]
        self.assertEqual(self.provar(locais), (0, {'ok': True}))
        (estado / 'outra-sessao').mkdir()
        self.assertEqual(self.provar(locais), (1, {'lugar': 'ESTADO'}))

    def test_prova_compartilha_prazo_da_suite(self):
        self.exigir_bwrap()
        self.gravar('testes/verificar.sh', 'echo SUITE_NAO_DEVE_RODAR')
        with mock.patch.object(entrega, 'PROVA_VISIBILIDADE', 'import time; time.sleep(30)'):
            r = entrega.suite(self.espelho(), self.estado, 3)
        self.assertTrue(r['prazo_vencido'])
        self.assertEqual(r['codigo'], 124)
        self.assertNotIn('SUITE_NAO_DEVE_RODAR', json.dumps(r))
        self.assertFalse(list(self.estado.glob('integracoes/*')))

    def test_json_mesmos_campos_em_sucesso_e_erro_pela_linha_de_comando(self):
        esp = self.espelho()
        for comando in ('arquivos', 'suite'):
            formatos = []
            for modo in ('sucesso', 'sha', 'espelho', 'argumentos'):
                args = [str(MODULO), comando, str(esp.caminho), esp.base, esp.cabeca]
                if modo == 'sha':
                    args[-1] = 'HEAD'
                elif modo == 'espelho':
                    args[2] = str(self.raiz / 'ausente')
                elif modo == 'argumentos':
                    args = args[:2]
                if comando == 'suite' and modo != 'argumentos':
                    args += ['--estado', str(self.estado)]
                p = subprocess.run([sys.executable, '-I', '-B', *args], capture_output=True)
                with self.subTest(comando=comando, modo=modo):
                    r = json.loads(p.stdout)
                    formatos.append(set(r))
                    self.assertEqual(r['recusado'], modo != 'sucesso')
                    self.assertEqual(p.returncode, int(r['recusado']))
            self.assertTrue(all(f == formatos[0] for f in formatos))

    def test_escape_unicode_sem_ambiguidade_e_separadores(self):
        valores = ['\U000e0001', '\ue0001', '\\U000e0001', '\u2028', '\u2029']
        saidas = [entrega.limpo(v) for v in valores]
        self.assertEqual(len(set(saidas)), len(valores))
        self.assertEqual(saidas[0], '\\U000e0001')
        self.assertEqual(saidas[-2:], ['\\u2028', '\\u2029'])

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
        # Ocultar a raiz impede o bwrap de encontrar o executável da suíte.
        self.gravar('testes/verificar.sh', 'echo NAO_EXECUTAR')
        with mock.patch.dict(os.environ, {'JANGADA_ISOLAR_OCULTAR_EXTRA': '/'}):
            r = entrega.suite(self.espelho(), self.estado, 20)
        self.assertTrue(r['recusado'])
        self.assertIsNotNone(r['codigo'])
        self.assertNotIn('NAO_EXECUTAR', r.get('saida', ''))
        self.assertFalse(list(self.estado.glob('integracoes/*')))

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
