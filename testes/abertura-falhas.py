#!/usr/bin/env python3
"""Testa as três correções de abertura do jangada-agente e do isolamento:

1. --janela com erro antes da sessão existir mostra o motivo e espera Enter
   quando há terminal na entrada, sem mudar abertura bem-sucedida, saída normal
   nem execução sem terminal na entrada.
2. Autor agy com escolha automática de conta tenta a seguinte na ordem de saldo
   entre as que confiam na pasta quando falta o modelo no catálogo, sem trocar
   de modelo e sem trocar de conta com --conta-agy ou JANGADA_AGY_CONTA.
3. preparar_isolamento tolera somente FileNotFoundError no lstat de arquivo que
   sumiu depois do rglob; link, FIFO, ligação física, dono errado e outros erros
   continuam recusando.

Uso: testes/abertura-falhas.py
"""
import ambiente
import json
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'orquestracao'))
import confianca  # noqa: E402


def _escrever_executavel(caminho, conteudo):
    caminho.write_text(conteudo, encoding='utf-8')
    caminho.chmod(0o755)


class AberturaFalhas(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='jangada-abertura-')
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.core = self.tmp / 'core'
        self.bin_dir = self.tmp / 'bin'
        self.home = self.tmp / 'home'
        self.config = self.tmp / 'config'
        self.state = self.tmp / 'state'
        self.estado = self.state / 'jangada'
        self.raiz = self.tmp / 'projetos/app'
        self.wts = self.home / '.local/share/jangada-worktrees/app'
        for pasta in (
            self.core / 'bin',
            self.bin_dir,
            self.home,
            self.config / 'jangada/agentes',
            self.estado / 'contas/conta1',
            self.estado / 'contas/conta2',
            self.estado / 'contas/conta3',
            self.raiz,
        ):
            pasta.mkdir(parents=True, exist_ok=True)

        for item in REPO.iterdir():
            if item.name not in ('bin', 'orquestracao'):
                (self.core / item.name).symlink_to(item)
        for item in (REPO / 'bin').iterdir():
            (self.core / 'bin' / item.name).symlink_to(item)
        shutil.copytree(REPO / 'orquestracao', self.core / 'orquestracao')
        (self.core / 'orquestracao/confianca.py').write_text(
            'import sys\nsys.exit(0)\n', encoding='utf-8')
        (self.core / 'bin/jangada-isolar').unlink()
        (self.core / 'bin/jangada-projeto').unlink()

        _escrever_executavel(self.core / 'bin/jangada-projeto', """#!/usr/bin/env bash
if [[ " $* " == *" sessao-abortar "* ]]; then
  exit 0
fi
echo '{"execucao":"exe-0123456789abcdef"}'
""")
        _escrever_executavel(self.core / 'bin/jangada-isolar', """#!/usr/bin/env bash
conta=""; delegar=""
while [[ "$1" != -- ]]; do
  case "$1" in --conta) conta="$2" ;; --delegar) delegar="$2" ;; *) exit 9 ;; esac
  shift 2
done
shift
if [[ "${2:-}" == models ]]; then
  FALSO_CONTA="$conta" exec "$@"
fi
printf '%s|%s' "$conta" "$delegar" >"$FALSO_DIR/isolar"
FALSO_CONTA="$conta" exec "$@"
""")
        _escrever_executavel(self.bin_dir / 'agy', """#!/usr/bin/env bash
if [[ "$*" == models ]]; then
  printf '%s\\n' "${FALSO_CONTA:-sem-conta}" >>"$FALSO_DIR/agy.models.log"
  if [[ -e "$FALSO_DIR/sem-catalogo-${FALSO_CONTA:-sem-conta}" ]]; then
    exit 1
  fi
  printf 'Fetching available models...\\n'
  if [[ -f "$FALSO_DIR/modelos-${FALSO_CONTA:-sem-conta}" ]]; then
    cat "$FALSO_DIR/modelos-${FALSO_CONTA:-sem-conta}"
  fi
  exit 0
fi
printf '%s\\0' "$@" >"$FALSO_DIR/agy.args"
""")
        _escrever_executavel(self.bin_dir / 'tmux', """#!/usr/bin/env bash
case " $* " in
  *" has-session "*) exit 1 ;;
  *" new-session "*)
    pasta=""; cmd=(); modo=opts
    while (($#)); do
      if [[ "$modo" == opts ]]; then
        case "$1" in
          -c) pasta="$2"; shift 2 ;;
          -F|-e|-s) shift 2 ;;
          --) modo=cmd; shift ;;
          *) shift ;;
        esac
      elif [[ "$modo" == cmd ]]; then
        if [[ "$1" == ';' ]]; then break; fi
        a="$1"
        [[ "$a" == *'\\;' ]] && a="${a%\\\\;};"
        cmd+=("$a"); shift
      fi
    done
    printf '$1\\n'
    (cd "$pasta" && "${cmd[@]}") ;;
  *" attach "*)
    printf 'attach\\n' >>"$FALSO_DIR/tmux.attach"
    exit "${FALSO_ATTACH_RC:-0}" ;;
esac
exit 0
""")
        _escrever_executavel(self.bin_dir / 'claude', '#!/bin/sh\nexit 0\n')
        _escrever_executavel(self.bin_dir / 'codex', '#!/bin/sh\nexit 0\n')
        _escrever_executavel(self.bin_dir / 'jangada-terminal', """#!/usr/bin/env bash
printf '%s\\n' "$@" >"$FALSO_DIR/terminal.args"
shift 3
exec "$@"
""")

        subprocess.run(['git', '-C', str(self.raiz), 'init', '-q', '-b', 'main'], check=True)
        subprocess.run(
            ['git', '-C', str(self.raiz), '-c', 'user.name=t', '-c', 'user.email=t@t',
             'commit', '-qm', 'inicio', '--allow-empty'],
            check=True,
        )

        self.catalogo(['conta1', 'conta2'])
        for conta in ('conta1', 'conta2'):
            self.confia(conta)
            self.modelos(conta, ['gemini-4-neon-high', 'gemini-4-hydrogen-high'])

    def catalogo(self, nomes):
        dados = [{'nome': n, 'pasta': str(self.estado / 'contas' / n)} for n in nomes]
        (self.estado / 'contas/agy.json').write_text(json.dumps(dados), encoding='utf-8')

    def confia(self, conta, confia_raiz=True):
        lista = [str(self.raiz)] if confia_raiz else []
        (self.estado / 'contas' / conta / 'settings.json').write_text(
            json.dumps({'trustedWorkspaces': lista}), encoding='utf-8')

    def modelos(self, conta, lista):
        linhas = ''.join(f'{m}\t{m}\n' for m in lista)
        (self.tmp / f'modelos-{conta}').write_text(linhas, encoding='utf-8')

    def cotas(self, saldos, data='2026-10-24T11:50:40+00:00'):
        provedores = []
        for conta, perc in saldos.items():
            provedores.append({
                'provedor': 'agy',
                'conta': conta,
                'grupos': [{
                    'grupo': 'gemini',
                    'janelas': [],
                    'origem': 'agy -p /usage',
                    'medido_em': data,
                    'valido_ate': data,
                    'motivo': None,
                    'percentual': perc,
                }],
            })
        (self.estado / 'cotas.json').write_text(
            json.dumps({'versao': 1, 'gerado': data, 'provedores': provedores}),
            encoding='utf-8',
        )

    def env_base(self, **extra):
        env = dict(os.environ)
        for chave in (
            'JANGADA_ISOLADO', 'JANGADA_SESSAO', 'JANGADA_DELEGAR',
            'JANGADA_VALIDAR_REVISOR', 'JANGADA_VALIDAR_MODELO', 'JANGADA_VALIDAR_ESFORCO',
            'JANGADA_AUTOR_MODELO', 'JANGADA_AUTOR_ESFORCO',
            'JANGADA_AGY_SETTINGS', 'JANGADA_AGY_CONTA', 'JANGADA_AGY_CONTA_MONTADA',
            'JANGADA_AGY_PASTA', 'JANGADA_AGENTE_JANELA',
            'TMUX', 'WAYLAND_DISPLAY', 'HYPRLAND_INSTANCE_SIGNATURE',
        ):
            env.pop(chave, None)
        env.update(
            HOME=str(self.home),
            XDG_CONFIG_HOME=str(self.config),
            XDG_STATE_HOME=str(self.state),
            TZ='UTC',
            PATH=f'{self.bin_dir}:{env.get("PATH", "")}',
            JANGADA_CORE_PATH=str(self.core),
            FALSO_DIR=str(self.tmp),
            JANGADA_AGENTE_ESCOLHER='0',
        )
        env.update(extra)
        return env

    def limpar_logs(self):
        for arq in ('agy.models.log', 'agy.args', 'isolar', 'tmux.attach', 'terminal.args'):
            (self.tmp / arq).unlink(missing_ok=True)

    def abrir(self, *args, extra_env=None):
        self.limpar_logs()
        env = self.env_base(**(extra_env or {}))
        return subprocess.run(
            [str(self.core / 'bin/jangada-agente'), '--projeto', str(self.raiz), *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def _ler_pty(self, mestre, prazo):
        saida = bytearray()
        fim = time.monotonic() + prazo
        while time.monotonic() < fim:
            pronto, _, _ = select.select([mestre], [], [], 0.05)
            if not pronto:
                continue
            try:
                bloco = os.read(mestre, 4096)
            except OSError:
                break
            if not bloco:
                break
            saida.extend(bloco)
        return saida.decode('utf-8', 'replace')

    # --- Item 1: --janela em falha mostra motivo e espera Enter ---------------

    def test_1_janela_com_erro_mostra_motivo_e_espera_enter(self):
        mestre, escravo = pty.openpty()
        env = self.env_base(WAYLAND_DISPLAY='wayland-teste')
        proc = subprocess.Popen(
            [str(self.core / 'bin/jangada-agente'), '--janela', '--projeto', str(self.raiz),
             '--perfil', 'perfil-inexistente', '--nome', 'falha-janela'],
            env=env,
            stdin=escravo,
            stdout=escravo,
            stderr=escravo,
            close_fds=True,
        )
        os.close(escravo)
        try:
            saida = bytearray()
            limite = time.monotonic() + 5
            while time.monotonic() < limite:
                pronto, _, _ = select.select([mestre], [], [], 0.05)
                if pronto:
                    try:
                        bloco = os.read(mestre, 4096)
                    except OSError:
                        break
                    if not bloco:
                        break
                    saida.extend(bloco)
                    if b'Enter' in saida:
                        break
                elif proc.poll() is not None:
                    break
            texto = saida.decode('utf-8', 'replace')
            self.assertIsNone(proc.poll(), f'janela fechou antes do Enter; saída: {texto!r}')
            self.assertIn('perfil não encontrado', texto)
            self.assertIn('Enter', texto)
            os.write(mestre, b'\n')
            rc = proc.wait(timeout=5)
            self.assertNotEqual(rc, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            os.close(mestre)

    def test_1_janela_sem_terminal_na_entrada_nao_espera(self):
        self.limpar_logs()
        env = self.env_base(WAYLAND_DISPLAY='wayland-teste')
        res = subprocess.run(
            [str(self.core / 'bin/jangada-agente'), '--janela', '--projeto', str(self.raiz),
             '--perfil', 'perfil-inexistente', '--nome', 'sem-tty'],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn('perfil não encontrado', res.stderr)
        self.assertNotIn('Enter', res.stdout + res.stderr)

    def test_1_janela_abertura_ok_nao_espera_e_mantem_saida(self):
        self.cotas({'conta1': 80, 'conta2': 20})
        mestre, escravo = pty.openpty()
        env = self.env_base(WAYLAND_DISPLAY='wayland-teste')
        proc = subprocess.Popen(
            [str(self.core / 'bin/jangada-agente'), '--janela', '--projeto', str(self.raiz),
             '--agente', 'agy', '--nome', 'ok-janela'],
            env=env,
            stdin=escravo,
            stdout=escravo,
            stderr=escravo,
            close_fds=True,
        )
        os.close(escravo)
        try:
            rc = proc.wait(timeout=10)
            texto = self._ler_pty(mestre, 0.2)
            self.assertEqual(rc, 0, texto)
            self.assertIn('conta do agy: conta1 (gemini 80%, medido às 11:50)', texto)
            self.assertNotIn('Enter', texto)
            self.assertTrue((self.tmp / 'tmux.attach').exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            os.close(mestre)

    def test_1_janela_saida_do_tmux_nao_espera_enter(self):
        self.cotas({'conta1': 80, 'conta2': 20})
        mestre, escravo = pty.openpty()
        env = self.env_base(WAYLAND_DISPLAY='wayland-teste', FALSO_ATTACH_RC='1')
        proc = subprocess.Popen(
            [str(self.core / 'bin/jangada-agente'), '--janela', '--projeto', str(self.raiz),
             '--agente', 'agy', '--nome', 'apos-sessao'],
            env=env,
            stdin=escravo,
            stdout=escravo,
            stderr=escravo,
            close_fds=True,
        )
        os.close(escravo)
        try:
            rc = proc.wait(timeout=10)
            texto = self._ler_pty(mestre, 0.2)
            self.assertEqual(rc, 1)
            self.assertNotIn('Enter', texto)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            os.close(mestre)

    def test_1_janela_erro_apos_worktree_desfaz_e_espera_enter(self):
        self.cotas({'conta1': 50, 'conta2': 90})
        self.modelos('conta1', ['gemini-4-hydrogen-high'])
        self.modelos('conta2', ['gemini-4-hydrogen-high'])
        mestre, escravo = pty.openpty()
        env = self.env_base(WAYLAND_DISPLAY='wayland-teste')
        proc = subprocess.Popen(
            [str(self.core / 'bin/jangada-agente'), '--janela', '--projeto', str(self.raiz),
             '--agente', 'agy', '--nome', 'falha-cat'],
            env=env,
            stdin=escravo,
            stdout=escravo,
            stderr=escravo,
            close_fds=True,
        )
        os.close(escravo)
        try:
            saida = bytearray()
            limite = time.monotonic() + 10
            while time.monotonic() < limite:
                pronto, _, _ = select.select([mestre], [], [], 0.05)
                if pronto:
                    try:
                        bloco = os.read(mestre, 4096)
                    except OSError:
                        break
                    if not bloco:
                        break
                    saida.extend(bloco)
                    if b'Enter' in saida:
                        break
                elif proc.poll() is not None:
                    break
            texto = saida.decode('utf-8', 'replace')
            self.assertIsNone(proc.poll(), f'janela fechou antes do Enter; saída: {texto!r}')
            self.assertIn('nas contas tentadas (conta2, conta1)', texto)
            self.assertFalse((self.wts / 'falha-cat').exists())
            os.write(mestre, b'\n')
            self.assertNotEqual(proc.wait(timeout=5), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            os.close(mestre)

    # --- Item 2: autor agy tenta próxima conta confiável na ordem de saldo ----

    def test_2_auto_tenta_proxima_conta_confiavel_sem_trocar_modelo(self):
        self.catalogo(['conta1', 'conta2', 'conta3'])
        self.confia('conta1', True)
        self.confia('conta2', True)
        self.confia('conta3', False)
        self.cotas({'conta1': 50, 'conta2': 90, 'conta3': 99})
        self.modelos('conta1', ['gemini-4-neon-high'])
        self.modelos('conta2', ['gemini-4-hydrogen-high'])
        self.modelos('conta3', ['gemini-4-neon-high'])

        res = self.abrir('--agente', 'agy', '--nome', 'troca')
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual((self.tmp / 'isolar').read_text(encoding='utf-8'), 'conta1|nativo')
        tentadas = (self.tmp / 'agy.models.log').read_text(encoding='utf-8').splitlines()
        self.assertEqual(tentadas, ['conta2', 'conta1'])
        self.assertIn('conta do agy: conta1 (gemini 50%, medido às 11:50; gemini-4-neon-high ausente em conta2)', res.stdout)
        reg = json.loads((self.estado / 'revisoes/app--troca.json').read_text(encoding='utf-8'))
        self.assertEqual(reg['conta_agy'], 'conta1')
        self.assertEqual(reg['modelos_tarefa']['autor']['modelo'], 'gemini-4-neon-high')
        args = (self.tmp / 'agy.args').read_bytes().decode('utf-8').split('\0')
        self.assertEqual(args[:2], ['--model', 'gemini-4-neon-high'])

    def test_2_auto_primeira_conta_com_modelo_mantem_saida_da_base(self):
        self.cotas({'conta1': 50, 'conta2': 90})
        self.modelos('conta1', ['gemini-4-neon-high'])
        self.modelos('conta2', ['gemini-4-neon-high'])

        res = self.abrir('--agente', 'agy', '--nome', 'direta')
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(res.stdout.splitlines(), ['conta do agy: conta2 (gemini 90%, medido às 11:50)'])
        tentadas = (self.tmp / 'agy.models.log').read_text(encoding='utf-8').splitlines()
        self.assertEqual(tentadas, ['conta2'])

    def test_2_auto_nenhuma_com_modelo_nomeia_contas_tentadas(self):
        self.catalogo(['conta1', 'conta2', 'conta3'])
        self.confia('conta1', True)
        self.confia('conta2', True)
        self.confia('conta3', False)
        self.cotas({'conta1': 40, 'conta2': 80, 'conta3': 99})
        self.modelos('conta1', ['gemini-4-hydrogen-high'])
        self.modelos('conta2', ['gemini-4-hydrogen-high'])
        self.modelos('conta3', ['gemini-4-neon-high'])

        res = self.abrir('--agente', 'agy', '--nome', 'nenhuma')
        self.assertNotEqual(res.returncode, 0)
        erro = [l for l in res.stderr.splitlines() if l.startswith('jangada-agente:')]
        self.assertEqual(len(erro), 1, res.stderr)
        self.assertIn('conta2, conta1', erro[0])
        self.assertNotIn('conta3', erro[0])
        self.assertIn('gemini-4-neon-high', erro[0])
        self.assertFalse((self.wts / 'nenhuma').exists())
        self.assertFalse((self.estado / 'revisoes/app--nenhuma.json').exists())
        tentadas = (self.tmp / 'agy.models.log').read_text(encoding='utf-8').splitlines()
        self.assertEqual(tentadas, ['conta2', 'conta1'])

    def test_2_auto_catalogo_indisponivel_e_tres_contas_em_ordem(self):
        self.catalogo(['conta1', 'conta2', 'conta3'])
        for c in ('conta1', 'conta2', 'conta3'):
            self.confia(c, True)
        self.cotas({'conta2': 60, 'conta3': 90})
        (self.tmp / 'sem-catalogo-conta3').write_text('', encoding='utf-8')
        self.modelos('conta2', ['gemini-4-hydrogen-high'])
        self.modelos('conta1', ['gemini-4-neon-high'])

        res = self.abrir('--agente', 'agy', '--nome', 'tres')
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(
            (self.tmp / 'agy.models.log').read_text(encoding='utf-8').splitlines(),
            ['conta3', 'conta2', 'conta1'],
        )
        self.assertEqual((self.tmp / 'isolar').read_text(encoding='utf-8'), 'conta1|nativo')
        self.assertIn(
            'conta do agy: conta1 (sem medida; gemini-4-neon-high ausente ou catálogo indisponível em conta3, conta2)',
            res.stdout,
        )
        (self.tmp / 'sem-catalogo-conta3').unlink()

    def test_2_conta_fixa_por_opcao_ou_ambiente_nao_troca(self):
        self.cotas({'conta1': 50, 'conta2': 90})
        self.modelos('conta1', ['gemini-4-neon-high'])
        self.modelos('conta2', ['gemini-4-hydrogen-high'])

        res_opt = self.abrir('--agente', 'agy', '--nome', 'fixa-opt', '--conta-agy', 'conta2')
        self.assertNotEqual(res_opt.returncode, 0)
        self.assertIn('gemini-4-neon-high ausente do catálogo do agy na conta conta2', res_opt.stderr)
        self.assertEqual((self.tmp / 'agy.models.log').read_text(encoding='utf-8').splitlines(), ['conta2'])
        self.assertFalse((self.wts / 'fixa-opt').exists())

        res_env = self.abrir('--agente', 'agy', '--nome', 'fixa-env', extra_env={'JANGADA_AGY_CONTA': 'conta2'})
        self.assertNotEqual(res_env.returncode, 0)
        self.assertIn('gemini-4-neon-high ausente do catálogo do agy na conta conta2', res_env.stderr)
        self.assertEqual((self.tmp / 'agy.models.log').read_text(encoding='utf-8').splitlines(), ['conta2'])
        self.assertFalse((self.wts / 'fixa-env').exists())

    def test_2_ajuda_mostra_paragrafo_das_contas_por_inteiro(self):
        res = subprocess.run(
            [str(self.core / 'bin/jangada-agente'), '--ajuda'],
            env=self.env_base(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(res.stdout.rstrip().endswith('Sem catálogo, nada muda.'), res.stdout)

    # --- Item 3: preparar_isolamento tolera só arquivo que sumiu antes do lstat

    def test_3_preparar_isolamento_tolera_arquivo_apagado_entre_listagem_e_leitura(self):
        estado = self.tmp / 'estado-isolamento'
        alvo = estado / 'revisoes/.tmp/.tmp-corrida'
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text('temporario', encoding='utf-8')
        orig_rglob = Path.rglob
        apagou = False

        def rglob_com_remocao(pasta, padrao):
            nonlocal apagou
            for caminho in orig_rglob(pasta, padrao):
                if caminho == alvo:
                    alvo.unlink()
                    apagou = True
                yield caminho

        with patch.object(confianca, 'isolado', lambda: False), \
             patch.object(Path, 'rglob', rglob_com_remocao):
            confianca.preparar_isolamento(estado)
        self.assertTrue(apagou)

    def test_3_preparar_isolamento_continua_recusando_link_fifo_hardlink_dono_e_erro(self):
        with patch.object(confianca, 'isolado', lambda: False):
            # Link simbólico válido e quebrado continuam recusados (mesmo após arquivo sumir).
            for nome, destino in (('valido', self.tmp / 'fora'), ('quebrado', self.tmp / 'inexistente')):
                with self.subTest(link=nome):
                    estado = self.tmp / f'estado-link-{nome}'
                    (estado / 'revisoes').mkdir(parents=True, exist_ok=True)
                    if nome == 'valido':
                        destino.write_text('x', encoding='utf-8')
                    (estado / 'revisoes/atalho').symlink_to(destino)
                    with self.assertRaisesRegex(ValueError, 'ligação ou canal'):
                        confianca.preparar_isolamento(estado)

            # Link simbólico junto com arquivo apagado no mesmo rglob continua recusado.
            estado_misto = self.tmp / 'estado-misto'
            (estado_misto / 'revisoes/.tmp').mkdir(parents=True, exist_ok=True)
            temporario = estado_misto / 'revisoes/.tmp/.tmp-sumiu'
            temporario.write_text('t', encoding='utf-8')
            (estado_misto / 'revisoes/link-real').symlink_to(self.tmp / 'fora')
            orig_rglob = Path.rglob

            def rglob_misto(pasta, padrao):
                for caminho in orig_rglob(pasta, padrao):
                    if caminho == temporario:
                        temporario.unlink()
                    yield caminho

            with patch.object(Path, 'rglob', rglob_misto):
                with self.assertRaisesRegex(ValueError, 'ligação ou canal'):
                    confianca.preparar_isolamento(estado_misto)

            # FIFO continua recusado.
            estado_fifo = self.tmp / 'estado-fifo'
            (estado_fifo / 'revisoes').mkdir(parents=True, exist_ok=True)
            os.mkfifo(estado_fifo / 'revisoes/canal')
            with self.assertRaisesRegex(ValueError, 'ligação ou canal'):
                confianca.preparar_isolamento(estado_fifo)

            # Ligação física (hardlink) continua recusada.
            estado_hl = self.tmp / 'estado-hardlink'
            (estado_hl / 'revisoes').mkdir(parents=True, exist_ok=True)
            arq = estado_hl / 'revisoes/reg.json'
            arq.write_text('{}', encoding='utf-8')
            os.link(arq, self.tmp / 'alias-hl.json')
            with self.assertRaisesRegex(ValueError, 'ligação adicional'):
                confianca.preparar_isolamento(estado_hl)

            # Outro erro no lstat (PermissionError) continua recusando.
            estado_perm = self.tmp / 'estado-perm'
            (estado_perm / 'revisoes').mkdir(parents=True, exist_ok=True)
            alvo = estado_perm / 'revisoes/arq.json'
            alvo.write_text('{}', encoding='utf-8')
            orig_lstat = Path.lstat

            def lstat_erro(caminho):
                if caminho == alvo:
                    raise PermissionError('sem permissão')
                return orig_lstat(caminho)

            with patch.object(Path, 'lstat', lstat_erro):
                with self.assertRaises(PermissionError):
                    confianca.preparar_isolamento(estado_perm)

            # Dono errado em pasta de entrega continua recusando.
            estado_dono = self.tmp / 'estado-dono'
            (estado_dono / 'fotos').mkdir(parents=True, exist_ok=True)
            real_stat = (estado_dono / 'fotos').lstat()
            falso_stat = os.stat_result((
                real_stat.st_mode, real_stat.st_ino, real_stat.st_dev,
                real_stat.st_nlink, real_stat.st_uid + 1, real_stat.st_gid,
                real_stat.st_size, real_stat.st_atime, real_stat.st_mtime, real_stat.st_ctime,
            ))

            def lstat_dono(caminho):
                if caminho == estado_dono / 'fotos':
                    return falso_stat
                return orig_lstat(caminho)

            with patch.object(Path, 'lstat', lstat_dono):
                with self.assertRaisesRegex(ValueError, 'outro usuário'):
                    confianca.preparar_isolamento(estado_dono)


if __name__ == '__main__':
    unittest.main(verbosity=2)
