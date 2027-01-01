#!/usr/bin/env bash
# Testa o jangada-orca e quem o chama: abas no Orca ao abrir, retomar, restaurar
# e encerrar. O orca-ide é falso, com as respostas do Orca 1.4.329, e cada aba
# dele é um pseudoterminal de verdade; o tmux é real, num soquete do teste.
#
# Os comandos rodam de uma cópia do Core em que a conferência do isolamento
# responde "fora" e o caminho de /opt não existe: o teste vale dentro de uma
# sessão de agente e nunca chama o Orca da máquina.
#
# Uso: testes/orca.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
repo="$PWD"
base_sem_orca=e3e5719
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
nao() { ! "$@"; }
igual() { [ "$1" = "$2" ]; }
pular() {
  if [[ "${JANGADA_TESTES_EXIGIR_ISOLAMENTO:-}" == 1 ]]; then falha "$* (o isolamento real é exigido)"; else echo "pulado $*"; fi
}
command -v tmux >/dev/null 2>&1 || { pular "jangada-orca: sem tmux"; exit "$falhas"; }

tmp="$(mktemp -d)" || exit 1
# O caminho do soquete do tmux tem limite de cerca de 100 bytes.
sock="$(mktemp -d /tmp/jangada-sock.XXXXXX)" || exit 1
tmux_real="$(command -v tmux)"
tm() { TMUX_TMPDIR="$sock" "$tmux_real" -L jangada "$@"; }
limpar_teste() {
  tm kill-server >/dev/null 2>&1
  [[ ! -s "$tmp/orca/pids" ]] || xargs kill <"$tmp/orca/pids" 2>/dev/null
  wait
  chmod -R u+rwx "${tmp:?}" 2>/dev/null
  rm -rf "${tmp:?}" "${sock:?}" ${casa_fora:+"$casa_fora"}
}
trap limpar_teste EXIT

casa_fora=""
core="$tmp/core"; casa="$tmp/casa"; estado="$casa/.local/state/jangada"; wts="$casa/wts"
proj="$tmp/projetos/proj"; outro="$tmp/projetos/outro"
mkdir -p "$core" "$tmp/bin" "$tmp/orca-bin" "$tmp/orca" "$casa" "$tmp/config/jangada" "$tmp/config/orca" "$tmp/run"
cache_real="$HOME/.cache"
chmod 700 "$tmp/run"
preparar_core() { # PASTA
  sed -i '/^def isolado():$/a\    return False' "$1/orquestracao/confianca.py"
}
cp -R agentes bin delegacao nucleo orquestracao provedores testes validacao "$core/"
preparar_core "$core"
sed -i "s#/opt/stably-orca/#$tmp/sem-orca/#" "$core/bin/jangada-orca"
conferir "a cópia do teste não aponta para o Orca da máquina" nao grep -q '/opt/' "$core/bin/jangada-orca"

while IFS= read -r nome; do unset "$nome"; done < <(compgen -e | grep -E '^(JANGADA_|ORCA_|CLAUDE)' | grep -v '^JANGADA_TESTES_')
unset TMUX HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DISPLAY DBUS_SESSION_BUS_ADDRESS CODEX_HOME XDG_CACHE_HOME XDG_DATA_HOME TERMINAL
# PATH sem o orca-ide da máquina.
limpo=""
IFS=: read -ra dirs <<<"$PATH"
for d in "${dirs[@]}"; do [[ -z "$d" || -e "$d/orca-ide" ]] || limpo+=":$d"; done
export PATH="$tmp/bin$limpo" HOME="$casa" XDG_STATE_HOME="$casa/.local/state" XDG_CONFIG_HOME="$tmp/config" XDG_RUNTIME_DIR="$tmp/run"
export JANGADA_CORE_PATH="$core" JANGADA_MARCA_ISOLADO="$tmp/.marca" TMUX_TMPDIR="$sock" FALSO="$tmp/orca" TERM=xterm-256color
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
: >"$GIT_CONFIG_GLOBAL"
conf() { printf 'JANGADA_PROJETOS=%s\nJANGADA_WORKTREES=%s\n' "$tmp/projetos" "$wts" >"$tmp/config/jangada/jangada.conf"; printf '%s' "${1:-}" >>"$tmp/config/jangada/jangada.conf"; }
conf
for r in "$proj" "$outro"; do git init -q -b main "$r"; git -C "$r" commit -q --allow-empty -m inicio; done

