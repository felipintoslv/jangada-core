"""Prazos do Git de fora, com configuração, estado e servidor tmux próprios."""

import ambiente
import isolamento
import ast
import json
import os
import re
from pathlib import Path
import shutil
import signal
import statistics
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

CORE = Path(__file__).resolve().parents[1]
REAL = '--tmux-real' in sys.argv
if REAL:
    sys.argv.remove('--tmux-real')


def git_em_shell(texto):
    """Linhas com Git em posição de comando, respeitando aspas e substituições."""
    encontrados = []
    palavra = ''
    linha, linha_palavra = 1, 1
    inicio, aspas, prefixo = True, '', ''
    pilha = []
    i = 0

    def concluir():
        nonlocal palavra, inicio, prefixo
        if not palavra:
            return
        if inicio:
            if palavra == 'git':
                encontrados.append(linha_palavra)
                inicio, prefixo = False, ''
            elif palavra in {'if', 'then', 'else', 'do', 'while', 'until', '!', 'exec'}:
                pass
            elif palavra in {'timeout', 'env', 'command'}:
                prefixo = palavra
            elif prefixo and (palavra.startswith(('-', '$')) or re.fullmatch(r'[0-9.]+[smhd]?', palavra)):
                if prefixo == 'command' and palavra in {'-v', '-V'}:
                    inicio, prefixo = False, ''
            elif not re.match(r'[A-Za-z_][A-Za-z_0-9]*=', palavra):
                inicio, prefixo = False, ''
        palavra = ''

    while i < len(texto):
        c = texto[i]
        if c == '\\' and aspas != "'" and i + 1 < len(texto):
            seguinte = texto[i + 1]
            if seguinte == '\n':
                linha += 1
            else:
                if not palavra:
                    linha_palavra = linha
                palavra += seguinte
            i += 2
            continue
        if c == '#' and not aspas and not palavra:
            fim = texto.find('\n', i)
            i = len(texto) if fim < 0 else fim
            continue
        substituicao = aspas != "'" and texto[i:i + 2] == '$('
        abre_grupo = not aspas and c == '('
        abre_crase = aspas != "'" and c == '`' and (not pilha or pilha[-1][0] != '`')
        if substituicao or abre_grupo or abre_crase:
            if abre_grupo:
                concluir()
            pilha.append(('`' if abre_crase else ')', inicio, aspas, prefixo, palavra, linha_palavra))
            inicio, aspas, prefixo, palavra = True, '', '', ''
            i += 2 if substituicao else 1
            continue
        if pilha and not aspas and c == pilha[-1][0]:
            concluir()
            _, inicio, aspas, prefixo, palavra, linha_palavra = pilha.pop()
            palavra += 'substituicao'
        elif not aspas and c == ')':
            concluir()
            inicio, prefixo = True, ''
        elif c in ('"', "'"):
            if aspas == c:
                aspas = ''
            elif not aspas:
                if not palavra:
                    linha_palavra = linha
                aspas = c
            else:
                palavra += c
        elif not aspas and c in ' \t\r\n;&|{}':
            concluir()
            if c in '\n;&|{':
                inicio, prefixo = True, ''
            if c == '\n':
                linha += 1
        else:
            if not palavra:
                linha_palavra = linha
            palavra += c
            if c == '\n':
                linha += 1
        i += 1
    concluir()
    return sorted(set(encontrados))


