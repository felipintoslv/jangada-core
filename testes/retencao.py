"""Testa jangada-agentes --limpar-antigos com estado fabricado em pasta temporária.

O estado real nunca é lido nem alterado. A remoção roda pelo módulo
nucleo/retencao.py no próprio processo, para valer também dentro do
isolamento; o caminho completo do comando, com terminal e confirmação
digitada, exige o controlador de fora e vira pulado ali.
"""

import ambiente
import base64
import contextlib
import fcntl
import functools
import hashlib
import io
import json
import os
import pty
import select
import shutil
import stat
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import isolamento

RAIZ = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(RAIZ / 'nucleo'))
import retencao  # noqa: E402

BASE = RAIZ / 'testes/contratos/agentes-77038af.txt'
DIA = 86400


def retrato(pasta):
    """Cada entrada, sem seguir link: tipo, conteúdo ou destino."""
    itens = []
    for caminho in sorted(Path(pasta).rglob('*')):
        relativo = str(caminho.relative_to(pasta))
        if caminho.is_symlink():
            itens.append((relativo, 'link', os.readlink(caminho)))
        elif caminho.is_dir():
            itens.append((relativo, 'pasta', ''))
        else:
            itens.append((relativo, 'arquivo', hashlib.sha256(caminho.read_bytes()).hexdigest()))
    return itens


def blocos(caminho):
    """Espaço ocupado pela árvore, sem seguir link: a conta do medir, que depende do sistema de arquivos."""
    total = os.lstat(caminho).st_blocks * 512
    for raiz, pastas, arquivos in os.walk(caminho):
        total += sum(os.lstat(os.path.join(raiz, nome)).st_blocks * 512 for nome in pastas + arquivos)
    return total


def dados(pasta):
    """O retrato sem o registro da limpeza e sem as travas, que ficam depois dela."""
    return [item for item in retrato(pasta)
            if item[0] != 'limpezas.jsonl' and not item[0].startswith(('revisoes/travas', 'provedores/.travas'))]


def iso(quando):
    return quando.isoformat(timespec='seconds')


# Com vivas.falha, responde como o tmux 3.x quando o socket não pode ser lido.
FALSO_TMUX = ('[ ! -e "$0.falha" ] || { echo "error connecting to /tmp/s (Permission denied)" >&2; exit 1; }; '
              '[ ! -e "$0" ] || cat "$0"')


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.estado = self.tmp / 'state/jangada'
        self.estado.mkdir(parents=True)
        self.fora = self.tmp / 'fora'
        (self.fora / 'pasta').mkdir(parents=True)
        (self.fora / 'alvo.txt').write_text('fora do estado\n')
        (self.fora / 'pasta/dentro.txt').write_text('fora do estado\n')
        self.vivas = self.tmp / 'vivas'
        self.agora = datetime.now().astimezone()
        bin_falso = self.tmp / 'bin'
        bin_falso.mkdir()
        tmux = bin_falso / 'tmux'
        tmux.write_text('#!/bin/sh\nfor a; do [ "$a" = list-sessions ] && { cat "$FALSO_VIVAS" 2>/dev/null; '
                        'exit 0; }; done\nexit 1\n')
        tmux.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith('JANGADA_') and k not in ('XDG_STATE_HOME', 'XDG_CONFIG_HOME')}
        self.env.update(HOME=str(self.tmp / 'casa'), XDG_STATE_HOME=str(self.tmp / 'state'),
                        XDG_CONFIG_HOME=str(self.tmp / 'config'), JANGADA_CORE_PATH=str(RAIZ),
                        FALSO_VIVAS=str(self.vivas), PATH=f'{bin_falso}:{os.environ["PATH"]}')

    def tearDown(self):
        self._tmp.cleanup()

    def gravar(self, relativo, texto='dados\n'):
        caminho = self.estado / relativo
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto)
        return caminho

    @staticmethod
    def contexto_codex(sessao, confianca='controlador', sha256=None, **campos):
        """Documento do arquivo com o contexto de uma rodada revisada pelo Codex fora do isolamento."""
        contexto = json.dumps(dict(dict(sessao=sessao, rodada=1, revisor_solicitado='codex', protegido=True),
                                   **campos)).encode()
        return {f'revisoes/validacao-{sessao}-r1.contexto.json': dict(
            sha256=sha256 or hashlib.sha256(contexto).hexdigest(),
            conteudo_base64=base64.b64encode(contexto).decode(), confianca=confianca)}

    def arquivar(self, sessao, codex=True, **campos):
        """Arquivo protegido da sessão; com codex, traz a prova da revisão do Codex."""
        documentos = self.contexto_codex(sessao) if codex else {}
        documento = dict(dict(versao=1, sessao=sessao, pendencias=[], documentos=documentos), **campos)
        bruto = json.dumps(documento).encode()
        self.gravar(f'revisoes/arquivo/{hashlib.sha256(bruto).hexdigest()}.json', bruto.decode())

    def consumir(self, sessao, dias):
        with open(self.estado / 'consumo-tarefas.jsonl', 'a') as arquivo:
            arquivo.write(json.dumps(dict(sessao=sessao, inicio=iso(self.agora - timedelta(days=dias + 1)),
                                          fim=iso(self.agora - timedelta(days=dias)))) + '\n')

    def dados(self, sessao):
        """Os dados que o encerramento deixa em cada área."""
        for relativo in (f'codex/{sessao}/sessions/a.jsonl', f'codex/revisao-codex-{sessao}/b.jsonl',
                         f'provedores/claude/{sessao}/projetos/c.jsonl', f'revisoes/inicios/{sessao}/d.json',
                         f'agentes/validacao-{sessao}-r1.md.log', f'agentes/validacao-{sessao}-r2.contexto.json',
                         f'agentes/fim-{sessao}.log', f'revisoes/validacao-{sessao}-r1.md.tmp'):
            self.gravar(relativo)

    def encerrada(self, sessao, dias=40, arquivo=True, consumo=True):
        self.dados(sessao)
        if arquivo:
            self.arquivar(sessao)
        if consumo:
            self.consumir(sessao, dias)

    def envelhecer(self, dias=60):
        marca = time.time() - dias * DIA
        for caminho in [*self.estado.rglob('*'), self.estado]:
            os.utime(caminho, (marca, marca), follow_symlinks=False)

    def abrir(self, dias=30, provedores=('claude',)):
        estado = retencao.Estado(str(self.estado), list(provedores), dias,
                                 ['sh', '-c', FALSO_TMUX, str(self.vivas)])
        self.addCleanup(estado.fechar)
        return estado

    def aplicar(self, dias=30, provedores=('claude',), antes=None):
        estado = self.abrir(dias, provedores)
        unidades = retencao.medir_todas(estado)
        grupos = retencao.agrupar(unidades)
        if antes:
            antes()
        if not grupos:
            return unidades, ''
        registro = retencao.abrir_registro(estado)
        erro = io.StringIO()
        try:
            retencao.aplicar(estado, grupos, registro, erro)
        finally:
            os.close(registro)
        return unidades, erro.getvalue()

    def existe(self, relativo):
        return os.path.lexists(self.estado / relativo)

    def comando(self, *argumentos, entrada=subprocess.DEVNULL, **env):
        return subprocess.run(['bash', str(RAIZ / 'bin/jangada-agentes'), *argumentos], stdin=entrada,
                              capture_output=True, text=True, env=dict(self.env, **env), timeout=60)

    def registros(self):
        caminho = self.estado / 'limpezas.jsonl'
        if not caminho.exists():
            return []
        return [json.loads(linha) for linha in caminho.read_text().splitlines()]