printf '#!/bin/sh\nexec sleep 600\n' >"$tmp/bin/claude"
printf '#!/bin/sh\nexit 0\n' | tee "$tmp/bin/notify-send" "$tmp/bin/codex" "$tmp/bin/agy" >"$tmp/bin/pkill"
# Repassa ao tmux real e guarda os argumentos, para comparar com os da base.
cat >"$tmp/bin/tmux" <<FIM
#!/usr/bin/env bash
[[ -z "\${REGISTRO_TMUX:-}" ]] || { printf '%q ' "\$@"; echo; } >>"\$REGISTRO_TMUX"
exec "$tmux_real" "\$@"
FIM

# Orca falso. Registra cada chamada em chamadas.jsonl e obedece ao arquivo modo:
# fechado, lento, erro, formato, cortado, sem-anexar ou nada.
cat >"$tmp/orca-bin/orca-ide" <<'FIM'
#!/usr/bin/env python3
import fcntl, json, os, pty, signal, sys, time, uuid
falso = os.environ['FALSO']
args = sys.argv[1:]
with open(falso + '/chamadas.jsonl', 'a') as f:
    f.write(json.dumps(args) + '\n')
trava = open(falso + '/trava', 'a')
fcntl.flock(trava, fcntl.LOCK_EX)


def ler(nome, padrao):
    try:
        with open(falso + '/' + nome) as f:
            return json.load(f)
    except FileNotFoundError:
        return padrao


def gravar(nome, dados):
    with open(falso + '/' + nome, 'w') as f:
        json.dump(dados, f)


def acerto(resultado):
    print(json.dumps({'id': 'x', 'ok': True, 'result': resultado, '_meta': {'runtimeId': 'r'}}))
    sys.exit(0)


def erro(codigo):
    print(json.dumps({'id': 'x', 'ok': False, 'error': {'code': codigo, 'message': 'falha sintética'}}))
    sys.exit(1)


def vivo(pid):
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


modo = open(falso + '/modo').read().strip() if os.path.exists(falso + '/modo') else ''
comando, opcoes, i = [], {}, 0
while i < len(args):
    if args[i] == '--json':
        i += 1
    elif args[i].startswith('--'):
        opcoes[args[i][2:]] = args[i + 1]; i += 2
    else:
        comando.append(args[i]); i += 1
comando = ' '.join(comando)
if '--json' not in args:
    sys.exit('sem --json')
if modo == 'lento':
    trava.close()
    # O neto segura a saída além do prazo de quem chamou.
    if os.fork() == 0:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        os.setsid()
    time.sleep(30)
    sys.exit(0)
if comando == 'status':
    aberto = modo != 'fechado'
    acerto({'app': {'running': aberto}, 'runtime': {'state': 'ready' if aberto else 'not_running', 'reachable': aberto}})
if modo == 'fechado':
    erro('runtime_unavailable')
if modo == 'erro':
    erro('falha\x1b[31m')
if modo == 'formato':
    print('{"ok":true,"result":{"terminals":"x","worktrees":7}}'); sys.exit(0)
abas, espacos = ler('terminais.json', []), ler('espacos.json', [])
if comando == 'repo add':
    espacos.append({'id': 'R%d::%s' % (len(espacos), opcoes['path']), 'path': opcoes['path'],
                    'displayName': os.path.basename(opcoes['path'])})
    gravar('espacos.json', espacos)
    acerto({'repo': {'path': opcoes['path']}})
elif comando == 'worktree list':
    acerto({'worktrees': espacos, 'totalCount': len(espacos), 'truncated': modo == 'cortado'})
elif comando == 'worktree set':
    alvo = [e for e in espacos if 'path:' + e['path'] == opcoes['worktree']] or erro('not_found')
    alvo[0]['displayName'] = opcoes['display-name']
    gravar('espacos.json', espacos)
    acerto({'worktree': alvo[0]})
elif comando == 'terminal list':
    acerto({'terminals': [dict({k: v for k, v in a.items() if k != 'pid'}, connected=vivo(a['pid'])) for a in abas],
            'totalCount': len(abas), 'truncated': False})