class Ambiente:
    def __init__(self, real=False):
        self.tmp = tempfile.TemporaryDirectory(prefix='jangada-git-prazo-')
        self.pasta = Path(self.tmp.name)
        self.config = self.pasta / 'config/jangada'
        self.estado = self.pasta / 'estado/jangada'
        self.raiz = self.pasta / 'projetos/proj'
        self.clones = self.pasta / 'clones'
        self.socket = 'iso06-' + self.pasta.name
        self.real = real
        self.paineis = {}
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(('JANGADA_', 'GIT_', 'LC_'))
                    and k not in ('TMUX', 'LANGUAGE', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR')}
        self.env.update(HOME=str(self.pasta / 'casa'), XDG_CONFIG_HOME=str(self.config.parent),
                        XDG_STATE_HOME=str(self.estado.parent), LC_ALL='C.UTF-8',
                        GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
                        GIT_AUTHOR_NAME='Teste', GIT_AUTHOR_EMAIL='teste@example.invalid',
                        GIT_COMMITTER_NAME='Teste', GIT_COMMITTER_EMAIL='teste@example.invalid',
                        JANGADA_CORE_PATH=str(CORE))
        for p in (self.config, self.estado / 'agentes', self.estado / 'revisoes',
                  self.raiz, self.clones, self.pasta / 'casa', self.pasta / 'bin'):
            p.mkdir(parents=True, exist_ok=True)
        self.configurar()
        tmux = shutil.which('tmux')
        if not tmux:
            raise RuntimeError('tmux ausente')
        self.tmux = [tmux, '-L', self.socket, '-f', '/dev/null']
        inv = self.pasta / 'bin/tmux'
        if real:
            inv.write_text('#!/bin/bash\nshift 2\nexec ' + tmux + ' -L ' + self.socket + ' "$@"\n')
        else:
            inv.write_text('#!/bin/bash\ncase " $* " in\n'
                           ' *" has-session "*) exit 1 ;;\n'
                           ' *" list-sessions "*) exit 0 ;;\n'
                           ' *" kill-session "*) echo encerrada >>"$HOME/mortas" ;;\n'
                           'esac\n')
        inv.chmod(0o700)
        self.env['PATH'] = str(inv.parent) + ':' + self.env['PATH']
        for provedor in ('claude', 'codex', 'agy'):
            p = inv.parent / provedor
            p.write_text('#!/bin/bash\necho chamado >>"$HOME/provedor-chamado"\nexit 93\n')
            p.chmod(0o700)
        self.git(self.raiz, 'init', '-q', '-b', 'main')
        (self.raiz / 'dado').write_text('base\n')
        self.git(self.raiz, 'add', '-A')
        self.git(self.raiz, 'commit', '-qm', 'início')

    def configurar(self, prazo='600'):
        (self.config / 'jangada.conf').write_text(
            f'JANGADA_PROJETOS={self.raiz.parent}\nJANGADA_WORKTREES={self.clones}\n'
            f'JANGADA_REPO={self.raiz}\nJANGADA_GIT_PRAZO={prazo}\n')

    def aprovar(self, s, pasta):
        cabeca = self.git(pasta, 'rev-parse', 'HEAD')
        marca = dict(cabeca=cabeca, num=1, limpo=True, base='main',
                     base_sha=self.git(self.raiz, 'rev-parse', 'main'), candidate_sha=cabeca,
                     candidate_tree=self.git(pasta, 'rev-parse', 'HEAD^{tree}'),
                     reviewer='codex', author='claude', local_verified=True, independent=True)
        nome = self.estado / 'revisoes' / ('validacao-' + s)
        nome.with_suffix('.aprovado').write_text(json.dumps(marca))
        Path(str(nome) + '-r1.contexto.json').write_text(json.dumps(marca))
        Path(str(nome) + '-r1.md').write_text('STATUS: APROVADO\nParecer fictício deste teste.\n')
        return marca

    def prazo_curto(self):
        self.configurar('1')
        real_timeout = shutil.which('timeout')
        p = self.pasta / 'bin/timeout'
        p.write_text('#!/bin/bash\nprintf "%s\\n" "$2" >>"$HOME/prazos"\n'
                     'shift 2\nexec ' + real_timeout + ' --kill-after=2 1 "$@"\n')
        p.chmod(0o700)

    def rodar(self, args, entrada=None, prazo=20, cwd=None):
        p = subprocess.Popen(args, cwd=cwd or self.raiz, env=self.env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, start_new_session=True)
        try:
            out, err = p.communicate(entrada, timeout=prazo)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            raise
        finally:
            for cano in (p.stdin, p.stdout, p.stderr):
                if cano is not None:
                    cano.close()
        return subprocess.CompletedProcess(args, p.returncode, out, err)

    def git(self, pasta, *args):
        p = self.rodar(['git', '-C', str(pasta), *args])
        if p.returncode:
            raise AssertionError(p.stderr.decode(errors='replace'))
        return p.stdout.strip().decode()

    def shell(self, texto, *args, **kw):
        return self.rodar(['bash', '-c', 'source "$1/bin/jangada-config"; ' + texto,
                          '_', str(CORE), *map(str, args)], **kw)

    def sessao(self, nome, antiga=False):
        s = 'proj--' + nome
        clone = self.clones / 'proj' / nome
        inicio = self.git(self.raiz, 'rev-parse', 'HEAD')
        if antiga:
            self.git(self.raiz, 'worktree', 'add', '-qb', 'agente/' + nome, str(clone), 'main')
        else:
            self.git(self.raiz, 'branch', 'agente/' + nome)
            p = self.shell('jangada_clone_criar "$2" "$3" "$4" "$5" main "$5"',
                           self.raiz, clone, 'agente/' + nome, inicio)
            if p.returncode:
                raise AssertionError(p.stderr.decode(errors='replace'))
        registro = dict(sessao=s, raiz=str(self.raiz), worktree=str(clone), dir=str(clone),
                        ramo='agente/' + nome, base='main', agente='claude', revisor='codex',
                        inicio=inicio, desde='2026-12-27T10:00:00-03:00', estado='trabalhando')
        (self.estado / 'revisoes' / (s + '.json')).write_text(json.dumps(registro))
        (self.estado / 'agentes' / (s + '.json')).write_text(json.dumps(registro))
        if self.real:
            p = self.rodar([*self.tmux, 'new-session', '-d', '-P', '-F', '#{pane_id}', '-s', s, 'sleep 300'])
            if p.returncode:
                raise AssertionError(p.stderr.decode(errors='replace'))
            self.paineis[s] = p.stdout.decode().strip()
        return s, clone

    def fechar(self):
        if self.real:
            subprocess.run([*self.tmux, 'kill-server'], capture_output=True, env=self.env)
        self.tmp.cleanup()

    def preparar_separado(self, sessao):
        self.env['JANGADA_SESSAO'] = sessao
        inicial = self.pasta / 'bash-inicial'
        inicial.write_text('set +o pipefail\ncase ${BASH_EXECUTION_STRING:-} in\n'
                           ' *limpar*) printf "%s\\n" "$BASHPID" >"$HOME/separado.pid" ;;\nesac\n')
        self.env['BASH_ENV'] = str(inicial)

    def parar_separado(self):
        marcador = self.pasta / 'casa/separado.pid'
        if marcador.exists():
            try:
                os.killpg(int(marcador.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass

    def esperar_separado(self, sessao, prazo=8):
        marcador = self.pasta / 'casa/separado.pid'
        fim = time.monotonic() + prazo
        while time.monotonic() < fim:
            try:
                pid = int(marcador.read_text())
                estado = Path(f'/proc/{pid}/stat').read_text().split(') ')[1][0]
                if estado == 'Z':
                    break
            except (FileNotFoundError, ProcessLookupError):
                if marcador.exists():
                    break
            except ValueError:
                pass
            time.sleep(.02)
        else:
            raise AssertionError('encerramento separado não terminou no prazo do teste')
        return (self.estado / 'agentes' / ('fim-' + sessao + '.log')).read_text()

    def core_falso(self):
        core = self.pasta / 'core'
        for nome in ('bin', 'nucleo', 'orquestracao', 'delegacao', 'provedores', 'agentes'):
            shutil.copytree(CORE / nome, core / nome, ignore=shutil.ignore_patterns('__pycache__'))
        for nome, texto in (
                ('jangada-projeto', '#!/bin/sh\necho "{\\"execucao\\":\\"exe-0123456789abcdef\\"}"\n'),
                ('jangada-isolar', '#!/bin/sh\nexit 1\n')):
            (core / 'bin' / nome).write_text(texto)
        for nome in ('orquestracao/confianca.py', 'nucleo/hook_agy.py'):
            p = core / nome
            p.write_text(re.sub(r'(?m)^(def isolado\(.*\):\n)', r'\1    return False\n', p.read_text()))
        self.env['JANGADA_CORE_PATH'] = str(core)
        return core


def medir():
    a = Ambiente(real=True)
    try:
        for n in range(5):
            a.sessao('medida' + str(n))
        for nome, cmd, repeticoes in (
                ('git_direto', ['git', '-C', str(a.raiz), 'rev-parse', 'HEAD'], 50),
                ('git_central', ['bash', '-c', 'source "$1/bin/jangada-config"; '
                 'for ((i=0;i<50;i++)); do jangada_git_seguro -C "$2" rev-parse HEAD; done',
                 '_', str(CORE), str(a.raiz)], 5),
                ('agentes_5_sessoes', [str(CORE / 'bin/jangada-agentes'), '--lista'], 20)):
            tempos = []
            for _ in range(repeticoes):
                inicio = time.monotonic()
                p = a.rodar(cmd)
                if p.returncode:
                    raise AssertionError(p.stderr.decode(errors='replace'))
                tempos.append((time.monotonic() - inicio) / (50 if nome == 'git_central' else 1))
            print(json.dumps(dict(medida=nome, mediana_ms=round(statistics.median(tempos)*1000, 3),
                                  max_ms=round(max(tempos)*1000, 3))), flush=True)
    finally:
        a.fechar()


class Prazos(unittest.TestCase):
    def setUp(self):
        self.a = Ambiente()
        self.addCleanup(self.a.fechar)

    def prazo_curto(self):
        self.a.prazo_curto()

    def test_configuracao_so_do_arquivo(self):
        self.a.env['JANGADA_GIT_PRAZO'] = '1'
        for valor, esperado in (('600', '600'), ('17', '17'), ('0', '600'),
                                ('-1', '600'), ('x', '600'), ('1.5', '600'),
                                ('99999999999999999999', '600')):
            with self.subTest(valor=valor):
                self.a.configurar(valor)
                p = self.a.shell('printf "%s" "$JANGADA_GIT_PRAZO"')
                self.assertEqual(p.stdout.decode(), esperado)
        self.a.configurar()
        (self.a.config / 'jangada.conf').write_text('')
        self.assertEqual(self.a.shell('printf "%s" "$JANGADA_GIT_PRAZO"').stdout, b'600')

    def test_fifo_no_git_e_memoria(self):
        self.prazo_curto()
        head = self.a.raiz / '.git/HEAD'
        head.unlink()
        os.mkfifo(head)
        p = self.a.shell('jangada_git_seguro -C "$2" rev-parse HEAD', self.a.raiz, prazo=5)
        self.assertIn(p.returncode, (124, 137))
        self.assertIn(str(self.a.raiz).encode(), p.stderr)
        self.assertIn(b'prazo', p.stderr)
        self.assertEqual((self.a.pasta / 'casa/prazos').read_text().strip(), '60')

    def test_config_do_clone_nao_descobre_git_antes_de_conferir_alternates(self):
        _, clone = self.a.sessao('alternates')
        alt = clone / '.git/objects/info/alternates'
        alt.unlink()
        os.mkfifo(alt)
        self.prazo_curto()
        p = self.a.shell('rc=0; jangada_clone_da_raiz "$2" "$3" || rc=$?; '
                         'printf "%s\\n%s" "$rc" "$JANGADA_GIT_MOTIVO"', self.a.raiz, clone, prazo=5)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.startswith(b'2\n'))
        self.assertIn(str(alt).encode(), p.stdout)
        self.assertNotIn(b'prazo', p.stderr)

    def test_pasta_da_mensagem_nao_muda_diretorio_do_git(self):
        config = self.a.pasta / 'config-fifo'
        os.mkfifo(config)
        self.prazo_curto()
        p = self.a.shell('jangada_git_consulta --pasta-mensagem "$2" -C / config --file "$3" --get x.y',
                         self.a.raiz, config, prazo=5)
        self.assertIn(p.returncode, (124, 137))
        self.assertIn(str(self.a.raiz).encode(), p.stderr)

    def test_limite_de_dados_sem_limitar_mapeamento(self):
        p = self.a.pasta / 'bin/git'
        p.write_text('#!/bin/bash\nprintf "%s %s" "$(ulimit -d)" "$(ulimit -v)"\n')
        p.chmod(0o700)
        p = self.a.shell('jangada_git_seguro -C "$2" status', self.a.raiz)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b'4194304 unlimited')

    def test_limite_menor_e_mantido(self):
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/bin/bash\nprintf "%s %s" "$(ulimit -Sd)" "$(ulimit -Hd)"\n')
        git.chmod(0o700)
        p = self.a.shell('ulimit -d 1048576; jangada_git_seguro -C "$2" status', self.a.raiz)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b'1048576 1048576')
        self.assertEqual(p.stderr, b'')

    def test_consulta_calada_e_erros_de_operacao_visiveis(self):
        for args in (('config', '--get', 'inexistente.chave'),
                     ('rev-parse', '--verify', '--quiet', 'refs/heads/inexistente')):
            with self.subTest(args=args):
                p = self.a.shell('jangada_git_consulta -C "$2" "${@:3}"', self.a.raiz, *args)
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual((p.stdout, p.stderr), (b'', b''))
        p = self.a.shell('jangada_git_seguro -C "$2" fetch . refs/heads/inexistente', self.a.raiz)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'fatal:', p.stderr)
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/bin/bash\nprintf "fatal: erro guardado\\n" >&2\nexit 128\n')
        git.chmod(0o700)
        p = self.a.shell('jangada_git_consulta -C "$2" rev-parse HEAD', self.a.raiz)
        self.assertEqual(p.returncode, 128)
        self.assertEqual(p.stderr, b'')
        for comando in ('rebase', 'fetch'):
            p = self.a.shell('jangada_git_seguro -C "$2" "$3"', self.a.raiz, comando)
            self.assertEqual(p.returncode, 128)
            self.assertIn(b'fatal: erro guardado', p.stderr)
        git.write_text('#!/bin/bash\nprintf "aviso de sucesso\\n" >&2\nexit 0\n')
        p = self.a.shell('jangada_git_seguro -C "$2" status', self.a.raiz)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stderr, b'aviso de sucesso\n')
        git.write_text('#!/bin/bash\nprintf "erro guardado\\n" >&2\nsleep 300\n')
        self.prazo_curto()
        p = self.a.shell('jangada_git_consulta -C "$2" rev-parse HEAD', self.a.raiz, prazo=5)
        self.assertIn(p.returncode, (124, 137))
        self.assertIn(b'erro guardado', p.stderr)
        self.assertIn(b'prazo', p.stderr)

    def test_pasta_sem_git_mantem_saida_da_base(self):
        pasta = self.a.pasta / 'sem-git'
        pasta.mkdir()
        (self.a.pasta / 'bin/tmux').write_text('#!/bin/bash\nexit 0\n')
        copia = dict(sessao='sem-git', raiz=str(pasta), worktree='', agente='claude',
                     revisor='codex', delegar='local')
        (self.a.estado / 'revisoes/sem-git.json').write_text(json.dumps(copia))
        # O tmux fictício só anexa: nenhum processo de provedor é aberto.
        casos = (
            (['jangada-agente', '--projeto', str(pasta), '--delegacao', 'local', '--revisor', 'codex'], 0, ''),
            (['jangada-validar', str(pasta)], 1, f'jangada-validar: {pasta} não é um repositório git\n'),
        )
        for comando, retorno, erro in casos:
            with self.subTest(comando=comando[0]):
                p = self.a.rodar([str(CORE / 'bin' / comando[0]), *comando[1:]], prazo=10, cwd=pasta)
                self.assertEqual(p.returncode, retorno, (p.stdout, p.stderr))
                self.assertEqual(p.stdout, b'')
                self.assertEqual(p.stderr, erro.encode())
        self.assertFalse((self.a.pasta / 'casa/provedor-chamado').exists())

    def test_previa_fzf_em_zsh_chama_bash_e_mantem_listagem(self):
        zsh = shutil.which('zsh')
        if not zsh:
            self.skipTest('zsh ausente')
        escolhida = self.a.raiz.parent / "pasta com 'aspas"
        self.a.git(self.a.raiz, 'clone', '-q', str(self.a.raiz), str(escolhida))
        fzf = self.a.pasta / 'bin/fzf'
        fzf.write_text('#!/usr/bin/python3\nimport os, shlex, subprocess, sys\n'
                       'sys.stdin.read()\n'
                       'previa = sys.argv[sys.argv.index("--preview") + 1]\n'
                       'previa = previa.replace("{}", shlex.quote(' + repr(str(escolhida)) + '))\n'
                       'p = subprocess.run([' + repr(zsh) + ', "-c", previa], capture_output=True)\n'
                       'open(os.environ["HOME"] + "/previa.out", "wb").write(p.stdout)\n'
                       'open(os.environ["HOME"] + "/previa.err", "wb").write(p.stderr)\n'
                       'sys.exit(p.returncode)\n')
        fzf.chmod(0o700)
        p = self.a.rodar([str(CORE / 'bin/jangada-agente')], prazo=10)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertEqual((self.a.pasta / 'casa/previa.err').read_bytes(), b'')
        self.assertTrue((self.a.pasta / 'casa/previa.out').read_bytes().endswith(b'\n\ndado\n'))

    def test_aviso_de_muitas_marcas_nao_sofre_sigpipe(self):
        origem = (CORE / 'bin/jangada-validar').read_text()
        inicio = origem.index('\navisar_marcas() {')
        fim = origem.index('\n}', inicio) + 2
        marcador = self.a.pasta / 'leu-tudo'
        texto = ('set -o pipefail; origem_dir="$2"; '
                 'jangada_indice_marcas() { for ((i=0;i<20000;i++)); do '
                 'printf "arquivo-%06d\\0" "$i"; done; touch "$2"; }; ')
        # A marca fora da função distingue corte prematuro de leitura completa.
        texto = texto.replace('touch "$2"', 'touch ' + shlex.quote(str(marcador)))
        p = self.a.shell(texto + origem[inicio:fim] + '\navisar_marcas', self.a.raiz)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(marcador.exists())
        aviso = p.stderr.decode().split('ignora: ', 1)[1].rstrip('\n')
        self.assertEqual(len(aviso), 300)

    def test_pacote_maior_que_teto_e_alocacao_recusada(self):
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/usr/bin/python3\nimport mmap, os, resource\n'
                       'assert resource.getrlimit(resource.RLIMIT_DATA) == (4 * 1024**3, 4 * 1024**3)\n'
                       'with open(os.environ["HOME"] + "/pacote", "w+b") as f:\n'
                       ' f.truncate(5 * 1024**3)\n'
                       ' with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:\n'
                       '  assert m[0] == m[-1] == 0\n'
                       'try:\n'
                       ' bytearray(4 * 1024**3)\n'
                       'except MemoryError:\n'
                       ' print("mapeamento aceito, alocação recusada")\n'
                       'else:\n'
                       ' raise AssertionError("limite de dados não aplicado")\n')
        git.chmod(0o700)
        p = self.a.shell('jangada_git_seguro -C "$2" status', self.a.raiz, prazo=5)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(b'aloca', p.stdout)

    def plantar(self, lugar, pasta):
        if lugar == 'HEAD':
            alvo, args = pasta / '.git/HEAD', ['rev-parse', 'HEAD']
        elif lugar == 'packed-refs':
            alvo, args = pasta / '.git/packed-refs', ['for-each-ref']
        elif lugar == 'index':
            alvo, args = pasta / '.git/index', ['ls-files']
        elif lugar == 'shallow':
            alvo, args = pasta / '.git/shallow', ['rev-list', 'HEAD']
        elif lugar == 'objeto':
            (pasta / 'local').write_text('objeto próprio do autor\n')
            self.a.git(pasta, 'add', 'local')
            self.a.git(pasta, 'commit', '-qm', 'objeto local')
            sha = self.a.git(pasta, 'rev-parse', 'HEAD:local')
            alvo, args = pasta / '.git/objects' / sha[:2] / sha[2:], ['cat-file', 'blob', sha]
        elif lugar == '.gitignore':
            alvo, args = pasta / '.gitignore', ['status', '--porcelain', '--untracked-files=all']
        elif lugar == 'submodulo':
            sub = pasta / 'sub'
            sub.mkdir()
            self.a.git(sub, 'init', '-q', '-b', 'main')
            (sub / 'dado').write_text('submódulo\n')
            self.a.git(sub, 'add', '-A')
            self.a.git(sub, 'commit', '-qm', 'submódulo')
            (pasta / '.gitmodules').write_text('[submodule "sub"]\n path = sub\n url = ./sub\n')
            self.a.git(pasta, 'add', 'sub', '.gitmodules')
            self.a.git(pasta, 'commit', '-qm', 'adiciona submódulo')
            alvo, args = sub / '.git/HEAD', ['status', '--porcelain', '--ignore-submodules=none']
        else:
            raise AssertionError(lugar)
        if alvo.exists():
            alvo.unlink()
        os.mkfifo(alvo)
        return args

    def test_cada_fifo_prende_git_sem_limite(self):
        for lugar in ('HEAD', 'packed-refs', 'index', 'shallow', 'objeto', '.gitignore', 'submodulo'):
            with self.subTest(lugar=lugar):
                pasta = self.a.pasta / ('original-' + lugar.replace('.', ''))
                self.a.git(self.a.raiz, 'clone', '-q', '--no-hardlinks', str(self.a.raiz), str(pasta))
                args = self.plantar(lugar, pasta)
                with self.assertRaises(subprocess.TimeoutExpired):
                    self.a.rodar(['git', '-C', str(pasta), *args], prazo=.3)
                self.prazo_curto()
                p = self.a.shell('jangada_git_seguro -C "$2" "${@:3}"', pasta, *args, prazo=5)
                self.assertIn(p.returncode, (124, 137), (p.stdout, p.stderr))
                self.assertIn(str(pasta).encode(), p.stderr)

    def test_comandos_recusam_e_encerramento_preserva(self):
        for lugar in ('HEAD', 'packed-refs', 'index', 'shallow', 'objeto', '.gitignore', 'submodulo'):
            with self.subTest(lugar=lugar):
                s, clone = self.a.sessao('fifo' + lugar.replace('.', '').replace('-', '').lower())
                self.plantar(lugar, clone)
                self.prazo_curto()
                raiz_antes = self.a.git(self.a.raiz, 'rev-parse', 'HEAD')
                for comando in ([str(CORE / 'bin/jangada-validar'), str(clone)],
                                [str(CORE / 'bin/jangada-agente-fim'), '--integrar', s]):
                    p = self.a.rodar(comando, prazo=12)
                    self.assertNotEqual(p.returncode, 0, (comando, p.stdout, p.stderr))
                    self.assertIn(str(clone).encode(), p.stdout + p.stderr)
                    self.assertTrue(clone.is_dir())
                    self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'HEAD'), raiz_antes)
                p = self.a.rodar([str(CORE / 'bin/jangada-agentes'), '--lista'], prazo=5)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn(s.encode(), p.stdout)
                arquivos_antes = set((self.a.estado / 'revisoes/arquivo').glob('*.json'))
                p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b'n\n', prazo=12)
                self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
                self.assertTrue((self.a.estado / 'agentes' / (s + '.json')).exists())
                self.assertEqual(set((self.a.estado / 'revisoes/arquivo').glob('*.json')), arquivos_antes)
                p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b's\n', prazo=12)
                if isolamento.sem_autoridade() and b'AUTORIZACAO_RECUSADA' in p.stderr:
                    self.assertNotEqual(p.returncode, 0)
                    self.assertTrue(clone.is_dir())
                    self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
                    isolamento.pular('conclusão do encerramento com FIFO em ' + lugar)
                    continue
                self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
                self.assertIn(b'pasta mantida', p.stderr)
                self.assertTrue(clone.is_dir())
                self.assertFalse((self.a.estado / 'agentes' / (s + '.json')).exists())
                self.assertFalse((self.a.estado / 'revisoes' / (s + '.json')).exists())
                self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'HEAD'), raiz_antes)
                self.assertFalse((self.a.pasta / 'casa/provedor-chamado').exists())

    def test_filho_e_interrupcao_nao_deixam_git_solto(self):
        self.prazo_curto()
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/usr/bin/python3\nimport os, signal, time\n'
                       'pid = os.fork()\n'
                       'if pid == 0:\n'
                       ' signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                       ' open(os.environ["HOME"] + "/filho", "w").write(str(os.getpid()) + " " + str(os.getpgrp()))\n'
                       ' time.sleep(300)\n'
                       'else:\n'
                       ' time.sleep(300)\n')
        git.chmod(0o700)
        for executor, sinal in ((e, s) for e in ('jangada_git_seguro', 'jangada_git_consulta')
                                for s in (None, signal.SIGINT, signal.SIGTERM)):
            with self.subTest(executor=executor, sinal=sinal):
                marcador = self.a.pasta / 'casa/filho'
                marcador.unlink(missing_ok=True)
                p = subprocess.Popen(['bash', '-c', 'source "$1/bin/jangada-config"; '
                                      f'{executor} -C "$2" status',
                                      '_', str(CORE), str(self.a.raiz)], env=self.a.env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     start_new_session=True)
                filho = grupo = None
                try:
                    fim = time.monotonic() + 3
                    while time.monotonic() < fim:
                        try:
                            filho, grupo = map(int, marcador.read_text().split())
                            break
                        except (FileNotFoundError, ValueError):
                            pass
                        time.sleep(.01)
                    self.assertIsNotNone(filho, 'o filho não terminou de gravar sua identidade')
                    if sinal:
                        os.killpg(p.pid, sinal)
                    out, err = p.communicate(timeout=5)
                    self.assertNotEqual(p.returncode, 0, (out, err))
                    fim = time.monotonic() + 2
                    while time.monotonic() < fim:
                        try:
                            estado = Path(f'/proc/{filho}/stat').read_text().split(') ')[1][0]
                        except (FileNotFoundError, ProcessLookupError):
                            break
                        if estado == 'Z':
                            break
                        time.sleep(.01)
                    else:
                        self.fail('filho do git continuou vivo')
                finally:
                    if grupo is not None:
                        try:
                            os.killpg(grupo, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    if p.poll() is None:
                        os.killpg(p.pid, signal.SIGKILL)
                    p.communicate(timeout=5)
                    for cano in (p.stdin, p.stdout, p.stderr):
                        if cano is not None:
                            cano.close()

    def test_classes_e_git_do_dono_sem_limite(self):
        self.prazo_curto()
        self.a.configurar('19')
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/bin/bash\ncat\n')
        git.chmod(0o700)
        comandos = ('status', 'add', 'fetch', 'pack-objects', 'unpack-objects', 'rebase', 'read-tree',
                    'update-index', 'reset', 'diff-files', 'cat-file', 'rev-list', 'log', 'ls-files', 'desconhecido',
                    'rev-parse', 'symbolic-ref', 'show-ref', 'config', 'check-ref-format', 'version', 'var')
        for comando in comandos:
            p = self.a.shell('jangada_git_seguro -c x.y=z -C "$2" "$3"',
                             self.a.raiz, comando, entrada=b'entrada preservada\n')
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout, b'entrada preservada\n')
        prazos = (self.a.pasta / 'casa/prazos').read_text().splitlines()
        self.assertEqual(prazos, ['19'] * 15 + ['60'] * 7)
        p = self.a.shell('jangada_git_do_dono -C "$2" status', self.a.raiz, entrada=b'dono\n')
        self.assertEqual(p.stdout, b'dono\n')
        self.assertEqual((self.a.pasta / 'casa/prazos').read_text().splitlines(), prazos)

    def funcoes_do_fim(self, nomes=('dir_comum', 'fonte_git', 'alternates_da_raiz', 'espelho_git',
                                  'levar_ao_espelho', 'preparar_ramo', 'guardar_ramo'), chamar=True):
        texto = (CORE / 'bin/jangada-agente-fim').read_text()
        funcoes = []
        for nome in nomes:
            inicio = texto.index('\n' + nome + '() {')
            fim = texto.index('\n}', inicio) + 2
            funcoes.append(texto[inicio:fim])
        texto = '\n'.join(funcoes)
        return texto + ('\nraiz="$2"; fonte="$3"; worktree="$3"; ramo="$4"; s="$5"; modo_clone=1; guardar_ramo' if chamar else '')

    def test_r2_comando_inteiro_commit_da_base_fifo(self):
        s, pasta = self.a.sessao('basefifo', antiga=True)
        base = self.a.git(self.a.raiz, 'rev-parse', 'HEAD')
        (pasta / 'entrega').write_text('entrega')
        self.a.git(pasta, 'add', '-A')
        self.a.git(pasta, 'commit', '-qm', 'entrega')
        objeto = self.a.raiz / '.git/objects' / base[:2] / base[2:]
        objeto.unlink()
        os.mkfifo(objeto)
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b'n\n', prazo=5)
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertIn(b'prazo', p.stderr)
        self.assertIn(str(pasta).encode(), p.stderr)
        self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
        self.assertFalse((self.a.pasta / 'casa/mortas').exists())

    def test_r2_regra_estatica_de_leitura_da_raiz(self):
        escritas = {'fetch', 'merge', 'update-ref', 'branch', 'worktree', 'init', 'checkout'}
        falhas = []
        for nome in ('jangada-agente-fim', 'jangada-agentes', 'jangada-validar', 'jangada-config'):
            texto = (CORE / 'bin' / nome).read_text().replace('\\\n', ' ')
            for numero, linha in enumerate(texto.splitlines(), 1):
                if linha.lstrip().startswith(('#', 'jangada_git_do_dono()')):
                    continue
                if re.search(r'\bgit\s+-C\s+"?\$(?:\{)?raiz(?:_[a-z]+)*\b', linha) and not linha.lstrip().startswith(('echo ', 'printf ')):
                    falhas.append(f'bin/{nome}:{numero}: git direto na raiz')
                for chamada in re.finditer(r'\bjangada_git_do_dono\b', linha):
                    args = shlex.shlex(linha[chamada.end():], posix=True, punctuation_chars=';&|()<>{}')
                    args.whitespace_split = True
                    espelho = False
                    comando = ''
                    try:
                        for palavra in args:
                            if palavra in ('-C', '-c', '--git-dir', '--work-tree'):
                                next(args)
                            elif palavra.startswith('--git-dir='):
                                espelho = palavra == '--git-dir=$espelho'
                            elif not palavra.startswith('-'):
                                comando = palavra
                                break
                        if comando == '$@' and espelho:
                            continue
                        if comando not in escritas or (comando == 'worktree' and next(args) != 'remove'):
                            falhas.append(f'bin/{nome}:{numero}: {comando or "executor indireto"}')
                    except (ValueError, StopIteration):
                        falhas.append(f'bin/{nome}:{numero}: chamada não reconhecida')
        self.assertEqual(falhas, [], '\n'.join(falhas))

    def test_demais_git_passam_pelos_executores(self):
        # Cada exceção tem origem protegida, escrita sem leitura hostil, ou roda
        # dentro do isolamento. O restante deve usar um dos executores comuns.
        excecoes = {
            'bin/jangada-config': (
                r'git "\$\{args\[@\]\}"',  # corpos dos dois executores únicos
                r'git -C / config -f "\$JANGADA_CORE_PATH/',  # instalação do dono
                r'git -C / init -q --bare',  # espelho protegido novo
                r'git -C / config --file "\$destino/',  # gravação do clone novo
                r'git -C / check-ref-format',  # não abre repositório
            ),
            'bin/jangada-agente-fim': (
                r'git -C / config -f "\$JANGADA_CORE_PATH/',  # instalação do dono
                r'git -C / check-ref-format',  # não abre repositório
            ),
            'bin/jangada-validar': (
                r'git -C "\$pasta_pedido"',  # cliente dentro do isolamento
                r'git -C / (?:check-ref-format|init)',  # sem repo ou foto nova
                r'git -C "\$(?:foto|foto_exec|dir)"',  # foto protegida ou isolamento
            ),
            'bin/jangada-assinar': (r'--exec ',),  # rebase da cópia do dono
        }
        falhas = []
        excecoes_python = {
            # Cópia instalada do dono, prazo próprio de 5 s e morte do grupo.
            'orquestracao/doctor.py': "comando = ['git', '--no-pager', '--no-optional-locks', '-C', str(self.core)]",
        }
        for arquivo in sorted((CORE / 'bin').glob('jangada*')):
            if not arquivo.is_file():
                continue
            nome = str(arquivo.relative_to(CORE))
            texto = arquivo.read_text()
            linhas = texto.splitlines()
            for linha in git_em_shell(texto):
                if not any(re.search(p, linhas[linha - 1]) for p in excecoes.get(nome, ())):
                    falhas.append(f'{nome}:{linha}: Git fora do executor comum')
            for linha, conteudo in enumerate(linhas, 1):
                if re.search(r'\[\s*["\']git["\']\s*,', conteudo):
                    falhas.append(f'{nome}:{linha}: Git direto em Python embutido')
        for pasta in ('nucleo', 'orquestracao', 'delegacao', 'validacao', 'provedores'):
            for arquivo in sorted((CORE / pasta).glob('*.py')):
                if arquivo == CORE / 'nucleo/git_seguro.py':
                    continue  # executor único do Python
                texto = arquivo.read_text()
                linhas = texto.splitlines()
                arvore = ast.parse(texto)
                docstrings = {id(no.value) for no in ast.walk(arvore)
                              if isinstance(no, ast.Expr) and isinstance(no.value, ast.Constant)}
                for no in ast.walk(arvore):
                    if (isinstance(no, (ast.List, ast.Tuple)) and no.elts
                            and isinstance(no.elts[0], ast.Constant) and no.elts[0].value == 'git'):
                        nome = str(arquivo.relative_to(CORE))
                        if linhas[no.lineno - 1].strip() != excecoes_python.get(nome):
                            falhas.append(f'{nome}:{no.lineno}: Git direto em Python')
                    if (isinstance(no, ast.Constant) and isinstance(no.value, str)
                            and id(no) not in docstrings and re.search(r'\s|\$\(', no.value)):
                        for linha in git_em_shell(no.value):
                            falhas.append(f'{arquivo.relative_to(CORE)}:{no.lineno + linha - 1}: Git em texto Shell')
        self.assertEqual(falhas, [], '\n'.join(falhas))

    def test_r2_status_da_raiz_nao_grava_indice(self):
        indice = self.a.raiz / '.git/index'
        antes = indice.read_bytes()
        dado = self.a.raiz / 'dado'
        instante = dado.stat().st_mtime + 2
        os.utime(dado, (instante, instante))
        p = self.a.shell('jangada_raiz_ler "$2" "$2" status --porcelain', self.a.raiz)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b'')
        self.assertEqual(indice.read_bytes(), antes)

    def test_r2_integracao_blob_fifo_depois_da_revisao(self):
        s, pasta = self.a.sessao('blobfifo', antiga=True)
        (pasta / 'entrega').write_text('entrega')
        self.a.git(pasta, 'add', '-A')
        self.a.git(pasta, 'commit', '-qm', 'entrega')
        marca = self.a.aprovar(s, pasta)
        texto = self.funcoes_do_fim(('dir_comum', 'alternates_da_raiz', 'espelho_git', 'levar_ao_espelho'), False)
        p = self.a.shell(texto + '\nraiz="$2"; fonte="$2"; worktree="$3"; modo_clone=0; '
                         's="$4"; ponta_base="$5"; cabeca="$6"; levar_ao_espelho',
                         self.a.raiz, pasta, s, marca['base_sha'], marca['candidate_sha'])
        self.assertEqual(p.returncode, 0, p.stderr)
        sha = self.a.git(pasta, 'rev-parse', 'HEAD:entrega')
        objeto = self.a.raiz / '.git/objects' / sha[:2] / sha[2:]
        objeto.unlink()
        os.mkfifo(objeto)
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), '--integrar', s], entrada=b's\n', prazo=8)
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertIn(b'prazo', p.stderr)
        self.assertIn(str(pasta).encode(), p.stderr)
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'main'), marca['base_sha'])
        self.assertTrue(pasta.is_dir())

    def test_r2_previas_com_ref_fifo(self):
        s, pasta = self.a.sessao('previafifo', antiga=True)
        self.a.aprovar(s, pasta)
        ref = self.a.raiz / '.git/refs/heads/agente/previafifo'
        ref.unlink()
        os.mkfifo(ref)
        self.prazo_curto()
        for opcao in ('--previa', '--integracao-json'):
            with self.subTest(opcao=opcao):
                p = self.a.rodar([str(CORE / 'bin/jangada-agentes'), opcao, s], prazo=5)
                self.assertIn('leitura não concluída'.encode(), p.stdout + p.stderr)
                self.assertIn(str(pasta).encode(), p.stdout + p.stderr)
                self.assertNotIn('não é do commit atual'.encode(), p.stdout)
                if opcao == '--integracao-json':
                    self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))

    def test_r2_previas_com_commit_da_base_e_blob_fifo(self):
        for lugar, opcao in (('base', '--previa'), ('blob', '--integracao-json')):
            with self.subTest(lugar=lugar):
                s, pasta = self.a.sessao('previa' + lugar, antiga=True)
                (pasta / 'entrega').write_text('entrega')
                self.a.git(pasta, 'add', '-A')
                self.a.git(pasta, 'commit', '-qm', 'entrega')
                marca = self.a.aprovar(s, pasta)
                sha = marca['base_sha'] if lugar == 'base' else self.a.git(pasta, 'rev-parse', 'HEAD:entrega')
                objeto = self.a.raiz / '.git/objects' / sha[:2] / sha[2:]
                dados = objeto.read_bytes()
                objeto.unlink()
                os.mkfifo(objeto)
                try:
                    self.prazo_curto()
                    p = self.a.rodar([str(CORE / 'bin/jangada-agentes'), opcao, s], prazo=5)
                    self.assertIn('leitura não concluída'.encode(), p.stdout + p.stderr)
                    self.assertIn(str(pasta).encode(), p.stdout + p.stderr)
                    self.assertNotIn('aprovação vale para'.encode(), p.stdout)
                    self.assertNotIn('não é do commit atual'.encode(), p.stdout)
                    if opcao == '--integracao-json':
                        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
                finally:
                    objeto.unlink()
                    objeto.write_bytes(dados)

    def test_r2_worktree_trocado_depois_do_kill(self):
        for alteracao in ('fifo', 'arquivo'):
            with self.subTest(alteracao=alteracao):
                s, pasta = self.a.sessao('aposkill' + alteracao, antiga=True)
                alvo = pasta / ('.gitignore' if alteracao == 'fifo' else 'novo')
                acao = ('mkfifo ' + shlex.quote(str(alvo)) if alteracao == 'fifo'
                        else 'echo novo >' + shlex.quote(str(alvo)))
                (self.a.pasta / 'bin/tmux').write_text('#!/bin/bash\ncase " $* " in\n'
                                                     ' *" has-session "*) exit 1 ;;\n'
                                                     ' *" list-sessions "*) exit 0 ;;\n'
                                                     ' *" kill-session "*) ' + acao + ' ;;\nesac\n')
                self.prazo_curto()
                p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b'n\n', prazo=6)
                self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
                self.assertIn(str(pasta).encode(), p.stderr)
                self.assertIn(b'prazo' if alteracao == 'fifo' else b'depois de parar', p.stderr)
                self.assertTrue(pasta.is_dir())
                self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
                self.assertFalse(list((self.a.estado / 'revisoes/arquivo').glob('*.json')))

    def test_r3_worktree_head_fifo_depois_do_kill_separado(self):
        s, pasta = self.a.sessao('headseparado', antiga=True)
        gitdir = Path(self.a.git(pasta, 'rev-parse', '--absolute-git-dir'))
        alvo = shlex.quote(str(gitdir / 'HEAD'))
        (self.a.pasta / 'bin/tmux').write_text('#!/bin/bash\ncase " $* " in\n'
                                             ' *" has-session "*) exit 1 ;;\n'
                                             ' *" list-sessions "*) exit 0 ;;\n'
                                             ' *" kill-session "*) rm -f ' + alvo + '; mkfifo ' + alvo + ' ;;\nesac\n')
        self.a.preparar_separado(s)
        self.addCleanup(self.a.parar_separado)
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], prazo=5)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        log = self.a.esperar_separado(s)
        self.assertIn('prazo', log)
        self.assertIn(str(pasta), log)
        self.assertIn('encerramento adiado: pasta e registros mantidos', log)
        self.assertTrue(pasta.is_dir())
        self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
        self.assertFalse(list((self.a.estado / 'revisoes/arquivo').glob('*.json')))

    def test_r3_pendencias_grandes_no_encerramento_separado(self):
        s, pasta = self.a.sessao('statusgrande', antiga=True)
        for numero in range(1100):
            (pasta / (f'arquivo-{numero:04d}-' + 'x' * 150)).write_text('novo\n')
        status = self.a.git(pasta, 'status', '--porcelain')
        self.assertGreater(len(status.encode()), 128 * 1024)
        self.a.preparar_separado(s)
        self.addCleanup(self.a.parar_separado)
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b's\n', prazo=8)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        log = self.a.esperar_separado(s)
        self.assertNotIn('Argument list too long', log)
        self.assertNotIn('surgiram alterações depois de parar', log)
        if isolamento.sem_autoridade() and 'AUTORIZACAO_RECUSADA' in log:
            self.skipTest('arquivamento das pendências grandes exige o controlador de fora')
        self.assertIn('sessão encerrada: ' + s, log)
        self.assertFalse(pasta.exists())

    def test_r3_validar_clone_com_head_da_raiz_fifo(self):
        _, pasta = self.a.sessao('raizfifo')
        head = self.a.raiz / '.git/HEAD'
        head.unlink()
        os.mkfifo(head)
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-validar'), str(pasta)], prazo=5)
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertIn(b'prazo', p.stderr)
        self.assertIn(str(self.a.raiz).encode(), p.stderr)

    def test_r2_raiz_parcial_com_espelho_vazio(self):
        origem = self.a.pasta / 'origem-parcial'
        self.a.git(self.a.raiz, 'clone', '-q', str(self.a.raiz), str(origem))
        self.a.git(origem, 'config', 'uploadpack.allowFilter', 'true')
        antigo = self.a.git(origem, 'rev-parse', 'HEAD:dado')
        (origem / 'dado').write_text('base atual\n')
        self.a.git(origem, 'commit', '-am', 'base atual')
        shutil.rmtree(self.a.raiz)
        self.a.raiz.mkdir()
        self.a.git(origem, 'clone', '-q', '--filter=blob:none', origem.as_uri(), str(self.a.raiz))
        self.a.git(self.a.raiz, 'config', 'maintenance.auto', 'false')
        p = self.a.rodar(['git', '-C', str(self.a.raiz), '--no-lazy-fetch', 'cat-file', '-e', antigo])
        self.assertNotEqual(p.returncode, 0, 'o blob antigo precisa faltar na raiz parcial')
        s, pasta = self.a.sessao('parcial')
        (pasta / 'entrega').write_text('entrega')
        self.a.git(pasta, 'add', '-A')
        self.a.git(pasta, 'commit', '-qm', 'entrega')
        cabeca = self.a.git(pasta, 'rev-parse', 'HEAD')
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], prazo=8)
        self.assertNotIn('não foi possível levar'.encode(), p.stderr)
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/parcial'), cabeca)
        if isolamento.sem_autoridade() and b'AUTORIZACAO_RECUSADA' in p.stderr:
            self.skipTest('arquivamento da raiz parcial exige o controlador de fora')
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertFalse(pasta.exists())

    def test_r1_classes_pesadas_por_padrao(self):
        self.prazo_curto()
        self.a.configurar('19')
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/bin/sh\nexit 0\n')
        git.chmod(0o700)
        pesadas = ('update-index', 'reset', 'diff-files', 'cat-file', 'rev-list', 'log', 'desconhecido')
        for comando in pesadas:
            self.assertEqual(self.a.shell('jangada_git_seguro -C "$2" "$3"', self.a.raiz, comando).returncode, 0)
        self.assertEqual((self.a.pasta / 'casa/prazos').read_text().splitlines(), ['19'] * len(pesadas))

    def test_r1_worktree_ref_com_prazo(self):
        _, pasta = self.a.sessao('ref', antiga=True)
        ref = self.a.raiz / '.git/refs/heads/agente/ref'
        ref.unlink()
        os.mkfifo(ref)
        self.prazo_curto()
        for executor in ('fonte_git', 'fonte_consulta'):
            with self.subTest(executor=executor):
                texto = self.funcoes_do_fim((executor,), False)
                p = self.a.shell(texto + f'\nmodo_clone=0; fonte="$2"; worktree="$3"; '
                                 f'{executor} rev-parse --verify refs/heads/agente/ref', self.a.raiz, pasta, prazo=4)
                self.assertIn(p.returncode, (124, 137), p.stderr)
                self.assertIn(str(pasta).encode(), p.stderr)

    def test_worktree_com_quebra_de_linha_nao_forja_registro(self):
        s, falso = self.a.sessao('falso', antiga=True)
        verdadeiro = self.a.pasta / 'registrado'
        self.a.git(self.a.raiz, 'worktree', 'move', str(falso), str(verdadeiro))
        shutil.copytree(verdadeiro, falso)
        com_quebra = self.a.pasta / ('nome\nworktree ' + str(falso))
        self.a.git(self.a.raiz, 'worktree', 'add', '--detach', str(com_quebra), 'main')
        for pasta, codigo in ((com_quebra, 0), (falso, 1)):
            with self.subTest(pasta=pasta):
                p = self.a.shell('_jangada_agy_worktree_da_raiz "$2" "$3"', self.a.raiz, pasta)
                self.assertEqual(p.returncode, codigo, (p.stdout, p.stderr))
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], prazo=5)
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertIn('não é worktree registrado'.encode(), p.stderr)
        self.assertTrue(falso.is_dir())
        self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
        self.assertFalse((self.a.pasta / 'casa/mortas').exists())

    def test_listagem_de_worktrees_mantem_codigo_do_git(self):
        _, pasta = self.a.sessao('listagem', antiga=True)
        real_git = shutil.which('git')
        git = self.a.pasta / 'bin/git'
        for codigo in (128, 124, 130):
            with self.subTest(codigo=codigo):
                git.write_text('#!/usr/bin/python3\nimport os, subprocess, sys\n'
                               'if "worktree" in sys.argv and "list" in sys.argv:\n'
                               ' subprocess.run([' + repr(real_git) + '] + sys.argv[1:])\n'
                               ' sys.exit(' + str(codigo) + ')\n'
                               'os.execv(' + repr(real_git) + ', [' + repr(real_git) + '] + sys.argv[1:])\n')
                git.chmod(0o700)
                p = self.a.shell('_jangada_agy_worktree_da_raiz "$2" "$3"', self.a.raiz, pasta)
                self.assertEqual(p.returncode, 0 if codigo == 128 else codigo, p.stderr)

    def test_r1_worktree_objeto_intermediario_com_prazo(self):
        s, pasta = self.a.sessao('objeto', antiga=True)
        base = self.a.git(self.a.raiz, 'rev-parse', 'main')
        for n in (1, 2):
            (pasta / str(n)).write_text(str(n))
            self.a.git(pasta, 'add', '-A')
            self.a.git(pasta, 'commit', '-qm', str(n))
        cabeca = self.a.git(pasta, 'rev-parse', 'HEAD')
        pai = self.a.git(pasta, 'rev-parse', 'HEAD^')
        objeto = self.a.raiz / '.git/objects' / pai[:2] / pai[2:]
        objeto.unlink()
        os.mkfifo(objeto)
        self.prazo_curto()
        nomes = ('dir_comum', 'alternates_da_raiz', 'espelho_git', 'levar_ao_espelho')
        texto = self.funcoes_do_fim(nomes, False)
        p = self.a.shell(texto + '\nmodo_clone=0; raiz="$2"; fonte="$2"; worktree="$3"; '
                         's="$4"; ponta_base="$5"; cabeca="$6"; espelho=""; chave=""; levar_ao_espelho',
                         self.a.raiz, pasta, s, base, cabeca, prazo=4)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'prazo', p.stderr)
        self.assertIn(str(pasta).encode(), p.stderr)

    def test_r1_clone_independente_com_base_avancada(self):
        objetos = self.a.pasta / 'objetos-emprestados'
        objetos.mkdir()
        alt = self.a.raiz / '.git/objects/info/alternates'
        alt.write_text(str(objetos) + '\n')
        s, clone = self.a.sessao('independente')
        self.assertEqual((clone / '.git/objects/info/alternates').read_text(), '')
        (clone / 'autor').write_text('autor')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'autor')
        cabeca = self.a.git(clone, 'rev-parse', 'HEAD')
        self.a.git(clone, 'tag', 'mesmo-commit', 'HEAD')
        (self.a.raiz / 'dono').write_text('dono')
        self.a.git(self.a.raiz, 'add', '-A')
        self.a.git(self.a.raiz, 'commit', '-qm', 'dono')
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b'n\n')
        self.assertNotIn('não foi possível ler os commits'.encode(), p.stderr)
        self.assertNotIn('não foi possível ler refs'.encode(), p.stderr)
        self.assertIn(b'autor', p.stdout)
        self.assertNotIn('descartar esses commits'.encode(), p.stdout + p.stderr)
        if not isolamento.sem_autoridade():
            self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
            self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/independente'), cabeca)
            self.assertFalse(clone.exists())

    def test_r1_semeia_espelho_antes_do_clone(self):
        s, clone = self.a.sessao('semente')
        (clone / 'novo').write_text('novo')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'novo')
        real_git = shutil.which('git')
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/usr/bin/python3\nimport json, os, sys\n'
                       'with open(os.environ["HOME"] + "/chamadas", "a") as f:\n'
                       ' f.write(json.dumps(sys.argv[1:]) + "\\n")\n'
                       'os.execv(' + repr(real_git) + ', [' + repr(real_git) + '] + sys.argv[1:])\n')
        git.chmod(0o700)
        p = self.a.shell(self.funcoes_do_fim(), self.a.raiz, clone, 'agente/semente', s)
        self.assertEqual(p.returncode, 0, p.stderr)
        chamadas = [json.loads(l) for l in (self.a.pasta / 'casa/chamadas').read_text().splitlines()]
        fetches = [c for c in chamadas if 'fetch' in c]
        self.assertEqual(len(fetches), 3)
        self.assertIn(str(self.a.raiz / '.git'), fetches[0])
        self.assertIn(str(clone), fetches[1])
        self.assertNotIn(str(clone), fetches[2])

    def raiz_rasa(self):
        origem = self.a.pasta / 'origem'
        self.a.git(self.a.raiz, 'clone', '-q', str(self.a.raiz), str(origem))
        for n in (1, 2):
            (origem / 'dado').write_text(str(n))
            self.a.git(origem, 'commit', '-am', str(n))
        shutil.rmtree(self.a.raiz)
        self.a.raiz.mkdir()
        self.a.git(origem, 'clone', '-q', '--depth=1', origem.as_uri(), str(self.a.raiz))
        self.a.git(self.a.raiz, 'config', 'maintenance.auto', 'false')
        return self.a.sessao('rasa')

    def test_r1_raiz_rasa_com_espelho_vazio(self):
        s, clone = self.raiz_rasa()
        (clone / 'autor').write_text('autor')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'autor')
        p = self.a.shell(self.funcoes_do_fim(), self.a.raiz, clone, 'agente/rasa', s)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/rasa'), self.a.git(clone, 'rev-parse', 'HEAD'))
        self.assertFalse((self.a.estado / 'revisoes/espelhos').exists())

    def test_r1_raiz_rasa_fetch_com_prazo(self):
        s, clone = self.raiz_rasa()
        antes = self.a.git(self.a.raiz, 'rev-parse', 'agente/rasa')
        self.plantar('objeto', clone)
        self.prazo_curto()
        p = self.a.shell(self.funcoes_do_fim(), self.a.raiz, clone, 'agente/rasa', s, prazo=5)
        self.assertIn(p.returncode, (124, 137), p.stderr)
        self.assertIn(str(clone).encode(), p.stderr)
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/rasa'), antes)
        self.assertTrue(clone.is_dir())
        self.assertFalse(list((self.a.raiz / '.git').rglob('*.lock')))

    def test_r1_encerramento_raiz_rasa_normal(self):
        s, clone = self.raiz_rasa()
        (clone / 'autor').write_text('autor')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'autor')
        cabeca = self.a.git(clone, 'rev-parse', 'HEAD')
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s])
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/rasa'), cabeca)
        if isolamento.sem_autoridade() and b'AUTORIZACAO_RECUSADA' in p.stderr:
            self.assertTrue(clone.is_dir())
            self.skipTest('arquivamento da raiz rasa exige o controlador de fora')
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertFalse(clone.exists())
        self.assertFalse((self.a.estado / 'revisoes' / (s + '.json')).exists())

    def test_r1_encerramento_raiz_rasa_prazo_exige_confirmacao(self):
        s, clone = self.raiz_rasa()
        antes = self.a.git(self.a.raiz, 'rev-parse', 'agente/rasa')
        (clone / 'autor').write_text('autor')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'autor')
        sha = self.a.git(clone, 'rev-parse', 'HEAD:autor')
        objeto = clone / '.git/objects' / sha[:2] / sha[2:]
        tmux = self.a.pasta / 'bin/tmux'
        tmux.write_text('#!/bin/bash\ncase " $* " in\n'
                        ' *" has-session "*) exit 1 ;;\n'
                        ' *" list-sessions "*) exit 0 ;;\n'
                        ' *" kill-session "*) rm -f ' + shlex.quote(str(objeto)) + '; mkfifo '
                        + shlex.quote(str(objeto)) + ' ;;\nesac\n')
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b'n\n', prazo=8)
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertIn('a transferência foi interrompida'.encode(), p.stderr)
        self.assertIn(str(clone).encode(), p.stderr)
        self.assertIn(b'encerramento adiado: pasta e registros mantidos', p.stderr)
        self.assertFalse(list((self.a.estado / 'revisoes/arquivo').glob('*.json')))
        self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
        self.assertTrue((self.a.estado / 'agentes' / (s + '.json')).exists())
        self.assertTrue(clone.is_dir())
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/rasa'), antes)
        self.assertFalse(list((self.a.raiz / '.git').rglob('*.lock')))

    def test_r1_abertura_direta_sem_commits(self):
        core = self.a.core_falso()
        pasta = self.a.pasta / 'vazio'
        pasta.mkdir()
        self.a.git(pasta, 'init', '-q', '-b', 'main')
        p = self.a.rodar([str(core / 'bin/jangada-agente'), '--direto', '--projeto', str(pasta),
                         '--agente', 'claude', '--revisor', 'codex', '--delegacao', 'local'])
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        dados = json.loads((self.a.estado / 'sessoes/vazio/vazio.json').read_text())
        self.assertEqual(dados.get('inicio', ''), '')

    def test_r1_abertura_gitdir_nu(self):
        core = self.a.core_falso()
        pasta = self.a.pasta / 'nu'
        pasta.mkdir()
        self.a.git(pasta, 'init', '-q', '--bare', str(pasta / '.bare'))
        (pasta / '.git').write_text('gitdir: ./.bare\n')
        p = self.a.rodar([str(core / 'bin/jangada-agente'), '--direto', '--projeto', str(pasta),
                         '--agente', 'claude', '--revisor', 'codex', '--delegacao', 'local'])
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertTrue((self.a.estado / 'sessoes/nu/nu.json').exists())

    def test_r1_fetch_recusado_nao_arquiva_nem_encerra(self):
        s, clone = self.a.sessao('adulterado')
        (clone / 'novo').write_text('conteúdo original\n')
        self.a.git(clone, 'add', 'novo')
        self.a.git(clone, 'commit', '-qm', 'autor')
        sha = self.a.git(clone, 'rev-parse', 'HEAD:novo')
        dados = b'adulterado\n'
        objeto = clone / '.git/objects' / sha[:2] / sha[2:]
        objeto.unlink()
        objeto.write_bytes(
            zlib.compress(b'blob ' + str(len(dados)).encode() + b'\0' + dados))
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b's\n')
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertNotIn('evidências preservadas'.encode(), p.stdout)
        self.assertFalse(list((self.a.estado / 'revisoes/arquivo').glob('*.json')))
        self.assertTrue((self.a.estado / 'revisoes' / (s + '.json')).exists())
        self.assertTrue((self.a.estado / 'agentes' / (s + '.json')).exists())
        self.assertTrue(clone.is_dir())

    def test_r1_consultas_auxiliares_toleram_so_falha_comum(self):
        real_git = shutil.which('git')
        for comando, texto in (
                ('ls-files', 'jangada_indice_marcas "$2"'),
                ('cat-file', '_jangada_levar_objetos "$2" "$3" "$3/objetos"'),
                ('rev-parse', 'jangada_indice_refazer "$2" "$3" ""'),
                ('diff-files', 'jangada_indice_refazer "$2" "$3" ""')):
            for codigo in (128, 124):
                with self.subTest(comando=comando, codigo=codigo):
                    git = self.a.pasta / 'bin/git'
                    git.write_text('#!/usr/bin/python3\nimport os, sys\n'
                                   'if ' + repr(comando) + ' in sys.argv: sys.exit(' + str(codigo) + ')\n'
                                   'os.execv(' + repr(real_git) + ', [' + repr(real_git) + '] + sys.argv[1:])\n')
                    git.chmod(0o700)
                    with tempfile.TemporaryDirectory(dir=self.a.pasta) as indice:
                        p = self.a.shell(texto, self.a.raiz, indice, entrada=b'')
                    self.assertEqual(p.returncode, 124 if codigo == 124 else 0, p.stderr)

    def test_r1_aviso_de_marcas_tolera_so_falha_comum(self):
        origem = (CORE / 'bin/jangada-validar').read_text()
        inicio = origem.index('\navisar_marcas() {')
        fim = origem.index('\n}', inicio) + 2
        for codigo in (128, 124):
            p = self.a.shell('set -o pipefail; origem_dir="$2"; jangada_indice_marcas() { return ' + str(codigo) + '; };'
                             + origem[inicio:fim] + '\navisar_marcas', self.a.raiz)
            self.assertEqual(p.returncode, 124 if codigo == 124 else 0, p.stderr)

    def test_fetch_para_raiz_recebe_so_do_espelho(self):
        s, clone = self.a.sessao('transferir')
        (clone / 'novo').write_text('commit preservado\n')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'entrega')
        cabeca = self.a.git(clone, 'rev-parse', 'HEAD')
        real_git = shutil.which('git')
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/usr/bin/python3\nimport json, os, sys\n'
                       'with open(os.environ["HOME"] + "/git-chamadas", "a") as f:\n'
                       ' f.write(json.dumps(sys.argv[1:]) + "\\n")\n'
                       'os.execv(' + repr(real_git) + ', [' + repr(real_git) + '] + sys.argv[1:])\n')
        git.chmod(0o700)
        p = self.a.shell(self.funcoes_do_fim(), self.a.raiz, clone, 'agente/transferir', s)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/transferir'), cabeca)
        chamadas = [json.loads(l) for l in (self.a.pasta / 'casa/git-chamadas').read_text().splitlines()]
        fetches = [c for c in chamadas if 'fetch' in c]
        self.assertEqual(len(fetches), 3)
        self.assertIn(str(clone), fetches[1])
        self.assertNotIn(str(clone), fetches[2])
        self.assertTrue(any(str(self.a.estado / 'revisoes/espelhos') in arg for arg in fetches[2]))

    def test_fetch_preso_nao_grava_na_raiz(self):
        s, clone = self.a.sessao('transferir')
        antes = self.a.git(self.a.raiz, 'rev-parse', 'agente/transferir')
        self.plantar('objeto', clone)
        self.prazo_curto()
        p = self.a.shell(self.funcoes_do_fim(), self.a.raiz, clone, 'agente/transferir', s, prazo=5)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(str(clone).encode(), p.stderr)
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'agente/transferir'), antes)
        self.assertFalse((self.a.raiz / '.git/FETCH_HEAD').exists())

    def test_rebase_interrompido_tenta_desfazer_sem_mudar_raiz(self):
        self.rebase_interrompido(True)

    def test_abort_interrompido_preserva_estado_e_commits(self):
        self.rebase_interrompido(False)

    def rebase_interrompido(self, desfazer):
        s, clone = self.a.sessao('rebase')
        (clone / 'dado').write_text('autor\n')
        self.a.git(clone, 'add', '-A')
        self.a.git(clone, 'commit', '-qm', 'autor')
        antes_clone = self.a.git(clone, 'rev-parse', 'HEAD')
        (self.a.raiz / 'dado').write_text('dono\n')
        self.a.git(self.a.raiz, 'add', '-A')
        self.a.git(self.a.raiz, 'commit', '-qm', 'dono')
        antes_raiz = self.a.git(self.a.raiz, 'rev-parse', 'HEAD')
        real_git = shutil.which('git')
        git = self.a.pasta / 'bin/git'
        git.write_text('#!/usr/bin/python3\nimport os, subprocess, sys, time\n'
                       'args = sys.argv[1:]\n'
                       'if "rebase" in args and "--abort" not in args:\n'
                       ' subprocess.run([' + repr(real_git) + '] + args)\n'
                       ' time.sleep(300)\n'
                       'if "rebase" in args and "--abort" in args:\n'
                       ' open(os.environ["HOME"] + "/abortou", "w").write("sim")\n'
                       + ('' if desfazer else ' time.sleep(300)\n') +
                       'os.execv(' + repr(real_git) + ', [' + repr(real_git) + '] + args)\n')
        git.chmod(0o700)
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), '--integrar', s], prazo=12)
        self.assertNotEqual(p.returncode, 0, (p.stdout, p.stderr))
        if desfazer:
            self.assertIn(b'interrompido', p.stderr)
            self.assertIn(b'desfeito', p.stderr)
            self.assertEqual(self.a.git(clone, 'rev-parse', 'HEAD'), antes_clone)
        else:
            self.assertIn(b'tentativa de desfazer falharam', p.stderr)
            self.assertTrue((clone / '.git/rebase-merge').is_dir())
            self.assertEqual(self.a.git(clone, 'rev-parse', 'refs/heads/agente/rebase'), antes_clone)
        self.assertTrue((self.a.pasta / 'casa/abortou').exists())
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'HEAD'), antes_raiz)

    def test_worktree_antigo_com_head_preso_tambem_e_preservado(self):
        s, worktree = self.a.sessao('antiga', antiga=True)
        cabeca = self.a.git(self.a.raiz, 'rev-parse', 'HEAD')
        gitdir = Path(self.a.git(worktree, 'rev-parse', '--absolute-git-dir'))
        (gitdir / 'HEAD').unlink()
        os.mkfifo(gitdir / 'HEAD')
        self.prazo_curto()
        p = self.a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b's\n', prazo=8)
        self.assertIn(str(worktree).encode(), p.stderr)
        self.assertIn('será mantida inteira'.encode(), p.stderr)
        self.assertTrue(worktree.is_dir())
        self.assertEqual(self.a.git(self.a.raiz, 'rev-parse', 'HEAD'), cabeca)
        if not isolamento.sem_autoridade():
            self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))