class Listagem(Base):
    def test_lista_sem_alterar_nada(self):
        self.encerrada('antiga')
        self.encerrada('recente', dias=10)
        self.dados('sem-prova')
        self.envelhecer()
        antes = retrato(self.tmp)
        p = self.comando('--limpar-antigos')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(retrato(self.tmp), antes)
        self.assertIn('SESSÃO', p.stdout)
        self.assertIn('ENCERRADA EM', p.stdout)
        self.assertIn('antiga', p.stdout)
        self.assertIn((self.agora - timedelta(days=40)).strftime('%d/%m/%Y'), p.stdout)
        self.assertIn('Total: 7 itens de 1 sessão', p.stdout)
        self.assertIn('sem prova de encerramento: 8 itens', p.stdout)
        self.assertIn('encerrada há menos de 30 dias: 8 itens', p.stdout)
        self.assertIn('Nada foi apagado.', p.stdout)
        self.assertNotIn('recente  ', p.stdout.split('Mantidos')[0])

    def test_sem_prova_lista_cada_entrada(self):
        self.encerrada('antiga')
        self.dados('sem-prova')
        self.envelhecer()
        p = self.comando('--limpar-antigos')
        self.assertEqual(p.returncode, 0, p.stderr)
        mantidos = p.stdout.split('sem prova de encerramento: 8 itens')[1].split('Nada foi apagado')[0]
        linhas = [linha.split() for linha in mantidos.splitlines()[1:]]
        self.assertEqual(linhas[0], ['SESSÃO', 'TIPO', 'CAMINHO', 'TAMANHO'])
        esperado = [('sem-prova', 'codex', 'codex/sem-prova'),
                    ('revisao-codex-sem-prova', 'codex', 'codex/revisao-codex-sem-prova'),
                    ('sem-prova', 'inicios', 'revisoes/inicios/sem-prova'),
                    ('sem-prova', 'provedor claude', 'provedores/claude/sem-prova'),
                    ('sem-prova', 'registro do fim', 'agentes/fim-sem-prova.log'),
                    ('sem-prova', 'rodadas em agentes', 'agentes/validacao-sem-prova-r1.md.log'),
                    ('sem-prova', 'rodadas em agentes', 'agentes/validacao-sem-prova-r2.contexto.json'),
                    ('sem-prova', 'rodadas em revisoes', 'revisoes/validacao-sem-prova-r1.md.tmp')]
        achado = [(l[0], ' '.join(l[1:-3]), l[-3]) for l in linhas[1:]]
        self.assertEqual(sorted(achado), sorted(esperado))
        for linha in linhas[1:]:
            self.assertEqual(' '.join(linha[-2:]), retencao.tamanho(blocos(self.estado / linha[-3])))
        self.assertNotIn('antiga', mantidos)

    def test_mensagens_que_o_encerramento_deixou(self):
        self.encerrada('antiga')
        pasta = self.estado / 'revisoes/mensagens'
        pasta.mkdir(mode=0o700)
        for nome in ('antiga.jsonl', 'antiga-2.jsonl', 'sem-prova.jsonl', 'antiga.txt'):
            (pasta / nome).write_text('{}\n')
        self.envelhecer()
        achadas = {u['nome']: u['motivo'] for u in self.abrir().unidades() if u['partes'] == ('revisoes', 'mensagens')}
        self.assertEqual(achadas, {'antiga.jsonl': 'elegivel', 'antiga-2.jsonl': 'sem_prova', 'sem-prova.jsonl': 'sem_prova'})

    def test_dias_muda_o_prazo(self):
        self.encerrada('recente', dias=10)
        self.envelhecer()
        p = self.comando('--limpar-antigos', '--dias', '5')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('recente', p.stdout.split('Mantidos')[0])
        self.assertIn('--limpar-antigos --dias 5 --aplicar', p.stdout)

    def test_um_dia_no_singular(self):
        p = self.comando('--limpar-antigos', '--dias', '1')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('encerrada há mais de 1 dia com prova', p.stdout)
        self.encerrada('antiga')
        self.encerrada('recente', dias=0)
        self.envelhecer()
        p = self.comando('--limpar-antigos', '--dias', '1')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('encerradas há mais de 1 dia, com prova', p.stdout)
        self.assertIn('encerrada há menos de 1 dia: 8 itens', p.stdout)
        self.assertNotIn(' 1 dias', p.stdout)

    def test_argumentos_invalidos(self):
        for argumentos in (('--dias', '0'), ('--dias', 'x'), ('--dias',), ('--outra',), ('--dias', '36501')):
            p = self.comando('--limpar-antigos', *argumentos)
            self.assertEqual(p.returncode, 2, argumentos)
            self.assertIn('uso: jangada-agentes --limpar-antigos', p.stderr)

    def test_estado_ausente_nao_cria_nada(self):
        self.estado.rmdir()
        p = self.comando('--limpar-antigos')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(self.estado.exists())

    def test_simular_faz_aplicar_so_listar(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = retrato(self.tmp)
        p = self.comando('--limpar-antigos', '--aplicar', JANGADA_SIMULAR='1')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('JANGADA_SIMULAR=1', p.stdout)
        self.assertEqual(retrato(self.tmp), antes)


class Recusas(Base):
    def test_aplicar_recusa_no_isolamento(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = retrato(self.tmp)
        p = self.comando('--limpar-antigos', '--aplicar', JANGADA_ISOLADO='1')
        self.assertEqual(p.returncode, 1)
        self.assertIn('AUTORIZACAO_RECUSADA', p.stderr)
        self.assertEqual(retrato(self.tmp), antes)

    def test_marca_do_isolamento(self):
        montagens = self.tmp / 'mountinfo'
        montagens.write_text('22 1 0:21 / / rw - ext4 /dev/x rw\n')
        ambiente_antes = os.environ.pop('JANGADA_ISOLADO', None)
        try:
            self.assertFalse(retencao.isolado(str(montagens)))
            with open(montagens, 'a') as arquivo:
                arquivo.write(f'40 22 0:5 / {retencao.MARCA} ro - tmpfs tmpfs ro\n')
            self.assertTrue(retencao.isolado(str(montagens)))
            self.assertTrue(retencao.isolado(str(self.tmp / 'ausente')))
        finally:
            if ambiente_antes is not None:
                os.environ['JANGADA_ISOLADO'] = ambiente_antes

    def test_aplicar_recusa_sem_terminal(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = retrato(self.tmp)
        p = self.comando('--limpar-antigos', '--aplicar')
        self.assertEqual(retrato(self.tmp), antes)
        self.assertEqual(p.returncode, 1)
        self.assertIn('--aplicar exige terminal', p.stderr)

    def test_confirmacao_digitada_pelo_terminal(self):
        self.encerrada('antiga')
        self.encerrada('outra')
        self.envelhecer()
        arquivo = sorted((self.estado / 'revisoes/arquivo').iterdir())
        conteudo = [a.read_bytes() for a in arquivo]
        p, saida = self.no_terminal('nao\n')
        self.assertEqual(p.returncode, 0, saida)
        self.assertIn('digite apagar', saida)
        self.assertTrue(self.existe('codex/antiga'))
        self.assertFalse(self.existe('limpezas.jsonl'))
        p, saida = self.no_terminal('apagar\n')
        self.assertEqual(p.returncode, 0, saida)
        self.assertFalse(self.existe('codex/antiga'))
        self.assertFalse(self.existe('codex/outra'))
        self.assertEqual([a.read_bytes() for a in arquivo], conteudo)
        self.assertEqual(len(self.registros()), 14)

    def no_terminal(self, resposta):
        """Roda o comando com stdin num pseudoterminal e devolve (processo, saída)."""
        mestre, escravo = pty.openpty()
        try:
            processo = subprocess.Popen(['bash', str(RAIZ / 'bin/jangada-agentes'), '--limpar-antigos', '--aplicar'],
                                        stdin=escravo, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, env=self.env)
            os.close(escravo)
            escravo = None
            os.write(mestre, resposta.encode())
            saida, erro = processo.communicate(timeout=60)
            while select.select([mestre], [], [], 0)[0]:
                try:
                    os.read(mestre, 4096)
                except OSError:
                    break
        finally:
            os.close(mestre)
            if escravo is not None:
                os.close(escravo)
        return processo, saida + erro


class Remocao(Base):
    def test_encerrada_antiga_sai_e_arquivo_fica(self):
        self.encerrada('antiga')
        self.envelhecer()
        # As duas marcas de aprovação são do encerramento: a limpeza não as toca.
        marcas = [self.estado / f'revisoes/validacao-antiga{s}' for s in ('.aprovado', '.unico')]
        for marca in marcas:
            marca.write_text('{}')
        arquivo = retrato(self.estado / 'revisoes/arquivo')
        consumo = (self.estado / 'consumo-tarefas.jsonl').read_bytes()
        _, erro = self.aplicar()
        self.assertEqual(erro, '')
        self.assertTrue(all(marca.exists() for marca in marcas))
        for relativo in ('codex/antiga', 'codex/revisao-codex-antiga', 'provedores/claude/antiga',
                         'revisoes/inicios/antiga', 'agentes/validacao-antiga-r1.md.log',
                         'agentes/validacao-antiga-r2.contexto.json', 'agentes/fim-antiga.log',
                         'revisoes/validacao-antiga-r1.md.tmp'):
            self.assertFalse(self.existe(relativo), relativo)
        self.assertEqual(retrato(self.estado / 'revisoes/arquivo'), arquivo)
        self.assertEqual((self.estado / 'consumo-tarefas.jsonl').read_bytes(), consumo)
        self.assertTrue(self.existe('codex') and self.existe('provedores/claude'))
        linhas = self.registros()
        self.assertEqual(len(linhas), 7)
        self.assertEqual({l['sessao'] for l in linhas}, {'antiga'})
        self.assertEqual({l['tipo'] for l in linhas},
                         {'codex', 'codex do revisor', 'provedor claude', 'inicios', 'rodadas em agentes',
                          'registro do fim', 'rodadas em revisoes'})
        rodadas = [l for l in linhas if l['tipo'] == 'rodadas em agentes'][0]
        self.assertEqual(sorted(rodadas['caminhos']),
                         ['agentes/validacao-antiga-r1.md.log', 'agentes/validacao-antiga-r2.contexto.json'])
        for linha in linhas:
            self.assertEqual(set(linha), {'sessao', 'tipo', 'caminhos', 'bytes', 'encerrada', 'quando', 'resultado'})
            self.assertEqual(linha['resultado'], 'removido')
            self.assertIsInstance(linha['bytes'], int)
            self.assertIsNotNone(retencao.data(linha['encerrada']))
            self.assertIsNotNone(retencao.data(linha['quando']))
        self.assertEqual(os.stat(self.estado / 'limpezas.jsonl').st_mode & 0o777, 0o600)

    def test_mantidas(self):
        for sessao in ('viva', 'aberta', 'em-revisao', 'alterada'):
            self.encerrada(sessao)
        self.encerrada('recente', dias=10)
        self.encerrada('sem-arquivo', arquivo=False)
        self.encerrada('sem-consumo', consumo=False)
        self.encerrada('com-pendencia', arquivo=False)
        self.arquivar('com-pendencia', pendencias=['x'])
        self.gravar('agentes/aberta.json', '{"estado":"concluido"}')
        self.gravar('revisoes/em-revisao.json', '{}')
        self.envelhecer()
        self.vivas.write_text('viva\n')
        self.gravar('provedores/claude/alterada/novo.jsonl')
        antes = dados(self.estado)
        unidades, _ = self.aplicar()
        self.assertEqual(dados(self.estado), antes)
        self.assertEqual(self.registros(), [])
        motivos = {(u['partes'], u['nome']): u['motivo'] for u in unidades}
        self.assertEqual(motivos[(('codex',), 'viva')], 'aberta')
        self.assertEqual(motivos[(('codex',), 'aberta')], 'aberta')
        self.assertEqual(motivos[(('codex',), 'em-revisao')], 'aberta')
        self.assertEqual(motivos[(('codex',), 'recente')], 'recente')
        self.assertEqual(motivos[(('codex',), 'sem-arquivo')], 'sem_prova')
        self.assertEqual(motivos[(('codex',), 'sem-consumo')], 'sem_prova')
        self.assertEqual(motivos[(('codex',), 'com-pendencia')], 'sem_prova')
        self.assertEqual(motivos[(('provedores', 'claude'), 'alterada')], 'alterada')
        self.assertEqual(motivos[(('codex',), 'alterada')], 'alterada')

    def test_registro_gravavel_pelo_agente_nao_prova(self):
        self.dados('forjada')
        self.gravar('validar.jsonl', json.dumps(dict(rotulo='forjada', resultado='APROVADO',
                                                      data=iso(self.agora - timedelta(days=90)))) + '\n')
        self.gravar('eventos-agentes.jsonl', json.dumps(dict(sessao='forjada', estado='concluido',
                                                              data=iso(self.agora - timedelta(days=90)))) + '\n')
        self.gravar('agentes/forjada-arquivo.json', json.dumps(dict(versao=1, sessao='forjada', pendencias=[])))
        # Arquivo com nome que não confere com o conteúdo não prova nada.
        self.gravar('revisoes/arquivo/' + '0' * 64 + '.json', json.dumps(dict(versao=1, sessao='forjada')))
        self.consumir('forjada', 90)
        self.envelhecer()
        antes = dados(self.estado)
        unidades, _ = self.aplicar()
        self.assertEqual(dados(self.estado), antes)
        self.assertTrue(all(u['motivo'] == 'sem_prova' for u in unidades if u.get('sessao') == 'forjada'))

    def test_prefixo_nao_leva_outra_sessao(self):
        self.encerrada('tarefa')
        self.encerrada('tarefa-2', dias=10)
        self.gravar('agentes/validacao-tarefa-2-r1.md')
        self.envelhecer()
        self.aplicar()
        self.assertFalse(self.existe('codex/tarefa'))
        self.assertFalse(self.existe('agentes/validacao-tarefa-r1.md.log'))
        for relativo in ('codex/tarefa-2', 'codex/revisao-codex-tarefa-2', 'provedores/claude/tarefa-2',
                         'revisoes/inicios/tarefa-2', 'agentes/validacao-tarefa-2-r1.md.log',
                         'agentes/validacao-tarefa-2-r1.md', 'agentes/fim-tarefa-2.log',
                         'revisoes/validacao-tarefa-2-r1.md.tmp'):
            self.assertTrue(self.existe(relativo), relativo)

    def test_dono_do_codex_do_revisor(self):
        # revisao-codex-X é de X; o nome inteiro sem rastro de sessão não pesa.
        self.encerrada('antiga')
        self.encerrada('revisao-codex-antiga', dias=10, arquivo=False)
        self.envelhecer()
        self.aplicar()
        self.assertTrue(self.existe('codex/revisao-codex-antiga'))

    def test_nomes_hostis_e_links(self):
        self.encerrada('antiga')
        self.encerrada('ligada')
        # No consumo, nome hostil recusa tudo (test_consumo_com_linha_invalida_nao_prova_nada).
        for nome in ('..', '.', 'a/b', 'a\nb', '../fora'):
            self.arquivar(nome)
        (self.estado / 'codex/a\nb').mkdir()
        os.symlink(self.fora / 'alvo.txt', self.estado / 'codex/antiga/saida')
        os.symlink(self.fora / 'pasta', self.estado / 'codex/antiga/pasta')
        os.symlink(self.fora, self.estado / 'provedores/claude/antiga/fora')
        (self.estado / 'agentes/fim-ligada.log').unlink()
        os.symlink(self.fora / 'pasta', self.estado / 'agentes/fim-ligada.log')
        os.symlink(self.fora / 'alvo.txt', self.estado / 'agentes/validacao-ligada-r3.md')
        shutil.rmtree(self.estado / 'codex/ligada')
        os.symlink(self.fora / 'pasta', self.estado / 'codex/ligada')
        self.envelhecer()
        fora = retrato(self.fora)
        unidades, _ = self.aplicar()
        self.assertEqual(retrato(self.fora), fora)
        self.assertFalse(self.existe('codex/antiga'))
        self.assertFalse(self.existe('provedores/claude/antiga'))
        self.assertTrue(self.existe('codex/a\nb'))
        self.assertTrue(self.existe('codex/ligada'))
        self.assertTrue(os.path.islink(self.estado / 'codex/ligada'))
        self.assertTrue(self.existe('agentes/fim-ligada.log'))
        self.assertTrue(self.existe('agentes/validacao-ligada-r3.md'))
        # Entrada de ligada que não se mede mantém os outros dados da sessão.
        self.assertTrue(self.existe('provedores/claude/ligada'))
        self.assertEqual({u['motivo'] for u in unidades if u.get('sessao') == 'ligada'}, {'incerta'})
        recusadas = {(u['partes'], u['nome']) for u in unidades if u['motivo'] == 'recusada'}
        self.assertIn((('codex',), 'a\nb'), recusadas)
        self.assertIn((('codex',), 'ligada'), recusadas)
        self.assertIn((('agentes',), 'fim-ligada.log'), recusadas)

    def test_area_ligada_fica_fora(self):
        self.encerrada('antiga')
        shutil.rmtree(self.estado / 'provedores/claude')
        (self.fora / 'antiga').mkdir()
        (self.fora / 'antiga/x').write_text('x')
        os.symlink(self.fora, self.estado / 'provedores/claude')
        self.envelhecer()
        fora = retrato(self.fora)
        estado = self.abrir()
        unidades = list(estado.unidades())
        self.assertTrue(any('provedores/claude/' in a for a in estado.avisos))
        self.assertFalse(any(u['partes'] == ('provedores', 'claude') for u in unidades))
        self.aplicar()
        self.assertEqual(retrato(self.fora), fora)

    def test_reconfere_antes_de_apagar(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = dados(self.estado)
        _, erro = self.aplicar(antes=lambda: self.vivas.write_text('antiga\n'))
        self.assertEqual(dados(self.estado), antes)
        self.assertIn('mantido na reconferência', erro)
        self.vivas.unlink()
        for arquivo in (self.estado / 'revisoes/arquivo').iterdir():
            _, erro = self.aplicar(antes=lambda: arquivo.write_text('{}'))
        self.assertIn('sem prova', erro)
        self.assertTrue(self.existe('codex/antiga'))

    def test_trava_ocupada_mantem(self):
        self.encerrada('antiga')
        self.envelhecer()
        travas = self.estado / 'revisoes/travas/antiga'
        travas.mkdir(parents=True)
        fd = os.open(travas, os.O_RDONLY | os.O_DIRECTORY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        espera, retencao.ESPERA_TRAVA = retencao.ESPERA_TRAVA, 0.2
        try:
            _, erro = self.aplicar()
        finally:
            retencao.ESPERA_TRAVA = espera
            os.close(fd)
        self.assertIn('em uso', erro)
        self.assertTrue(self.existe('codex/antiga'))
        self.assertEqual(self.registros(), [])

    def test_consulta_ao_tmux_que_falha_nao_libera(self):
        def vivas(*comando):
            return retencao.Estado.sessoes_vivas(type('E', (), {'tmux': list(comando)})())
        sem_servidor = ('no server running on /tmp/tmux-1000/jangada',
                        'error connecting to /tmp/tmux-1000/jangada (No such file or directory)')
        for mensagem in sem_servidor:
            self.assertEqual(vivas('sh', '-c', f'echo "{mensagem}" >&2; exit 1'), set(), mensagem)
        for script in ('echo "error connecting to /tmp/s (Permission denied)" >&2; exit 1',
                       'echo "lost server" >&2; exit 1',
                       'echo "no server running on /tmp/s" >&2; exit 2',
                       'echo "no server running on /tmp/s" >&2; echo sobra >&2; exit 1',
                       'echo antiga; echo "no server running on /tmp/s" >&2; exit 1',
                       'exit 1'):
            with self.assertRaises(retencao.Recusa, msg=script):
                vivas('sh', '-c', script)
        for comando in ((), (str(self.tmp / 'sem-tmux'),)):
            with self.assertRaises(retencao.Recusa, msg=comando):
                vivas(*comando)

    @unittest.skipUnless(shutil.which('tmux'), 'tmux ausente')
    def test_tmux_real_sem_servidor_e_sem_permissao(self):
        socket = self.tmp / 's'
        self.assertEqual(retencao.Estado.sessoes_vivas(type('E', (), {'tmux': ['tmux', '-S', str(socket)]})()),
                         set())
        fechada = self.tmp / 'fechada'
        fechada.mkdir(mode=0o000)
        try:
            if os.access(fechada, os.R_OK | os.X_OK):
                self.skipTest('permissão não se aplica a este usuário')
            with self.assertRaises(retencao.Recusa):
                retencao.Estado.sessoes_vivas(type('E', (), {'tmux': ['tmux', '-S', str(fechada / 's')]})())
        finally:
            fechada.chmod(0o700)

    def test_tmux_que_falha_mantem_os_dados(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = dados(self.estado)
        Path(str(self.vivas) + '.falha').touch()
        with self.assertRaises(retencao.Recusa):
            self.abrir()
        falso = self.tmp / 'bin/tmux'
        falso.write_text('#!/bin/sh\necho "error connecting to /tmp/s (Permission denied)" >&2\nexit 1\n')
        p = self.comando('--limpar-antigos')
        self.assertEqual(p.returncode, 1)
        self.assertIn('não foi possível listar as sessões do tmux', p.stderr)
        self.assertEqual(dados(self.estado), antes)
        Path(str(self.vivas) + '.falha').unlink()
        _, erro = self.aplicar(antes=lambda: Path(str(self.vivas) + '.falha').touch())
        self.assertIn('não foi possível listar as sessões do tmux', erro)
        self.assertEqual(dados(self.estado), antes)
        self.assertEqual(self.registros(), [])

    def mudar_entre_remocoes(self, mudanca):
        """Muda o estado logo depois da primeira remoção das rodadas em agentes."""
        self.encerrada('antiga')
        self.envelhecer()
        original, feitas = retencao.apagar, []

        def apagar(estado, partes, nome, contagem):
            original(estado, partes, nome, contagem)
            feitas.append(nome)
            if nome == 'validacao-antiga-r1.md.log':
                mudanca()
        retencao.apagar = apagar
        try:
            _, erro = self.aplicar()
        finally:
            retencao.apagar = original
        self.assertFalse(self.existe('agentes/validacao-antiga-r1.md.log'))
        self.assertTrue(self.existe('agentes/validacao-antiga-r2.contexto.json'), erro)
        self.assertNotIn('validacao-antiga-r2.contexto.json', feitas)
        self.assertIn('agentes/validacao-antiga-r2.contexto.json mantido', erro)
        linhas = [r for r in self.registros() if r['tipo'] == 'rodadas em agentes']
        self.assertEqual([r['caminhos'] for r in linhas], [['agentes/validacao-antiga-r1.md.log']])
        return erro

    def test_sessao_reaberta_entre_duas_remocoes(self):
        erro = self.mudar_entre_remocoes(lambda: self.gravar('agentes/antiga.json', '{}'))
        self.assertIn('sessão viva ou aberta', erro)
        self.assertTrue(self.existe('revisoes/validacao-antiga-r1.md.tmp'))

    def test_sessao_viva_entre_duas_remocoes(self):
        self.assertIn('sessão viva ou aberta', self.mudar_entre_remocoes(lambda: self.vivas.write_text('antiga\n')))

    def test_alvo_alterado_entre_duas_remocoes(self):
        alvo = self.estado / 'agentes/validacao-antiga-r2.contexto.json'
        self.assertIn('alterada depois do encerramento', self.mudar_entre_remocoes(lambda: os.utime(alvo)))

    def test_tmux_falha_entre_duas_remocoes(self):
        erro = self.mudar_entre_remocoes(lambda: Path(str(self.vivas) + '.falha').touch())
        self.assertIn('não foi possível listar as sessões do tmux', erro)

    def aplicar_pelo_main(self, resposta='nao'):
        """O main com --aplicar, como se fosse fora do isolamento e num terminal."""
        saida, erro = io.StringIO(), io.StringIO()
        isolado, isatty, entrada = retencao.isolado, os.isatty, sys.stdin
        retencao.isolado, os.isatty, sys.stdin = (lambda *_: False), (lambda _: True), io.StringIO(resposta + '\n')
        try:
            with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
                codigo = retencao.main([str(self.estado), 'claude', '--aplicar', '--',
                                        'sh', '-c', FALSO_TMUX, str(self.vivas)])
        finally:
            retencao.isolado, os.isatty, sys.stdin = isolado, isatty, entrada
        return codigo, saida.getvalue(), erro.getvalue()

    def test_consumo_com_linha_invalida_nao_prova_nada(self):
        recente = json.dumps(dict(sessao='antiga', fim=iso(self.agora)))
        for linha in ('{"sessao":"\\u0061ntiga","fim":"2026-',
                      recente[:len(recente) // 2],
                      '[1]', '{"fim":"%s"}' % iso(self.agora), json.dumps(dict(sessao='../x', fim=iso(self.agora))),
                      json.dumps(dict(sessao='outra', fim='ontem')), '{"sessao":"outra","fim":"\udcff"}'):
            with self.subTest(linha=linha):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.encerrada('terceira')
                with open(self.estado / 'consumo-tarefas.jsonl', 'ab') as arquivo:
                    arquivo.write(linha.encode('utf-8', 'surrogateescape') + b'\n\n')
                self.envelhecer()
                antes = dados(self.estado)
                estado = self.abrir()
                self.assertTrue(estado.impedimentos)
                self.assertTrue(any('consumo-tarefas.jsonl' in a for a in estado.avisos))
                unidades, _ = self.aplicar()
                self.assertEqual(dados(self.estado), antes)
                self.assertTrue(all(u['motivo'] == 'sem_prova' for u in unidades if 'sessao' in u))
                codigo, saida, erro = self.aplicar_pelo_main()
                self.assertEqual(codigo, 1, saida + erro)
                self.assertIn('nada foi apagado: consumo-tarefas.jsonl', erro)
                self.assertNotIn('digite apagar', saida)
                self.assertEqual(dados(self.estado), antes)

    def test_consumo_valido_com_linha_em_branco_prova(self):
        self.encerrada('antiga')
        with open(self.estado / 'consumo-tarefas.jsonl', 'a') as arquivo:
            arquivo.write('\n  \n')
        self.envelhecer()
        self.assertFalse(self.abrir().impedimentos)
        self.aplicar()
        self.assertFalse(self.existe('codex/antiga'))

    def test_alteracao_em_outra_area_depois_da_listagem(self):
        self.encerrada('antiga')
        self.envelhecer()
        alvo = self.estado / 'provedores/claude/antiga/projetos/c.jsonl'
        antes = dados(self.estado)
        _, erro = self.aplicar(antes=lambda: os.utime(alvo))
        self.assertEqual(sorted(i[0] for i in dados(self.estado)), sorted(i[0] for i in antes))
        self.assertIn('codex/antiga mantido na reconferência: alterada depois do encerramento', erro)
        self.assertEqual(self.registros(), [])

    def test_alteracao_em_outra_area_entre_duas_remocoes(self):
        alvo = self.estado / 'revisoes/validacao-antiga-r1.md.tmp'
        erro = self.mudar_entre_remocoes(lambda: os.utime(alvo))
        self.assertIn('alterada depois do encerramento', erro)
        self.assertTrue(self.existe('revisoes/validacao-antiga-r1.md.tmp'))

    def test_dado_que_nao_se_mede_mantem_a_sessao(self):
        self.encerrada('antiga')
        shutil.rmtree(self.estado / 'provedores/claude/antiga')
        os.symlink(self.fora, self.estado / 'provedores/claude/antiga')
        self.envelhecer()
        antes = dados(self.estado)
        unidades, _ = self.aplicar()
        self.assertEqual(dados(self.estado), antes)
        self.assertTrue(all(u['motivo'] in ('incerta', 'recusada') for u in unidades if 'antiga' in u.get('donos', ())))

    def test_provedor_fora_da_lista_e_conferido(self):
        self.encerrada('antiga')
        self.gravar('provedores/agy-velha/antiga/e.json')
        self.envelhecer()
        os.utime(self.estado / 'provedores/agy-velha/antiga/e.json')
        antes = dados(self.estado)
        unidades, _ = self.aplicar()
        self.assertEqual(dados(self.estado), antes)
        self.assertTrue(all(u['motivo'] == 'alterada' for u in unidades if u.get('sessao') == 'antiga'))
        self.envelhecer()
        unidades, _ = self.aplicar()
        self.assertFalse(self.existe('codex/antiga'))
        self.assertTrue(self.existe('provedores/agy-velha/antiga/e.json'))
        self.assertIn('fora_da_lista', {u['motivo'] for u in unidades})

    def test_registro_travado_nada_apaga(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = dados(self.estado)
        caminho = self.estado / 'limpezas.jsonl'
        caminho.touch(mode=0o600)
        fd = os.open(caminho, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        espera, retencao.ESPERA_TRAVA = retencao.ESPERA_TRAVA, 0.2
        try:
            _, erro = self.aplicar()
        finally:
            retencao.ESPERA_TRAVA = espera
            os.close(fd)
        self.assertIn('limpezas.jsonl em uso', erro)
        self.assertEqual(dados(self.estado), antes)
        self.assertEqual(caminho.read_text(), '')

    def test_arquivo_ilegivel_faz_dono_desconhecido_pesar(self):
        self.encerrada('antiga')
        self.gravar('revisoes/arquivo/' + '0' * 64 + '.json', '{}')
        self.envelhecer()
        self.aplicar()
        self.assertTrue(self.existe('codex/revisao-codex-antiga'))
        self.assertFalse(self.existe('codex/antiga'))

    def montado(self, relativos):
        """montagens() com as pastas do estado acrescentadas, como se viessem do mountinfo."""
        original = retencao.montagens
        retencao.montagens = lambda: original() + [str(self.estado / r) for r in relativos]
        pilha = contextlib.ExitStack()
        pilha.callback(setattr, retencao, 'montagens', original)
        return pilha

    def test_area_ou_pasta_acima_montada_impede_tudo(self):
        for montada, partes in (('codex', ('codex',)), ('provedores', ('provedores', 'claude')),
                                ('provedores/claude', ('provedores', 'claude')),
                                ('revisoes', ('revisoes', 'inicios')), ('agentes', ('agentes',))):
            with self.subTest(montada=montada):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.envelhecer()
                antes = dados(self.estado)
                with self.montado([montada]):
                    estado = self.abrir()
                    unidades = list(estado.unidades())
                    self.assertTrue(any(i.startswith('/'.join(partes)) for i in estado.impedimentos),
                                    estado.impedimentos)
                    self.assertFalse(any(u['partes'] == partes for u in unidades))
                    codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
                    self.assertEqual(codigo, 1)
                    self.assertIn('nada foi apagado', erro)
                    _, erro = self.aplicar()
                    self.assertIn('mantido na reconferência', erro)
                    nome = os.listdir(self.estado.joinpath(*partes))[0]
                    contagem = [0]
                    with self.assertRaises(retencao.Recusa):
                        retencao.apagar(estado, partes, nome, contagem)
                    self.assertEqual(contagem, [0])
                self.assertEqual(dados(self.estado), antes)
                self.assertFalse(self.existe('limpezas.jsonl') and self.registros())

    def test_area_em_outro_dispositivo_impede_tudo(self):
        self.encerrada('antiga')
        self.envelhecer()
        antes = dados(self.estado)
        estado = self.abrir()
        original = os.stat

        def outro(caminho, *args, **kwargs):
            info = original(caminho, *args, **kwargs)
            if caminho == 'codex' and kwargs.get('dir_fd') == estado.fd:
                return os.stat_result((*info[:2], info.st_dev + 1, *info[3:10]))
            return info
        os.stat = outro
        try:
            list(estado.unidades())
            self.assertTrue(any(i.startswith('codex/') for i in estado.impedimentos), estado.impedimentos)
            contagem = [0]
            with self.assertRaises(retencao.Recusa):
                retencao.apagar(estado, ('codex',), 'antiga', contagem)
            self.assertEqual(contagem, [0])
        finally:
            os.stat = original
        self.assertEqual(dados(self.estado), antes)

    def test_montagem_entre_duas_remocoes(self):
        pilha = contextlib.ExitStack()
        try:
            self.mudar_entre_remocoes(lambda: pilha.enter_context(self.montado(['agentes'])))
        finally:
            pilha.close()

    def escrita_no_registro(self, falsa):
        """Troca os.write só para o descritor de limpezas.jsonl."""
        original = os.write

        def escrever(fd, dados):
            if os.readlink(f'/proc/self/fd/{fd}') == str(self.estado / 'limpezas.jsonl'):
                return falsa(original, fd, dados)
            return original(fd, dados)
        os.write = escrever
        pilha = contextlib.ExitStack()
        pilha.callback(setattr, os, 'write', original)
        return pilha

    def test_escrita_parcial_do_registro_completa_a_linha(self):
        self.encerrada('antiga')
        self.encerrada('outra')
        self.envelhecer()
        chamadas = []

        def parcial(original, fd, dados):
            chamadas.append(len(dados))
            return original(fd, dados[:7])
        with self.escrita_no_registro(parcial):
            codigo, saida, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 0, erro)
        self.assertGreater(len(chamadas), 14)
        registros = self.registros()
        self.assertEqual(len(registros), 14)
        self.assertEqual({r['sessao'] for r in registros}, {'antiga', 'outra'})
        caminhos = [c for r in registros for c in r['caminhos']]
        self.assertEqual(len(caminhos), 16)
        self.assertIn('codex/antiga', caminhos)
        self.assertIn('agentes/validacao-outra-r2.contexto.json', caminhos)
        self.assertFalse(self.existe('codex/antiga'))
        self.assertTrue((self.estado / 'limpezas.jsonl').read_bytes().endswith(b'}\n'))

    def test_falha_do_registro_e_falha_explicita(self):
        for nome, falsa in (('zero', lambda original, fd, dados: 0),
                            ('parcial e zero', lambda original, fd, dados:
                             original(fd, dados[:7]) if dados.startswith(b'{') else 0),
                            ('erro', lambda original, fd, dados: (_ for _ in ()).throw(OSError(28, 'sem espaço')))):
            with self.subTest(falha=nome):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.encerrada('outra')
                self.envelhecer()
                with self.escrita_no_registro(falsa):
                    codigo, saida, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertEqual(codigo, 1, erro)
                self.assertIn('erro: antiga (codex): apagado sem registro completo em limpezas.jsonl', erro)
                self.assertIn('codex/antiga', erro.split('sem registro completo')[1])
                self.assertIn('os grupos seguintes ficam mantidos', erro)
                self.assertIn('Apagados: 0 itens', saida)
                self.assertFalse(self.existe('codex/antiga'))
                self.assertTrue(self.existe('codex/outra'))
                self.assertTrue(self.existe('codex/revisao-codex-antiga'))

    def listar_pelo_main(self):
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = retencao.main([str(self.estado), 'claude', '--', 'sh', '-c', FALSO_TMUX, str(self.vivas)])
        return codigo, saida.getvalue(), erro.getvalue()

    def test_linha_incompleta_do_registro_impede_a_execucao_seguinte(self):
        self.encerrada('antiga')
        self.encerrada('outra')
        self.envelhecer()
        with self.escrita_no_registro(lambda original, fd, dados:
                                      original(fd, dados[:7]) if dados.startswith(b'{') else 0):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 1, erro)
        self.assertFalse(self.existe('codex/antiga'))
        danificado = (self.estado / 'limpezas.jsonl').read_bytes()
        self.assertFalse(danificado.endswith(b'\n'))
        restantes = sorted(p.relative_to(self.estado) for p in self.estado.rglob('*'))

        codigo, saida, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 1, erro)
        self.assertIn('limpezas.jsonl danificado (última linha sem quebra de linha)', erro)
        self.assertIn('conserte o arquivo à mão', erro)
        self.assertIn('nada foi apagado', erro)
        self.assertNotIn('digite apagar', saida)
        self.assertEqual((self.estado / 'limpezas.jsonl').read_bytes(), danificado)
        self.assertEqual(sorted(p.relative_to(self.estado) for p in self.estado.rglob('*')), restantes)
        self.assertTrue(self.existe('codex/outra'))

        codigo, saida, erro = self.listar_pelo_main()
        self.assertEqual(codigo, 0, erro)
        self.assertIn('aviso: limpezas.jsonl danificado', erro)
        self.assertIn('outra', saida)

    def test_registro_danificado_recusa_a_aplicacao(self):
        casos = {'sem quebra no fim': (b'{"a":1}\n{"b":', 'última linha sem quebra de linha'),
                 'linha inválida no meio': (b'{"a":1}\n{"b"\n{"c":3}\n', 'linha 2 não é objeto JSON'),
                 'linha que não é objeto': (b'{"a":1}\n[1]\n', 'linha 2 não é objeto JSON'),
                 'utf-8 inválido': (b'{"a":"\xff"}\n', 'linha 1 não é objeto JSON'),
                 'grande demais': (b'{"a":1}\n' * 4, 'passa de 64 MiB'),
                 'link': (None, 'não abre')}
        for nome, (conteudo, motivo) in casos.items():
            with self.subTest(caso=nome):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.envelhecer()
                if conteudo is None:
                    (self.estado / 'fora.jsonl').write_text('{"a":1}\n')
                    (self.estado / 'limpezas.jsonl').symlink_to(self.estado / 'fora.jsonl')
                else:
                    (self.estado / 'limpezas.jsonl').write_bytes(conteudo)
                with mock.patch.object(retencao, 'LIMITE', 16 if nome == 'grande demais' else retencao.LIMITE):
                    codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertEqual(codigo, 1, erro)
                self.assertIn(f'limpezas.jsonl danificado ({motivo}', erro)
                self.assertTrue(self.existe('codex/antiga'))
                if conteudo is not None:
                    self.assertEqual((self.estado / 'limpezas.jsonl').read_bytes(), conteudo)

    def test_registro_danificado_depois_da_listagem_mantem_todos_os_grupos(self):
        self.encerrada('antiga')
        self.encerrada('outra')
        self.envelhecer()
        danificar = lambda: (self.estado / 'limpezas.jsonl').write_bytes(b'{"a":')
        _, erro = self.aplicar(antes=danificar)
        self.assertIn('erro: limpezas.jsonl danificado (última linha sem quebra de linha)', erro)
        self.assertIn('e os grupos seguintes ficam mantidos', erro)
        self.assertTrue(self.existe('codex/antiga'))
        self.assertTrue(self.existe('codex/outra'))
        self.assertEqual((self.estado / 'limpezas.jsonl').read_bytes(), b'{"a":')

    def test_registro_integro_com_linhas_anteriores_continua_aceito(self):
        anteriores = [dict(sessao='velha', tipo='codex', caminhos=['codex/velha'], bytes=1), dict(outra=True)]
        (self.estado / 'limpezas.jsonl').write_text(
            ''.join(json.dumps(r) + '\n' for r in anteriores[:1]) + '\n' + json.dumps(anteriores[1]) + '\n')
        self.encerrada('antiga')
        self.envelhecer()
        codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 0, erro)
        self.assertFalse(self.existe('codex/antiga'))
        registros = [json.loads(l) for l in (self.estado / 'limpezas.jsonl').read_text().splitlines() if l]
        self.assertEqual(registros[:2], anteriores)
        self.assertIn('codex/antiga', [c for r in registros[2:] for c in r['caminhos']])

    def trocar(self, modulo, nome, falsa):
        original = getattr(modulo, nome)
        setattr(modulo, nome, lambda *args, **kwargs: falsa(original, *args, **kwargs))
        self.addCleanup(setattr, modulo, nome, original)

    def arvore_do_codex(self):
        """codex/antiga com subpastas e vários arquivos, para a remoção ter várias etapas."""
        self.encerrada('antiga')
        for relativo in ('x/1.txt', 'x/2.txt', 'x/z/3.txt', 'y/4.txt', 'y/5.txt'):
            self.gravar(f'codex/antiga/{relativo}')
        self.envelhecer()

    def removidos_sem_registro(self, antes):
        """Entradas de área que sumiram e não estão em nenhuma linha do registro."""
        depois = {item[0] for item in dados(self.estado)}
        registrados = [c for r in self.registros() for c in r['caminhos']]
        sumidos = {item[0] for item in antes if item[0] not in depois}
        return {c for c in sumidos if not any(c == r or c.startswith(r + '/') for r in registrados)}

    def test_descendente_que_some_no_meio_da_remocao(self):
        for some in ('o resto da árvore', 'o resto da árvore e a própria pasta'):
            with self.subTest(some=some):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.arvore_do_codex()
                antes = dados(self.estado)
                pasta = str(self.estado / 'codex' / 'antiga')
                feito = []

                def unlink(original, nome, *args, dir_fd=None, **kwargs):
                    original(nome, *args, dir_fd=dir_fd, **kwargs)
                    if dir_fd is not None and not feito and \
                            os.readlink(f'/proc/self/fd/{dir_fd}').startswith(pasta + '/'):
                        feito.append(nome)
                        for raiz, pastas, arquivos in os.walk(pasta, topdown=False):
                            for item in arquivos:
                                original(os.path.join(raiz, item))
                            for item in pastas:
                                os.rmdir(os.path.join(raiz, item))
                        if some.endswith('pasta'):
                            os.rmdir(pasta)
                with mock.patch.object(retencao.os, 'unlink', functools.partial(unlink, os.unlink)):
                    codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertTrue(feito)
                self.assertEqual(codigo, 0, erro)
                self.assertNotIn('codex/antiga', erro)
                self.assertFalse(self.existe('codex/antiga'))
                linha, = [r for r in self.registros() if r['tipo'] == 'codex']
                self.assertEqual((linha['caminhos'], linha['resultado']), (['codex/antiga'], 'removido'))
                self.assertEqual(self.removidos_sem_registro(antes), set())

    def na_remocao(self, nome):
        """Liga uma troca só depois da reconferência da entrada `nome`, já na remoção."""
        ligado, original = [], retencao.reconferir

        def reconferir(estado, unidade, grupo, travadas):
            resposta = original(estado, unidade, grupo, travadas)
            ligado[:] = [unidade['nome'] == nome]
            return resposta
        self.addCleanup(setattr, retencao, 'reconferir', original)
        retencao.reconferir = reconferir
        return ligado

    def test_descendente_que_some_entre_a_listagem_e_a_consulta(self):
        self.arvore_do_codex()
        antes = dados(self.estado)
        ligado, pasta = self.na_remocao('antiga'), str(self.estado / 'codex' / 'antiga' / 'x')

        class Entrada:
            def __init__(self, entrada, fd):
                self.name, self.entrada, self.fd = entrada.name, entrada, fd

            def stat(self, follow_symlinks=True):
                if self.name == '1.txt':
                    os.unlink(self.name, dir_fd=self.fd)
                return self.entrada.stat(follow_symlinks=follow_symlinks)

        def scandir(original, alvo='.'):
            if ligado and ligado[0] and isinstance(alvo, int) and os.readlink(f'/proc/self/fd/{alvo}') == pasta:
                with original(alvo) as entradas:
                    return contextlib.nullcontext([Entrada(e, alvo) for e in entradas])
            return original(alvo)
        with mock.patch.object(retencao.os, 'scandir', functools.partial(scandir, os.scandir)):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 0, erro)
        self.assertFalse(self.existe('codex/antiga'))
        linha, = [r for r in self.registros() if r['tipo'] == 'codex']
        self.assertEqual((linha['caminhos'], linha['resultado']), (['codex/antiga'], 'removido'))
        self.assertEqual(self.removidos_sem_registro(antes), set())

    def test_alvo_que_some_entre_a_consulta_e_a_abertura_e_pulado(self):
        self.arvore_do_codex()
        ligado, codex = self.na_remocao('antiga'), str(self.estado / 'codex')

        def abrir(original, caminho, *args, dir_fd=None, **kwargs):
            if (ligado and ligado[0] and caminho == 'antiga' and dir_fd is not None
                    and os.readlink(f'/proc/self/fd/{dir_fd}') == codex):
                ligado[0] = False
                shutil.rmtree(self.estado / 'codex' / 'antiga')
            return original(caminho, *args, dir_fd=dir_fd, **kwargs)
        with mock.patch.object(retencao.os, 'open', functools.partial(abrir, os.open)):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 0, erro)
        self.assertNotIn('codex/antiga', erro)
        self.assertNotIn('codex/antiga', [c for r in self.registros() for c in r['caminhos']])
        self.assertIn('codex/revisao-codex-antiga', [c for r in self.registros() for c in r['caminhos']])

    def test_arquivo_que_some_entre_a_consulta_e_a_exclusao_e_pulado(self):
        self.encerrada('antiga')
        self.envelhecer()
        alvo = 'validacao-antiga-r1.md.log'
        ligado = self.na_remocao(alvo)

        def unlink(original, nome, *args, **kwargs):
            if ligado and ligado[0] and nome == alvo:
                ligado[0] = False
                (self.estado / 'agentes' / alvo).unlink()
            return original(nome, *args, **kwargs)
        with mock.patch.object(retencao.os, 'unlink', functools.partial(unlink, os.unlink)):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 0, erro)
        self.assertNotIn(alvo, erro)
        linha, = [r for r in self.registros() if r['tipo'] == 'rodadas em agentes']
        self.assertEqual(linha['caminhos'], ['agentes/validacao-antiga-r2.contexto.json'])

    def test_alvo_ausente_antes_de_comecar_e_pulado(self):
        for alvo in ('codex/antiga', 'agentes/validacao-antiga-r1.md.log'):
            with self.subTest(alvo=alvo):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.envelhecer()
                original = retencao.reconferir

                def reconferir(estado, unidade, grupo, travadas):
                    resposta = original(estado, unidade, grupo, travadas)
                    caminho = self.estado.joinpath(*unidade['partes'], unidade['nome'])
                    if '/'.join(unidade['partes'] + (unidade['nome'],)) == alvo:
                        shutil.rmtree(caminho) if caminho.is_dir() else caminho.unlink()
                    return resposta
                with mock.patch.object(retencao, 'reconferir', reconferir):
                    codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertEqual(codigo, 0, erro)
                self.assertNotIn(alvo, erro)
                caminhos = [c for r in self.registros() for c in r['caminhos']]
                self.assertNotIn(alvo, caminhos)
                self.assertIn('codex/revisao-codex-antiga', caminhos)
                self.assertIn('agentes/validacao-antiga-r2.contexto.json', caminhos)

    def test_falha_antes_da_primeira_exclusao_mantem_sem_registro(self):
        self.arvore_do_codex()

        def arvore(original, fd, *args):
            if os.readlink(f'/proc/self/fd/{fd}') == str(self.estado / 'codex' / 'antiga'):
                raise PermissionError(13, 'sem permissão')
            return original(fd, *args)
        with mock.patch.object(retencao, 'apagar_arvore', functools.partial(arvore, retencao.apagar_arvore)):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 1, erro)
        self.assertIn('aviso: codex/antiga mantido: [Errno 13] sem permissão', erro)
        self.assertTrue(self.existe('codex/antiga/x/1.txt'))
        self.assertNotIn('codex/antiga', [c for r in self.registros() for c in r['caminhos']])

    def test_falha_depois_da_primeira_exclusao_registra_parcial(self):
        for falha in (PermissionError(13, 'sem permissão'), RuntimeError('inesperado')):
            with self.subTest(falha=type(falha).__name__):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.arvore_do_codex()
                antes = dados(self.estado)
                pasta = str(self.estado / 'codex' / 'antiga')

                def rmdir(original, nome, *args, dir_fd=None, **kwargs):
                    if dir_fd is not None and os.readlink(f'/proc/self/fd/{dir_fd}').startswith(pasta):
                        raise falha
                    return original(nome, *args, dir_fd=dir_fd, **kwargs)
                with mock.patch.object(retencao.os, 'rmdir', functools.partial(rmdir, os.rmdir)):
                    codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertEqual(codigo, 1, erro)
                self.assertIn('erro: codex/antiga não foi apagado por inteiro', erro)
                self.assertTrue(self.existe('codex/antiga'))
                linha, = [r for r in self.registros() if r['tipo'] == 'codex']
                self.assertEqual((linha['caminhos'], linha['resultado']), (['codex/antiga'], 'parcial'))
                self.assertEqual(self.removidos_sem_registro(antes), set())
                # O que restou foi alterado agora: o resto da sessão fica.
                self.assertIn('codex/revisao-codex-antiga mantido na reconferência', erro)

    def test_erro_inesperado_na_reconferencia_seguinte_registra_o_ja_apagado(self):
        self.encerrada('antiga')
        self.envelhecer()
        original = retencao.reconferir

        def reconferir(estado, unidade, grupo, travadas):
            if unidade['nome'] == 'validacao-antiga-r2.contexto.json':
                raise RuntimeError('inesperado')
            return original(estado, unidade, grupo, travadas)
        with mock.patch.object(retencao, 'reconferir', reconferir):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 1, erro)
        self.assertIn('agentes/validacao-antiga-r2.contexto.json mantido na reconferência', erro)
        linha, = [r for r in self.registros() if r['tipo'] == 'rodadas em agentes']
        self.assertEqual(linha['caminhos'], ['agentes/validacao-antiga-r1.md.log'])
        self.assertTrue(self.existe('agentes/validacao-antiga-r2.contexto.json'))

    def sinais_como_antes(self):
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)
        self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, ()), set())

    def so_o_primeiro_grupo(self, antes, erro, nome):
        """Uma linha completa, nada apagado sem linha e o resto das duas sessões intacto."""
        linha, = self.registros()
        self.assertIn(f'erro: limpeza interrompida ({nome}) depois de {linha["sessao"]} ({linha["tipo"]}); '
                      'os grupos seguintes ficam mantidos', erro)
        self.assertEqual(self.removidos_sem_registro(antes), set())
        depois = {item[0] for item in dados(self.estado)}
        sumidos = {item[0] for item in antes if item[0] not in depois}
        self.assertTrue(all(any(c == r or c.startswith(r + '/') for r in linha['caminhos']) for c in sumidos))
        self.assertTrue(self.existe('codex/outra'))
        self.sinais_como_antes()

    def test_sinal_durante_a_gravacao_do_registro_completa_a_linha(self):
        for numero in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sinal=numero.name):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.encerrada('outra')
                self.envelhecer()
                antes = dados(self.estado)

                def escrever(original, fd, dados):
                    os.kill(os.getpid(), numero)
                    return original(fd, dados[:5])
                with self.escrita_no_registro(escrever):
                    codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertEqual(codigo, 1, erro)
                self.so_o_primeiro_grupo(antes, erro, numero.name)

    def test_sinal_entre_dois_grupos_para_antes_do_segundo(self):
        self.encerrada('antiga')
        self.encerrada('outra')
        self.envelhecer()
        antes = dados(self.estado)
        original, restauradas = signal.pthread_sigmask, []

        def mascara(como, sinais):
            resposta = original(como, sinais)
            if como == signal.SIG_SETMASK and not restauradas:
                restauradas.append(como)
                os.kill(os.getpid(), signal.SIGTERM)
            return resposta
        with mock.patch.object(retencao.signal, 'pthread_sigmask', mascara):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 1, erro)
        self.so_o_primeiro_grupo(antes, erro, 'SIGTERM')

    def test_sinal_ignorado_continua_ignorado(self):
        self.encerrada('antiga')
        self.envelhecer()
        anterior = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGHUP, anterior)

        def escrever(original, fd, dados):
            os.kill(os.getpid(), signal.SIGHUP)
            return original(fd, dados)
        with self.escrita_no_registro(escrever):
            codigo, _, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 0, erro)
        self.assertFalse(self.existe('codex/revisao-codex-antiga'))
        self.assertIs(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)

    def test_interrupcao_no_meio_registra_o_que_foi_apagado(self):
        self.arvore_do_codex()
        antes = dados(self.estado)
        chamadas = []

        def unlink(original, nome, *args, **kwargs):
            chamadas.append(nome)
            if len(chamadas) == 2:
                raise KeyboardInterrupt
            return original(nome, *args, **kwargs)
        with mock.patch.object(retencao.os, 'unlink', functools.partial(unlink, os.unlink)):
            codigo, saida, erro = self.aplicar_pelo_main(resposta='apagar')
        self.assertEqual(codigo, 1, erro)
        self.assertIn('erro: limpeza interrompida em antiga (codex); os grupos seguintes ficam mantidos', erro)
        self.assertEqual([(r['caminhos'], r['resultado']) for r in self.registros()], [(['codex/antiga'], 'parcial')])
        self.assertEqual(self.removidos_sem_registro(antes), set())
        self.assertTrue(self.existe('codex/revisao-codex-antiga'))

    def test_pasta_em_sessoes_protege_a_sessao(self):
        pasta = self.estado / 'sessoes/xis'
        casos = {'vazia': pasta.mkdir, 'com registro': lambda: self.gravar('sessoes/xis/xis.json', '{}'),
                 'com registro alheio': lambda: self.gravar('sessoes/xis/outra.json', '{}'),
                 'link': lambda: pasta.symlink_to(self.fora / 'pasta'), 'fifo': lambda: os.mkfifo(pasta),
                 'arquivo': lambda: pasta.write_text('')}
        for caso, criar in casos.items():
            for momento in ('antes da listagem', 'depois da listagem'):
                with self.subTest(caso=caso, momento=momento):
                    shutil.rmtree(self.estado)
                    self.estado.mkdir()
                    self.encerrada('xis')
                    self.encerrada('outra')
                    (self.estado / 'sessoes').mkdir()
                    if momento == 'antes da listagem':
                        criar()
                    self.envelhecer()
                    # Sem o retrato, que esperaria o outro lado do FIFO.
                    guardados = [c for c in self.estado.rglob('*xis*') if 'sessoes' not in c.parts and 'arquivo' not in c.parts]
                    self.assertGreater(len(guardados), 5)
                    self.aplicar(antes=criar if momento == 'depois da listagem' else None)
                    self.assertEqual([c for c in guardados if not os.path.lexists(c)], [])
                    self.assertFalse(self.existe('codex/outra'))
                    self.assertTrue(os.path.lexists(pasta))

    def test_metadados_de_uma_pasta_em_sessoes_protegem_so_ela(self):
        self.encerrada('xis')
        self.encerrada('outra')
        (self.estado / 'sessoes/xis').mkdir(parents=True)
        self.envelhecer()
        real = os.stat

        def falso(caminho, *args, **kwargs):
            if caminho == 'xis' and real(kwargs['dir_fd']).st_ino == real(self.estado / 'sessoes').st_ino:
                raise OSError(5, 'Input/output error', caminho)
            return real(caminho, *args, **kwargs)

        with mock.patch.object(os, 'stat', falso):
            self.aplicar()
        self.assertTrue(self.existe('codex/xis/sessions/a.jsonl'))
        self.assertFalse(self.existe('codex/outra'))

    def test_sessoes_ilegivel_protege_todas(self):
        self.encerrada('xis')
        for criar in (lambda p: p.symlink_to(self.fora), lambda p: p.write_text(''), os.mkfifo):
            alvo = self.estado / 'sessoes'
            criar(alvo)
            self.envelhecer()
            unidades, _ = self.aplicar()
            # A pasta do revisor fica em dúvida, porque o nome inteiro dela também conta como aberto.
            self.assertEqual({u['motivo'] for u in unidades if u['tipo'] != retencao.DUVIDA}, {'aberta'})
            self.assertEqual({u['motivo'] for u in unidades if u['tipo'] == retencao.DUVIDA}, {'sem_prova'})
            self.assertTrue(any('sessoes/' in a for a in self.abrir().avisos))
            alvo.unlink()

    def motivo_do_revisor(self, sessao='antiga'):
        estado = self.abrir()
        unidade, = [u for u in retencao.medir_todas(estado)
                    if u['partes'] == ('codex',) and u['nome'] == f'revisao-codex-{sessao}']
        return unidade

    def test_pasta_do_revisor_sem_prova_do_codex_fica(self):
        provas = {'sem contexto': {},
                  'do executor': self.contexto_codex('antiga', confianca='declarado_pelo_executor'),
                  'dentro do isolamento': self.contexto_codex('antiga', protegido=False),
                  'outro revisor': self.contexto_codex('antiga', revisor_solicitado='agy'),
                  'outra sessão': {'revisoes/validacao-antiga-r1.contexto.json':
                                   self.contexto_codex('outra')['revisoes/validacao-outra-r1.contexto.json']},
                  'resumo errado': self.contexto_codex('antiga', sha256='0' * 64)}
        for nome, documentos in provas.items():
            with self.subTest(prova=nome):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga', arquivo=False)
                self.arquivar('antiga', codex=False, documentos=documentos)
                self.envelhecer()
                unidade = self.motivo_do_revisor()
                self.assertEqual((unidade['motivo'], unidade['sessao'], unidade['tipo']),
                                 ('sem_prova', 'revisao-codex-antiga', 'codex'))
                self.aplicar()
                self.assertTrue(self.existe('codex/revisao-codex-antiga/b.jsonl'))
                self.assertFalse(self.existe('codex/antiga'))
                self.assertNotIn('codex/revisao-codex-antiga',
                                 [c for r in self.registros() for c in r['caminhos']])

    def test_pasta_do_revisor_com_prova_do_codex_apaga(self):
        self.encerrada('antiga')
        self.envelhecer()
        unidade = self.motivo_do_revisor()
        self.assertEqual((unidade['motivo'], unidade['sessao'], unidade['tipo']),
                         ('elegivel', 'antiga', 'codex do revisor'))
        self.aplicar()
        self.assertFalse(self.existe('codex/revisao-codex-antiga'))
        self.assertIn('codex/revisao-codex-antiga', [c for r in self.registros() for c in r['caminhos']])

    def test_pasta_do_revisor_com_rastro_do_nome_inteiro_fica(self):
        nome = 'revisao-codex-antiga'
        rastros = {'consumo': lambda: self.consumir(nome, 40),
                   'estado': lambda: self.gravar(f'agentes/{nome}.json'),
                   'pasta da sessão': lambda: (self.estado / 'sessoes' / nome).mkdir(parents=True),
                   'arquivo': lambda: self.arquivar(nome, codex=False),
                   'arquivo pendente': lambda: self.arquivar(nome, codex=False, pendencias=['revisão']),
                   'arquivo de outra versão': lambda: self.arquivar(nome, codex=False, versao=2),
                   'rodada em agentes': lambda: self.gravar(f'agentes/validacao-{nome}-r1.md'),
                   'rodada em revisoes': lambda: self.gravar(f'revisoes/validacao-{nome}-r2.contexto.json'),
                   'registro do fim': lambda: self.gravar(f'agentes/fim-{nome}.log'),
                   'início': lambda: self.gravar(f'revisoes/inicios/{nome}/a.json'),
                   'provedor': lambda: self.gravar(f'provedores/agy-conta/{nome}/e.json')}
        for rastro, criar in rastros.items():
            with self.subTest(rastro=rastro):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                criar()
                self.envelhecer()
                unidade = self.motivo_do_revisor()
                self.assertEqual((unidade['motivo'], unidade['tipo']), ('sem_prova', retencao.DUVIDA))
                self.aplicar()
                self.assertTrue(self.existe('codex/revisao-codex-antiga/b.jsonl'))
                self.assertFalse(self.existe('codex/antiga'))

    def test_pasta_do_revisor_com_linha_do_consumo_sem_fim_fica_em_duvida(self):
        self.encerrada('antiga')
        with open(self.estado / 'consumo-tarefas.jsonl', 'a') as arquivo:
            arquivo.write(json.dumps(dict(sessao='revisao-codex-antiga')) + '\n')
        self.envelhecer()
        unidade = self.motivo_do_revisor()
        self.assertEqual((unidade['motivo'], unidade['tipo']), ('sem_prova', retencao.DUVIDA))

    def test_pasta_do_revisor_com_o_nome_so_num_registro_fica_em_duvida(self):
        nome = 'revisao-codex-antiga'
        evento = json.dumps(dict(data=iso(self.agora), sessao=nome, projeto='p', agente='claude', estado='ativo'))
        registros = {
            'eventos-agentes.jsonl': lambda: self.gravar('eventos-agentes.jsonl', evento + '\n'),
            'linha inválida': lambda: self.gravar('eventos-agentes.jsonl', '{"sessao": "' + nome + '"\n'),
            'linha ilegível': lambda: (self.estado / 'eventos-agentes.jsonl').write_bytes(
                b'\xff\xfe' + nome.encode() + b'\n'),
            'nome escapado': lambda: self.gravar('eventos-agentes.jsonl',
                                                 json.dumps(dict(sessao=nome)).replace('r', '\\u0072', 1) + '\n'),
            'nome no meio de outro campo': lambda: self.gravar('eventos-agentes.jsonl',
                                                               json.dumps(dict(nota=f'agentes/{nome}.json')) + '\n'),
            'nome depois do prefixo repetido': lambda: self.gravar(
                'eventos-agentes.jsonl', json.dumps(dict(sessao='revisao-codex-' + nome)) + '\n'),
            'validar.jsonl': lambda: self.gravar('validar.jsonl', json.dumps(dict(rotulo=nome)) + '\n'),
            'revisoes/validar.jsonl': lambda: self.gravar('revisoes/validar.jsonl', json.dumps(dict(rotulo=nome)) + '\n'),
            'delegacoes.jsonl': lambda: self.gravar('delegacoes.jsonl', json.dumps(dict(sessao=nome)) + '\n'),
            'outro registro da raiz': lambda: self.gravar('novo.jsonl', json.dumps(dict(sessao=nome)) + '\n'),
            'sessão no limpezas.jsonl': lambda: self.gravar('limpezas.jsonl', json.dumps(dict(
                sessao=nome, tipo='codex', caminhos=[f'codex/{nome}/velho'], resultado='apagado')) + '\n'),
            'registro que é link': lambda: os.symlink('/dev/null', self.estado / 'eventos-agentes.jsonl'),
            'registro com outra ligação': lambda: os.link(self.gravar('validar.jsonl', '{}\n'),
                                                          self.estado / 'validar-copia'),
            'registro acima do limite': lambda: os.truncate(self.gravar('delegacoes.jsonl', '{}\n'),
                                                            retencao.LIMITE + 1),
        }
        for registro, criar in registros.items():
            with self.subTest(registro=registro):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                criar()
                self.envelhecer()
                unidade = self.motivo_do_revisor()
                self.assertEqual((unidade['motivo'], unidade['tipo']), ('sem_prova', retencao.DUVIDA))
                self.aplicar()
                self.assertTrue(self.existe('codex/revisao-codex-antiga/b.jsonl'))

    def test_nome_em_outro_campo_do_consumo_mantem_a_pasta_do_revisor(self):
        nome = 'revisao-codex-antiga'
        for nota in (nome, f'agentes/{nome}.json', nome.replace('r', '\\u0072', 1)):
            with self.subTest(nota=nota):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                caminho = self.estado / 'consumo-tarefas.jsonl'
                registro = json.loads(caminho.read_text())
                registro['nota'] = nome
                linha = json.dumps(registro).replace(nome, nota)
                self.assertIn(nome, json.loads(linha)['nota'])
                caminho.write_text(linha + '\n')
                self.envelhecer()
                unidade = self.motivo_do_revisor()
                self.assertEqual((unidade['motivo'], unidade['tipo']), ('sem_prova', retencao.DUVIDA))
                self.aplicar()
                self.assertTrue(self.existe(f'codex/{nome}/b.jsonl'))
                self.assertFalse(self.existe('codex/antiga'))
                self.assertNotIn(f'codex/{nome}', [c for r in self.registros() for c in r['caminhos']])

    def test_consumo_ilegivel_mantem_a_pasta_do_revisor_em_duvida(self):
        nome = 'revisao-codex-antiga'
        for caso in ('link', 'outra ligação física', 'acima do limite'):
            with self.subTest(consumo=caso):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                self.envelhecer()
                self.assertEqual(self.motivo_do_revisor()['motivo'], 'elegivel')
                caminho = self.estado / 'consumo-tarefas.jsonl'
                if caso == 'link':
                    caminho.unlink()
                    caminho.symlink_to('/dev/null')
                elif caso == 'outra ligação física':
                    os.link(caminho, self.estado / 'consumo-copia')
                else:
                    os.truncate(caminho, retencao.LIMITE + 1)
                unidade = self.motivo_do_revisor()
                self.assertEqual((unidade['motivo'], unidade['tipo']), ('sem_prova', retencao.DUVIDA))
                codigo, saida, erro = self.aplicar_pelo_main(resposta='apagar')
                self.assertEqual(codigo, 1, saida + erro)
                self.assertIn('nada foi apagado: consumo-tarefas.jsonl', erro)
                self.assertTrue(self.existe(f'codex/{nome}/b.jsonl'))
                self.assertFalse(self.registros())

    def test_registros_sem_o_nome_inteiro_mantem_a_pasta_do_revisor_elegivel(self):
        self.encerrada('antiga')
        self.encerrada('outra')
        self.gravar('eventos-agentes.jsonl', ''.join(
            json.dumps(dict(data=iso(self.agora), sessao=s, projeto='p', agente='claude', estado='encerrado')) + '\n'
            for s in ('antiga', 'outra')))
        self.gravar('validar.jsonl', json.dumps(dict(rotulo='antiga', revisor='codex')) + '\n')
        self.gravar('revisoes/validar.jsonl', json.dumps(dict(rotulo='antiga', revisor='codex')) + '\n')
        self.gravar('delegacoes.jsonl', json.dumps(dict(sessao='antiga', papel='leitor')) + '\n')
        self.gravar('limpezas.jsonl', json.dumps(dict(
            sessao='antiga', tipo='codex do revisor', caminhos=['codex/revisao-codex-antiga/velho'],
            resultado='parcial')) + '\n')
        self.envelhecer()
        lidos = []
        ler = retencao.ler
        with mock.patch.object(retencao, 'ler', lambda fd, nome: lidos.append((retencao.real(fd), nome)) or ler(fd, nome)):
            estado = self.abrir()
            unidades = [u for u in retencao.medir_todas(estado) if u['partes'] == ('codex',)]
        registros = [l for l in lidos if l[1].endswith('.jsonl')]
        self.assertEqual(len(registros), len(set(registros)))
        self.assertEqual(len(registros), 6)
        revisores = {u['nome']: (u['motivo'], u['sessao'], u['tipo'])
                     for u in unidades if u['nome'].startswith('revisao-codex-')}
        self.assertEqual(revisores, {'revisao-codex-antiga': ('elegivel', 'antiga', 'codex do revisor'),
                                     'revisao-codex-outra': ('elegivel', 'outra', 'codex do revisor')})
        self.aplicar()
        self.assertFalse(self.existe('codex/revisao-codex-antiga'))
        self.assertFalse(self.existe('codex/revisao-codex-outra'))

    def test_ponto_de_montagem_recusado(self):
        self.encerrada('antiga')
        pasta = str(self.estado / 'codex')
        self.assertTrue(retencao.cruza_montagem(pasta + '/antiga', [pasta + '/antiga']))
        self.assertTrue(retencao.cruza_montagem(pasta + '/antiga', [pasta + '/antiga/sessions']))
        self.assertFalse(retencao.cruza_montagem(pasta + '/antiga', [pasta + '/antiga-2', '/']))
        fd = os.open(pasta, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with self.assertRaises(retencao.Recusa):
                retencao.medir(fd, pasta, 'antiga', True, [pasta + '/antiga/sessions'])
            self.assertGreater(retencao.medir(fd, pasta, 'antiga', True, ['/'])[0], -1)
        finally:
            os.close(fd)

    def test_provedor_agy_e_trava(self):
        self.encerrada('antiga')
        self.gravar('provedores/agy-conta/antiga/e.json')
        self.gravar('provedores/agy-outra/antiga/e.json')
        self.envelhecer()
        self.aplicar(provedores=('claude', 'agy-conta'))
        self.assertFalse(self.existe('provedores/agy-conta/antiga'))
        self.assertTrue(self.existe('provedores/agy-outra/antiga'))
        self.assertTrue((self.estado / 'provedores/.travas/agy-conta/antiga').is_file())


class Aprovadas(Base):
    def setUp(self):
        super().setUp()
        self.config = self.tmp / 'config/jangada'
        self.config.mkdir(parents=True)
        self.lista = self.config / 'limpeza-aprovada.txt'

    def aprovar(self, texto='antiga\n'):
        self.lista.write_text(texto)
        self.lista.chmod(0o600)

    def main(self, resposta='apagar', antes=None, opcoes=('--aprovadas',)):
        class Entrada(io.StringIO):
            def readline(entrada, *args):
                if antes:
                    antes()
                return super().readline(*args)
        saida, erro = io.StringIO(), io.StringIO()
        with (mock.patch.object(retencao, 'isolado', return_value=False),
              mock.patch.object(retencao.os, 'isatty', return_value=True),
              mock.patch.object(sys, 'stdin', Entrada(resposta + '\n')),
              mock.patch.dict(os.environ, {'JANGADA_CONFIG': str(self.config), 'JANGADA_SIMULAR': '0'}),
              contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro)):
            codigo = retencao.main([str(self.estado), 'claude', '--aplicar', *opcoes, '--',
                                    'sh', '-c', FALSO_TMUX, str(self.vivas)])
        return codigo, saida.getvalue(), erro.getvalue()

    def test_aprovada_lista_apaga_e_registra(self):
        self.dados('antiga')
        self.envelhecer()
        self.aprovar('# nomes exatos\n\nantiga\nantiga\n')
        antes = retrato(self.tmp)
        p = self.comando('--limpar-antigos', '--aprovadas')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(retrato(self.tmp), antes)
        grupo = p.stdout.split('Aprovadas pelo dono, sem prova de encerramento:')[1].split('Mantidos')[0]
        self.assertIn('codex/antiga', grupo)
        self.assertIn('Total: 6 itens de 1 sessão', grupo)
        self.assertNotIn('codex/revisao-codex-antiga', grupo)
        codigo, saida, erro = self.main()
        self.assertEqual(codigo, 0, saida + erro)
        self.assertFalse(self.existe('codex/antiga'))
        self.assertTrue(self.existe('codex/revisao-codex-antiga'))
        self.assertTrue(self.registros())
        for r in self.registros():
            self.assertEqual(r['base'], 'aprovacao_do_dono')
            self.assertIsNone(r['encerrada'])
        self.assertEqual(self.lista.read_text(), '# nomes exatos\n\nantiga\nantiga\n')

    def test_ajuda_e_uso_apresentam_aprovadas(self):
        p = self.comando('--ajuda')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('[--dias N] [--aprovadas] [--aplicar]', p.stdout)
        self.assertIn('$JANGADA_CONFIG/limpeza-aprovada.txt', p.stdout)
        self.assertIn('Sessões terminadas em "concluido" ou "aguardando"', p.stdout)
        p = self.comando('--limpar-antigos', '--invalida')
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn('[--dias N] [--aprovadas] [--aplicar]', p.stderr)

    def test_mistura_prova_e_aprovacao_sem_mudar_registro_legado(self):
        self.encerrada('com-prova')
        self.dados('antiga')
        self.envelhecer()
        self.aprovar()
        codigo, saida, erro = self.main()
        self.assertEqual(codigo, 0, saida + erro)
        self.assertIn('com prova de encerramento:', saida)
        self.assertIn('Aprovadas pelo dono, sem prova de encerramento:', saida)
        self.assertFalse(self.existe('codex/com-prova'))
        self.assertFalse(self.existe('codex/revisao-codex-com-prova'))
        self.assertFalse(self.existe('codex/antiga'))
        linhas = self.registros()
        self.assertEqual({r['sessao'] for r in linhas}, {'com-prova', 'antiga'})
        for linha in linhas:
            if linha['sessao'] == 'com-prova':
                self.assertNotIn('base', linha)
                self.assertIsNotNone(retencao.data(linha['encerrada']))
            else:
                self.assertEqual(linha['base'], 'aprovacao_do_dono')
                self.assertIsNone(linha['encerrada'])

    def test_prova_aparece_apos_listagem_e_muda_a_base(self):
        self.dados('antiga')
        self.envelhecer()
        self.aprovar()
        antes = dados(self.estado)
        def provar():
            self.arquivar('antiga', codex=False)
            self.consumir('antiga', 40)
        codigo, _, erro = self.main(antes=provar)
        self.assertEqual(codigo, 0, erro)
        self.assertIn('aprovação ou prova mudou', erro)
        self.assertFalse(self.registros())
        depois = [item for item in dados(self.estado)
                  if not item[0].startswith('revisoes/arquivo') and item[0] != 'consumo-tarefas.jsonl']
        self.assertEqual(depois, antes)

    def test_sem_opcao_ou_fora_da_lista_fica(self):
        self.dados('antiga')
        self.envelhecer()
        self.aprovar('outra\n')
        antes = dados(self.estado)
        codigo, _, erro = self.main()
        self.assertEqual(codigo, 0, erro)
        self.assertIn('outra: nenhum dado corresponde ao nome exato', erro)
        self.aprovar()
        codigo, _, erro = self.main(opcoes=())
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(dados(self.estado), antes)
        self.assertFalse(self.registros())

    def test_nome_exato_sem_prefixo(self):
        self.dados('antiga')
        self.dados('antiga-2')
        self.envelhecer()
        self.aprovar()
        codigo, _, erro = self.main()
        self.assertEqual(codigo, 0, erro)
        self.assertFalse(self.existe('codex/antiga'))
        self.assertTrue(self.existe('codex/antiga-2'))
        self.assertEqual({r['sessao'] for r in self.registros()}, {'antiga'})

    def test_travas_retem_com_aviso(self):
        casos = {
            'tmux': (lambda: self.vivas.write_text('antiga\n'), 'sessão viva ou aberta'),
            'aberto': (lambda: self.gravar('agentes/antiga.json', '{"estado":"ativo"}'), 'sessão viva ou aberta'),
            'aguardando': (lambda: self.gravar('agentes/antiga.json', '{"estado":"aguardando"}'), 'sessão viva ou aberta'),
            'restauravel': (lambda: self.gravar('agentes/antiga.json', '{"estado":"interrompido"}'), 'sessão viva ou aberta'),
            'revisao': (lambda: self.gravar('revisoes/antiga.json', '{}'), 'sessão viva ou aberta'),
            'recente': (lambda: self.gravar('provedores/claude/antiga/novo'), 'modificado há menos de 30 dias'),
            'fora do catalogo recente': (lambda: self.gravar('provedores/agy-velha/antiga/novo'), 'modificado há menos de 30 dias'),
            'consumo': (lambda: self.gravar('consumo-tarefas.jsonl', '{\n'), 'consumo-tarefas.jsonl'),
            'registro': (lambda: self.gravar('limpezas.jsonl', '{\n'), 'limpezas.jsonl danificado'),
            'arquivo': (lambda: self.gravar('revisoes/arquivo/' + '0' * 64 + '.json', '{}'), 'ilegível ou adulterado'),
            'registro ilegivel': (lambda: (self.estado / 'eventos-agentes.jsonl').symlink_to(self.fora / 'alvo.txt'), 'ilegível'),
        }
        casos['incerta'] = (lambda: (self.estado / 'agentes/fim-antiga.log').unlink()
                           or (self.estado / 'agentes/fim-antiga.log').symlink_to(self.fora / 'alvo.txt'),
                           'não pôde ser medido')
        for caso, (preparar, motivo) in casos.items():
            with self.subTest(caso=caso):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.vivas.write_text('')
                self.dados('antiga')
                self.envelhecer()
                self.aprovar()
                preparar()
                antes = dados(self.estado)
                codigo, _, erro = self.main()
                self.assertIn(motivo, erro)
                self.assertIn('aviso: aprovada antiga:', erro)
                self.assertEqual(dados(self.estado), antes)
                if caso != 'registro':
                    self.assertFalse(self.registros())

    def test_revisor_atribuido_ou_em_duvida(self):
        self.dados('antiga')
        self.arquivar('antiga')
        self.envelhecer()
        self.aprovar()
        codigo, _, erro = self.main()
        self.assertEqual(codigo, 0, erro)
        self.assertFalse(self.existe('codex/revisao-codex-antiga'))
        self.assertIn('codex do revisor', {r['tipo'] for r in self.registros()})
        shutil.rmtree(self.estado)
        self.estado.mkdir()
        self.dados('antiga')
        self.arquivar('antiga')
        self.gravar('agentes/fim-revisao-codex-antiga.log')
        self.envelhecer()
        self.aprovar('antiga\nrevisao-codex-antiga\n')
        codigo, _, erro = self.main()
        self.assertEqual(codigo, 0, erro)
        self.assertIn(retencao.DUVIDA, erro)
        self.assertTrue(self.existe('codex/revisao-codex-antiga'))

    def test_nome_inteiro_do_revisor_nao_aprova_o_dono(self):
        self.dados('antiga')
        self.envelhecer()
        self.aprovar('revisao-codex-antiga\n')
        codigo, _, erro = self.main()
        self.assertEqual(codigo, 0, erro)
        self.assertFalse(self.existe('codex/revisao-codex-antiga'))
        self.assertTrue(self.existe('codex/antiga'))

    def test_lista_insegura_recusa_tudo(self):
        self.encerrada('com-prova')
        self.dados('antiga')
        self.envelhecer()
        casos = ('ausente', 'link', 'pasta', 'fifo', 'ligacao', 'grupo', 'outros', 'grande', 'dono', 'ilegivel')
        for caso in casos:
            with self.subTest(caso=caso):
                if self.lista.is_dir():
                    self.lista.rmdir()
                elif os.path.lexists(self.lista):
                    self.lista.unlink()
                self.aprovar()
                if caso == 'ausente':
                    self.lista.unlink()
                elif caso in ('link', 'pasta', 'fifo'):
                    self.lista.unlink()
                    if caso == 'link':
                        self.lista.symlink_to(self.fora / 'alvo.txt')
                    elif caso == 'pasta':
                        self.lista.mkdir()
                    else:
                        os.mkfifo(self.lista)
                elif caso == 'ligacao':
                    os.link(self.lista, self.config / 'ligacao')
                elif caso == 'grupo':
                    self.lista.chmod(0o620)
                elif caso == 'outros':
                    self.lista.chmod(0o602)
                elif caso == 'grande':
                    os.truncate(self.lista, 1024 * 1024 + 1)
                antes = retrato(self.estado)
                with contextlib.ExitStack() as pilha:
                    if caso == 'dono':
                        pilha.enter_context(mock.patch.object(retencao.os, 'getuid', return_value=os.getuid() + 1))
                    if caso == 'ilegivel':
                        original = os.open
                        def abrir(nome, *args, **kwargs):
                            if nome == 'limpeza-aprovada.txt':
                                raise PermissionError('sem leitura')
                            return original(nome, *args, **kwargs)
                        pilha.enter_context(mock.patch.object(retencao.os, 'open', abrir))
                    codigo, _, erro = self.main()
                self.assertEqual(codigo, 1, erro)
                self.assertIn('limpeza-aprovada.txt', erro)
                self.assertEqual(retrato(self.estado), antes)

    def test_linha_invalida_recusa_lista_inteira(self):
        self.encerrada('com-prova')
        self.dados('antiga')
        self.envelhecer()
        for linha in ('../antiga', '.', '..', 'antiga*', ' antiga', 'antiga ', 'a/b', 'a#b', 'á', 'a\r', '\x00'):
            with self.subTest(linha=repr(linha)):
                self.aprovar('antiga\n' + linha + '\n')
                antes = retrato(self.estado)
                codigo, _, erro = self.main()
                self.assertEqual(codigo, 1, erro)
                self.assertIn('linha 2 inválida', erro)
                self.assertEqual(retrato(self.estado), antes)

    def test_retira_nome_antes_da_exclusao(self):
        self.dados('antiga')
        self.envelhecer()
        self.aprovar()
        antes = dados(self.estado)
        codigo, _, erro = self.main(antes=lambda: self.aprovar('# retirada\n'))
        self.assertEqual(codigo, 0, erro)
        self.assertIn('mantido na reconferência', erro)
        self.assertEqual(dados(self.estado), antes)
        self.assertFalse(self.registros())

    def test_reconfere_lista_e_travas_antes_de_cada_unidade(self):
        for mudar, motivo in ((lambda: self.aprovar(''), 'sem prova'),
                              (lambda: self.lista.chmod(0o666), 'limpeza-aprovada.txt'),
                              (lambda: self.gravar('provedores/claude/antiga/novo'), 'sem prova'),
                              (lambda: self.vivas.write_text('antiga\n'), 'sessão viva ou aberta')):
            with self.subTest(motivo=motivo):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.vivas.write_text('')
                self.gravar('agentes/validacao-antiga-r1.md')
                self.gravar('agentes/validacao-antiga-r2.md')
                self.envelhecer()
                self.aprovar()
                original = retencao.apagar
                def apagar(*args):
                    original(*args)
                    mudar()
                with mock.patch.object(retencao, 'apagar', apagar):
                    _, _, erro = self.main()
                self.assertFalse(self.existe('agentes/validacao-antiga-r1.md'))
                self.assertTrue(self.existe('agentes/validacao-antiga-r2.md'))
                self.assertIn(motivo, erro)
                self.assertEqual(self.registros()[0]['caminhos'], ['agentes/validacao-antiga-r1.md'])

    def test_confirmacao_e_recusas_continuam(self):
        self.dados('antiga')
        self.envelhecer()
        self.aprovar()
        antes = dados(self.estado)
        codigo, saida, erro = self.main(resposta='nao')
        self.assertEqual(codigo, 0, erro)
        self.assertIn('digite apagar', saida)
        for env, motivo in (({'JANGADA_ISOLADO': '1'}, 'AUTORIZACAO_RECUSADA'), ({}, 'exige terminal')):
            p = self.comando('--limpar-antigos', '--aprovadas', '--aplicar', **env)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(motivo, p.stderr)
        self.assertEqual(dados(self.estado), antes)

    def test_aprovadas_so_com_limpar_antigos(self):
        for args in (('--aprovadas',), ('--lista', '--aprovadas')):
            p = self.comando(*args)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn('--aprovadas exige --limpar-antigos', p.stderr)

    def test_sem_opcao_igual_a_base_a760a49(self):
        base = self.tmp / 'base'
        base.mkdir()
        for nome in ('bin/jangada-agentes', 'bin/jangada-config', 'nucleo/retencao.py'):
            alvo = base / nome
            alvo.parent.mkdir(exist_ok=True)
            alvo.write_bytes(subprocess.check_output(['git', '-C', str(RAIZ), 'show', f'a760a49:{nome}']))
        shutil.copyfile(RAIZ / 'nucleo/sessoes.py', base / 'nucleo/sessoes.py')
        self.encerrada('com-prova')
        self.dados('antiga')
        self.envelhecer()
        for presente in (False, True):
            if presente:
                self.aprovar()
            for args in (('--limpar-antigos',), ('--limpar-antigos', '--aplicar')):
                with self.subTest(lista=presente, argumentos=args):
                    atual = self.comando(*args)
                    anterior = subprocess.run(['bash', str(base / 'bin/jangada-agentes'), *args],
                                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                              env=dict(self.env, JANGADA_CORE_PATH=str(base)), timeout=60)
                    self.assertEqual((atual.returncode, atual.stdout, atual.stderr),
                                     (anterior.returncode, anterior.stdout, anterior.stderr))