elif comando == 'terminal create':
    alvo = [e for e in espacos if 'path:' + e['path'] == opcoes['worktree']] or erro('not_found')
    aba = 'term_' + str(uuid.uuid4())
    leitura, escrita = os.pipe()
    if os.fork() == 0:
        # O hospedeiro dos terminais: não tem a variável da aba.
        os.setsid()
        trava.close()
        nulo = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(nulo, fd)
        pid, mestre = pty.fork()
        if pid == 0:
            os.environ.update(ORCA_TERMINAL_HANDLE=aba, TERM='xterm-256color')
            os.environ.pop('TMUX', None)
            if modo == 'sem-anexar':
                os.execvp('sleep', ['sleep', '600'])
            time.sleep(0.4)
            os.execvp('sh', ['sh', '-c', opcoes['command']])
        os.write(escrita, str(pid).encode())
        os.close(escrita)
        try:
            while os.read(mestre, 65536):
                pass
        except OSError:
            pass
        os.waitpid(pid, 0)
        os._exit(0)
    os.close(escrita)
    pid = int(os.read(leitura, 32))
    with open(falso + '/pids', 'a') as f:
        f.write('%d\n' % pid)
    abas.append({'handle': aba, 'worktreeId': alvo[0]['id'], 'worktreePath': alvo[0]['path'],
                 'title': opcoes['title'], 'pid': pid})
    gravar('terminais.json', abas)
    acerto({'terminal': {'handle': aba, 'title': opcoes['title']}})
elif comando == 'terminal close':
    alvo = [a for a in abas if a['handle'] == opcoes['terminal']] or erro('not_found')
    if vivo(alvo[0]['pid']):
        os.kill(alvo[0]['pid'], signal.SIGHUP)
    gravar('terminais.json', [a for a in abas if a is not alvo[0]])
    acerto({'close': {'handle': opcoes['terminal']}})
erro('unknown_command')
FIM
chmod +x "$tmp/bin/"* "$tmp/orca-bin/orca-ide"

# Roda um comando do Core com o Orca falso; sem_orca, sem nenhum.
com_orca() { (cd "$proj" && PATH="$tmp/orca-bin:$PATH" timeout 100 "$core/bin/$1" "${@:2}") <<<"${RESPOSTA:-}" >"$tmp/saida" 2>"$tmp/erro"; }
modo() { printf '%s\n' "$1" >"$tmp/orca/modo"; }
abas() { jq -r --arg t "$1" '[.[] | select(.title == $t)] | length' "$tmp/orca/terminais.json" 2>/dev/null || echo 0; }
total_abas() { jq length "$tmp/orca/terminais.json" 2>/dev/null || echo 0; }
aba_de() { jq -r --arg t "$1" '.[] | select(.title == $t) | .handle' "$tmp/orca/terminais.json"; }
chamadas() { jq -r '.[0:2] | join(" ")' "$tmp/orca/chamadas.jsonl" 2>/dev/null | grep -cx -- "$1"; }
todas_chamadas() { wc -l <"$tmp/orca/chamadas.jsonl"; }
viva() { tm has-session -t "=$1" 2>/dev/null; }
clientes() { tm list-clients -t "=$1" 2>/dev/null | wc -l; }
um_aviso() { [ "$(grep -c 'aviso: Orca não organizado' "$tmp/erro")" = 1 ]; }
abrir() { com_orca jangada-agente --projeto "$proj" --agente claude --revisor codex --nome "$1"; }
# Sessão já aberta, com a cópia protegida que o jangada-agente grava.
sessao_pronta() { # SESSAO RAIZ WORKTREE
  tm new-session -d -s "$1" 'sleep 600'
  mkdir -p "$estado/revisoes"
  jq -n --arg s "$1" --arg r "$2" --arg w "$3" '{sessao: $s, raiz: $r, worktree: $w}' >"$estado/revisoes/$1.json"
}
# Roda COMANDO num terminal, como filho de um processo com ou sem a variável da
# aba ABA: "aba" é um terminal do Orca; "janela" a herdou de quem a abriu.
em_terminal() { # aba|janela ABA COMANDO...
  python3 - "$@" >"$tmp/terminal" 2>&1 <<'FIM' &
import os, pty, sys
tipo, aba, comando = sys.argv[1], sys.argv[2], sys.argv[3:]
if tipo == 'janela' and os.environ.get('ORCA_TERMINAL_HANDLE') != aba:
    os.environ['ORCA_TERMINAL_HANDLE'] = aba
    os.execvp('python3', ['python3', '-c', '''import os, pty, sys
pid, fd = pty.fork()
if pid == 0: os.execvp(sys.argv[1], sys.argv[1:])
try:
    while os.read(fd, 65536): pass
except OSError: pass
os.waitpid(pid, 0)''', *comando])
pid, fd = pty.fork()
if pid == 0:
    os.environ['ORCA_TERMINAL_HANDLE'] = aba
    os.execvp(comando[0], comando)
with open(os.environ['FALSO'] + '/pid-terminal', 'w') as f:
    f.write(str(pid))
try:
    while True:
        os.write(1, os.read(fd, 65536))
except OSError:
    pass
os.waitpid(pid, 0)
FIM
}
esperar() { local i; for ((i = 0; i < 150; i++)); do "$@" >/dev/null 2>&1 && return; sleep 0.1; done; return 1; }
com_cliente() { [ "$(clientes "$1")" -ge 1 ]; }
# Aba do dono, viva e fora do jangada.
aba_do_dono() { # ABA TITULO PID
  jq --arg h "$1" --arg t "$2" --argjson p "$3" '. + [{handle: $h, worktreeId: "R0::x", worktreePath: "x", title: $t, pid: $p}]' \
    "$tmp/orca/terminais.json" >"$tmp/t.json" && mv "$tmp/t.json" "$tmp/orca/terminais.json"
}