@unittest.skipUnless(REAL and not isolamento.sem_autoridade(),
                     'use --tmux-real fora da proteção para conferir o canal e o arquivamento')
class EncerramentoReal(unittest.TestCase):
    def test_fifo_encerra_pergunta_arquiva_e_retira_marcas(self):
        self.encerrar(False)

    def test_encerramento_separado_tambem_preserva(self):
        self.encerrar(True)

    def encerrar(self, separado):
        a = Ambiente(real=True)
        self.addCleanup(a.fechar)
        s, clone = a.sessao('pergunta')
        sys.path.insert(0, str(CORE / 'nucleo'))
        import politica
        politica_sessao = politica.conferir(dict(versao=1, raiz=str(a.raiz), mediacao=True,
                                                executar=[]), str(a.raiz))
        copia = a.estado / 'revisoes' / (s + '.json')
        registro = json.loads(copia.read_text())
        registro.update(execucao='exe-0123456789abcdef', politica_sessao=politica_sessao,
                        politica_sha256=politica.resumo(politica_sessao))
        copia.write_text(json.dumps(registro))
        propria = a.estado / 'sessoes' / s
        propria.mkdir(parents=True, mode=0o700)
        (propria / (s + '.json')).write_text(json.dumps(registro))
        (a.estado / 'agentes' / (s + '.json')).unlink()
        (propria / ('prompt-' + s + '.md')).write_text('pedido preservado\n')
        canal = a.pasta / 'canal'
        canal.mkdir(mode=0o700)
        pid_servidor = a.rodar([*a.tmux, 'display-message', '-p', '#{pid}'])
        self.assertEqual(pid_servidor.returncode, 0, pid_servidor.stderr)
        servidor = ['python3', '-I', '-B', str(CORE / 'nucleo/atendente.py'), str(canal), s,
                    str(CORE / 'bin/jangada-validar'), pid_servidor.stdout.decode().strip(), str(a.estado)]
        p = a.rodar([*a.tmux, 'respawn-pane', '-k', '-t', a.paineis[s], shlex.join(servidor)])
        self.assertEqual(p.returncode, 0, p.stderr)
        fim = time.monotonic() + 8
        while not (canal / 'perguntar.sock').exists() and time.monotonic() < fim:
            time.sleep(.05)
        self.assertTrue((canal / 'perguntar.sock').exists())
        env_cliente = dict(a.env, JANGADA_ISOLADO='1', JANGADA_SESSAO=s,
                           JANGADA_PERGUNTAR_SOQUETE=str(canal / 'perguntar.sock'))
        cliente = subprocess.Popen([str(CORE / 'bin/jangada-perguntar'), '--esperar', '600',
                                    '--mensagem', 'posso encerrar?'], env=env_cliente,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)
        try:
            mensagens = a.estado / 'revisoes/mensagens' / (s + '.jsonl')
            fim = time.monotonic() + 8
            while (not mensagens.exists() or 'posso encerrar?' not in mensagens.read_text()) and time.monotonic() < fim:
                time.sleep(.05)
            self.assertIn('posso encerrar?', mensagens.read_text())
            (clone / 'commit-preservado').write_text('commit que não pode ser perdido\n')
            a.git(clone, 'add', 'commit-preservado')
            a.git(clone, 'commit', '-qm', 'commit preservado')
            candidato = a.git(clone, 'rev-parse', 'HEAD')
            arvore = a.git(clone, 'rev-parse', 'HEAD^{tree}')
            base = a.git(a.raiz, 'rev-parse', 'main')
            for rodada, (extensao, revisor, status) in enumerate((
                    ('aprovado', 'codex', 'APROVADO'),
                    ('unico', 'claude', 'APROVADO_PROVEDOR_UNICO')), start=1):
                marca = dict(cabeca=candidato, num=rodada, limpo=True, base='main',
                             base_sha=base, candidate_sha=candidato, candidate_tree=arvore,
                             reviewer=revisor, author='claude', local_verified=True,
                             independent=extensao == 'aprovado', execucao=registro['execucao'])
                nome = 'validacao-' + s
                (a.estado / 'revisoes' / (nome + '.' + extensao)).write_text(json.dumps(marca))
                (a.estado / 'revisoes' / (nome + f'-r{rodada}.contexto.json')).write_text(json.dumps(marca))
                (a.estado / 'revisoes' / (nome + f'-r{rodada}.md')).write_text(
                    'STATUS: ' + status + '\nParecer fictício deste teste.\n')
            (clone / 'trabalho').write_text('alteração sem commit preservada\n')
            (clone / '.git/HEAD').unlink()
            os.mkfifo(clone / '.git/HEAD')
            a.prazo_curto()
            if separado:
                a.env['JANGADA_SESSAO'] = s
            p = a.rodar([str(CORE / 'bin/jangada-agente-fim'), s], entrada=b's\n', prazo=15)
            self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
            if separado:
                self.assertIn(b'encerrando a partir da', p.stdout)
                fim = time.monotonic() + 15
                while copia.exists() and time.monotonic() < fim:
                    time.sleep(.05)
                self.assertFalse(copia.exists())
                registros = list((a.estado / 'encerradas').rglob('fim-' + s + '.log'))
                self.assertEqual(len(registros), 1)
                self.assertIn('pasta mantida', registros[0].read_text())
            else:
                self.assertIn(b'pasta mantida', p.stderr)
            out, err = cliente.communicate(timeout=5)
            self.assertEqual(cliente.returncode, 1, (out, err))
            self.assertIn(b'canal fechou', err)
            self.assertNotEqual(a.rodar([*a.tmux, 'has-session', '-t', '=' + s]).returncode, 0)
            self.assertEqual((clone / 'trabalho').read_text(), 'alteração sem commit preservada\n')
            self.assertTrue((clone / '.git/objects' / candidato[:2] / candidato[2:]).is_file())
            self.assertFalse(mensagens.exists())
            self.assertFalse(copia.exists())
            self.assertFalse(propria.exists())
            self.assertTrue(list((a.estado / 'encerradas').iterdir()))
            for extensao in ('aprovado', 'unico'):
                self.assertFalse((a.estado / 'revisoes' / ('validacao-' + s + '.' + extensao)).exists())
            arquivos = [json.loads(p.read_text()) for p in (a.estado / 'revisoes/arquivo').rglob('*.json')]
            self.assertTrue(any('revisoes/mensagens/' + s + '.jsonl' in p['documentos'] for p in arquivos))
        finally:
            if cliente.poll() is None:
                os.killpg(cliente.pid, signal.SIGKILL)
                cliente.communicate()
            for cano in (cliente.stdin, cliente.stdout, cliente.stderr):
                if cano is not None:
                    cano.close()


if __name__ == '__main__':
    if '--medir' in sys.argv:
        medir()
    else:
        unittest.main()
