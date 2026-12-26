#!/usr/bin/env python3
"""Leitores dos registros de sessão com e sem sessoes/, em pasta temporária.

Compatibilidade usa só agentes/ e passa também no código anterior ao módulo
nucleo/pasta_sessao.py. As demais classes montam sessoes/ à mão, menos a
Mudancas, que testa quem cria, desfaz e encerra a pasta. A limpeza é testada
em testes/retencao.py.
"""

import ambiente
import base64
import errno
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ / 'nucleo'), str(RAIZ / 'orquestracao')]
import confianca  # noqa: E402
import consultas  # noqa: E402
import contexto  # noqa: E402
import observacao  # noqa: E402
import pasta_sessao  # noqa: E402
import projetos  # noqa: E402
import rodadas  # noqa: E402
import sessoes  # noqa: E402
import ultimo_turno  # noqa: E402

CONVERSA = '11111111-2222-3333-4444-%012d'
FALHAS = (OSError, ValueError, RecursionError)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.estado = self.tmp / 'estado'
        self.agentes = self.estado / 'agentes'
        self.sessoes = self.estado / 'sessoes'
        self.agentes.mkdir(parents=True)
        (self.estado / 'revisoes').mkdir()
        self.projeto = self.tmp / 'projeto'
        self.projeto.mkdir()
        remendo = patch.object(confianca, 'isolado', lambda: False)
        remendo.start()
        self.addCleanup(remendo.stop)
        # Leitura que esperasse o outro lado de um FIFO não voltaria.
        signal.alarm(5)
        self.addCleanup(signal.alarm, 0)

    def gravar(self, pasta, sessao='x', marca='antiga', numero=1, **campos):
        """Registro, prompt, protocolo e parecer da sessão, todos com a marca do lugar."""
        pasta.mkdir(parents=True, exist_ok=True)
        dados = dict(dict(sessao=sessao, tarefa=marca, worktree=f'/w/{sessao}', raiz=str(self.projeto),
                          execucao='exe-' + marca, estado='trabalhando', conversa=CONVERSA % numero), **campos)
        (pasta / f'{sessao}.json').write_text(json.dumps(dados))
        (pasta / f'prompt-{sessao}.md').write_text('prompt ' + marca)
        (pasta / f'protocolo-{sessao}.md').write_text('protocolo ' + marca)
        (pasta / f'validacao-{sessao}-r{numero}.md').write_text('parecer ' + marca)
        (self.estado / f'revisoes/{sessao}.json').write_text(json.dumps(dict(sessao=sessao, agente='agy')))
        return pasta

    def nova(self, sessao='x', marca='nova', numero=2, **campos):
        return self.gravar(self.sessoes / sessao, sessao, marca, numero, **campos)

    def documentos(self, caminho):
        return {chave: base64.b64decode(item['conteudo_base64']).decode()
                for chave, item in json.loads(Path(caminho).read_text())['documentos'].items()
                if chave.startswith('agentes/')}

    def retrato(self):
        return sorted((str(p.relative_to(self.estado)), p.lstat().st_mode, p.lstat().st_mtime_ns)
                      for p in self.estado.rglob('*'))

    def banco(self):
        origem = self.agentes / 'projetos' / projetos.chave(self.projeto)
        origem.mkdir(parents=True)
        db = sqlite3.connect(origem / 'tarefas.sqlite')
        db.execute('CREATE TABLE tarefas (id TEXT, status TEXT)')
        db.commit()
        db.close()
        novo = self.tmp / 'novo'
        novo.mkdir()
        return novo

    def observados(self):
        return {str(Path(c).relative_to(self.estado))
                for c in json.loads(observacao.observar(self.estado))['caminhos']}

    def conferir_leitores(self, marca, numero, sessao='x'):
        achado = contexto.contexto_sessao(self.estado, sessao)
        self.assertEqual((achado['tarefa'], achado['parecer']), (marca, dict(
            rodada=numero, origem=f'validacao-{sessao}-r{numero}.md', texto='parecer ' + marca)))
        self.assertEqual(contexto.sessao_worktree(self.estado, f'/w/{sessao}'), {'versao': 1, 'sessao': sessao})
        consulta = consultas.consultar(self.estado)
        self.assertEqual(consulta['erros'], [])
        self.assertEqual([s['tarefa'] for s in consulta['sessoes'] if s['sessao'] == sessao], [marca])
        self.assertEqual(rodadas.rodadas_sessao(self.estado, sessao)['execucao'], 'exe-' + marca)
        self.assertEqual(ultimo_turno.ultimo_turno(self.estado, sessao)['conversa'], CONVERSA % numero)
        esperado = {f'agentes/prompt-{sessao}.md': 'prompt ' + marca,
                    f'agentes/protocolo-{sessao}.md': 'protocolo ' + marca}
        self.assertEqual(self.documentos(confianca.registrar_inicio(self.estado, sessao)), esperado)
        arquivo = self.documentos(confianca.arquivar(self.estado, sessao))
        self.assertEqual(json.loads(arquivo.pop(f'agentes/{sessao}.json'))['tarefa'], marca)
        self.assertEqual(arquivo, dict(esperado, **{f'agentes/validacao-{sessao}-r{numero}.md': 'parecer ' + marca}))