echo "== uso"
for ruim in "a b" "x';id;'" '$(id)' "-x" "../x" ".." ""; do
  com_orca jangada-orca "$ruim"; rc=$?
  conferir "sessão inválida recusada: '$ruim' ($rc)" igual "$rc" 2
done
com_orca jangada-orca --fechar "term_x; id"; rc=$?
conferir "aba inválida recusada ($rc)" igual "$rc" 2
conferir "nenhuma recusa chamou o Orca" test ! -e "$tmp/orca/chamadas.jsonl"

echo "== coordenador"
com_orca jangada-coordenador --projeto "$proj"; rc=$?
conferir "abre ($rc)" igual "$rc" 0
conferir "a saída é só o nome da sessão" igual "$(cat "$tmp/saida" "$tmp/erro")" proj--coordenador
conferir "o projeto entra no Orca com o nome do coordenador" \
  igual "$(jq -c 'map([.path, .displayName])' "$tmp/orca/espacos.json")" "[[\"$proj\",\"proj · Coordenador\"]]"
conferir "uma aba Coordenador, anexada à sessão" bash -c '[ "$1" = 1 ] && [ "$2" = 1 ]' _ "$(abas Coordenador)" "$(clientes proj--coordenador)"
conferir "o comando da aba é o attach da sessão" \
  jq -se 'any(.[]; index("exec tmux -L jangada attach-session -t '"'=proj--coordenador'"'"))' "$tmp/orca/chamadas.jsonl"
com_orca jangada-coordenador --projeto "$proj"; rc=$?
conferir "retomar com a sessão viva não repete a aba ($rc)" bash -c '[ "$1 $2" = "0 1" ]' _ "$rc" "$(total_abas)"

echo "== tarefas"
abrir t1
conferir "t1 abre" viva proj--t1
conferir "aba t1 anexada à sessão dela" bash -c '[ "$1 $2" = "1 1" ]' _ "$(abas t1)" "$(clientes proj--t1)"
abrir t1
com_orca jangada-orca --projeto "$proj"
conferir "retomar a tarefa e rodar o comando de novo não repetem nada" bash -c '[ "$1 $2" = "2 1" ]' _ "$(total_abas)" "$(chamadas "repo add")"
conferir "o comando direto conta o que achou" bash -c 'grep -q "^Coordenador: aba já aberta" "$1" && grep -q "^t1: aba já aberta" "$1"' _ "$tmp/saida"
sessao_pronta proj--junta "$proj" "$wts/proj/junta"
(PATH="$tmp/orca-bin:$PATH" "$core/bin/jangada-orca" proj--junta >/dev/null 2>"$tmp/junta1") &
a=$!
(PATH="$tmp/orca-bin:$PATH" "$core/bin/jangada-orca" proj--junta >/dev/null 2>"$tmp/junta2") &
b=$!
wait "$a"; ra=$?; wait "$b"; rb=$?
conferir "duas chamadas juntas criam uma aba só" bash -c '[ "$1 $2 $3" = "0 0 1" ]' _ "$ra" "$rb" "$(abas junta)"
sessao_pronta proj--coord--dupla "$proj" "$wts/proj--coord/dupla"
com_orca jangada-orca proj--coord--dupla
conferir "nome com dois hifens: o título é o da tarefa" igual "$(abas dupla)" 1
tm kill-session -t =proj--coord--dupla