class IgualABase(Base):
    """Sem a opção nova, --limpar-orfaos e --lista saem como na base 77038af."""

    def fabricar(self):
        futuro = '2099-01-01T00:00:00-03:00'
        self.gravar('agentes/viva.json', json.dumps(dict(estado='ativo', dir=str(self.tmp / 'wt'),
                                                         atualizado=futuro, ramo='agente/viva', tarefa='uma')))
        self.gravar('agentes/feita.json', json.dumps(dict(estado='concluido', dir=str(self.tmp / 'wt2'),
                                                          atualizado=futuro, ramo='agente/feita', tarefa='duas')))
        self.gravar('agentes/orfa.json', json.dumps(dict(estado='concluido', dir=str(self.tmp / 'wt3'),
                                                         atualizado='2020-01-01T00:00:00-03:00')))
        self.gravar('agentes/revisao-viva-r1.json', '{}')
        self.gravar('agentes/validacao-viva-r1.contexto.json', '{}')
        self.encerrada('antiga')
        self.vivas.write_text('viva\n')
        self.envelhecer()

    def saida(self):
        partes = []
        for argumento in ('--lista', '--limpar-orfaos', '--lista'):
            p = self.comando(argumento)
            partes.append(f'== {argumento} {p.returncode}\n{p.stdout}{p.stderr}')
        partes.append('== agentes\n' + ''.join(f'{n}\n' for n in sorted(os.listdir(self.estado / 'agentes'))))
        return ''.join(partes).replace(str(self.tmp), '${TMP}')

    def test_limpar_orfaos_e_lista_iguais_a_base(self):
        self.fabricar()
        self.assertEqual(self.saida(), BASE.read_text())