class Compatibilidade(Base):
    """Sem sessoes/: o mesmo resultado antes e depois do módulo."""

    def test_leitores_em_agentes(self):
        self.gravar(self.agentes)
        self.gravar(self.agentes, 'y', 'outra')
        self.conferir_leitores('antiga', 1)
        self.assertFalse(self.sessoes.exists())

    def test_sem_estado(self):
        ausente = self.tmp / 'ausente'
        self.assertEqual(contexto.contexto_sessao(ausente, 'x'),
                         {'versao': 1, 'sessao': 'x', 'tarefa': '', 'parecer': None})
        self.assertIsNone(contexto.sessao_worktree(ausente, '/w/x')['sessao'])
        self.assertEqual(rodadas.rodadas_sessao(ausente, 'x')['rodadas'], [])
        consulta = consultas.consultar(ausente)
        self.assertEqual((consulta['sessoes'], consulta['erros']), ([], []))
        self.assertFalse(ausente.exists())

    def test_regra_de_cada_consulta_em_agentes(self):
        self.gravar(self.agentes)
        (self.agentes / 'pasta.json').mkdir()
        self.assertEqual(contexto.sessao_worktree(self.estado, '/w/x')['sessao'], 'x')
        erros = consultas.consultar(self.estado)['erros']
        self.assertEqual(len(erros), 1)
        self.assertTrue(erros[0].startswith('pasta.json: '), erros)
        (self.agentes / 'link.json').symlink_to('x.json')
        with self.assertRaises(OSError):
            contexto.sessao_worktree(self.estado, '/w/x')
        erros = consultas.consultar(self.estado)['erros']
        self.assertEqual(len(erros), 2)
        self.assertIn(str(self.agentes / 'link.json'), erros[0])
        self.assertEqual(consultas.consultar(self.estado, self.projeto)['erros'], [])

    def test_campo_sessao_divergente_continua_aceito_em_agentes(self):
        self.gravar(self.agentes, sessao='x')
        dados = json.loads((self.agentes / 'x.json').read_text())
        (self.agentes / 'x.json').write_text(json.dumps(dict(dados, sessao='w')))
        self.assertEqual(contexto.contexto_sessao(self.estado, 'x')['tarefa'], 'antiga')
        self.assertEqual(consultas.consultar(self.estado)['sessoes'][0]['sessao'], 'w')

    def test_observacao(self):
        self.gravar(self.agentes)
        self.assertEqual(self.observados(), {'agentes', 'agentes/x.json', 'revisoes', 'revisoes/x.json'})

    def test_reassociar(self):
        novo = self.banco()
        self.gravar(self.agentes)
        with self.assertRaisesRegex(ValueError, 'encerre as sessões do projeto'):
            projetos.reassociar(self.estado, self.projeto, novo)
        self.gravar(self.agentes, raiz='/outro')
        self.assertEqual(projetos.reassociar(self.estado, self.projeto, novo)['caminho'], str(novo))

    def test_evidencia_recusa_link_e_raiz_por_link(self):
        self.gravar(self.agentes)
        atalho = self.tmp / 'atalho'
        atalho.symlink_to(self.estado)
        for funcao in (confianca.registrar_inicio, confianca.arquivar):
            with self.assertRaisesRegex(ValueError, 'atravessar ligação simbólica'):
                funcao(atalho, 'x')
        (self.agentes / 'prompt-x.md').unlink()
        (self.agentes / 'prompt-x.md').symlink_to(self.agentes / 'x.json')
        for funcao in (confianca.registrar_inicio, confianca.arquivar):
            with self.assertRaisesRegex(OSError, str(self.agentes / 'prompt-x.md')):
                funcao(self.estado, 'x')