echo "== espaço e abas do dono"
jq --arg p "$proj" 'map(if .path == $p then .displayName = "Nome do dono" else . end)' "$tmp/orca/espacos.json" >"$tmp/e.json" && mv "$tmp/e.json" "$tmp/orca/espacos.json"
dono_aba=term_00000000-0000-4000-8000-000000000001
sleep 600 & dono_pid=$!
aba_do_dono "$dono_aba" "minha aba" "$dono_pid"
abrir t2
conferir "aba t2 criada" igual "$(abas t2)" 1
conferir "espaço que já existe mantém o nome" igual "$(jq -r '.[0].displayName' "$tmp/orca/espacos.json")" "Nome do dono"

echo "== terminal que já é do Orca"
aba_propria=term_00000000-0000-4000-8000-000000000002
em_terminal aba "$aba_propria" env PATH="$tmp/orca-bin:$PATH" bash -c "until [ -e '$tmp/orca/vai' ]; do sleep 0.1; done; exec '$core/bin/jangada-coordenador' --projeto '$outro'"
terminal=$!
esperar test -s "$tmp/orca/pid-terminal"
aba_do_dono "$aba_propria" "terminal do dono" "$(cat "$tmp/orca/pid-terminal")"
criadas="$(chamadas "terminal create")"
: >"$tmp/orca/vai"
conferir "o coordenador anexa ao terminal em que foi aberto" esperar com_cliente outro--coordenador
conferir "e esse terminal é o espelho: nenhuma aba criada" igual "$(chamadas "terminal create")" "$criadas"
com_orca jangada-orca --projeto "$outro"
conferir "repetir de fora também não cria" igual "$(chamadas "terminal create")" "$criadas"
# A janela do jangada aberta de dentro da aba do coordenador herda a variável.
sessao_pronta outro--janela "$outro" "$wts/outro/janela"
em_terminal janela "$aba_propria" "$tmux_real" -L jangada attach-session -t '=outro--janela'
janela=$!
esperar com_cliente outro--janela
com_orca jangada-orca --espelhos outro--janela
conferir "janela que herdou a aba do coordenador não passa por espelho" test ! -s "$tmp/saida"
com_orca jangada-orca outro--janela
conferir "e a tarefa ganha a aba dela" igual "$(abas janela)" 1
tm kill-session -t =outro--janela; wait "$janela"

echo "== encerrar"
aba_t1="$(aba_de t1)"
echo sujo >"$wts/proj/t1/sujo.txt"
com_orca jangada-agente-fim proj--t1; rc=$?
conferir "encerramento recusado ($rc): sessão e aba ficam" bash -c '[ "$1" != 0 ] && [ "$2" = 1 ]' _ "$rc" "$(abas t1)"
conferir "recusado: nada é fechado no Orca" igual "$(chamadas "terminal close")" 0
rm "$wts/proj/t1/sujo.txt"
com_orca jangada-agente-fim proj--t1; rc=$?
conferir "encerra ($rc)" bash -c '[ "$1" = 0 ] && [ ! -e "$2" ]' _ "$rc" "$wts/proj/t1"
conferir "a aba da tarefa fecha, e só ela" bash -c '[ "$1 $2" = "0 1" ] && grep -q "$3" "$4"' _ "$(abas t1)" "$(chamadas "terminal close")" "$aba_t1" "$tmp/orca/chamadas.jsonl"
conferir "as abas do dono, do coordenador e de t2 ficam" bash -c '[ "$1 $2 $3" = "1 1 1" ]' _ "$(abas "minha aba")" "$(abas Coordenador)" "$(abas t2)"

# Um shell do dono que digitou o attach continua vivo depois da sessão.
abrir t3
com_orca jangada-orca --espelhos proj--t3
shell_aba=term_00000000-0000-4000-8000-000000000003
rm -f "$tmp/orca/pid-terminal"
em_terminal aba "$shell_aba" bash -c "'$tmux_real' -L jangada attach-session -t '=proj--t3'; sleep 600"
shell_dono=$!
esperar test -s "$tmp/orca/pid-terminal"
aba_do_dono "$shell_aba" "shell do dono" "$(cat "$tmp/orca/pid-terminal")"
# O tmux é filho do shell: as duas abas espelham a sessão.
dois_espelhos() { com_orca jangada-orca --espelhos proj--t3; [ "$(wc -l <"$tmp/saida")" = 2 ]; }
conferir "a aba do Core e o shell do dono espelham t3" esperar dois_espelhos
com_orca jangada-agente-fim proj--t3; rc=$?
conferir "encerrar fecha a aba do Core e deixa o shell do dono ($rc)" bash -c '[ "$1 $2 $3" = "0 0 1" ]' _ "$rc" "$(abas t3)" "$(abas "shell do dono")"
kill "$(cat "$tmp/orca/pid-terminal")" 2>/dev/null; wait "$shell_dono"