class Encerradas(Base):
    """encerradas/SESSAO.DATA-HORA-PID, com o que o agente deixou dentro."""
    PASTA = 'encerradas/antiga.20260101-100000-1'

    def setUp(self):
        super().setUp()
        self.gravar(self.PASTA + '/antiga.json', '{}')
        self.gravar(self.PASTA + '/implementacoes/x/a.txt')
        self.addCleanup(self.liberar)

    def liberar(self):
        for raiz, pastas, _ in os.walk(self.estado):
            for nome in pastas:
                caminho = os.path.join(raiz, nome)
                if not os.path.islink(caminho):
                    os.chmod(caminho, 0o700)

    def test_segue_as_provas_e_o_prazo(self):
        self.envelhecer()
        self.aplicar()
        self.assertTrue(self.existe(self.PASTA), 'sem prova')
        self.encerrada('antiga', dias=20)
        self.envelhecer()
        self.aplicar()
        self.assertTrue(self.existe(self.PASTA), 'antes do prazo')
        self.aplicar(dias=10)
        self.assertFalse(self.existe(self.PASTA))
        self.assertIn(self.PASTA, json.dumps(self.registros()))

    def test_todas_as_do_mesmo_nome_e_nenhuma_de_outro(self):
        self.gravar('encerradas/antiga.20260102-100000-2/antiga.json', '{}')
        for nome in ('antiga-b.20260101-100000-1', 'antiga.x.20260101-100000-1', 'antiga', 'antiga.20260101-100000'):
            self.gravar(f'encerradas/{nome}/x.json', '{}')
        self.encerrada('antiga')
        self.envelhecer()
        self.aplicar()
        self.assertEqual(sorted(os.listdir(self.estado / 'encerradas')),
                         ['antiga', 'antiga-b.20260101-100000-1', 'antiga.20260101-100000', 'antiga.x.20260101-100000-1'])

    def test_subpasta_fechada_link_e_fifo_nao_travam_nem_saem_do_escopo(self):
        pasta = self.estado / self.PASTA
        (pasta / 'link').symlink_to(self.fora / 'pasta')
        (pasta / 'arquivo').symlink_to(self.fora / 'alvo.txt')
        os.mkfifo(pasta / 'fifo')
        modos = (0o000, 0o100, 0o300, 0o400, 0o500)
        for i in range(len(modos)):
            funda = pasta / f'fechada{i}/dentro'
            funda.mkdir(parents=True)
            (funda / 'a').write_text('x')
            (funda / 'sai').symlink_to(self.fora / 'pasta')
        self.encerrada('antiga')
        self.envelhecer()
        for i, modo in enumerate(modos):
            os.chmod(pasta / f'fechada{i}/dentro', modo)
            os.chmod(pasta / f'fechada{i}', modo)
        fora = retrato(self.fora)
        unidades = retencao.medir_todas(self.abrir())
        self.assertEqual([u.get('motivo') for u in unidades if u['partes'] == ('encerradas',)], ['elegivel'])
        self.assertEqual(stat.S_IMODE(os.lstat(pasta / 'fechada0').st_mode), 0, 'a listagem não muda permissão')
        _, erro = self.aplicar()
        self.assertEqual(erro, '')
        self.assertFalse(self.existe(self.PASTA))
        self.assertEqual(retrato(self.fora), fora)

    def fechada_com_recente(self, *caminho, modo=0o000):
        """Subpastas uma dentro da outra, fechadas, com um arquivo de agora na mais funda."""
        pasta = self.estado / self.PASTA
        funda = pasta.joinpath(*caminho)
        funda.mkdir(parents=True)
        (funda / 'a').write_bytes(b'x' * 200000)
        self.envelhecer()
        agora = time.time()
        os.utime(funda / 'a', (agora, agora))
        while funda != pasta:
            os.chmod(funda, modo)
            funda = funda.parent
        return pasta

    @unittest.skipIf(os.geteuid() == 0, 'root lê pasta fechada')
    def test_arquivo_recente_em_subpasta_fechada_mantem_a_sessao(self):
        self.encerrada('antiga')
        for i, (caminho, modo) in enumerate(((('f',), 0), (('f',), 0o100), (('f', 'g'), 0), (('f', 'g', 'h'), 0o300))):
            with self.subTest(caminho=caminho, modo=modo):
                pasta = self.fechada_com_recente(f'n{i}', *caminho, modo=modo)
                unidade = [u for u in retencao.medir_todas(self.abrir()) if u['partes'] == ('encerradas',)][0]
                self.assertEqual((unidade['motivo'], unidade['parcial']), ('elegivel', True))
                self.assertEqual(stat.S_IMODE(os.lstat(pasta / f'n{i}').st_mode), modo, 'a listagem não abre')
                antes = [item[0] for item in dados(self.estado)]
                _, erro = self.aplicar()
                self.assertIn(f'{self.PASTA} mantido na reconferência: alterada depois do encerramento', erro)
                self.assertTrue(self.existe('codex/antiga'), 'os outros dados da sessão também ficam')
                self.assertTrue((pasta.joinpath(f'n{i}', *caminho) / 'a').exists())
                self.assertLessEqual(set(antes), {item[0] for item in dados(self.estado)})
                self.assertEqual(self.registros(), [])
                # Aberta, a listagem seguinte já a vê inteira.
                unidade = [u for u in retencao.medir_todas(self.abrir()) if u['partes'] == ('encerradas',)][0]
                self.assertEqual((unidade['motivo'], unidade['parcial']), ('alterada', False))
                shutil.rmtree(pasta / f'n{i}')

    @unittest.skipIf(os.geteuid() == 0, 'root lê pasta fechada')
    def test_subpasta_que_nao_abre_fica_com_motivo(self):
        self.encerrada('antiga')
        self.fechada_com_recente('f')
        with mock.patch.object(retencao, 'abrir_liberada', side_effect=PermissionError('não')):
            _, erro = self.aplicar()
        self.assertTrue(self.existe(self.PASTA))
        self.assertTrue(self.existe('codex/antiga'))
        self.assertIn('subpasta sem permissão que não pôde ser aberta e medida', erro)

    @unittest.skipIf(os.geteuid() == 0, 'root lê pasta fechada')
    def test_tamanho_parcial_e_dito_e_o_registro_traz_o_inteiro(self):
        self.encerrada('antiga')
        pasta = self.fechada_com_recente('f', 'g')
        for item in ('f', 'f/g'):
            os.chmod(pasta / item, 0o700)
        self.envelhecer()
        inteiro = blocos(pasta)
        for item in ('f/g', 'f'):
            os.chmod(pasta / item, 0)
        p = self.comando('--limpar-antigos')
        self.assertEqual(p.returncode, 0, p.stderr)
        linha = next(l for l in p.stdout.splitlines() if 'registros da sessão' in l)
        self.assertTrue(linha.endswith('(parcial)'), linha)
        self.assertRegex(p.stdout, r'Total: [^\n]*, pelo menos ')
        self.assertIn('\n(parcial): há subpasta sem permissão', p.stdout)
        self.assertEqual(self.aplicar()[1], '')
        registro = next(r for r in self.registros() if r['caminhos'] == [self.PASTA])
        self.assertEqual(registro['bytes'], inteiro)
        self.dados('sem-prova')
        self.assertNotIn('parcial', self.comando('--limpar-antigos').stdout)

    @unittest.skipIf(os.geteuid() == 0, 'root lê pasta fechada')
    def test_aprovada_com_arquivo_recente_em_subpasta_fechada_fica(self):
        self.fechada_com_recente('f', 'g')
        config = self.tmp / 'config/jangada'
        config.mkdir(parents=True)
        (config / 'limpeza-aprovada.txt').write_text('antiga\n')
        estado = retencao.Estado(str(self.estado), ['claude'], 30, ['sh', '-c', FALSO_TMUX, str(self.vivas)], str(config))
        self.addCleanup(estado.fechar)
        saida = io.StringIO()
        grupos = retencao.listar(estado, retencao.medir_todas(estado), saida)
        self.assertEqual([g['base'] for g in grupos], ['aprovacao_do_dono'])
        self.assertRegex(saida.getvalue(), self.PASTA + r' .*\(parcial\)')
        registro, erro = retencao.abrir_registro(estado), io.StringIO()
        self.addCleanup(os.close, registro)
        self.assertEqual(retencao.aplicar(estado, grupos, registro, erro), (0, 0))
        self.assertIn('dado modificado há menos de 30 dias', erro.getvalue())
        self.assertTrue(self.existe(self.PASTA))

    def test_link_no_lugar_da_pasta_fica(self):
        shutil.rmtree(self.estado / self.PASTA)
        (self.estado / self.PASTA).symlink_to(self.fora / 'pasta')
        self.encerrada('antiga')
        self.envelhecer()
        fora = retrato(self.fora)
        self.aplicar()
        self.assertTrue(self.existe(self.PASTA))
        self.assertEqual(retrato(self.fora), fora)

    def test_reaberta_com_o_mesmo_nome_mantem_a_anterior(self):
        self.encerrada('antiga')
        self.gravar('sessoes/antiga/antiga.json', '{"sessao": "antiga"}')
        self.envelhecer()
        self.aplicar()
        self.assertTrue(self.existe(self.PASTA))
        self.assertTrue(self.existe('sessoes/antiga/antiga.json'))

    def test_pasta_encerrada_e_rastro_do_revisor(self):
        """Sessão que se chama como a pasta do revisor de outra: o dono fica em dúvida."""
        self.encerrada('antiga')
        self.gravar('encerradas/revisao-codex-antiga.20260101-100000-1/a.json', '{}')
        self.envelhecer()
        self.aplicar()
        self.assertTrue(self.existe('codex/revisao-codex-antiga'))

    def test_retencao_apaga_historicos_da_encerrada_e_preserva_comuns_e_aberta(self):
        self.encerrada('antiga')
        for nome in ('validar.jsonl', 'eventos-agentes.jsonl', 'delegacoes.jsonl'):
            self.gravar(f'{self.PASTA}/{nome}', f'{{"sessao":"antiga","rotulo":"antiga"}}\n')
            self.gravar(nome, f'{{"sessao":"comum","rotulo":"comum","origem":"{nome}"}}\n')
            self.gravar(f'sessoes/aberta/{nome}', f'{{"sessao":"aberta","rotulo":"aberta"}}\n')
        self.gravar('sessoes/aberta/aberta.json', '{"sessao":"aberta"}\n')
        self.envelhecer()
        comuns_antes = {n: (self.estado / n).read_bytes()
                        for n in ('validar.jsonl', 'eventos-agentes.jsonl', 'delegacoes.jsonl')}
        aberta_antes = retrato(self.estado / 'sessoes/aberta')
        _, erro = self.aplicar()
        self.assertEqual(erro, '')
        self.assertFalse(self.existe(self.PASTA))
        for nome, esperado in comuns_antes.items():
            self.assertEqual((self.estado / nome).read_bytes(), esperado, nome)
        self.assertEqual(retrato(self.estado / 'sessoes/aberta'), aberta_antes)

    def test_rastro_nos_historicos_de_sessoes_e_encerradas_preserva_revisor(self):
        nome = 'revisao-codex-antiga'
        casos = {
            'sessoes/validar.jsonl': lambda: self.gravar('sessoes/outra/validar.jsonl',
                                                         json.dumps(dict(rotulo=nome)) + '\n'),
            'sessoes/eventos-agentes.jsonl': lambda: self.gravar('sessoes/outra/eventos-agentes.jsonl',
                                                                 json.dumps(dict(sessao=nome)) + '\n'),
            'sessoes/delegacoes.jsonl': lambda: self.gravar('sessoes/outra/delegacoes.jsonl',
                                                            json.dumps(dict(sessao=nome)).replace('r', '\\u0072', 1) + '\n'),
            'encerradas/validar.jsonl': lambda: self.gravar('encerradas/outra.20260101-100000-2/validar.jsonl',
                                                            json.dumps(dict(rotulo=nome)) + '\n'),
            'encerradas/delegacoes.jsonl': lambda: self.gravar('encerradas/outra.20260101-100000-2/delegacoes.jsonl',
                                                               '{"sessao": "' + nome + '"\n'),
            'link em sessoes': lambda: ((self.estado / 'sessoes/outra').mkdir(parents=True, exist_ok=True),
                                        (self.estado / 'sessoes/outra/validar.jsonl').symlink_to('/dev/null')),
            'outra ligação em encerradas': lambda: os.link(
                self.gravar('encerradas/outra.20260101-100000-2/delegacoes.jsonl', '{}\n'),
                self.estado / 'copia-delegacoes'),
        }
        for caso, criar in casos.items():
            with self.subTest(caso=caso):
                shutil.rmtree(self.estado)
                self.estado.mkdir()
                self.encerrada('antiga')
                criar()
                self.envelhecer()
                unidade = next(u for u in self.abrir().unidades()
                               if u['partes'] == ('codex',) and u['nome'] == nome)
                self.assertEqual((unidade['motivo'], unidade['tipo']), ('sem_prova', retencao.DUVIDA))
                self.aplicar()
                self.assertTrue(self.existe(f'codex/{nome}/b.jsonl'))
                self.assertFalse(self.existe('codex/antiga'))

    def test_sobra_de_historicos_efemeros_nao_e_confundida_com_provedor(self):
        self.encerrada('antiga')
        self.gravar('provedores/historicos/efemera-999999/validar.jsonl', '{}\n')
        self.envelhecer()
        estado = self.abrir()
        self.assertNotIn('historicos', estado.provedores_presentes())
        unidades = retencao.medir_todas(estado)
        self.assertFalse(any(u.get('provedor') == 'historicos' or 'historicos' in u['partes'] for u in unidades))
        self.assertEqual(estado.impedimentos, set())
        self.assertEqual(self.aplicar()[1], '')
        self.assertFalse(self.existe('codex/antiga'))


if __name__ == '__main__':
    isolamento.instalar()
    unittest.main(verbosity=1)