class Propria(Base):
    """Com sessoes/: a pasta da sessão vale, e só ela."""

    def setUp(self):
        super().setUp()
        import pasta_sessao
        self.modulo = pasta_sessao

    def recusam(self, sessao='x', evidencia=True):
        """Cada leitor de uma sessão recusa, sem voltar ao registro de agentes/."""
        leitores = [contexto.contexto_sessao, rodadas.rodadas_sessao, ultimo_turno.ultimo_turno]
        if evidencia:
            leitores += [confianca.registrar_inicio, confianca.arquivar]
        for leitor in leitores:
            with self.subTest(leitor=leitor.__name__), self.assertRaises(FALHAS):
                leitor(self.estado, sessao)

    def listadas(self):
        return {s.nome: s for s in self.modulo.listar(self.estado)}

    def test_leitores_em_sessoes(self):
        self.nova()
        self.gravar(self.agentes, 'y', 'outra')
        antes = self.retrato()
        contexto.sessao_worktree(self.estado, '/w/x')
        contexto.contexto_sessao(self.estado, 'x')
        consultas.consultar(self.estado)
        observacao.observar(self.estado)
        self.assertEqual(self.retrato(), antes)
        self.conferir_leitores('nova', 2)
        self.conferir_leitores('outra', 1, 'y')

    def test_sem_a_pasta_agentes(self):
        self.agentes.rmdir()
        self.nova()
        self.conferir_leitores('nova', 2)

    def test_nos_dois_lugares_vale_sessoes(self):
        self.gravar(self.agentes)
        self.nova()
        self.conferir_leitores('nova', 2)
        self.assertEqual([(s.nome, s.propria) for s in self.modulo.listar(self.estado)], [('x', True)])

    def test_pasta_vazia_nao_volta_ao_registro_antigo(self):
        self.gravar(self.agentes)
        (self.sessoes / 'x').mkdir(parents=True)
        self.assertEqual(contexto.contexto_sessao(self.estado, 'x'),
                         {'versao': 1, 'sessao': 'x', 'tarefa': '', 'parecer': None})
        self.assertIsNone(contexto.sessao_worktree(self.estado, '/w/x')['sessao'])
        self.assertEqual(consultas.consultar(self.estado)['sessoes'], [])
        self.assertIsNone(rodadas.rodadas_sessao(self.estado, 'x')['execucao'])
        self.assertIsNone(ultimo_turno.ultimo_turno(self.estado, 'x')['conversa'])
        self.assertEqual(self.documentos(confianca.registrar_inicio(self.estado, 'x')), {})
        self.assertEqual(self.listadas(), {})
        self.assertEqual(list(self.modulo.pastas(self.estado)), [('x', None)])

    def test_registro_de_outra_sessao_na_pasta_e_ignorado(self):
        self.gravar(self.agentes, 'y', 'outra')
        self.gravar(self.sessoes / 'x', 'y', 'forjada')
        self.nova()
        self.conferir_leitores('outra', 1, 'y')
        self.assertEqual(set(self.listadas()), {'x', 'y'})

    def test_campo_sessao_divergente_e_erro(self):
        self.gravar(self.agentes)
        self.nova(sessao='x')
        registro = self.sessoes / 'x/x.json'
        dados = json.loads(registro.read_text())
        for sessao in ('y', None, 1):
            registro.write_text(json.dumps(dict(dados, sessao=sessao)))
            self.recusam(evidencia=False)
            with self.assertRaises(ValueError):
                contexto.sessao_worktree(self.estado, '/w/x')
            consulta = consultas.consultar(self.estado)
            self.assertEqual(consulta['sessoes'], [])
            self.assertIn('x.json: sessoes/x', consulta['erros'][0])

    def test_link_fifo_ou_arquivo_no_lugar_da_pasta(self):
        self.gravar(self.agentes)
        self.gravar(self.agentes, 'y', 'outra')
        self.sessoes.mkdir()
        alvo = self.sessoes / 'x'
        fora = self.gravar(self.tmp / 'fora', marca='de fora')
        for criar in (lambda: alvo.symlink_to(fora), lambda: alvo.symlink_to(self.agentes),
                      lambda: alvo.symlink_to('ausente'), lambda: os.mkfifo(alvo), lambda: alvo.write_text('{}')):
            criar()
            self.recusam()
            listadas = self.listadas()
            self.assertIsNotNone(listadas['x'].erro)
            self.assertEqual(listadas['y'].registro['tarefa'], 'outra')
            consulta = consultas.consultar(self.estado)
            self.assertEqual([s['sessao'] for s in consulta['sessoes']], ['y'])
            self.assertEqual(len(consulta['erros']), 1)
            with self.assertRaisesRegex(ValueError, 'sessoes/x'):
                contexto.sessao_worktree(self.estado, '/w/y')
            self.assertNotIn('sessoes/x', self.observados())
            alvo.unlink()

    def test_link_fifo_ou_pasta_no_lugar_do_registro(self):
        self.gravar(self.agentes)
        self.gravar(self.agentes, 'y', 'outra')
        self.nova()
        registro = self.sessoes / 'x/x.json'
        registro.unlink()
        for criar, desfazer in ((lambda: registro.symlink_to(self.agentes / 'x.json'), registro.unlink),
                                (lambda: registro.symlink_to('ausente'), registro.unlink),
                                (lambda: os.link(self.agentes / 'y.json', registro), registro.unlink),
                                (lambda: os.mkfifo(registro), registro.unlink),
                                (registro.mkdir, registro.rmdir),
                                (lambda: registro.write_text('{'), registro.unlink),
                                (lambda: registro.write_text('[' * 200000), registro.unlink),
                                (lambda: registro.write_text('null'), registro.unlink)):
            criar()
            self.recusam(evidencia=False)
            consulta = consultas.consultar(self.estado)
            # O registro de y ganha uma segunda ligação num dos casos, e o ler_json a aceita.
            self.assertEqual([s['sessao'] for s in consulta['sessoes']], ['y'])
            self.assertEqual(len(consulta['erros']), 1)
            self.assertIsNotNone(self.listadas()['x'].erro)
            desfazer()

    def test_link_e_fifo_em_prompt_protocolo_e_parecer(self):
        self.gravar(self.agentes)
        for nome in ('prompt-x.md', 'protocolo-x.md', 'validacao-x-r2.md', 'x.json'):
            for criar in (lambda p: p.symlink_to(self.agentes / 'x.json'), os.mkfifo):
                pasta = self.nova()
                (pasta / nome).unlink()
                criar(pasta / nome)
                with self.subTest(nome=nome), self.assertRaises(FALHAS):
                    confianca.arquivar(self.estado, 'x')
                if nome.startswith('pro'):
                    with self.assertRaises(FALHAS):
                        confianca.registrar_inicio(self.estado, 'x')
                if nome.startswith('validacao'):
                    with self.assertRaises(FALHAS):
                        contexto.contexto_sessao(self.estado, 'x')
                (pasta / nome).unlink()

    def test_sessoes_invalida_falha_a_consulta_inteira(self):
        self.gravar(self.agentes)
        novo = self.banco()
        fora = self.tmp / 'fora'
        self.gravar(fora / 'x', marca='de fora')
        for criar in (lambda: self.sessoes.symlink_to(fora), lambda: self.sessoes.symlink_to('ausente'),
                      lambda: os.mkfifo(self.sessoes), lambda: self.sessoes.write_text('')):
            criar()
            self.recusam()
            for consulta in (lambda: contexto.sessao_worktree(self.estado, '/w/x'), self.listadas,
                             lambda: list(self.modulo.pastas(self.estado)), self.observados):
                with self.assertRaises(OSError):
                    consulta()
            for filtro in (None, self.projeto):
                resultado = consultas.consultar(self.estado, filtro)
                self.assertEqual((resultado['sessoes'], len(resultado['erros'])), ([], 1))
            with patch.object(Path, 'glob', return_value=[]), self.assertRaises(OSError):
                projetos.reassociar(self.estado, self.projeto, novo)
            self.sessoes.unlink()

    def test_troca_depois_de_abrir_nao_muda_o_que_se_le(self):
        self.nova()
        fora = self.gravar(self.tmp / 'fora', marca='de fora')
        with self.modulo.resolver(self.estado, 'x') as pasta:
            (self.sessoes / 'x').rename(self.sessoes / 'guardada')
            (self.sessoes / 'x').symlink_to(fora)
            self.assertTrue(pasta.propria)
            self.assertEqual(self.modulo.registro(pasta, 'x')['tarefa'], 'nova')

    def test_falha_nos_metadados_de_uma_pasta_nao_esconde_as_outras(self):
        self.gravar(self.agentes)
        self.nova()
        self.nova('y', 'outra')
        real = os.stat

        def falso(caminho, *args, **kwargs):
            if caminho == 'x' and kwargs.get('dir_fd') is not None:
                raise OSError(errno.EIO, os.strerror(errno.EIO), caminho)
            return real(caminho, *args, **kwargs)

        with patch.object(os, 'stat', falso):
            listadas = self.listadas()
            self.assertEqual(listadas['x'].erro.errno, errno.EIO)
            self.assertEqual((listadas['x'].propria, listadas['x'].registro), (True, None))
            self.assertEqual(listadas['y'].registro['tarefa'], 'outra')
            consulta = consultas.consultar(self.estado)
            observados = self.observados()
        self.assertEqual([s['tarefa'] for s in consulta['sessoes']], ['outra'])
        self.assertEqual(len(consulta['erros']), 1)
        self.assertIn('x.json: ', consulta['erros'][0])
        self.assertIn('sessoes/y', observados)
        self.assertNotIn('sessoes/x', observados)

    def test_registro_de_uma_sessao_nao_derruba_a_resposta(self):
        self.gravar(self.agentes, 'y', 'outra')
        registro = json.dumps(dict(sessao='x', raiz=str(self.projeto)))[:-1]
        for pasta in (self.agentes, self.sessoes / 'x'):
            pasta.mkdir(parents=True, exist_ok=True)
            for nome, conteudo in (('x.json', '[' * 200000), ('x.json', registro + ', "a": NaN}'),
                                   ('x.json', registro + ', "a": -Infinity}'),
                                   ('x.json', registro + r', "tarefa": "\ud800"}')):
                (pasta / nome).write_text(conteudo)
                with self.subTest(pasta=pasta.name, conteudo=conteudo[-20:]):
                    self.conferir_resposta(1)
            (pasta / 'x.json').unlink()
        for criar, desfazer, caminho in ((os.mkdir, os.rmdir, os.fsencode(self.sessoes) + b'/\xff'),
                                         (os.mkfifo, os.unlink, os.fsencode(self.agentes) + b'/\xff.json')):
            criar(caminho)
            with self.subTest(caminho=caminho):
                self.conferir_resposta(1)
            desfazer(caminho)

    def test_aninhamento_no_limite_cabe_na_resposta(self):
        def registro(niveis):
            dados = 1
            for _ in range(niveis):
                dados = {'k': dados}
            return dados

        def aceito(niveis):
            try:
                consultas.conferir_registro(registro(niveis))
                return True
            except RecursionError:
                return False

        # O limite do interpretador depende da pilha do processo: é achado aqui.
        menor, maior = 100, 400000
        self.assertTrue(aceito(menor))
        self.assertFalse(aceito(maior))
        while maior - menor > 1:
            meio = (menor + maior) // 2
            menor, maior = (meio, maior) if aceito(meio) else (menor, meio)
        json.dumps({'sessoes': [{'sessao': 'x', 'a': registro(menor)}]}, ensure_ascii=False, allow_nan=False)

    def conferir_resposta(self, erros):
        consulta = consultas.consultar(self.estado)
        self.assertEqual([s['sessao'] for s in consulta['sessoes']], ['y'])
        self.assertEqual(len(consulta['erros']), erros)
        # Como o jangada-projeto imprime.
        json.dumps(consulta, ensure_ascii=False, allow_nan=False).encode('utf-8')

    def test_sem_pasta_nao_le_da_pasta_corrente(self):
        self.agentes.rmdir()
        self.gravar(self.tmp / 'corrente')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp / 'corrente')
        with self.modulo.resolver(self.estado, 'x') as pasta, self.assertRaises(FileNotFoundError):
            self.modulo.registro(pasta, 'x')

    def test_nome_invalido(self):
        for nome in ('..', '.', '', 'a/b', '../agentes', 'a b', 'x' * 256):
            with self.assertRaises(ValueError), self.modulo.resolver(self.estado, nome):
                pass
        (self.sessoes / 'a b').mkdir(parents=True)
        self.nova()
        self.assertIsNotNone(self.listadas()['a b'].erro)
        self.assertEqual(self.listadas()['x'].registro['tarefa'], 'nova')

    def test_filtro_por_projeto_nao_e_bloqueado_por_registro_ilegivel_alheio(self):
        self.nova()
        self.nova('z')
        (self.sessoes / 'z/z.json').write_text('{')
        consulta = consultas.consultar(self.estado, self.projeto)
        self.assertEqual(([s['sessao'] for s in consulta['sessoes']], consulta['erros']), (['x'], []))
        self.assertEqual(len(consultas.consultar(self.estado)['erros']), 1)

    def test_observacao_nao_lista_o_conteudo(self):
        pasta = self.nova()
        (self.sessoes / 'vazia').mkdir()
        for numero in range(50):
            (pasta / f'{numero}.json').write_text('{}')
        with patch.object(observacao, 'LIMITE_ENTRADAS', 10):
            self.assertEqual(self.observados(), {'agentes', 'revisoes', 'revisoes/x.json',
                                                 'sessoes', 'sessoes/x', 'sessoes/vazia'})
        with patch.object(observacao, 'LIMITE_ENTRADAS', 2), self.assertRaisesRegex(ValueError, 'limite de entradas'):
            self.observados()

    def test_reassociar_olha_os_dois_lugares(self):
        novo = self.banco()

        def recusa(texto):
            with self.assertRaisesRegex(ValueError, texto):
                projetos.reassociar(self.estado, self.projeto, novo)

        pasta = self.nova()
        recusa('encerre as sessões do projeto')
        # A pasta alterada ou vazia não esconde o registro antigo.
        self.nova(raiz='/outro')
        self.gravar(self.agentes)
        recusa('encerre as sessões do projeto')
        (pasta / 'x.json').unlink()
        recusa('encerre as sessões do projeto')
        (self.agentes / 'x.json').unlink()
        recusa('sessão x sem registro legível')
        for conteudo in ('{', '{"sessao": "x"}', '{"sessao": "y", "raiz": "/outro"}', '{"sessao": "x", "raiz": "outro"}'):
            (pasta / 'x.json').write_text(conteudo)
            recusa('sessão x sem registro legível')
        self.nova(raiz='/outro')
        self.assertEqual(projetos.reassociar(self.estado, self.projeto, novo)['caminho'], str(novo))