abrir t5
# Falha no encerramento depois de a sessão acabar: a pasta fica, e a aba também.
abrir t4
mkdir -p "$estado/revisoes/travas-rodar"; ln -s /dev/null "$estado/revisoes/travas-rodar/proj--t4.lock"
com_orca jangada-agente-fim proj--t4; rc=$?
conferir "falha depois do fim da sessão ($rc): pasta e aba ficam" \
  bash -c '[ "$1" != 0 ] && [ "$2" = 1 ] && [ -d "$3" ]' _ "$rc" "$(abas t4)" "$wts/proj/t4"
rm "$estado/revisoes/travas-rodar/proj--t4.lock"

# Clone que passa a emprestar objetos de outro lugar: encerra mantendo a pasta.
echo "$outro/.git/objects" >"$wts/proj/t5/.git/objects/info/alternates"
RESPOSTA=s com_orca jangada-agente-fim proj--t5; rc=$?
conferir "pasta mantida a pedido ($rc): a sessão acaba e a aba fica" \
  bash -c '[ "$1 $2" = "0 1" ] && [ -d "$3" ] && grep -q "pasta mantida" "$4"' _ "$rc" "$(abas t5)" "$wts/proj/t5" "$tmp/erro"
conferir "pasta mantida: a sessão acabou" nao viva proj--t5

echo "== restaurar"
com_orca jangada-agentes --restaurar proj--t4; rc=$?
conferir "restaurar t4 abre uma aba anexada ($rc)" bash -c '[ "$1 $2" = "0 1" ]' _ "$rc" "$(clientes proj--t4)"
tm kill-session -t =proj--t4
com_orca jangada-agentes --restaurar; rc=$?
conferir "restaurar todas também ($rc)" bash -c '[ "$1 $2" = "0 1" ] && grep -q "sessões restauradas: 1" "$3"' _ "$rc" "$(clientes proj--t4)" "$tmp/saida"

echo "== fim do coordenador"
antes="$(todas_chamadas)"
com_orca jangada-coordenador --fim outro--coordenador; rc=$?
conferir "--fim não chama o Orca ($rc)" bash -c '[ "$1" = 0 ] && [ "$2" = "$3" ]' _ "$rc" "$antes" "$(todas_chamadas)"
wait "$terminal"
com_orca jangada-coordenador --finalizar outro--coordenador
conferir "--finalizar também não" igual "$antes" "$(todas_chamadas)"

echo "== o clone nunca chega ao Orca"
conferir "houve chamadas a conferir" test "$(todas_chamadas)" -gt 20
conferir "nenhuma chamada leva a pasta das tarefas" nao grep -qF "$wts" "$tmp/orca/chamadas.jsonl"
antes="$(todas_chamadas)"
sessao_pronta proj--raiz-falsa "$wts/proj/t2" "$wts/proj/outra"
sessao_pronta proj--raiz-igual "$proj/igual" "$proj/igual"; mkdir -p "$proj/igual"
ln -s "$wts/proj/t2" "$tmp/atalho"
sessao_pronta proj--raiz-link "$tmp/atalho" ""
tm new-session -d -s proj--sem-copia 'sleep 600'
mkdir -p "$estado/sessoes/proj--sem-copia"
jq -n --arg r "$outro" '{sessao: "proj--sem-copia", raiz: $r}' >"$estado/sessoes/proj--sem-copia/proj--sem-copia.json"
for s in raiz-falsa raiz-igual raiz-link sem-copia; do
  com_orca jangada-orca "proj--$s"; rc=$?
  conferir "$s: recusada com um aviso ($rc)" bash -c '[ "$1" = 1 ] && [ "$(wc -l <"$2")" = 1 ]' _ "$rc" "$tmp/erro"
  tm kill-session -t "=proj--$s"
