#!/usr/bin/env python3
"""Integração com provedor único: estado temporário, terminal e suíte isolada.

Os testes de ligação simulam a consulta da marca do isolamento externo e os
ancestrais acima do lançador, na cópia temporária de modos.py.
Os casos reais restauram o módulo e usam bwrap, sem provedores.
"""
import ambiente
import json
import os
from pathlib import Path
import pty
import select
import shlex
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import isolamento

CORE = Path(__file__).resolve().parents[1]
BASE = 'edaa46f'
PROVEDORES = ('agy', 'claude', 'codex')
PAR = {'agy': ('gemini-4-neon-high', 'gemini-4-hydrogen-high'),
       'claude': ('sonnet', 'opus'), 'codex': ('gpt-6-luna', 'gpt-6.1-sol')}

# O intermediário sai: o terminal simula o dono, sem herdar o processo do agente
# que executa a suíte. O isolamento de montagem continua sendo o mesmo.
LANCADOR = r'''
import ctypes, fcntl, json, os, signal, subprocess, sys, termios
escravo, resultado, origem, *comando = sys.argv[1:]
if os.fork(): os._exit(0)
os.setsid()
with open(resultado + '.pid', 'w') as f: f.write(str(os.getpid()))
if escravo != '-':
    fd = os.open(escravo, os.O_RDWR)
    fcntl.ioctl(fd, termios.TIOCSCTTY, 0)
ctypes.CDLL(None).prctl(15, origem.encode(), 0, 0, 0)
signal.signal(signal.SIGINT, lambda *_: None)
r = subprocess.run(comando, input=os.environ.get('ENTRADA_TESTE', '').encode(),
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
with open(resultado + '.tmp', 'w') as f: json.dump(dict(codigo=r.returncode, saida=r.stdout.decode()), f)
os.replace(resultado + '.tmp', resultado)
'''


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
        self.real_modos = (self.core / 'nucleo/modos.py').read_text()
        # O processo da ferramenta pode recolher órfãos; só os pais até o
        # lançador pertencem à árvore de processos simulada pelo teste.
        (self.core / 'nucleo/modos.py').write_text(self.real_modos.replace(
            "\nif __name__ == '__main__':", '''
_ancestrais_reais = ancestrais
def ancestrais():
    cadeia = _ancestrais_reais()
    for i, (_, _, argumentos) in enumerate(cadeia):
        if os.path.join(os.environ['HOME'], 'resultado.json') in argumentos:
            return cadeia[:i + 1]
    return cadeia
def isolado():
    return False

if __name__ == '__main__':''', 1))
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
        (self.core / 'nucleo/entrega_unica.py').write_text(self.real_entrega.rsplit("if __name__", 1)[0] + '''
import json, os, pathlib, sys
if __name__ != '__main__':
    # O filtro de saída reutiliza limpo da PU-4a, sem acionar o executor falso.
    pass
else:
    def falso():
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
            if caso == 'motivos':
                r.update(recusado=True, codigo=9, recusados=[
                    dict(motivo='suíte ou isolamento terminou com código 9'), dict(motivo='execução recusada')])
            if caso == 'sem-suite': r['sem_suite'] = True
            if caso == 'avisos':
                r.update(pulados=['pulado: suíte\\x1b[31m\\u202e'], pulados_omitidos=2, pulados_cortados=1)
            if caso == 'ambiente':
                nomes = ('JANGADA_CONFIG', 'JANGADA_WORKTREES', 'JANGADA_ISOLAR_OCULTAR',
                         'JANGADA_ISOLAR_OCULTAR_EXTRA', 'JANGADA_AGY_SETTINGS')
                (pasta / 'ambiente.json').write_text(json.dumps({n: os.environ.get(n) for n in nomes}))
        if etapa == 'arquivos':
            if caso == 'arquivo': r.update(recusado=True, recusados=[dict(motivo='arquivo recusado')])
            if caso == 'avisos':
                r.update(arquivos=[
                    dict(status='M', origem='docs/configuração.md', destino='docs/configuração.md',
                         modo_origem='100644', modo_destino='100644'),
                    dict(status='R100', origem='antigo á.md', destino='novo ç\\u202e.md',
                         modo_origem='100644', modo_destino='100644'),
                    dict(status='M', origem='rodar', destino='rodar', modo_origem='100644', modo_destino='100755')],
                    destaques=[dict(caminho='rodar', modo='100755', motivo='executável novo')])
            if (pasta / 'recusar-arquivos').exists():
                r.update(recusado=True, recusados=[dict(motivo='arquivos recusados sob a trava')])
        print(json.dumps(sanitizar(r), ensure_ascii=True))
    falso()
''')

    def rodar(self, *args, **env):
        self.saida = subprocess.run([str(self.core / 'bin/jangada-agente-fim'), '--integrar',
                                     *args, self.sessao], env=self.env | env,
                                    input=b'', capture_output=True, timeout=30)
        return self.saida

    def terminal(self, resposta=None, mudar=lambda: None, *, origem='jangada-central',
                 central=True, tty=True, env=None, exigir_pergunta=True, interromper=False):
        mestre, escravo = pty.openpty()
        resultado = self.home / 'resultado.json'
        resultado.unlink(missing_ok=True)
        comando = [str(self.core / 'bin/jangada-agente-fim'), '--integrar', self.sessao]
        if central:
            comando = ['flock', str(self.home / 'central.lock'), *comando]
        p = subprocess.Popen([sys.executable, '-I', '-B', '-c', LANCADOR,
                              os.ttyname(escravo) if tty else '-', str(resultado), origem, *comando],
                             env=self.env | (env or {}), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pergunta, visto = b'digite os 12 primeiros caracteres do commit: ', b''
        respondeu = False
        limite = time.monotonic() + 45
        try:
            while not resultado.exists():
                if time.monotonic() >= limite:
                    self.fail('o terminal não terminou: ' + visto.decode(errors='replace'))
                if select.select([mestre], [], [], 0.05)[0]:
                    visto += os.read(mestre, 65536)
                if pergunta in visto and not respondeu:
                    # A suíte tem de ter terminado antes da primeira pergunta.
                    chamadas = self.home / 'chamadas'
                    if chamadas.exists():
                        self.assertEqual(chamadas.read_text(), 'arquivos\nsuite\n')
                    mudar()
                    os.write(mestre, bytes([3]) if interromper else ((resposta or self.cabeca[:12]) + '\n').encode())
                    respondeu = True
            p.wait(timeout=5)
            dados = json.loads(resultado.read_text())
        finally:
            if not resultado.exists() and resultado.with_suffix('.json.pid').exists():
                os.killpg(int(resultado.with_suffix('.json.pid').read_text()), signal.SIGKILL)
            os.close(mestre)
            os.close(escravo)
        self.saida = subprocess.CompletedProcess(comando, dados['codigo'],
                                                 visto + dados['saida'].encode(), b'')
        saida = self.saida.stdout.decode()
        if exigir_pergunta and not respondeu:
            self.pular_recusa_do_isolamento(saida)
            self.fail('não abriu a confirmação: ' + saida)
        return self.saida

    def pular_recusa_do_isolamento(self, saida):
        if 'dentro do isolamento' in saida or 'AUTORIZACAO_RECUSADA' in saida:
            if os.environ.get('JANGADA_TESTES_EXIGIR_ISOLAMENTO') == '1':
                self.fail(saida)
            isolamento.pular(self.id() + ': integração exige controlador fora do isolamento')
            self.skipTest('integração exige controlador fora do isolamento')

    def retrato(self):
        return (self.git(self.raiz, 'show-ref'), self.git(self.clone, 'show-ref'),
                self.git(self.raiz, 'status', '--porcelain'),
                self.git(self.clone, 'status', '--porcelain'),
                (self.raiz / 'normal.txt').read_bytes(),
                self.arq_marca.read_bytes() if self.arq_marca.exists() else None)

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
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'marca .unico')

    def test_marca_de_outra_sessao(self):
        outro = self.git(self.clone, 'commit-tree', self.git(self.clone, 'rev-parse', 'HEAD^{tree}'),
                         '-p', self.base, '-m', 'outra sessão')
        marca_outra = self.revisoes / 'validacao-app--outra.unico'
        self.json(marca_outra, dict(self.marca, cabeca=outro, candidate_sha=outro))
        shutil.copyfile(marca_outra, self.arq_marca)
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

    def test_nome_recusado_com_acento_quebra_e_direcao(self):
        (self.core / 'nucleo/entrega_unica.py').write_text(self.real_entrega)
        self.gravar(self.clone, 'ação\n\u202e\\u000a.txt', 'conteúdo\n')
        self.cabeca = self.commit(self.clone)
        self.configurar()
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'arquivos recusados')
        linhas = (self.saida.stdout + self.saida.stderr).decode().splitlines()
        motivo = r'ação\u000a\u202e\\u000a.txt: nome com quebra de linha'
        self.assertIn(motivo, linhas)
        self.assertEqual({l for l in linhas if 'nome com quebra de linha' in l}, {motivo})
        self.assertNotIn('\u202e', ''.join(linhas))

    def test_motivos_da_suite_em_texto_com_acentos(self):
        self.executor('motivos')
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'a suíte isolada não saiu com 0 dentro do prazo')
        linhas = (self.saida.stdout + self.saida.stderr).decode().splitlines()
        self.assertEqual(linhas[:2], ['suíte ou isolamento terminou com código 9', 'execução recusada'])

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
        self.assertIn(f'a cópia da sessão ({self.clone}) tem filtro'.encode(), self.saida.stdout + self.saida.stderr)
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

    def test_confirmacao_com_commit_errado(self):
        antes = self.retrato()
        self.terminal('0' * 12)
        self.recusa(antes, 'o commit digitado não confere')

    def test_entrada_padrao_nao_confirma(self):
        antes = self.retrato()
        self.terminal('0' * 12, env={'ENTRADA_TESTE': self.cabeca[:12] + '\n'})
        self.recusa(antes, 'o commit digitado não confere')

    def test_sem_terminal(self):
        antes = self.retrato()
        self.terminal(tty=False, exigir_pergunta=False)
        self.pular_recusa_do_isolamento(self.saida.stdout.decode())
        self.recusa(antes, 'sem terminal para confirmar')

    def test_confirmacao_grafica_recusada(self):
        antes = self.retrato()
        self.rodar('--confirmacao', self.base, self.cabeca)
        self.recusa(antes, '--confirmacao não vale no modo de provedor único')
        self.assertIn(b'jangada-agente-fim --integrar app--t', self.saida.stdout)

    def test_isolamento_recusado(self):
        antes = self.retrato()
        self.rodar(JANGADA_ISOLADO='1')
        self.recusa(antes, 'dentro do isolamento')

    def test_marca_montada_sem_variavel_de_isolamento(self):
        (self.core / 'nucleo/modos.py').write_text(self.real_modos)
        antes = self.retrato()
        # A raiz é uma montagem real; a marca extra só torna a guarda mais restrita.
        self.terminal(env={'JANGADA_MARCA_ISOLADO': '/'}, exigir_pergunta=False)
        self.recusa(antes, 'dentro do isolamento não se integra entrega de provedor único')

    def test_sessao_e_coordenador_recusados(self):
        for chave in ('JANGADA_SESSAO', 'JANGADA_COORDENADOR'):
            with self.subTest(chave=chave):
                antes = self.retrato()
                self.terminal(env={chave: 'outra'}, exigir_pergunta=False)
                self.pular_recusa_do_isolamento(self.saida.stdout.decode())
                self.recusa(antes, chave + ' está definida')

    def test_central_aberta_por_agente_recusa(self):
        antes = self.retrato()
        self.terminal(origem='codex', exigir_pergunta=False)
        self.pular_recusa_do_isolamento(self.saida.stdout.decode())
        self.recusa(antes, 'o pedido veio de um processo do codex')

    def test_central_no_tmux_do_jangada_recusa(self):
        antes = self.retrato()
        self.terminal(env={'TMUX': '/tmp/central-teste/jangada,1,0'}, exigir_pergunta=False)
        self.pular_recusa_do_isolamento(self.saida.stdout.decode())
        self.recusa(antes, 'dentro do tmux do jangada')

    def test_mudancas_durante_confirmacao(self):
        for caso in ('desligado', 'religado', 'vencido', 'base', 'cabeca', 'marca', 'copia'):
            with self.subTest(caso=caso):
                # Cada mudança parte dos commits que a marca aprova.
                self.git(self.raiz, 'update-ref', 'refs/heads/main', self.base)
                self.git(self.clone, 'reset', '--hard', self.cabeca)
                self.configurar()
                (self.home / 'chamadas').unlink(missing_ok=True)
                esperado = []

                def mudar():
                    p = self.config / 'modos/app.json'
                    if caso == 'desligado': p.unlink()
                    if caso == 'religado': self.json(p, dict(json.loads(p.read_text()), ativacao='b' * 32))
                    if caso == 'vencido': self.json(p, dict(json.loads(p.read_text()), ate=int(time.time()) - 1))
                    if caso == 'base':
                        novo = self.git(self.raiz, 'commit-tree', self.git(self.raiz, 'rev-parse', 'HEAD^{tree}'),
                                        '-p', self.base, '-m', 'base andou')
                        self.git(self.raiz, 'update-ref', 'refs/heads/main', novo)
                    if caso == 'cabeca':
                        self.gravar(self.clone, 'concorrente.txt', 'outro commit\n')
                        self.commit(self.clone)
                    if caso == 'marca': self.json(self.arq_marca, dict(self.marca, num=2))
                    if caso == 'copia':
                        self.json(self.revisoes / (self.sessao + '.json'), dict(self.copia, desde='outra abertura'))
                    esperado.append(self.retrato())

                self.terminal(mudar=mudar)
                self.recusa(esperado[0], 'nada foi integrado')

    def test_base_andou_antes_do_comando(self):
        self.gravar(self.raiz, 'outro.txt', 'avanço da base\n')
        self.commit(self.raiz)
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'a base main andou; faça o rebase na sessão e depois rode fora do isolamento:')
        self.assertIn(b'JANGADA_SESSAO=app--t jangada-validar --base main', self.saida.stdout + self.saida.stderr)
        self.assertNotIn(b'--forcar', self.saida.stdout + self.saida.stderr)
        self.assertFalse((self.home / 'chamadas').exists())

    def test_cabeca_movida_antes_do_comando(self):
        self.gravar(self.clone, 'posterior.txt', 'commit posterior ao parecer\n')
        self.commit(self.clone)
        antes = self.retrato()
        self.rodar()
        self.recusa(antes, 'falta marca .unico válida')
        self.assertFalse((self.home / 'chamadas').exists())

    def test_repetir_integracao_nao_exige_marca(self):
        self.conferir_integracao_simulada('agy')
        for sem_marca in (False, True):
            with self.subTest(sem_marca=sem_marca):
                if sem_marca:
                    self.arq_marca.unlink()
                antes = self.retrato()
                chamadas = (self.home / 'chamadas').read_bytes()
                self.rodar()
                self.assertEqual(self.saida.returncode, 0, self.saida)
                self.assertIn(b'nada a integrar', self.saida.stdout + self.saida.stderr)
                self.assertEqual(self.retrato(), antes)
                self.assertEqual((self.home / 'chamadas').read_bytes(), chamadas)

    def test_filtro_adicionado_durante_confirmacao(self):
        antes = self.retrato()
        self.terminal(mudar=lambda: self.git(self.clone, 'config', 'filter.ensaio.clean', 'false'))
        self.recusa(antes, 'cópia da sessão')

    def test_recusa_de_arquivos_sob_a_trava(self):
        antes = self.retrato()
        self.terminal(mudar=lambda: (self.home / 'recusar-arquivos').touch())
        self.recusa(antes, 'arquivos recusados sob a trava')

    def test_suite_recebe_ambiente_da_configuracao(self):
        valores = dict(JANGADA_WORKTREES=str(self.clone.parents[1]), JANGADA_ISOLAR_OCULTAR='login-a',
                       JANGADA_ISOLAR_OCULTAR_EXTRA='login-b', JANGADA_AGY_SETTINGS=str(self.home / 'login.json'))
        (self.config / 'jangada.conf').write_text(''.join(f'{k}={v}\n' for k, v in valores.items()))
        self.executor('ambiente')
        antes = self.retrato()
        self.terminal('0' * 12)
        self.recusa(antes, 'o commit digitado não confere')
        self.assertEqual(json.loads((self.home / 'ambiente.json').read_text()),
                         dict(valores, JANGADA_CONFIG=str(self.config)))

    def test_erro_ao_ler_configuracao_do_clone_recusa(self):
        pasta = self.home / 'bin'
        pasta.mkdir()
        comando = pasta / 'git'
        comando.write_text('#!/bin/bash\nif [[ " $* " == *" config --includes "* '
                           '&& " $* " == *" -C $CLONE_TESTE "* ]]; then exit 42; fi\n'
                           'exec /usr/bin/git "$@"\n')
        comando.chmod(0o755)
        antes = self.retrato()
        self.rodar(PATH=str(pasta) + ':/usr/bin:/bin', CLONE_TESTE=str(self.clone))
        self.recusa(antes, 'o git config falhou em ' + str(self.clone))

    def test_sem_suite_e_avisos_na_confirmacao(self):
        for caso, aviso in (('sem-suite', 'projeto sem suíte'), ('avisos', 'Pulados omitidos: 2; cortados: 1')):
            with self.subTest(caso=caso):
                self.executor(caso)
                (self.home / 'chamadas').unlink(missing_ok=True)
                antes = self.retrato()
                self.terminal('0' * 12)
                self.recusa(antes, aviso)
                self.assertIn('não houve revisão de outro provedor'.encode(), self.saida.stdout)
                self.assertNotIn(b'\x1b', self.saida.stdout)
                self.assertNotIn('\u202e', self.saida.stdout.decode())

    def test_confirmacao_legivel_com_acentos_e_escapes(self):
        self.executor('avisos')
        antes = self.retrato()
        self.terminal('0' * 12)
        self.recusa(antes, 'o commit digitado não confere')
        linhas = self.saida.stdout.decode().splitlines()
        self.assertIn('modificado: docs/configuração.md', linhas)
        self.assertIn(r'renomeado: novo ç\u202e.md (origem: antigo á.md)', linhas)
        self.assertIn('modificado: rodar (modo 100644 para 100755)', linhas)
        self.assertIn('rodar: executável novo', linhas)
        self.assertIn(r'pulado: suíte\u001b[31m\u202e', linhas)
        self.assertNotIn('\u202e', ''.join(linhas))
        self.assertNotIn(chr(27), ''.join(linhas))

    def test_filtro_aceita_byte_invalido_em_fluxo_estrito(self):
        codigo = ('import runpy,sys; sys.stdin.reconfigure(encoding="utf-8",errors="strict"); '
                  'runpy.run_path(sys.argv.pop(1),run_name="__main__")')
        r = subprocess.run([sys.executable, '-I', '-B', '-c', codigo,
                            str(self.core / 'nucleo/modos.py'), 'saida-integracao'],
                           input=b'arquivo-\xff.txt\n', capture_output=True,
                           env=self.env | {'LC_ALL': 'C', 'PYTHONUTF8': '0', 'PYTHONCOERCECLOCALE': '0'},
                           timeout=5)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.decode(), r'arquivo-\udcff.txt' + '\n')

    def preparar_escritor(self):
        pid = self.home / 'escritor.pid'
        self.env['ESCRITOR_TESTE'] = str(pid)
        comando = self.core / 'bin/jangada-agente-fim'
        texto = comando.read_text()
        alvo = '  PID_FILTRO_UNICO=$!\n'
        self.assertEqual(texto.count(alvo), 1)
        comando.write_text(texto.replace(alvo, alvo + '  sleep 20 &\n  printf "%s" "$!" >"$ESCRITOR_TESTE"\n'))

        def retirar_escritor():
            try:
                os.kill(int(pid.read_text()), signal.SIGKILL)
            except (FileNotFoundError, ProcessLookupError):
                pass

        self.addCleanup(retirar_escritor)

    def test_espera_filtro_lento_na_recusa(self):
        fim = self.home / 'filtro-terminou'
        self.env['FILTRO_FIM_TESTE'] = str(fim)
        p = self.core / 'nucleo/modos.py'
        texto = p.read_text().replace('def saida_integracao():', 'def saida_integracao_original():', 1)
        wrapper = '''def saida_integracao():
    time.sleep(0.4)
    saida_integracao_original()
    with open(os.environ['FILTRO_FIM_TESTE'], 'w') as f:
        f.write('terminou')


'''
        p.write_text(texto.replace('def esperar_filtro_integracao(', wrapper + 'def esperar_filtro_integracao(', 1))
        self.json(self.arq_marca, dict(self.marca, candidate_sha='0' * 40))
        antes = self.retrato()
        saida = self.home / 'saida.txt'
        with saida.open('wb') as f:
            processo = subprocess.Popen([str(self.core / 'bin/jangada-agente-fim'), '--integrar', self.sessao],
                                        env=self.env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                        start_new_session=True)
            self.assertEqual(processo.wait(timeout=5), 1)
        self.assertTrue(fim.exists(), 'o comando devolveu o terminal antes de o filtro terminar')
        self.assertIn('falta marca .unico válida', saida.read_text())
        self.assertEqual(self.retrato(), antes)

    def test_ctrl_c_codigo_e_retrato(self):
        antes = self.retrato()
        self.terminal(interromper=True, central=False)
        self.assertEqual(self.saida.returncode, 130, self.saida.stdout.decode())
        self.assertEqual(self.retrato(), antes)

    def test_espera_filtro_tem_prazo_com_escritor_vivo(self):
        self.preparar_escritor()
        self.json(self.arq_marca, dict(self.marca, candidate_sha='0' * 40))
        antes = self.retrato()
        inicio = time.monotonic()
        comando = [str(self.core / 'bin/jangada-agente-fim'), '--integrar', self.sessao]
        r = subprocess.run(comando, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                           start_new_session=True, timeout=5)
        self.assertLess(time.monotonic() - inicio, 5)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('falta marca .unico válida', (r.stdout + r.stderr).decode())
        os.kill(int((self.home / 'escritor.pid').read_text()), 0)
        self.assertEqual(self.retrato(), antes)

    def suite_real(self, codigo='echo "pulado: caso opcional"\n', *, prazo=None):
        prova = subprocess.run(['bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc', 'true'],
                               capture_output=True) if shutil.which('bwrap') else None
        if isolamento.sem_autoridade() or prova is None or prova.returncode:
            motivo = 'os casos de integração com bwrap real exigem o controlador fora do isolamento'
            if os.environ.get('JANGADA_TESTES_EXIGIR_ISOLAMENTO') == '1':
                self.fail(motivo)
            isolamento.pular(self.id() + ': ' + motivo)
            self.skipTest(motivo)
        (self.core / 'nucleo/entrega_unica.py').write_text(self.real_entrega)
        (self.core / 'nucleo/modos.py').write_text(self.real_modos)
        self.gravar(self.clone, 'testes/verificar.sh', 'set -eu\n' + codigo)
        self.cabeca = self.commit(self.clone)
        self.configurar(getattr(self, 'provedor_real', 'agy'))
        if prazo is not None:
            p = self.core / 'bin/jangada-agente-fim'
            texto = p.read_text()
            self.assertEqual(texto.count('--prazo 300)'), 1)
            p.write_text(texto.replace('--prazo 300)', f'--prazo {prazo})'))

    def conferir_integracao_real(self, provedor):
        self.provedor_real = provedor
        self.suite_real('test "$JANGADA_ISOLADO" = 1\necho "pulado: caso opcional"\n')
        self.terminal()
        self.assertEqual(self.saida.returncode, 0, self.saida.stdout.decode())
        self.assertEqual(self.git(self.raiz, 'rev-parse', 'main'), self.cabeca)
        self.assertEqual(self.git(self.raiz, 'rev-parse', 'agente/t'), self.cabeca)
        self.assertEqual(self.git(self.raiz, 'status', '--porcelain'), '')
        self.assertIn('provedor único', self.saida.stdout.decode())
        self.assertIn('provedor único', self.git(self.raiz, 'reflog', '-1', '--format=%gs', 'main'))
        self.assertTrue(self.clone.is_dir())
        self.assertTrue((self.revisoes / (self.sessao + '.json')).is_file())
        self.assertEqual(json.loads(self.arq_marca.read_text()), self.marca)
        registro = (self.revisoes / ('verificar-' + self.sessao + '.log')).read_text()
        self.assertIn('provedor único', registro)
        self.assertIn('pulado: caso opcional', registro)

    def conferir_integracao_simulada(self, provedor):
        self.configurar(provedor)
        self.terminal()
        self.assertEqual(self.saida.returncode, 0, self.saida.stdout.decode())
        self.assertEqual(self.git(self.raiz, 'rev-parse', 'main'), self.cabeca)
        self.assertEqual(self.git(self.raiz, 'status', '--porcelain'), '')
        self.assertIn('provedor único', self.git(self.raiz, 'reflog', '-1', '--format=%gs', 'main'))
        self.assertEqual(json.loads(self.arq_marca.read_text()), self.marca)

    def test_integracao_simulada_agy(self):
        self.conferir_integracao_simulada('agy')

    def test_integracao_simulada_claude(self):
        self.conferir_integracao_simulada('claude')

    def test_integracao_simulada_codex(self):
        self.conferir_integracao_simulada('codex')

    def test_integracao_real_agy(self):
        self.conferir_integracao_real('agy')

    def test_integracao_real_claude(self):
        self.conferir_integracao_real('claude')

    def test_integracao_real_codex(self):
        self.conferir_integracao_real('codex')

    def test_suite_real_falha(self):
        self.suite_real('exit 9\n')
        antes = self.retrato()
        self.rodar()
        self.pular_recusa_do_isolamento(self.saida.stdout.decode())
        self.recusa(antes, 'a suíte isolada não saiu com 0 dentro do prazo')
        self.assertIn('código 9', self.saida.stdout.decode())

    def test_suite_real_prazo_vencido(self):
        self.suite_real('sleep 10\n', prazo=1)
        antes = self.retrato()
        self.rodar()
        self.pular_recusa_do_isolamento(self.saida.stdout.decode())
        self.recusa(antes, 'a suíte isolada não saiu com 0 dentro do prazo')
        self.assertIn('prazo', self.saida.stdout.decode())

    def test_sessao_comum_igual_a_base_sem_modulos_do_modo(self):
        shutil.rmtree(self.core / 'delegacao')
        (self.core / 'nucleo/modos.py').unlink()
        (self.core / 'nucleo/entrega_unica.py').unlink()
        copia = {k: v for k, v in self.copia.items() if k != 'modo_unico'}
        for p in (self.revisoes / (self.sessao + '.json'), self.estado / 'agentes' / (self.sessao + '.json')):
            self.json(p, copia)
        self.arq_marca.unlink()
        self.json(self.arq_marca.with_suffix('.aprovado'), dict(self.marca, independent=True))
        resultados = []
        for versao in (BASE, 'atual'):
            for nome in ('bin/jangada-agente-fim', 'bin/jangada-config'):
                texto = ((CORE / nome).read_bytes() if versao == 'atual' else
                         subprocess.run(['git', '-C', str(CORE), 'show', f'{versao}:{nome}'],
                                        capture_output=True, check=True).stdout)
                (self.core / nome).write_bytes(texto)
            self.git(self.raiz, 'reset', '--hard', self.base)
            self.git(self.raiz, 'update-ref', 'refs/heads/agente/t', self.base)
            r = self.rodar('--confirmacao', self.base, self.cabeca)
            resultados.append((r.returncode, r.stdout, r.stderr, self.git(self.raiz, 'show-ref'),
                               self.git(self.raiz, 'status', '--porcelain')))
            self.assertEqual(r.returncode, 0, r.stdout.decode() + r.stderr.decode())
        self.assertEqual(*resultados)


if __name__ == '__main__':
    unittest.main()