class RegraEmShell(Base):
    """jangada_pasta_sessao, de bin/jangada-config, contra pasta_sessao.resolver()."""

    def pelo_shell(self, *nomes):
        ambiente_limpo = {k: v for k, v in os.environ.items() if not k.startswith('JANGADA_')}
        # O PATH vazio depois do source confirma que a função não abre processo.
        saida = subprocess.run(
            ['bash', '-c', 'source "$1"; JANGADA_ESTADO="$2"; shift 2; PATH=; for n; do '
             'r="$(jangada_pasta_sessao "$n")"; printf "%s\\0%s\\0" "$?" "$r"; done',
             '_', str(RAIZ / 'bin/jangada-config'), str(self.estado), *nomes],
            env=dict(ambiente_limpo, HOME=str(self.tmp), JANGADA_CORE_PATH=str(RAIZ)),
            capture_output=True, text=True, check=True, timeout=20)
        self.assertEqual(saida.stderr, '')
        partes = saida.stdout.split('\0')[:-1]
        return list(zip(partes[::2], partes[1::2], strict=True))

    def pelo_modulo(self, nome):
        import pasta_sessao
        try:
            with pasta_sessao.resolver(self.estado, nome) as pasta:
                return '0', str(self.sessoes / nome if pasta.propria else self.agentes)
        except (OSError, ValueError):
            return '1', ''

    def comparar(self, *nomes):
        obtido = self.pelo_shell(*nomes)
        self.assertEqual(obtido, [self.pelo_modulo(nome) for nome in nomes])
        return obtido

    def test_nomes(self):
        self.nova('x')
        self.nova('..a')
        ruins = ['', '.', '..', 'a/b', '../agentes', '/x', 'x/', 'a b', 'a\nb', 'x\n', 'é', '*', 'a' * 256]
        self.assertEqual({r for r, _ in self.comparar(*ruins)}, {'1'})
        self.assertEqual({r for r, _ in self.comparar('x', '..a', '-x', '_', 'a' * 255, 'ausente')}, {'0'})

    def test_entradas_de_outro_tipo(self):
        for alvo in (self.sessoes, self.sessoes / 'x', self.agentes):
            for tipo in ('link', 'link solto', 'arquivo', 'fifo'):
                with self.subTest(alvo=alvo.name, tipo=tipo):
                    shutil.rmtree(self.sessoes, ignore_errors=True)
                    shutil.rmtree(self.agentes, ignore_errors=True)
                    self.agentes.mkdir()
                    alvo.parent.mkdir(exist_ok=True)
                    if alvo.is_dir():
                        alvo.rmdir()
                    fora = self.tmp / 'fora'
                    (fora / 'x').mkdir(parents=True, exist_ok=True)
                    if tipo == 'arquivo':
                        alvo.write_text('')
                    elif tipo == 'fifo':
                        os.mkfifo(alvo)
                    else:
                        alvo.symlink_to(fora if tipo == 'link' else self.tmp / 'nada')
                    # Só a sessão atingida é recusada quando o alvo é sessoes/x.
                    outra = '0' if alvo == self.sessoes / 'x' else '1'
                    self.assertEqual([r for r, _ in self.comparar('x', 'y')], ['1', outra])
                    alvo.unlink()

    def test_permissoes(self):
        if os.getuid() == 0:
            self.skipTest('root ignora as permissões')
        self.nova('x')
        for alvo in (self.estado, self.sessoes, self.sessoes / 'x', self.agentes):
            for modo in (0o000, 0o100, 0o200, 0o300, 0o400, 0o500, 0o600, 0o700):
                with self.subTest(alvo=alvo.name, modo=oct(modo)):
                    alvo.chmod(modo)
                    try:
                        self.comparar('x', 'y')
                    finally:
                        alvo.chmod(0o700)

    def test_estado_ausente_ou_estranho(self):
        shutil.rmtree(self.agentes)
        self.assertEqual(self.comparar('x'), [('0', str(self.agentes))])
        real = self.tmp / 'real'
        self.estado.rename(real)
        self.assertEqual(self.comparar('x'), [('0', str(self.agentes))])
        self.estado.symlink_to(real)
        self.assertEqual(self.comparar('x'), [('0', str(self.agentes))])
        (real / 'sessoes/x').mkdir(parents=True)
        self.assertEqual(self.comparar('x'), [('0', str(self.sessoes / 'x'))])
        self.estado.unlink()
        self.estado.write_text('')
        self.assertEqual(self.comparar('x'), [('1', '')])