done
com_orca jangada-orca --projeto "$wts/proj/t2"
conferir "e nenhuma delas chamou o Orca" igual "$antes" "$(todas_chamadas)"
rm -rf "${proj:?}/igual"

echo "== Orca com problema"
for m in fechado erro formato cortado lento; do
  modo "$m"
  inicio=$SECONDS
  abrir "p-$m"
  conferir "$m: a tarefa abre, com um aviso e em menos de 20 s" \
    bash -c '[ "$1" = 1 ] && (($2 < 20))' _ "$(grep -c 'aviso: Orca não organizado' "$tmp/erro")" "$((SECONDS - inicio))"
  conferir "$m: a sessão está viva" viva "proj--p-$m"
  conferir "$m: nenhuma aba criada" igual "$(abas "p-$m")" 0
done
conferir "o texto do Orca sai sem caractere de controle" nao grep -q $'\x1b' "$tmp/erro"
com_orca jangada-coordenador --projeto "$proj"; rc=$?
conferir "lento: retomar o coordenador segue ($rc)" bash -c '[ "$1" = 0 ]' _ "$rc"
conferir "lento: com um aviso" um_aviso
com_orca jangada-agente-fim proj--t2; rc=$?
conferir "lento: o encerramento termina, e a aba fica ($rc)" bash -c '[ "$1 $2" = "0 1" ] && [ ! -e "$3" ]' _ "$rc" "$(abas t2)" "$wts/proj/t2"
conferir "lento: com um aviso ao fechar" um_aviso
modo sem-anexar
com_orca jangada-orca proj--p-erro; rc=$?
conferir "aba que não anexa é fechada, com aviso ($rc)" bash -c '[ "$1 $2" = "1 0" ]' _ "$rc" "$(abas p-erro)"
modo ""

echo "== desligado, ausente e isolado"
conf $'JANGADA_ORCA=0\n'
antes="$(todas_chamadas)"
com_orca jangada-orca --projeto "$proj"; rc=$?
conferir "JANGADA_ORCA=0: silêncio e nenhuma chamada ($rc)" \
  bash -c '[ "$1 $2" = "0 $3" ] && [ ! -s "$4" ] && [ ! -s "$5" ]' _ "$rc" "$antes" "$(todas_chamadas)" "$tmp/saida" "$tmp/erro"
conf
JANGADA_ISOLADO=1 com_orca jangada-orca --projeto "$proj"
conferir "dentro do isolamento: nenhuma chamada" igual "$antes" "$(todas_chamadas)"
rmdir "$tmp/config/orca"
com_orca jangada-orca --projeto "$proj"; rc=$?
conferir "Orca nunca usado com esta configuração: silêncio ($rc)" \
  bash -c '[ "$1 $2" = "0 $3" ] && [ ! -s "$4" ]' _ "$rc" "$antes" "$(todas_chamadas)" "$tmp/erro"
mkdir "$tmp/config/orca"
"$core/bin/jangada-orca" --projeto "$proj" >"$tmp/saida" 2>&1; rc=$?
conferir "sem o programa: silêncio ($rc)" bash -c '[ "$1" = 0 ] && [ ! -s "$2" ]' _ "$rc" "$tmp/saida"

echo "== sem o Orca, igual à base"
if git -C "$repo" cat-file -e "$base_sem_orca:bin/jangada-coordenador" 2>/dev/null; then
  mkdir "$tmp/base"
  git -C "$repo" archive "$base_sem_orca" agentes bin delegacao nucleo orquestracao provedores testes validacao | tar -x -C "$tmp/base"
  preparar_core "$tmp/base"
  # Abre coordenador e tarefa num estado vazio e guarda saída e argumentos do
  # tmux. Troca o que muda a cada abertura: pasta do Core e identificadores.
  percurso() { # CORE DESTINO
    tm kill-server >/dev/null 2>&1
    chmod -R u+rwx "${casa:?}"; rm -rf "${casa:?}"; mkdir -p "$casa"
    git -C "$proj" for-each-ref --format='%(refname)' refs/heads/agente | while read -r r; do git -C "$proj" update-ref -d "$r"; done
    rm -f "$2"
    (
      cd "$proj" || exit
      export JANGADA_CORE_PATH="$1" REGISTRO_TMUX="$2.tmux"
      rm -f "$REGISTRO_TMUX"
      for _ in 1 2; do timeout 60 "$1/bin/jangada-coordenador" --projeto "$proj"; echo "rc=$?"; done
      for _ in 1 2; do timeout 60 "$1/bin/jangada-agente" --projeto "$proj" --agente claude --revisor codex --nome igual; echo "rc=$?"; done
      timeout 60 "$1/bin/jangada-agente-fim" proj--igual; echo "rc=$?"
    ) </dev/null >"$2" 2>&1
    sed -i -E -e "s#$1#CORE#g" -e 's/exe-[0-9a-f]{16}/EXE/g' -e 's/[0-9a-f]{32,64}/HEX/g' -e 's/[0-9]{8}-[0-9]{6}-[0-9]+/DATA/g' "$2" "$2.tmux"
  }
  percurso "$tmp/base" "$tmp/da-base"
  percurso "$core" "$tmp/de-agora"
  conferir "a comparação abriu as duas sessões" bash -c '[ "$(grep -c new-session "$1")" = 2 ]' _ "$tmp/da-base.tmux"
  conferir "saída igual ao abrir, retomar e encerrar" cmp "$tmp/da-base" "$tmp/de-agora"
  conferir "argumentos do tmux iguais" cmp "$tmp/da-base.tmux" "$tmp/de-agora.tmux"
