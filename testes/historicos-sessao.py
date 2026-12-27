"""Confere o leitor único e os consumidores de históricos por sessão (ISO-02c)."""

import ambiente
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import unittest

RAIZ = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(RAIZ / 'nucleo'))
sys.path.insert(0, str(RAIZ / 'orquestracao'))

import consumo_tarefa  # noqa: E402
import indicadores  # noqa: E402
import pasta_sessao  # noqa: E402
import rodadas  # noqa: E402


def gravar_jsonl(caminho, linhas):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open('w', encoding='utf-8') as f:
        for item in linhas:
            if isinstance(item, str):
                f.write(item + '\n')
            else:
                f.write(json.dumps(item, ensure_ascii=False) + '\n')


def criar_copia_aberta(estado, sessao, projeto, execucao='e1'):
    revisoes = estado / 'revisoes'
    revisoes.mkdir(parents=True, exist_ok=True)
    (revisoes / f'{sessao}.json').write_text(json.dumps({
        'sessao': sessao,
        'agente': 'codex',
        'raiz': f'/projetos/{projeto}',
        'worktree': f'/worktrees/{sessao}',
        'execucao': execucao,
    }), encoding='utf-8')


def env_isolado(estado):
    """Monta ambiente que aponta o jangada-config para ESTADO (que deve terminar em /jangada)."""
    base = estado.parent
    home = base / 'home'
    cfg = base / 'config'
    home.mkdir(parents=True, exist_ok=True)
    cfg.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith('JANGADA_') and k != 'ANTIGRAVITY_APP_DATA_DIR'}
    env.update(
        HOME=str(home),
        XDG_STATE_HOME=str(base),
        XDG_CONFIG_HOME=str(cfg),
        JANGADA_CORE_PATH=str(RAIZ),
        JANGADA_CORE_PY=str(RAIZ),
    )
    return env


def escolher_conta_agy(estado, nomes=('c1', 'c2')):
    env = env_isolado(estado)
    contas_dir = estado / 'contas'
    contas_dir.mkdir(parents=True, exist_ok=True)
    pasta = estado.parent / 'proj-confiavel'
    pasta.mkdir(parents=True, exist_ok=True)
    lista = []
    for nome in nomes:
        p = contas_dir / nome
        p.mkdir(parents=True, exist_ok=True)
        (p / 'settings.json').write_text(json.dumps({'trustedWorkspaces': [str(pasta.resolve())]}), encoding='utf-8')
        lista.append({'nome': nome, 'pasta': str(p.resolve()), 'argon': False})
    (contas_dir / 'agy.json').write_text(json.dumps(lista), encoding='utf-8')
    script = (
        'source "$JANGADA_CORE_PATH/bin/jangada-config"\n'
        f'jangada_conta_agy_escolher {json.dumps(str(pasta.resolve()))}\n'
        'printf "%s\\t%s\\n" "$CONTA_AGY_ESCOLHIDA" "$CONTA_AGY_SALDO"\n'
    )
    saida = subprocess.check_output(['bash', '-c', script], env=env, text=True)
    return saida.strip().split('\t')


def rodar_metricas(estado):
    env = env_isolado(estado)
    return subprocess.run([str(RAIZ / 'bin/jangada-validar'), '--metricas'],
                          env=env, text=True, capture_output=True, check=False)


def normalizar_indicadores(dados):
    return {
        'versao': dados['versao'],
        'tarefas': sorted(dados['tarefas'], key=lambda x: x['sessao']),
        'revisores': sorted(dados['revisores'],
                            key=lambda x: (x['revisor'], x['modelo'], x['origem'], bool(x.get('provedor_unico')))),
        'local_vs_agy': sorted(dados['local_vs_agy'],
                               key=lambda x: (x['papel'], x['destino'], x['origem'])),
    }