class ListaDeSessoes(Base):
    def selecionar(self, estrito, vivas=()):
        return {s['nome']: s for s in
                sessoes.selecionar(str(self.agentes), list(vivas), 24, 168, estrito, str(self.estado))}

    def test_junta_os_dois_lugares(self):
        self.gravar(self.agentes, 'x')
        self.gravar(self.agentes, 'y')
        self.nova('x')
        self.nova('z')
        for estrito in (False, True):
            achadas = self.selecionar(estrito, ['x', 'y', 'z'])
            self.assertEqual({n: s['tarefa'] for n, s in achadas.items()}, dict(x='nova', y='antiga', z='nova'))

    def test_pasta_sem_registro_esconde_o_antigo(self):
        self.gravar(self.agentes, 'x')
        (self.sessoes / 'x').mkdir(parents=True)
        for estrito in (False, True):
            self.assertEqual(self.selecionar(estrito), {})
            self.assertEqual(self.selecionar(estrito, ['x'])['x']['tarefa'], '')

    def test_registro_ilegivel(self):
        self.gravar(self.agentes, 'x')
        self.nova('y')
        for troca in ('fifo', 'link', 'outra', 'fundo', 'lista'):
            with self.subTest(troca=troca):
                shutil.rmtree(self.sessoes / 'x', ignore_errors=True)
                self.nova('x')
                alvo = self.sessoes / 'x/x.json'
                alvo.unlink()
                if troca == 'fifo':
                    os.mkfifo(alvo)
                elif troca == 'link':
                    alvo.symlink_to(self.agentes / 'x.json')
                else:
                    alvo.write_text(dict(outra='{"sessao": "y"}', fundo='[' * 200000, lista='[]')[troca])
                with patch.object(sys, 'stderr'):
                    achadas = self.selecionar(False, ['x', 'y'])
                self.assertEqual({n: s['tarefa'] for n, s in achadas.items()}, dict(x='', y='nova'))
                self.assertRaises(FALHAS, self.selecionar, True, ['x', 'y'])

    def test_campo_fora_do_contrato_na_consulta_estrita(self):
        self.nova('x', mensagem=[1])
        self.assertRaises(ValueError, self.selecionar, True)