else
  echo "pulado comparação com a base: o commit $base_sem_orca não está neste repositório"
fi

echo "== o agente isolado não alcança o Orca"
# Casa fora do /tmp, que o isolamento troca por um vazio: ali o soquete sumiria
# sem prova de que a casa mínima o esconde.
soquetes=""
if ! bwrap --ro-bind / / --dev /dev --proc /proc true 2>/dev/null; then
  pular "isolamento real: o bwrap não cria namespace aqui"
elif ! casa_fora="$(mkdir -p "$cache_real" && mktemp -d "$cache_real/teste-orca.XXXXXX" 2>/dev/null)"; then
  pular "isolamento real: $cache_real não é gravável aqui"
else
  orca_casa="$casa_fora/.config/orca"
  mkdir -p "$orca_casa/daemon" "$orca_casa/linux-orca-cli-shim"
  python3 - "$orca_casa/o-1.sock" "$orca_casa/daemon/pty.sock" "$tmp/run/orca.sock" >/dev/null 2>&1 <<'FIM' &
import os, socket, sys, time
abertos = []
for caminho in sys.argv[1:]:
    s = socket.socket(socket.AF_UNIX)
    os.chdir(os.path.dirname(caminho)); s.bind(os.path.basename(caminho)); s.listen()
    abertos.append(s)
time.sleep(600)
FIM
  soquetes=$!
  esperar test -S "$tmp/run/orca.sock"
  abrir preso
  # O linux-orca-cli-shim entra no PATH de quem abre de um terminal do Orca.
  isolado() { # [VARIAVEL=VALOR]
    # shellcheck disable=SC2016 # roda no isolamento
    (cd "$wts/proj/preso" && env HOME="$casa_fora" PATH="$orca_casa/linux-orca-cli-shim:$PATH" ORCA_TERMINAL_HANDLE="$dono_aba" \
      ORCA_USER_DATA_PATH="$orca_casa" ORCA_AGENT_HOOK_TOKEN=x ORCA_PANE_KEY=x JANGADA_SESSAO=proj--preso "$@" \
      timeout 60 "$core/bin/jangada-isolar" -- bash -c '
        echo dentro; compgen -e | grep "^ORCA_"; find "$1" "$2" -type s' _ "$orca_casa" "$tmp/run") >"$tmp/saida" 2>"$tmp/erro"
  }
  isolado
  conferir "o isolamento rodou" grep -qx dentro "$tmp/saida"
  conferir "nenhuma variável ORCA_* entra" nao grep -q '^ORCA_' "$tmp/saida"
  conferir "nenhum soquete do Orca aparece" nao grep -q 'sock$' "$tmp/saida"
  # Os modos antigos mostram os dois: a conferência acima enxerga o que procura.
  isolado JANGADA_ISOLAR_CASA=inteira JANGADA_ISOLAR_AMBIENTE=herdado
  conferir "controle: nos modos antigos, variável e soquete aparecem" \
    bash -c 'grep -q "^ORCA_TERMINAL_HANDLE" "$1" && grep -q "pty.sock$" "$1"' _ "$tmp/saida"
fi
kill ${soquetes:+"$soquetes"} "$dono_pid" 2>/dev/null

if ((falhas)); then echo "$falhas falha(s)"; exit 1; fi
echo "tudo certo"
