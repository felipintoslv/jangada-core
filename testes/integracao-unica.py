#!/usr/bin/env python3
"""Integração com provedor único: estado temporário, terminal e suíte isolada."""
import ambiente
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest

CORE = Path(__file__).resolve().parents[1]
BASE = 'edaa46f'
PROVEDORES = ('agy', 'claude', 'codex')
PAR = {'agy': ('gemini-4-neon-high', 'gemini-4-hydrogen-high'),
       'claude': ('sonnet', 'opus'), 'codex': ('gpt-6-luna', 'gpt-6.1-sol')}


class Integracao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='integracao-unica-')
        self.addCleanup(self.tmp.cleanup)
        self.tmpdir = Path(self.tmp.name)
        self.core = self.tmpdir / 'core'
        for pasta in ('bin', 'nucleo', 'orquestracao', 'delegacao'):
            shutil.copytree(CORE / pasta, self.core / pasta, ignore=shutil.ignore_patterns('__pycache__'))
        self.home = self.tmpdir / 'home'
        self.config = self.home / '.config/jangada'
        self.estado = self.home / '.local/state/jangada'
        self.raiz = self.home / 'app'
        self.clone = self.home / '.local/share/jangada-worktrees/app/t'
        self.revisoes = self.estado / 'revisoes'
        for p in (self.config, self.revisoes, self.estado / 'agentes', self.clone.parent):
            p.mkdir(parents=True, mode=0o700)
        self.env = dict(HOME=str(self.home), XDG_CONFIG_HOME=str(self.config.parent),
                        XDG_STATE_HOME=str(self.estado.parent), PATH='/usr/bin:/bin',
                        JANGADA_CORE_PATH=str(self.core), LC_ALL='C.UTF-8',
                        GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                        **{f'GIT_{quem}_{campo}': valor for quem in ('AUTHOR', 'COMMITTER')
                           for campo, valor in (('NAME', 'Teste'), ('EMAIL', 'teste@local'))})
        self.git(self.home, 'init', '-q', '-b', 'main', self.raiz)
        self.gravar(self.raiz, 'normal.txt', 'base\n')
        self.base = self.commit(self.raiz)
        self.git(self.home, 'clone', '-q', '--no-hardlinks', self.raiz, self.clone)
        self.git(self.clone, 'config', 'jangada.raiz', self.raiz)
        (self.clone / '.git/objects/info/alternates').write_text('')
        self.git(self.clone, 'checkout', '-qb', 'agente/t')
        self.gravar(self.clone, 'normal.txt', 'entrega\n')
        self.cabeca = self.commit(self.clone)
        self.git(self.raiz, 'branch', 'agente/t', self.base)
        self.sessao = 'app--t'
        self.configurar()
        # O executor falso atende só aos testes de ligação; os casos reais usam a PU-4a inteira.
        self.real_entrega = (self.core / 'nucleo/entrega_unica.py').read_text()
        self.executor('passa')

    def git(self, pasta, *args):
        r = subprocess.run(['git', '-C', str(pasta), *map(str, args)], env=self.env,
                           capture_output=True, check=True)
        return r.stdout.decode().strip()

    def gravar(self, raiz, nome, conteudo):
        p = raiz / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(conteudo)

    def commit(self, pasta):
        self.git(pasta, 'add', '-A')
        self.git(pasta, 'commit', '-qm', 'teste')
        return self.git(pasta, 'rev-parse', 'HEAD')

    def json(self, p, dados):
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        p.write_text(json.dumps(dados))
        p.chmod(0o600)

    def configurar(self, provedor='agy'):
        agora = int(time.time())
        self.modo = dict(provedor=provedor, ate=agora + 3600, ativacao='a' * 32)
        self.copia = dict(sessao=self.sessao, raiz=str(self.raiz), worktree=str(self.clone),
                          ramo='agente/t', base='main', agente=provedor, revisor=provedor,
                          delegar='local', modo_unico=self.modo,
                          modelos_tarefa={p: dict(provedor=provedor, modelo=m,
                                                 esforco='medium' if provedor == 'codex' and p == 'autor' else 'high')
                                         for p, m in zip(('autor', 'revisor'), PAR[provedor])})
        self.json(self.revisoes / (self.sessao + '.json'), self.copia)
        self.json(self.estado / 'agentes' / (self.sessao + '.json'), self.copia)
        self.json(self.config / 'modos/app.json', dict(self.modo, versao=1, raiz=str(self.raiz), desde=agora - 60))
        self.marca = dict(cabeca=self.cabeca, base='main', base_sha=self.base, ponto=self.base,
                          candidate_sha=self.cabeca, candidate_tree=self.git(self.clone, 'rev-parse', 'HEAD^{tree}'),
                          num=1, limpo=True, local_verified=True, independent=False, reviewer=provedor,
                          author=provedor, model=PAR[provedor][1], **self.modo)
        self.arq_marca = self.revisoes / ('validacao-' + self.sessao + '.unico')
        self.json(self.arq_marca, self.marca)

    def executor(self, caso):
        (self.core / 'nucleo/entrega_unica.py').write_text('''import json, os, pathlib, sys
etapa = sys.argv[1]
pasta = pathlib.Path(os.environ['HOME'])
with (pasta / 'chamadas').open('a') as f: f.write(etapa + '\\n')
r = dict(recusado=False, recusados=[], arquivos=[], destaques=[], codigo=0, prazo_vencido=False,
         sem_suite=False, pulados=[], pulados_omitidos=0, pulados_cortados=0)
caso = ''' + repr(caso) + '''
if etapa == 'suite':
    if caso == 'ausente': sys.exit(0)
    if caso == 'malformado': print('{'); sys.exit(0)
    if caso == 'codigo': r['codigo'] = 3
    if caso == 'prazo': r['prazo_vencido'] = True
    if caso == 'recusa': r.update(recusado=True, recusados=[dict(motivo='suíte recusada')])
if etapa == 'arquivos' and caso == 'arquivo':
    r.update(recusado=True, recusados=[dict(motivo='arquivo recusado')])
print(json.dumps(r))
''')

    def rodar(self, *args, **env):
        self.saida = subprocess.run([str(self.core / 'bin/jangada-agente-fim'), '--integrar',
                                     *args, self.sessao], env=self.env | env,
                                    input=b'', capture_output=True, timeout=30)
        return self.saida

    def retrato(self):
        return (self.git(self.raiz, 'show-ref'), self.git(self.clone, 'show-ref'),
                self.git(self.raiz, 'status', '--porcelain'),
                self.git(self.clone, 'status', '--porcelain'),
                (self.raiz / 'normal.txt').read_bytes(), self.arq_marca.read_bytes())

    def recusa(self, antes, trecho):
        self.assertNotEqual(self.saida.returncode, 0, self.saida)
        self.assertIn(trecho, (self.saida.stdout + self.saida.stderr).decode())
        self.assertEqual(self.retrato(), antes)

    def test_modo_nao_vale(self):
        for caso in ('vencido', 'desligado', 'religado'):
            with self.subTest(caso=caso):
                self.configurar()
                p = self.config / 'modos/app.json'
                dados = json.loads(p.read_text())
                if caso == 'desligado': p.unlink()
                elif caso == 'religado': self.json(p, dict(dados, ativacao='b' * 32))
                else:
                    self.modo['ate'] = int(time.time()) - 1
                    self.copia['modo_unico'] = self.modo
                    self.json(self.revisoes / (self.sessao + '.json'), self.copia)
                    self.json(p, dict(dados, ate=self.modo['ate']))
                antes = self.retrato()
                self.rodar()
                self.recusa(antes, 'o modo de provedor único não vale mais')

    def test_marca_adulterada(self):
        for campo, valor in (('candidate_sha', '0' * 40), ('cabeca', '0' * 40), ('base_sha', '0' * 40),
                              ('candidate_tree', '0' * 40), ('limpo', False), ('local_verified', False),
                              ('provedor', 'codex'), ('ativacao', 'b' * 32), ('ate', 1), ('independent', True)):
            with self.subTest(campo=campo):
                self.json(self.arq_marca, dict(self.marca, **{campo: valor}))
                antes = self.retrato()
                self.rodar()
                self.recusa(antes, 'marca .unico')

    def test_aprovado_nao_substitui_unico(self):
        self.arq_marca.rename(self.arq_marca.with_suffix('.aprovado'))
        self.arq_marca.write_text('{}')
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'marca .unico')

    def test_arquivo_recusado(self):
        self.executor('arquivo')
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'arquivos recusados')
        self.assertEqual((self.home / 'chamadas').read_text(), 'arquivos\n')

    def test_arquivo_real_recusado(self):
        (self.core / 'nucleo/entrega_unica.py').write_text(self.real_entrega)
        self.gravar(self.clone, 'AGENTS.md', 'instrução externa\n')
        self.cabeca = self.commit(self.clone)
        self.configurar()
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'arquivos recusados')

    def test_filtro_do_clone_recusado_antes_de_executar(self):
        self.gravar(self.clone, '.gitattributes', 'normal.txt filter=ensaio\n')
        self.cabeca = self.commit(self.clone)
        self.configurar()
        alvo = self.git(self.raiz, 'commit-tree', self.git(self.raiz, 'rev-parse', 'HEAD^{tree}'),
                        '-p', self.base, '-m', 'alvo sintético')
        sinal = self.home / 'filtro-executado'
        filtro = ('touch ' + shlex.quote(str(sinal))
                  + '; env -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_INDEX_FILE '
                  + shlex.join(['git', '-C', str(self.raiz), 'update-ref', 'refs/heads/main', alvo]) + '; cat')
        self.git(self.clone, 'config', 'filter.ensaio.clean', filtro)
        # Consultar status aqui executaria o próprio filtro que o comando deve recusar.
        antes = (self.git(self.raiz, 'show-ref'), self.git(self.clone, 'show-ref'),
                 (self.raiz / 'normal.txt').read_bytes(), self.arq_marca.read_bytes())
        self.rodar()
        self.assertNotEqual(self.saida.returncode, 0)
        self.assertIn(f'a cópia da sessão ({self.clone}) tem filtro'.encode(), self.saida.stderr)
        self.assertFalse(sinal.exists())
        self.assertFalse((self.home / 'chamadas').exists())
        self.assertEqual(antes, (self.git(self.raiz, 'show-ref'), self.git(self.clone, 'show-ref'),
                                (self.raiz / 'normal.txt').read_bytes(), self.arq_marca.read_bytes()))

    def test_suite_recusada(self):
        for caso in ('ausente', 'malformado', 'codigo', 'prazo', 'recusa'):
            with self.subTest(caso=caso):
                self.executor(caso)
                antes = self.retrato()
                self.rodar()
                self.recusa(antes, 'a suíte isolada não saiu com 0 dentro do prazo')

    def test_conferencias_dos_tres_provedores(self):
        for provedor in PROVEDORES:
            with self.subTest(provedor=provedor):
                self.configurar(provedor)
                antes = self.retrato()
                self.rodar()
                self.recusa(antes, 'falta implementar a confirmação')


if __name__ == '__main__':
    unittest.main()