class Mudancas(Base):
    MORTO = ['false']

    def setUp(self):
        super().setUp()
        remendo = patch.dict(os.environ)
        remendo.start()
        self.addCleanup(remendo.stop)
        os.environ.pop('JANGADA_ISOLADO', None)
        self.encerradas = self.estado / 'encerradas'
        self.fora = self.tmp / 'fora'
        self.fora.mkdir()
        (self.fora / 'a').write_text('fora')

    def encerrar(self, prazo=0, conferencia='', tmux=None, esperada=None, herdada=None):
        esperada = esperada or self.identidade()
        return Path(pasta_sessao.encerrar(self.estado, 'x', prazo, esperada, conferencia, tmux or self.MORTO, herdada))

    def identidade(self):
        return pasta_sessao.identidade(os.lstat(self.sessoes / 'x'))

    def intacta(self, erro, *args, **kw):
        ino = os.lstat(self.sessoes / 'x').st_ino
        with self.assertRaises(erro):
            self.encerrar(*args, **kw)
        self.assertEqual(os.lstat(self.sessoes / 'x').st_ino, ino)
        self.assertEqual(list(self.encerradas.glob('*')), [])

    def test_cria_exclusiva_e_so_para_o_dono(self):
        self.assertRegex(pasta_sessao.criar(self.estado, 'x'), r'^[0-9]+:[0-9]+$')
        for pasta in (self.sessoes, self.sessoes / 'x'):
            self.assertEqual(pasta.stat().st_mode & 0o7777, 0o700)
        for por in (lambda p: None, lambda p: (p.rmdir(), p.symlink_to(self.fora)),
                    lambda p: (p.unlink(), p.write_text('')), lambda p: (p.unlink(), p.symlink_to('ausente'))):
            por(self.sessoes / 'x')
            self.assertRaises(OSError, pasta_sessao.criar, self.estado, 'x')
        self.assertEqual(os.listdir(self.fora), ['a'])

    def test_nao_cria_por_link_nem_no_isolamento(self):
        self.sessoes.symlink_to(self.fora)
        self.assertRaises(OSError, pasta_sessao.criar, self.estado, 'x')
        self.sessoes.unlink()
        for nome in ('', '.', '..', 'a/b', '../x'):
            self.assertRaises(ValueError, pasta_sessao.criar, self.estado, nome)
        os.environ['JANGADA_ISOLADO'] = '1'
        self.assertRaises(ValueError, pasta_sessao.criar, self.estado, 'x')
        self.assertEqual(os.listdir(self.fora), ['a'])
        self.assertFalse(self.sessoes.exists())

    def test_desfaz_so_a_que_criou(self):
        criada = pasta_sessao.criar(self.estado, 'x')
        fechada = self.sessoes / 'x/fechada'
        fechada.mkdir()
        (self.sessoes / 'x/link').symlink_to(self.fora)
        (fechada / 'sai').symlink_to(self.fora / 'a')
        fechada.chmod(0)
        pasta_sessao.desfazer(self.estado, 'x', criada)
        self.assertEqual(os.listdir(self.sessoes), [])
        self.assertEqual((self.fora / 'a').read_text(), 'fora')
        pasta_sessao.desfazer(self.estado, 'x', criada)
        # Troca com as duas no disco: o inode não é reaproveitado.
        criada = pasta_sessao.criar(self.estado, 'x')
        (self.sessoes / 'x').rename(self.sessoes / 'y')
        for por in (lambda p: p.mkdir(), lambda p: (p.rmdir(), p.symlink_to('y'))):
            por(self.sessoes / 'x')
            self.assertRaises(ValueError, pasta_sessao.desfazer, self.estado, 'x', criada)
            self.assertTrue(os.path.lexists(self.sessoes / 'x'))
        self.assertTrue((self.sessoes / 'y').is_dir())

    def test_encerra_pelo_nome_sem_ler_o_conteudo(self):
        self.nova('x')
        pasta = self.sessoes / 'x'
        (pasta / 'x.json').unlink()
        os.mkfifo(pasta / 'x.json')
        (pasta / 'link').symlink_to(self.fora)
        (pasta / 'fechada').mkdir(mode=0)
        ino = pasta.stat().st_ino
        pasta.chmod(0o500)
        destino = self.encerrar()
        self.addCleanup((destino / 'fechada').chmod, 0o700)
        self.assertEqual(destino.stat().st_ino, ino)
        self.assertRegex(destino.name, r'^x\.[0-9]{8}-[0-9]{6}-[0-9]+$')
        self.assertEqual(self.encerradas.stat().st_mode & 0o7777, 0o700)
        self.assertTrue((destino / 'link').is_symlink())
        self.assertEqual(os.listdir(self.sessoes), [])
        pasta_sessao.criar(self.estado, 'x')

    def test_pasta_fechada_pelo_agente_nao_prende_o_nome(self):
        for modo in (0, 0o100, 0o300, 0o400):
            with self.subTest(modo=oct(modo)):
                self.nova('x')
                (self.sessoes / 'x').chmod(modo)
                destino = self.encerrar(conferencia='{"sessao": "x"}')
                self.assertEqual(destino.stat().st_mode & 0o7777, 0o700)
                self.assertTrue((destino / 'x.json').is_file())
                self.nova('x')
                (self.sessoes / 'x').chmod(modo)
                self.assertEqual(pasta_sessao.liberar(self.estado, 'x'), self.identidade())
                self.assertTrue((self.sessoes / 'x/x.json').is_file())
                (self.sessoes / 'x').rename(self.tmp / f'fim-{modo}')
                destino.rename(self.tmp / f'guardada-{modo}')

    def test_outra_pasta_com_o_mesmo_nome_fica_intacta(self):
        self.nova('x')
        antiga = self.identidade()
        (self.sessoes / 'x').rename(self.sessoes / 'y')
        self.nova('x')
        (self.sessoes / 'x/x.json').unlink()
        (self.sessoes / 'x').chmod(0)
        self.intacta(pasta_sessao.Mudou, esperada=antiga)
        self.assertRaises(pasta_sessao.Mudou, pasta_sessao.liberar, self.estado, 'x', antiga)
        self.assertEqual((self.sessoes / 'x').stat().st_mode & 0o777, 0)

    def test_libera_so_a_pasta_da_sessao(self):
        self.assertIsNone(pasta_sessao.liberar(self.estado, 'x'))
        self.sessoes.mkdir()
        self.assertIsNone(pasta_sessao.liberar(self.estado, 'x'))
        self.fora.chmod(0o500)
        (self.sessoes / 'x').symlink_to(self.fora)
        self.assertRaises(OSError, pasta_sessao.liberar, self.estado, 'x')
        self.assertEqual(self.fora.stat().st_mode & 0o777, 0o500)
        self.fora.chmod(0o700)
        (self.sessoes / 'x').unlink()
        self.nova('x')
        (self.sessoes / 'x').chmod(0)
        with patch.object(pasta_sessao.os, 'geteuid', lambda: os.getuid() + 1):
            self.assertRaises(PermissionError, pasta_sessao.liberar, self.estado, 'x')
        os.environ['JANGADA_ISOLADO'] = '1'
        self.assertRaises(ValueError, pasta_sessao.liberar, self.estado, 'x')
        self.assertEqual((self.sessoes / 'x').stat().st_mode & 0o777, 0)

    def test_trava_de_quem_chamou(self):
        self.nova('x')
        travas = self.estado / 'revisoes/.travas'
        travas.mkdir(parents=True)
        fds = [os.open(travas / 'x.lock', os.O_WRONLY | os.O_CREAT, 0o600) for _ in range(2)]
        outro = os.open(travas / 'y.lock', os.O_WRONLY | os.O_CREAT, 0o600)
        for fd in (*fds, outro):
            self.addCleanup(os.close, fd)
        pasta_sessao.fcntl.flock(fds[0], pasta_sessao.fcntl.LOCK_EX)
        self.intacta(pasta_sessao.Ocupada)
        self.intacta(pasta_sessao.Ocupada, herdada=fds[1])
        self.intacta(ValueError, herdada=outro)
        self.encerrar(herdada=fds[0])
        # A trava segue com quem chamou.
        self.assertRaises(BlockingIOError, pasta_sessao.fcntl.flock, fds[1],
                          pasta_sessao.fcntl.LOCK_EX | pasta_sessao.fcntl.LOCK_NB)

    def test_apaga_a_pasta_da_chamada_sem_seguir_link(self):
        pasta = self.tmp / 'apoio-runtime-1'
        (pasta / 'fechada/dentro').mkdir(parents=True)
        (pasta / 'link').symlink_to(self.fora)
        (pasta / 'fechada').chmod(0)
        pasta.chmod(0)
        pasta_sessao.apagar_chamada(pasta)
        self.assertFalse(pasta.exists())
        pasta_sessao.apagar_chamada(pasta)
        pasta.symlink_to(self.fora)
        self.assertRaises(OSError, pasta_sessao.apagar_chamada, pasta)
        self.assertRaises(ValueError, pasta_sessao.apagar_chamada, self.fora)
        self.assertEqual(os.listdir(self.fora), ['a'])

    def test_nao_encerra_viva_em_uso_ou_isolada(self):
        self.nova('x')
        self.intacta(ValueError, tmux=['true'])
        travas = self.estado / 'revisoes/.travas'
        for alvo in (travas / 'x.lock', self.sessoes / 'x'):
            fd = os.open(alvo, os.O_RDONLY)
            pasta_sessao.fcntl.flock(fd, pasta_sessao.fcntl.LOCK_EX)
            with patch.object(pasta_sessao.time, 'sleep', lambda _: None), \
                    patch.object(pasta_sessao.time, 'monotonic', iter(range(0, 1000, 5)).__next__):
                self.intacta(pasta_sessao.Ocupada)
            os.close(fd)
        (travas / 'x.lock.d').mkdir()
        self.intacta(pasta_sessao.Ocupada)
        (travas / 'x.lock.d').rmdir()
        os.environ['JANGADA_ISOLADO'] = '1'
        self.intacta(ValueError)
        del os.environ['JANGADA_ISOLADO']
        self.encerrar()

    def test_nao_encerra_registro_que_mudou(self):
        self.nova('x', desde='d1', estado='concluido')
        self.intacta(pasta_sessao.Mudou, conferencia='{"desde": "d2"}')
        self.intacta(pasta_sessao.Mudou, conferencia='{"desde": "d1", "estado": "trabalhando"}')
        self.encerrar(conferencia='{"desde": "d1", "estado": "concluido"}')

    def test_link_no_caminho_nao_e_seguido(self):
        self.sessoes.mkdir()
        (self.sessoes / 'x').symlink_to(self.fora)
        self.intacta(OSError)
        (self.sessoes / 'x').unlink()
        self.nova('x')
        self.encerradas.rmdir()
        self.encerradas.symlink_to(self.fora)
        self.assertRaises(OSError, self.encerrar)
        self.assertTrue((self.sessoes / 'x').is_dir())
        self.assertEqual(os.listdir(self.fora), ['a'])

    def test_nao_encerra_nem_desfaz_pasta_montada(self):
        if subprocess.run(['bwrap', '--dev-bind', '/', '/', 'true'], capture_output=True, check=False).returncode:
            self.skipTest('bwrap não cria namespace aqui')
        criada = pasta_sessao.criar(self.estado, 'x')
        (self.sessoes / 'x/sub').mkdir()
        for origem in ('x', 'x/sub'):
            with subprocess.Popen(['bwrap', '--dev-bind', '/', '/', '--bind', str(self.sessoes / origem), str(self.fora),
                                   'sh', '-c', 'echo pronto; read x'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
                self.assertEqual(p.stdout.readline(), b'pronto\n')
                self.intacta(ValueError)
                with patch.object(pasta_sessao, 'montada', lambda alvo, _, real=pasta_sessao.montada: real(alvo, 0)):
                    self.assertRaises(ValueError, pasta_sessao.desfazer, self.estado, 'x', criada)
                self.assertTrue((self.sessoes / 'x/sub').is_dir())
                p.stdin.close()
        self.encerrar(prazo=3)
        self.assertEqual(os.listdir(self.sessoes), [])


if __name__ == '__main__':
    unittest.main()