class HistoricosSessaoTeste(unittest.TestCase):
    def test_linha_forjada_sessao_projeto_execucao_e_origem_ausente_ou_conflitante(self):
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()
            criar_copia_aberta(estado, 'sa', 'alpha', 'ea1')
            criar_copia_aberta(estado, 'sb', 'beta', 'eb1')
            gravar_jsonl(estado / 'consumo-tarefas.jsonl', [
                {'sessao': 'enc1', 'projeto': 'alpha', 'execucao': 'ee1', 'autor': 'claude',
                 'tokens': {'entrada': 10, 'saida': 5, 'cache_lido': 0}, 'fim': '2026-12-01T10:00:00-03:00'},
                # Duas linhas para o mesmo (sessao, execucao) com projetos diferentes: sem origem.
                {'sessao': 'conflito', 'projeto': 'alpha', 'execucao': 'ec1', 'autor': 'claude',
                 'tokens': {'entrada': 1, 'saida': 1, 'cache_lido': 0}, 'fim': '2026-12-01T10:00:00-03:00'},
                {'sessao': 'conflito', 'projeto': 'beta', 'execucao': 'ec1', 'autor': 'claude',
                 'tokens': {'entrada': 1, 'saida': 1, 'cache_lido': 0}, 'fim': '2026-12-01T10:05:00-03:00'},
            ])

            # Sessão aberta sa tenta forjar sb, outro projeto e outra execução.
            gravar_jsonl(estado / 'sessoes' / 'sa' / 'validar.jsonl', [
                {'rotulo': 'sa', 'execucao': 'ea1', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'revisar', 'revisor': 'codex', 'modelo': 'm',
                 'data': '2026-12-10T10:00:00-03:00', 'segundos': 5, 'itens': 2},
                {'rotulo': 'sb', 'execucao': 'eb1', 'projeto': 'beta', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'forjado', 'modelo': 'x',
                 'data': '2026-12-10T10:01:00-03:00', 'segundos': 1, 'itens': 0},
                {'rotulo': 'sa', 'execucao': 'ea1', 'projeto': 'beta', 'rodada': 2,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'forjado-proj', 'modelo': 'x',
                 'data': '2026-12-10T10:02:00-03:00', 'segundos': 1, 'itens': 0},
                {'rotulo': 'sa', 'execucao': 'outra', 'projeto': 'alpha', 'rodada': 3,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'forjado-exec', 'modelo': 'x',
                 'data': '2026-12-10T10:03:00-03:00', 'segundos': 1, 'itens': 0},
                # Projeto ausente é preenchido pela origem protegida.
                {'rotulo': 'sa', 'execucao': 'ea1', 'rodada': 2,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'data': '2026-12-10T10:04:00-03:00', 'segundos': 3, 'itens': 0},
            ])
            # Sessão sem cópia protegida em revisoes/ é ignorada.
            gravar_jsonl(estado / 'sessoes' / 'sem-origem' / 'validar.jsonl', [
                {'rotulo': 'sem-origem', 'execucao': 'x', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'fantasma', 'modelo': 'm',
                 'data': '2026-12-10T10:05:00-03:00', 'segundos': 2, 'itens': 0},
            ])
            # Sessão encerrada legítima, encerrada sem consumo e encerrada conflitante.
            gravar_jsonl(estado / 'encerradas' / 'enc1.20261201-100000-123' / 'validar.jsonl', [
                {'rotulo': 'enc1', 'execucao': 'ee1', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'claude', 'modelo': 'opus',
                 'data': '2026-12-01T09:50:00-03:00', 'segundos': 4, 'itens': 0},
                {'rotulo': 'sb', 'execucao': 'eb1', 'projeto': 'beta', 'rodada': 9,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'forjado-enc', 'modelo': 'x',
                 'data': '2026-12-01T09:51:00-03:00', 'segundos': 1, 'itens': 0},
                {'rotulo': 'enc1', 'execucao': 'ee1', 'projeto': 'beta', 'rodada': 2,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'forjado-enc-proj', 'modelo': 'x',
                 'data': '2026-12-01T09:52:00-03:00', 'segundos': 1, 'itens': 0},
            ])
            gravar_jsonl(estado / 'encerradas' / 'conflito.20261201-101000-124' / 'validar.jsonl', [
                {'rotulo': 'conflito', 'execucao': 'ec1', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'conflitante', 'modelo': 'm',
                 'data': '2026-12-01T10:01:00-03:00', 'segundos': 1, 'itens': 0},
            ])
            gravar_jsonl(estado / 'encerradas' / 'orfa.20261201-102000-125' / 'validar.jsonl', [
                {'rotulo': 'orfa', 'execucao': 'eo1', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'orfa', 'modelo': 'm',
                 'data': '2026-12-01T10:02:00-03:00', 'segundos': 1, 'itens': 0},
            ])
            # Delegação forjada em sa e legítima em enc1.
            gravar_jsonl(estado / 'sessoes' / 'sa' / 'delegacoes.jsonl', [
                {'sessao': 'sb', 'execucao': 'eb1', 'projeto': 'beta', 'papel': 'leitor',
                 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c2',
                 'data': '2026-12-10T10:00:00-03:00', 'cota_depois': 99},
                {'sessao': 'sa', 'execucao': 'ea1', 'projeto': 'beta', 'papel': 'leitor',
                 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c2',
                 'data': '2026-12-10T10:00:00-03:00', 'cota_depois': 98},
                {'sessao': 'sa', 'execucao': 'ea1', 'projeto': 'alpha', 'papel': 'leitor',
                 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c1',
                 'data': '2026-12-10T10:00:00-03:00', 'cota_depois': 80},
            ])
            gravar_jsonl(estado / 'sessoes' / 'sem-origem' / 'delegacoes.jsonl', [
                {'sessao': 'sem-origem', 'execucao': 'x', 'projeto': 'alpha', 'papel': 'leitor',
                 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c2',
                 'data': '2026-12-10T11:00:00-03:00', 'cota_depois': 95},
            ])

            # 1. ler_historico direto (encerradas antes de sessoes)
            lidas = pasta_sessao.ler_historico(estado, 'validar.jsonl')
            revisores = [x['revisor'] for x in lidas]
            self.assertEqual(revisores, ['claude', 'codex', 'codex'])
            self.assertTrue(all(x['projeto'] == 'alpha' for x in lidas))

            # 2. rodadas.py: sb não recebe nenhuma linha forjada por sa ou enc1.
            self.assertEqual(rodadas.rodadas_sessao(estado, 'sb')['rodadas'], [])
            self.assertEqual(len(rodadas.rodadas_sessao(estado, 'sa')['rodadas']), 2)
            self.assertEqual(len(rodadas.rodadas_sessao(estado, 'enc1')['rodadas']), 1)

            # 3. indicadores.py
            ind = indicadores.montar(estado)
            nomes_rev = {r['revisor'] for r in ind['revisores']}
            self.assertEqual(nomes_rev, {'codex', 'claude'})
            self.assertEqual(indicadores.montar(estado, projeto='beta')['revisores'], [])

            # 4. jangada-validar --metricas
            met = rodar_metricas(estado)
            self.assertEqual(met.returncode, 0, met.stderr)
            self.assertIn('alpha:', met.stdout)
            self.assertNotIn('beta:', met.stdout)
            for ruim in ('forjado', 'fantasma', 'conflitante', 'orfa'):
                self.assertNotIn(ruim, met.stdout)

            # 5. jangada_conta_agy_escolher: ignora c2 forjada e sem-origem; usa c1=80.
            escolhida, saldo = escolher_conta_agy(estado)
            self.assertEqual((escolhida, saldo), ('c1', '80'))

    def test_entradas_hostis_surrogates_nan_e_infinity_nao_derrubam(self):
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()
            for nome in ('s-boa1', 's-hostil', 's-link', 's-fifo', 's-hard', 's-dir', 's-grande', 's-boa2'):
                criar_copia_aberta(estado, nome, 'proj', 'e1')
            gravar_jsonl(estado / 'consumo-tarefas.jsonl', [
                {'sessao': 's-boa1', 'projeto': 'proj', 'execucao': 'e1', 'autor': 'codex',
                 'tokens': {'entrada': 10, 'saida': 2, 'cache_lido': 0}, 'fim': '2026-12-10T10:00:00-03:00'},
            ])

            boa = lambda s, r: {
                'rotulo': s, 'execucao': 'e1', 'projeto': 'proj', 'rodada': r,
                'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                'data': f'2026-12-10T10:0{r}:00-03:00', 'segundos': 4, 'itens': 0,
            }
            gravar_jsonl(estado / 'sessoes' / 's-boa1' / 'validar.jsonl', [boa('s-boa1', 1)])
            gravar_jsonl(estado / 'sessoes' / 's-boa2' / 'validar.jsonl', [boa('s-boa2', 1)])

            # Sessão hostil mistura linhas boas com substituto isolado, NaN, Infinity,
            # JSON quebrado, linha muito aninhada e linha acima de LINHA_HISTORICO_MAX.
            hostil_arq = estado / 'sessoes' / 's-hostil' / 'validar.jsonl'
            hostil_arq.parent.mkdir(parents=True, exist_ok=True)
            with hostil_arq.open('wb') as f:
                f.write((json.dumps(boa('s-hostil', 1)) + '\n').encode('utf-8'))
                f.write(b'{"rotulo":"s-hostil","execucao":"e1","projeto":"proj","rodada":2,'
                        b'"etapa":"revisor","resultado":"aprovado","revisor":"codex","modelo":"\\ud800",'
                        b'"data":"2026-12-10T10:02:00-03:00","segundos":4,"itens":0}\n')
                f.write(b'{"rotulo":"s-hostil","execucao":"e1","projeto":"proj","rodada":3,'
                        b'"etapa":"revisor","resultado":"aprovado","revisor":"codex","modelo":"m",'
                        b'"data":"2026-12-10T10:03:00-03:00","segundos":NaN,"itens":0}\n')
                f.write(b'{"rotulo":"s-hostil","execucao":"e1","projeto":"proj","rodada":4,'
                        b'"etapa":"revisor","resultado":"aprovado","revisor":"codex","modelo":"m",'
                        b'"data":"2026-12-10T10:04:00-03:00","segundos":Infinity,"itens":0}\n')
                f.write(b'{"rotulo":"s-hostil","execucao":"e1","projeto":"proj","rodada":5,'
                        b'"etapa":"revisor","resultado":"aprovado","revisor":"codex","modelo":"m",'
                        b'"data":"2026-12-10T10:05:00-03:00","segundos":-Infinity,"itens":0}\n')
                f.write(b'{quebrado\n')
                f.write(b'[' * 100000 + b'\n')
                f.write(b'\xff\xfe{"nao":"utf8"}\n')
                f.write(b'{"rotulo":"s-hostil","pad":"' + b'x' * (pasta_sessao.LINHA_HISTORICO_MAX + 32) + b'"}\n')
                f.write((json.dumps(boa('s-hostil', 6)) + '\n').encode('utf-8'))

            # Link simbólico, FIFO, hardlink, diretório e arquivo esparso acima de LIMITE_SESSAO.
            alvo = Path(tmp) / 'alvo.jsonl'
            gravar_jsonl(alvo, [boa('s-link', 1)])
            (estado / 'sessoes' / 's-link').mkdir(parents=True)
            (estado / 'sessoes' / 's-link' / 'validar.jsonl').symlink_to(alvo)

            (estado / 'sessoes' / 's-fifo').mkdir(parents=True)
            os.mkfifo(estado / 'sessoes' / 's-fifo' / 'validar.jsonl')

            (estado / 'sessoes' / 's-hard').mkdir(parents=True)
            gravar_jsonl(Path(tmp) / 'hard.jsonl', [boa('s-hard', 1)])
            os.link(Path(tmp) / 'hard.jsonl', estado / 'sessoes' / 's-hard' / 'validar.jsonl')

            (estado / 'sessoes' / 's-dir' / 'validar.jsonl').mkdir(parents=True)

            grande = estado / 'sessoes' / 's-grande' / 'validar.jsonl'
            gravar_jsonl(grande, [boa('s-grande', 1)])
            os.truncate(grande, pasta_sessao.LIMITE_SESSAO + 1)

            # emitir_historico via CLI: sai 0 e imprime todas as linhas boas (4 boas + 1 com \ud800 em ASCII).
            # s-grande é esparso (zeros no fim): lê a cauda sem derrubar, avisa com o nome e conta no teto.
            emitido = subprocess.run(
                ['python3', '-I', '-B', str(RAIZ / 'nucleo/pasta_sessao.py'),
                 '--historico', str(estado), 'validar.jsonl', '--com-revisoes'],
                text=True, capture_output=True, check=False)
            self.assertEqual(emitido.returncode, 0, emitido.stderr)
            self.assertIn('sessoes/s-grande/validar.jsonl', emitido.stderr)
            self.assertIn('lendo apenas a cauda', emitido.stderr)
            linhas_emitidas = [json.loads(l) for l in emitido.stdout.splitlines() if l]
            rotulos_rodadas = [(x['rotulo'], x['rodada']) for x in linhas_emitidas]
            for esperado in [('s-boa1', 1), ('s-hostil', 1), ('s-hostil', 6), ('s-boa2', 1)]:
                self.assertIn(esperado, rotulos_rodadas)
            # NaN/Infinity foram descartados na emissão; link/hard/grande também.
            self.assertNotIn(('s-hostil', 3), rotulos_rodadas)
            self.assertNotIn(('s-hostil', 4), rotulos_rodadas)
            self.assertNotIn(('s-hostil', 5), rotulos_rodadas)
            self.assertNotIn(('s-link', 1), rotulos_rodadas)
            self.assertNotIn(('s-hard', 1), rotulos_rodadas)
            self.assertNotIn(('s-grande', 1), rotulos_rodadas)

            # jangada-validar --metricas: não quebra no aviso nem na contagem das 4 linhas boas.
            met = rodar_metricas(estado)
            self.assertEqual(met.returncode, 0, met.stderr)
            self.assertIn('registradas dentro do isolamento', met.stdout)
            self.assertIn('proj: 4 entrega(s) aprovada(s)', met.stdout)

            # indicadores --json e texto também não quebram com \ud800, NaN/Infinity nem entradas hostis.
            env = env_isolado(estado)
            ind_json = subprocess.run([str(RAIZ / 'bin/jangada-indicadores'), '--json', '--estado', str(estado)],
                                      env=env, text=True, capture_output=True, check=False)
            self.assertEqual(ind_json.returncode, 0, ind_json.stderr)
            dados = json.loads(ind_json.stdout)
            self.assertEqual(sum(r['pareceres'] for r in dados['revisores']), 8)
            ind_txt = subprocess.run([str(RAIZ / 'bin/jangada-indicadores'), '--estado', str(estado)],
                                     env=env, text=True, capture_output=True, check=False)
            self.assertEqual(ind_txt.returncode, 0, ind_txt.stderr)

            # rodadas_sessao na sessão hostil devolve as rodadas boas sem travar e zera segundos não finitos.
            rod = rodadas.rodadas_sessao(estado, 's-hostil')
            self.assertEqual([r['rodada'] for r in rod['rodadas']], [1, 2, 3, 4, 5, 6])
            self.assertIsNone(rod['rodadas'][1]['modelo'])
            self.assertEqual([r['segundos'] for r in rod['rodadas'][2:5]], [None, None, None])

    def test_tetos_sessao_somado_e_cauda_no_comum(self):
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()

            # 1. Arquivo comum acima do teto: lê a cauda dentro do teto e avisa no stderr.
            linhas_comum = [
                {'rotulo': 'antiga', 'execucao': 'e0', 'projeto': 'p', 'rodada': i,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'a' * 80}
                for i in range(1, 20)
            ]
            gravar_jsonl(estado / 'validar.jsonl', linhas_comum)
            err = io.StringIO()
            with redirect_stderr(err):
                lidas = pasta_sessao.ler_historico(estado, 'validar.jsonl', limite=700)
            self.assertTrue(len(lidas) > 0, 'arquivo comum acima do teto não pode devolver vazio')
            self.assertIn('lendo apenas a cauda', err.getvalue())
            # A última linha está presente e a primeira foi deixada para trás.
            self.assertEqual(lidas[-1]['rodada'], 19)
            self.assertGreater(lidas[0]['rodada'], 1)

            # 2. Sessão acima de LIMITE_SESSAO com linhas válidas: lê a cauda, devolve as
            # últimas linhas, avisa no stderr com o nome da sessão e conta no teto somado.
            (estado / 'validar.jsonl').unlink()
            criar_copia_aberta(estado, 'g', 'p', 'e1')
            gravar_jsonl(estado / 'sessoes' / 'g' / 'validar.jsonl', [
                {'rotulo': 'g', 'execucao': 'e1', 'projeto': 'p', 'rodada': i,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'z' * 1050}
                for i in range(1, 2001)
            ])
            err_g = io.StringIO()
            with pasta_sessao.pasta_leitura(estado) as fd_estado:
                origens_g = pasta_sessao.OrigensProtegidas(fd_estado)
                with redirect_stderr(err_g):
                    lidas_g = pasta_sessao.ler_historico(fd_estado, 'validar.jsonl', origens=origens_g)
            self.assertTrue(len(lidas_g) > 0, 'sessão acima de LIMITE_SESSAO deve devolver a cauda')
            self.assertEqual(lidas_g[-1]['rodada'], 2000)
            self.assertGreater(lidas_g[0]['rodada'], 1)
            self.assertIn('sessoes/g/validar.jsonl', err_g.getvalue())
            self.assertIn('lendo apenas a cauda', err_g.getvalue())
            self.assertEqual(origens_g.restante, pasta_sessao.LIMITE_TOTAL_SESSOES - pasta_sessao.LIMITE_SESSAO)

            # 3. Teto por arquivo de sessão + teto somado por comando (s0 entra na soma).
            (estado / 'sessoes' / 'g' / 'validar.jsonl').unlink()
            (estado / 'revisoes' / 'g.json').unlink()
            criar_copia_aberta(estado, 's0', 'p', 'e1')
            gravar_jsonl(estado / 'sessoes' / 's0' / 'validar.jsonl', [
                {'rotulo': 's0', 'execucao': 'e1', 'projeto': 'p', 'rodada': i,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'y' * 60}
                for i in range(1, 12)
            ])
            for nome in ('s1', 's2', 's3', 's4'):
                criar_copia_aberta(estado, nome, 'p', 'e1')
                gravar_jsonl(estado / 'sessoes' / nome / 'validar.jsonl', [
                    {'rotulo': nome, 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                     'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                     'pad': 'x' * 200},
                ])

            err2 = io.StringIO()
            with redirect_stderr(err2):
                # s0 excede limite_sessao (500 bytes): lê 500 bytes da cauda e desconta de limite_total (900).
                # Restam ~400 bytes: cabe s1 (~350 bytes) e estoura em s2/s3/s4.
                lidas2 = pasta_sessao.ler_historico(estado, 'validar.jsonl',
                                                    limite_sessao=500, limite_total=900)
            rotulos = [x['rotulo'] for x in lidas2]
            self.assertIn('s0', rotulos)
            self.assertEqual([x['rodada'] for x in lidas2 if x['rotulo'] == 's0'][-1], 11)
            self.assertIn('s1', rotulos)
            self.assertNotIn('s4', rotulos)
            self.assertIn('sessoes/s0/validar.jsonl', err2.getvalue())
            self.assertIn('limite somado', err2.getvalue())

            # 4. Prioridade do orçamento: abertas primeiro, depois encerradas da mais nova à mais antiga.
            est_prio = Path(tmp) / 'prio' / 'jangada'
            est_prio.mkdir(parents=True)
            criar_copia_aberta(est_prio, 'z-aberta', 'p', 'e1')
            gravar_jsonl(est_prio / 'sessoes' / 'z-aberta' / 'validar.jsonl', [
                {'rotulo': 'z-aberta', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'a' * 180},
            ])
            gravar_jsonl(est_prio / 'consumo-tarefas.jsonl', [
                {'sessao': 'a-antiga', 'projeto': 'p', 'execucao': 'e1', 'autor': 'codex',
                 'tokens': {'entrada': 1, 'saida': 1, 'cache_lido': 0}, 'fim': '2026-12-01T10:00:00-03:00'},
                {'sessao': 'b-nova', 'projeto': 'p', 'execucao': 'e1', 'autor': 'codex',
                 'tokens': {'entrada': 1, 'saida': 1, 'cache_lido': 0}, 'fim': '2026-12-20T10:00:00-03:00'},
            ])
            gravar_jsonl(est_prio / 'encerradas' / 'a-antiga.20261201-100000-1' / 'validar.jsonl', [
                {'rotulo': 'a-antiga', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'b' * 180},
            ])
            gravar_jsonl(est_prio / 'encerradas' / 'b-nova.20261220-100000-2' / 'validar.jsonl', [
                {'rotulo': 'b-nova', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'c' * 180},
            ])
            err3 = io.StringIO()
            with redirect_stderr(err3):
                # Cada arquivo tem ~330 bytes; limite_total=700 cabe z-aberta e b-nova, deixando a-antiga fora.
                lidas3 = pasta_sessao.ler_historico(est_prio, 'validar.jsonl',
                                                    limite_sessao=500, limite_total=700)
            rotulos3 = [x['rotulo'] for x in lidas3]
            self.assertIn('z-aberta', rotulos3)
            self.assertIn('b-nova', rotulos3)
            self.assertNotIn('a-antiga', rotulos3)
            self.assertIn('limite somado', err3.getvalue())

            # 5. Arquivo abaixo de limite_sessao e acima do orçamento restante: lê a cauda e mantém a última linha.
            est_corte = Path(tmp) / 'corte' / 'jangada'
            est_corte.mkdir(parents=True)
            criar_copia_aberta(est_corte, 'c1', 'p', 'e1')
            criar_copia_aberta(est_corte, 'c2', 'p', 'e1')
            gravar_jsonl(est_corte / 'sessoes' / 'c1' / 'validar.jsonl', [
                {'rotulo': 'c1', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'a' * 250},
            ])
            gravar_jsonl(est_corte / 'sessoes' / 'c2' / 'validar.jsonl', [
                {'rotulo': 'c2', 'execucao': 'e1', 'projeto': 'p', 'rodada': i,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                 'pad': 'b' * 60}
                for i in range(1, 9)
            ])
            tam_c2 = (est_corte / 'sessoes' / 'c2' / 'validar.jsonl').stat().st_size
            tam_c1 = (est_corte / 'sessoes' / 'c1' / 'validar.jsonl').stat().st_size
            # c2 cabe inteira em limite_sessao (tam_c2 + 500), mas excede o orçamento que resta após c1 (600 bytes).
            self.assertGreater(tam_c2, 600)
            err4 = io.StringIO()
            with redirect_stderr(err4):
                lidas4 = pasta_sessao.ler_historico(est_corte, 'validar.jsonl',
                                                    limite_sessao=tam_c2 + 500,
                                                    limite_total=tam_c1 + 600)
            rodadas_c2 = [x['rodada'] for x in lidas4 if x['rotulo'] == 'c2']
            self.assertTrue(len(rodadas_c2) > 0, 'arquivo cortado pelo teto somado deve devolver a cauda')
            self.assertEqual(rodadas_c2[-1], 8)
            self.assertGreater(rodadas_c2[0], 1)
            self.assertIn('sessoes/c2/validar.jsonl', err4.getvalue())
            self.assertIn('lendo apenas a cauda', err4.getvalue())
            self.assertIn('limite somado', err4.getvalue())

    def test_consumo_revisor_ignora_sessoes_e_encerradas(self):
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'estado'
            criar_copia_aberta(estado, 's1', 'p', 'e1')
            gravar_jsonl(estado / 'revisoes' / 'validar.jsonl', [
                {'rotulo': 's1', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'claude', 'modelo': 'opus',
                 'data': '2026-12-10T10:00:00-03:00',
                 'tokens_revisor': {'entrada': 100, 'saida': 50, 'cache_lido': 10, 'total': 160}},
            ])
            gravar_jsonl(estado / 'sessoes' / 's1' / 'validar.jsonl', [
                {'rotulo': 's1', 'execucao': 'e1', 'projeto': 'p', 'rodada': 2,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'claude', 'modelo': 'opus',
                 'data': '2026-12-10T10:05:00-03:00',
                 'tokens_revisor': {'entrada': 9999, 'saida': 9999, 'cache_lido': 9999, 'total': 9999}},
            ])
            gravar_jsonl(estado / 'encerradas' / 's1.20261210-101000-1' / 'validar.jsonl', [
                {'rotulo': 's1', 'execucao': 'e1', 'projeto': 'p', 'rodada': 3,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'claude', 'modelo': 'opus',
                 'data': '2026-12-10T10:06:00-03:00',
                 'tokens_revisor': {'entrada': 8888, 'saida': 8888, 'cache_lido': 8888, 'total': 8888}},
            ])
            soma = consumo_tarefa.somar_revisor(estado, 's1', 'e1')
            self.assertEqual(soma['rodadas'], 1)
            self.assertEqual(soma['total'], 160)

    def test_fontes_protegidas_lidas_uma_vez_por_comando(self):
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()
            consumos = []
            for i in range(5):
                criar_copia_aberta(estado, f'ab{i}', 'p', 'e1')
                gravar_jsonl(estado / 'sessoes' / f'ab{i}' / 'validar.jsonl', [
                    {'rotulo': f'ab{i}', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                     'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                     'data': '2026-12-10T10:00:00-03:00', 'segundos': 2, 'itens': 0},
                ])
                gravar_jsonl(estado / 'sessoes' / f'ab{i}' / 'delegacoes.jsonl', [
                    {'sessao': f'ab{i}', 'execucao': 'e1', 'projeto': 'p', 'papel': 'leitor',
                     'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'segundos': 3,
                     'codigo_saida': 0, 'recusa': False},
                ])
                consumos.append({'sessao': f'enc{i}', 'projeto': 'p', 'execucao': 'e1', 'autor': 'claude',
                                 'tokens': {'entrada': 10, 'saida': 5, 'cache_lido': 0},
                                 'fim': '2026-12-01T10:00:00-03:00'})
                gravar_jsonl(estado / 'encerradas' / f'enc{i}.20261201-10000{i}-1' / 'validar.jsonl', [
                    {'rotulo': f'enc{i}', 'execucao': 'e1', 'projeto': 'p', 'rodada': 1,
                     'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'claude', 'modelo': 'opus',
                     'data': '2026-12-01T09:50:00-03:00', 'segundos': 3, 'itens': 0},
                ])
                gravar_jsonl(estado / 'encerradas' / f'enc{i}.20261201-10000{i}-1' / 'delegacoes.jsonl', [
                    {'sessao': f'enc{i}', 'execucao': 'e1', 'projeto': 'p', 'papel': 'explorador',
                     'destino': 'local', 'modelo': 'qwen3:4b', 'segundos': 2,
                     'codigo_saida': 0, 'recusa': False},
                ])
            gravar_jsonl(estado / 'consumo-tarefas.jsonl', consumos)

            original_ler = pasta_sessao.ler_jsonl_seguro
            original_obj = pasta_sessao.objeto
            leituras_consumo = 0
            leituras_copia = {}

            def contar_ler(fd, nome, *args, **kwargs):
                nonlocal leituras_consumo
                if nome == 'consumo-tarefas.jsonl':
                    leituras_consumo += 1
                return original_ler(fd, nome, *args, **kwargs)

            def contar_obj(fd, nome, *args, **kwargs):
                leituras_copia[nome] = leituras_copia.get(nome, 0) + 1
                return original_obj(fd, nome, *args, **kwargs)

            pasta_sessao.ler_jsonl_seguro = contar_ler
            pasta_sessao.objeto = contar_obj
            try:
                indicadores.montar(estado)
            finally:
                pasta_sessao.ler_jsonl_seguro = original_ler
                pasta_sessao.objeto = original_obj

            self.assertEqual(leituras_consumo, 1)
            for i in range(5):
                self.assertEqual(leituras_copia.get(f'ab{i}.json'), 1)

    def test_paridade_historico_unificado_vs_dividido(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            unif = base / 'u' / 'jangada'
            div = base / 'd' / 'jangada'
            unif.mkdir(parents=True)
            div.mkdir(parents=True)

            consumos = [
                {'sessao': 'enc-a', 'projeto': 'alpha', 'execucao': 'ea1', 'autor': 'claude',
                 'tokens': {'entrada': 100, 'saida': 40, 'cache_lido': 20}, 'motivo': None,
                 'inicio': '2026-12-01T09:00:00-03:00', 'fim': '2026-12-01T10:00:00-03:00',
                 'contexto_inicial': 80, 'motivo_contexto': None},
                {'sessao': 'enc-b', 'projeto': 'beta', 'execucao': 'eb1', 'autor': 'codex',
                 'tokens': {'entrada': 50, 'saida': 15, 'cache_lido': 5}, 'motivo': None,
                 'inicio': '2026-12-02T09:00:00-03:00', 'fim': '2026-12-02T10:00:00-03:00',
                 'contexto_inicial': 40, 'motivo_contexto': None},
            ]
            rev_valid = [
                {'rotulo': 'enc-a', 'execucao': 'ea1', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'revisar', 'revisor': 'codex', 'modelo': 'r1',
                 'data': '2026-12-01T09:30:00-03:00', 'segundos': 8, 'itens': 2,
                 'tokens_revisor': {'entrada': 10, 'saida': 5, 'cache_lido': 0, 'total': 15}},
                {'rotulo': 'enc-a', 'execucao': 'ea1', 'projeto': 'alpha', 'rodada': 2,
                 'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'r1',
                 'data': '2026-12-01T09:45:00-03:00', 'segundos': 6, 'itens': 0,
                 'responde_a': {'rodada': 1, 'revisor': 'codex', 'modelo': 'r1'},
                 'resposta': {'corrigidos': 2, 'rejeitados': 0, 'sem_classificar': 0},
                 'tokens_revisor': {'entrada': 12, 'saida': 4, 'cache_lido': 0, 'total': 16}},
                {'rotulo': 'aberta-c', 'execucao': 'ec1', 'projeto': 'alpha', 'rodada': 1,
                 'etapa': 'revisor', 'resultado': 'revisar', 'revisor': 'claude', 'modelo': 'opus',
                 'data': '2026-12-10T10:00:00-03:00', 'segundos': 12, 'itens': 1},
            ]
            val_sessao = {
                'enc-a': [{'rotulo': 'enc-a', 'execucao': 'ea1', 'projeto': 'alpha', 'rodada': 1,
                           'etapa': 'revisor', 'resultado': 'revisar', 'revisor': 'codex', 'modelo': 'r1',
                           'data': '2026-12-01T09:31:00-03:00', 'segundos': 8, 'itens': 2}],
                'enc-b': [{'rotulo': 'enc-b', 'execucao': 'eb1', 'projeto': 'beta', 'rodada': 1,
                           'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'claude', 'modelo': 'opus',
                           'data': '2026-12-02T09:40:00-03:00', 'segundos': 5, 'itens': 0}],
                'aberta-c': [{'rotulo': 'aberta-c', 'execucao': 'ec1', 'projeto': 'alpha', 'rodada': 1,
                              'etapa': 'revisor', 'resultado': 'revisar', 'revisor': 'claude', 'modelo': 'opus',
                              'data': '2026-12-10T10:01:00-03:00', 'segundos': 12, 'itens': 1}],
            }
            del_sessao = {
                'enc-a': [{'sessao': 'enc-a', 'execucao': 'ea1', 'projeto': 'alpha', 'papel': 'leitor',
                           'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c1',
                           'data': '2026-12-01T09:15:00-03:00', 'cota_depois': 60,
                           'segundos': 4, 'codigo_saida': 0, 'recusa': False, 'tokens_agy': 20}],
                'enc-b': [{'sessao': 'enc-b', 'execucao': 'eb1', 'projeto': 'beta', 'papel': 'explorador',
                           'destino': 'local', 'modelo': 'qwen3:4b', 'data': '2026-12-02T09:20:00-03:00',
                           'segundos': 2, 'codigo_saida': 0, 'recusa': False,
                           'tokens_local_entrada': 30, 'tokens_local_saida': 10}],
                'aberta-c': [{'sessao': 'aberta-c', 'execucao': 'ec1', 'projeto': 'alpha', 'papel': 'leitor',
                              'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c2',
                              'data': '2026-12-10T10:05:00-03:00', 'cota_depois': 85,
                              'segundos': 5, 'codigo_saida': 0, 'recusa': False, 'tokens_agy': 25}],
            }

            for raiz in (unif, div):
                criar_copia_aberta(raiz, 'aberta-c', 'alpha', 'ec1')
                gravar_jsonl(raiz / 'consumo-tarefas.jsonl', consumos)
                gravar_jsonl(raiz / 'revisoes' / 'validar.jsonl', rev_valid)

            # Unificado: tudo nos arquivos comuns na raiz.
            gravar_jsonl(unif / 'validar.jsonl', sum(val_sessao.values(), []))
            gravar_jsonl(unif / 'delegacoes.jsonl', sum(del_sessao.values(), []))

            # Dividido: encerradas em encerradas/ e aberta em sessoes/.
            gravar_jsonl(div / 'encerradas' / 'enc-a.20261201-100000-10' / 'validar.jsonl', val_sessao['enc-a'])
            gravar_jsonl(div / 'encerradas' / 'enc-a.20261201-100000-10' / 'delegacoes.jsonl', del_sessao['enc-a'])
            gravar_jsonl(div / 'encerradas' / 'enc-b.20261202-100000-11' / 'validar.jsonl', val_sessao['enc-b'])
            gravar_jsonl(div / 'encerradas' / 'enc-b.20261202-100000-11' / 'delegacoes.jsonl', del_sessao['enc-b'])
            gravar_jsonl(div / 'sessoes' / 'aberta-c' / 'validar.jsonl', val_sessao['aberta-c'])
            gravar_jsonl(div / 'sessoes' / 'aberta-c' / 'delegacoes.jsonl', del_sessao['aberta-c'])

            # 1. indicadores
            self.assertEqual(normalizar_indicadores(indicadores.montar(unif)),
                             normalizar_indicadores(indicadores.montar(div)))
            self.assertEqual(normalizar_indicadores(indicadores.montar(unif, projeto='alpha')),
                             normalizar_indicadores(indicadores.montar(div, projeto='alpha')))
            self.assertEqual(normalizar_indicadores(indicadores.montar(unif, desde='2026-12-02')),
                             normalizar_indicadores(indicadores.montar(div, desde='2026-12-02')))

            # 2. rodadas
            for s in ('enc-a', 'enc-b', 'aberta-c'):
                self.assertEqual(rodadas.rodadas_sessao(unif, s), rodadas.rodadas_sessao(div, s))

            # 3. consumo_tarefa soma-revisor
            self.assertEqual(consumo_tarefa.somar_revisor(unif, 'enc-a', 'ea1'),
                             consumo_tarefa.somar_revisor(div, 'enc-a', 'ea1'))

            # 4. jangada-validar --metricas (normalizando só o caminho do aviso)
            m_unif = rodar_metricas(unif)
            m_div = rodar_metricas(div)
            self.assertEqual(m_unif.returncode, 0, m_unif.stderr)
            self.assertEqual(m_div.returncode, 0, m_div.stderr)
            self.assertEqual(m_unif.stdout.replace(str(unif), 'ESTADO'),
                             m_div.stdout.replace(str(div), 'ESTADO'))

            # 5. jangada_conta_agy_escolher (cada estado com seu próprio catálogo em estado/contas)
            self.assertEqual(escolher_conta_agy(unif), escolher_conta_agy(div))
            self.assertEqual(escolher_conta_agy(div), ['c2', '85'])

    def test_encerramento_leva_tres_historicos_sem_perda_entre_fechar_e_ler(self):
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()
            sessao = 'ciclo'
            execucao = 'exe-0123456789abcdef'
            criar_copia_aberta(estado, sessao, 'alpha', execucao)
            pasta = estado / 'sessoes' / sessao
            pasta.mkdir(parents=True)
            ident = pasta_sessao.identidade(os.stat(pasta))
            (pasta / f'{sessao}.json').write_text(json.dumps({
                'sessao': sessao, 'worktree': '', 'ramo': '', 'base': '',
                'raiz': '/projetos/alpha', 'execucao': execucao,
                'desde': '2026-12-10T09:00:00-03:00',
            }), encoding='utf-8')
            gravar_jsonl(pasta / 'validar.jsonl', [{
                'rotulo': sessao, 'execucao': execucao, 'projeto': 'alpha', 'rodada': 1,
                'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'r1',
                'data': '2026-12-10T09:30:00-03:00', 'segundos': 7, 'itens': 0,
            }])
            gravar_jsonl(pasta / 'eventos-agentes.jsonl', [{
                'data': '2026-12-10T09:05:00-03:00', 'sessao': sessao, 'projeto': 'alpha',
                'agente': 'claude', 'estado': 'trabalhando', 'execucao': execucao,
            }])
            gravar_jsonl(pasta / 'delegacoes.jsonl', [{
                'data': '2026-12-10T09:15:00-03:00', 'sessao': sessao, 'projeto': 'alpha',
                'papel': 'leitor', 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c2',
                'cota_depois': 77, 'segundos': 3, 'codigo_saida': 0, 'recusa': False,
                'execucao': execucao,
            }])

            antes_hist = {n: pasta_sessao.ler_historico(estado, n) for n in pasta_sessao.HISTORICOS}
            antes_rod = rodadas.rodadas_sessao(estado, sessao)
            antes_met = rodar_metricas(estado)
            antes_conta = escolher_conta_agy(estado)
            self.assertEqual(antes_met.returncode, 0, antes_met.stderr)
            self.assertEqual(antes_conta, ['c2', '77'])

            # Ordem do jangada-agente-fim: grava consumo-tarefas.jsonl, encerra pasta, apaga revisoes/S.json.
            gravar_jsonl(estado / 'consumo-tarefas.jsonl', [{
                'sessao': sessao, 'projeto': 'alpha', 'execucao': execucao, 'autor': 'claude',
                'tokens': {'entrada': 50, 'saida': 10, 'cache_lido': 0}, 'motivo': None,
                'inicio': '2026-12-10T09:00:00-03:00', 'fim': '2026-12-10T10:00:00-03:00',
                'contexto_inicial': 20, 'motivo_contexto': None,
            }])
            # Conferência no ponto intermediário (consumo gravado, pasta ainda aberta): nada perdido nem duplicado.
            self.assertEqual({n: pasta_sessao.ler_historico(estado, n) for n in pasta_sessao.HISTORICOS}, antes_hist)

            isolado_antes = os.environ.pop('JANGADA_ISOLADO', None)
            try:
                destino = Path(pasta_sessao.encerrar(estado, sessao, 5, ident, '', ['false']))
            finally:
                if isolado_antes is not None:
                    os.environ['JANGADA_ISOLADO'] = isolado_antes
            (estado / 'revisoes' / f'{sessao}.json').unlink()

            self.assertFalse(pasta.exists())
            for nome in pasta_sessao.HISTORICOS:
                self.assertTrue((destino / nome).is_file(), nome)

            # Depois do encerramento e remoção de revisoes/S.json: todos os leitores devolvem exatamente o mesmo.
            depois_hist = {n: pasta_sessao.ler_historico(estado, n) for n in pasta_sessao.HISTORICOS}
            self.assertEqual(depois_hist, antes_hist)
            self.assertEqual(rodadas.rodadas_sessao(estado, sessao), antes_rod)
            depois_met = rodar_metricas(estado)
            self.assertEqual(depois_met.returncode, 0, depois_met.stderr)
            self.assertEqual(depois_met.stdout, antes_met.stdout)
            self.assertEqual(escolher_conta_agy(estado), antes_conta)
            ind = indicadores.montar(estado)
            self.assertEqual(len(ind['tarefas']), 1)
            self.assertEqual(ind['tarefas'][0]['rodadas_sessao'], 1)
            self.assertEqual(len(ind['tarefas'][0]['delegacoes']), 1)

    def test_campos_hostis_gigantes_nao_finitos_bool_lista_objeto(self):
        """10**400, NaN, 1e999, bool, lista e objeto em qualquer campo não derrubam nenhum consumidor."""
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()
            criar_copia_aberta(estado, 's1', 'proj', 'e1')
            gravar_jsonl(estado / 'consumo-tarefas.jsonl', [{
                'sessao': 's1', 'projeto': 'proj', 'execucao': 'e1', 'autor': 'claude',
                'tokens': {'entrada': 10, 'saida': 5, 'cache_lido': 0}, 'motivo': None,
                'inicio': '2026-12-10T09:00:00-03:00', 'fim': '2026-12-10T10:00:00-03:00',
                'contexto_inicial': 10, 'motivo_contexto': None,
            }])
            gigante = '1' + '0' * 400
            valores_crus = [gigante, 'NaN', '1e999', '-1e999', 'true', 'false', '[]', '{}', '-5']

            # Monta linhas cruas em validar.jsonl e delegacoes.jsonl com cada valor hostil em cada campo.
            val_linhas = [
                json.dumps({'rotulo': 's1', 'execucao': 'e1', 'projeto': 'proj', 'rodada': 1,
                            'etapa': 'revisor', 'resultado': 'aprovado', 'revisor': 'codex', 'modelo': 'm',
                            'data': '2026-12-10T09:10:00-03:00', 'segundos': 10, 'itens': 0}),
            ]
            for v in valores_crus:
                for campo in ('segundos', 'itens', 'rodada', 'revisor', 'modelo'):
                    base_obj = ('{"rotulo":"s1","execucao":"e1","projeto":"proj","rodada":1,'
                                '"etapa":"revisor","resultado":"aprovado","revisor":"codex","modelo":"m",'
                                '"data":"2026-12-10T09:11:00-03:00","segundos":5,"itens":1}')
                    # Substitui o campo alvo pelo literal JSON bruto v.
                    if campo in ('revisor', 'modelo'):
                        alvo = f'"{campo}":"{"codex" if campo == "revisor" else "m"}"'
                    elif campo == 'segundos':
                        alvo = '"segundos":5'
                    elif campo == 'itens':
                        alvo = '"itens":1'
                    else:
                        alvo = '"rodada":1'
                    val_linhas.append(base_obj.replace(alvo, f'"{campo}":{v}', 1))
                # Também resposta/responde_a com campos hostis.
                val_linhas.append(
                    '{"rotulo":"s1","execucao":"e1","projeto":"proj","rodada":2,'
                    '"etapa":"revisor","resultado":"aprovado","revisor":"codex","modelo":"m",'
                    '"data":"2026-12-10T09:12:00-03:00","segundos":4,"itens":0,'
                    f'"responde_a":{{"rodada":1,"revisor":{v},"modelo":{v}}},'
                    f'"resposta":{{"corrigidos":{v},"rejeitados":{v},"sem_classificar":{v}}}}}')
            gravar_jsonl(estado / 'sessoes' / 's1' / 'validar.jsonl', val_linhas)

            del_linhas = [
                json.dumps({'sessao': 's1', 'execucao': 'e1', 'projeto': 'proj', 'papel': 'leitor',
                            'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c1',
                            'data': '2026-12-10T09:20:00-03:00', 'cota_depois': 70,
                            'segundos': 6, 'codigo_saida': 0, 'recusa': False, 'tokens_agy': 100}),
                json.dumps({'sessao': 's1', 'execucao': 'e1', 'projeto': 'proj', 'papel': 'leitor',
                            'destino': 'local', 'modelo': 'qwen3:4b',
                            'data': '2026-12-10T09:21:00-03:00',
                            'segundos': 4, 'codigo_saida': 0, 'recusa': False,
                            'tokens_local_entrada': 20, 'tokens_local_saida': 10}),
            ]
            for v in valores_crus:
                for destino in ('agy', 'local'):
                    for campo in ('segundos', 'tokens_agy', 'tokens_local_entrada', 'tokens_local_saida',
                                  'papel', 'destino', 'modelo', 'cota_depois', 'codigo_saida'):
                        obj = (f'{{"sessao":"s1","execucao":"e1","projeto":"proj","papel":"leitor",'
                               f'"destino":"{destino}","modelo":"gemini-4-neon-high","conta":"c2",'
                               f'"data":"2026-12-10T09:30:00-03:00","cota_depois":50,'
                               f'"segundos":2,"codigo_saida":0,"recusa":false,'
                               f'"tokens_agy":10,"tokens_local_entrada":5,"tokens_local_saida":5}}')
                        trocas = {
                            'segundos': '"segundos":2',
                            'tokens_agy': '"tokens_agy":10',
                            'tokens_local_entrada': '"tokens_local_entrada":5',
                            'tokens_local_saida': '"tokens_local_saida":5',
                            'papel': '"papel":"leitor"',
                            'destino': f'"destino":"{destino}"',
                            'modelo': '"modelo":"gemini-4-neon-high"',
                            'cota_depois': '"cota_depois":50',
                            'codigo_saida': '"codigo_saida":0',
                        }
                        del_linhas.append(obj.replace(trocas[campo], f'"{campo}":{v}', 1))
            gravar_jsonl(estado / 'sessoes' / 's1' / 'delegacoes.jsonl', del_linhas)

            # 1. indicadores --json (UTF-8 real, sem allow_nan=True) e texto: sem traceback.
            env = env_isolado(estado)
            ind_json = subprocess.run([str(RAIZ / 'bin/jangada-indicadores'), '--json', '--estado', str(estado)],
                                      env=env, text=True, capture_output=True, check=False)
            self.assertEqual(ind_json.returncode, 0, ind_json.stderr)
            dados = json.loads(ind_json.stdout)
            # Nenhuma mediana ou soma pode ficar fora do teto ou não finita.
            for g in dados['local_vs_agy']:
                if g['segundos_medianos'] is not None:
                    self.assertLessEqual(g['segundos_medianos'], indicadores.NUMERO_MAX)
                if g['tokens_entrada'] is not None:
                    self.assertLessEqual(g['tokens_entrada'], indicadores.NUMERO_MAX)
            ind_txt = subprocess.run([str(RAIZ / 'bin/jangada-indicadores'), '--estado', str(estado)],
                                     env=env, text=True, capture_output=True, check=False)
            self.assertEqual(ind_txt.returncode, 0, ind_txt.stderr)

            # 2. rodadas.py: sem traceback nem valor gigante/NaN.
            rod = rodadas.rodadas_sessao(estado, 's1')
            for r in rod['rodadas']:
                if r['segundos'] is not None:
                    self.assertLessEqual(r['segundos'], 2 ** 53)
                if r['apontamentos'] is not None:
                    self.assertLessEqual(r['apontamentos'], 2 ** 53)

            # 3. jangada-validar --metricas: não quebra nem deixa 1e308 contaminar a média.
            met = rodar_metricas(estado)
            self.assertEqual(met.returncode, 0, met.stderr)
            self.assertIn('proj:', met.stdout)
            self.assertNotIn('e+308', met.stdout)

            # 4. jangada_conta_agy_escolher: 10**400/NaN/bool em cota_depois não derrubam; c1=70 vence c2=50.
            escolhida, saldo = escolher_conta_agy(estado)
            self.assertEqual((escolhida, saldo), ('c1', '70'))

    def test_execucao_nula_ou_ausente_antes_e_depois_do_encerramento(self):
        """Delegação sem execução (ex.: sessão restaurada) segue valendo após encerrar quando há projeto único."""
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / 'jangada'
            estado.mkdir()
            # Sessão com projeto único: consumo tem exe-1, delegações têm execucao=null e ausente.
            criar_copia_aberta(estado, 'rest', 'alpha', 'exe-0000000000000001')
            pasta = estado / 'sessoes' / 'rest'
            pasta.mkdir(parents=True)
            ident = pasta_sessao.identidade(os.stat(pasta))
            gravar_jsonl(pasta / 'delegacoes.jsonl', [
                {'sessao': 'rest', 'execucao': None, 'projeto': 'alpha', 'papel': 'leitor',
                 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c2',
                 'data': '2026-12-10T10:00:00-03:00', 'cota_depois': 88,
                 'segundos': 4, 'codigo_saida': 0, 'recusa': False, 'tokens_agy': 20},
                {'sessao': 'rest', 'projeto': 'alpha', 'papel': 'explorador',
                 'destino': 'local', 'modelo': 'qwen3:4b',
                 'data': '2026-12-10T10:05:00-03:00',
                 'segundos': 2, 'codigo_saida': 0, 'recusa': False,
                 'tokens_local_entrada': 15, 'tokens_local_saida': 5},
            ])

            antes_del = pasta_sessao.ler_historico(estado, 'delegacoes.jsonl')
            antes_ind = normalizar_indicadores(indicadores.montar(estado))['local_vs_agy']
            antes_conta = escolher_conta_agy(estado)
            self.assertEqual(len(antes_del), 2)
            self.assertEqual(antes_conta, ['c2', '88'])

            # Encerramento: consumo gravado com execucao, pasta movida, revisoes/rest.json removida.
            gravar_jsonl(estado / 'consumo-tarefas.jsonl', [
                {'sessao': 'rest', 'projeto': 'alpha', 'execucao': 'exe-0000000000000001', 'autor': 'claude',
                 'tokens': {'entrada': 10, 'saida': 5, 'cache_lido': 0}, 'fim': '2026-12-10T11:00:00-03:00'},
                # Sessão divergente: dois consumos de projetos diferentes -> execucao=None deve ser ignorada.
                {'sessao': 'div', 'projeto': 'alpha', 'execucao': 'exe-0000000000000002', 'autor': 'claude',
                 'tokens': {'entrada': 1, 'saida': 1, 'cache_lido': 0}, 'fim': '2026-12-10T11:00:00-03:00'},
                {'sessao': 'div', 'projeto': 'beta', 'execucao': 'exe-0000000000000003', 'autor': 'claude',
                 'tokens': {'entrada': 1, 'saida': 1, 'cache_lido': 0}, 'fim': '2026-12-10T11:05:00-03:00'},
            ])
            gravar_jsonl(estado / 'encerradas' / 'div.20261210-110500-9' / 'delegacoes.jsonl', [
                {'sessao': 'div', 'execucao': None, 'projeto': 'alpha', 'papel': 'leitor',
                 'destino': 'agy', 'modelo': 'gemini-4-neon-high', 'conta': 'c1',
                 'data': '2026-12-10T12:00:00-03:00', 'cota_depois': 99,
                 'segundos': 1, 'codigo_saida': 0, 'recusa': False},
            ])
            isolado_antes = os.environ.pop('JANGADA_ISOLADO', None)
            try:
                pasta_sessao.encerrar(estado, 'rest', 5, ident, '', ['false'])
            finally:
                if isolado_antes is not None:
                    os.environ['JANGADA_ISOLADO'] = isolado_antes
            (estado / 'revisoes' / 'rest.json').unlink()

            # Depois do encerramento: linhas sem execução de rest continuam valendo; as de div são ignoradas.
            depois_del = pasta_sessao.ler_historico(estado, 'delegacoes.jsonl')
            self.assertEqual(depois_del, antes_del)
            self.assertEqual(normalizar_indicadores(indicadores.montar(estado))['local_vs_agy'], antes_ind)
            self.assertEqual(escolher_conta_agy(estado), ['c2', '88'])


if __name__ == '__main__':
    unittest.main()
