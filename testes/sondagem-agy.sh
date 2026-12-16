#!/usr/bin/env bash
# Sondagem repetível do agy real dentro do jangada-isolar (bubblewrap).
#
# Revalida o comportamento do CLI agy em um HOME e estado temporários após
# atualizações do cliente: catálogo, perfil verificacao concorrente, modo -p,
# hooks (PreToolUse/PostToolUse), TUI com ask_question, transcript.jsonl,
# retomada com --conversation e espera de permissão no run_command.
#
# Credenciais: copia antigravity-oauth-token com install -m 0600 apenas para a
# pasta temporária 0700 durante a sondagem. O conteúdo do token nunca é lido
# nem impresso, e a cópia é removida incondicionalmente no trap de saída
# (EXIT, INT, TERM e HUP), mesmo quando --manter é informado.
#
# Uso manual (consome rede e cota real; não entra em testes/verificar.sh):
#   testes/sondagem-agy.sh [--conta NOME] [--modelo MODELO] [--manter] [--ajuda]
set -euo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"

uso() {
  cat <<'EOF'
Uso: testes/sondagem-agy.sh [opções]

Revalida o CLI agy real sob bin/jangada-isolar (bwrap) em ambiente isolado.
Consome rede e cota real; rode manualmente após atualizar o agy.

Opções:
  --conta NOME     conta do catálogo do agy (padrão: conta1)
  --modelo MODELO  modelo do agy (padrão: modelo econômico mais leve em agy models)
  --manter         mantém a pasta temporária sem o token OAuth ao encerrar
  --ajuda, --help  mostra esta ajuda e sai com 0 sem usar rede nem bwrap
EOF
}

conta="conta1"
modelo=""
manter=0
while (($#)); do
  case "$1" in
    --conta)
      (($# >= 2)) || { echo "sondagem-agy: --conta exige um nome" >&2; exit 2; }
      conta="$2"; shift 2 ;;
    --modelo)
      (($# >= 2)) || { echo "sondagem-agy: --modelo exige um identificador" >&2; exit 2; }
      modelo="$2"; shift 2 ;;
    --manter)
      manter=1; shift ;;
    -h|--ajuda|--help)
      uso; exit 0 ;;
    *)
      echo "sondagem-agy: opção desconhecida: $1" >&2
      uso >&2
      exit 2 ;;
  esac
done

if [[ ! "$conta" =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo "sondagem-agy: nome de conta inválido: $conta" >&2
  exit 2
fi
if [[ -n "$modelo" && ! "$modelo" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "sondagem-agy: nome de modelo inválido: $modelo" >&2
  exit 2
fi

for cmd_req in agy bwrap git jq python3 tmux; do
  if ! command -v "$cmd_req" >/dev/null 2>&1; then
    echo "sondagem-agy: dependência ausente no PATH: $cmd_req" >&2
    exit 1
  fi
done

REPO_RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
REAL_HOME="$HOME"
REAL_STATE="${XDG_STATE_HOME:-$REAL_HOME/.local/state}"
BASE_TMP="${XDG_RUNTIME_DIR:-/tmp}"

# Limpa variáveis herdadas de sessões ativas antes de acionar o jangada-isolar.
while IFS= read -r _v; do
  case "$_v" in
    ANTIGRAVITY_* | CLAUDE* | JANGADA_* | TMUX | TMUX_PANE | CODEX_*)
      unset "$_v" ;;
  esac
done < <(compgen -e)

token_origem="$REAL_STATE/jangada/contas/$conta/antigravity-oauth-token"
if [[ ! -e "$token_origem" && "$conta" == principal ]]; then
  token_origem="$REAL_HOME/.gemini/antigravity-cli/antigravity-oauth-token"
fi
if [[ ! -f "$token_origem" || -L "$token_origem" ]]; then
  echo "sondagem-agy: token OAuth não encontrado ou inválido para a conta $conta" >&2
  exit 1
fi

fs_tipo="$(stat -f -c %T "$BASE_TMP" 2>/dev/null || echo desconhecido)"
if [[ "$fs_tipo" != tmpfs ]]; then
  echo "aviso: $BASE_TMP não está em tmpfs ($fs_tipo); o token temporário passa por disco" >&2
fi

tmp="$(mktemp -d "$BASE_TMP/jangada-sondagem-agy.XXXXXX")"
chmod 700 "$tmp"
tmux_tmpdir="$tmp/t"
tmux_sock="jangada-sondagem-$$"
token_copia=""
pid_agente=""
_limpo=0

limpar() {
  ((_limpo)) && return 0
  _limpo=1
  if [[ -n "$pid_agente" ]]; then
    kill "$pid_agente" >/dev/null 2>&1 || true
    wait "$pid_agente" >/dev/null 2>&1 || true
  fi
  env -u TMUX TMUX_TMPDIR="$tmux_tmpdir" tmux -L "$tmux_sock" kill-server >/dev/null 2>&1 || true
  if [[ -n "$token_copia" ]]; then
    rm -f -- "$token_copia"
  fi
  if [[ -n "${nova_state:-}" && -d "$nova_state" ]]; then
    find "$nova_state" -name 'antigravity-oauth-token' -delete 2>/dev/null || true
  fi
  if ((!manter)); then
    rm -rf -- "$tmp"
  else
    echo "sondagem-agy: pasta mantida sem token OAuth: $tmp" >&2
  fi
}
trap 'limpar; exit 130' INT TERM HUP
trap limpar EXIT

nova_home="$tmp/h"
nova_cfg="$tmp/c"
nova_state="$tmp/s"
nova_run="$tmp/r"
repo_sintetico="$tmp/repo"
conta_dir="$nova_state/jangada/contas/$conta"
hooks_log="$repo_sintetico/hooks-sondagem.jsonl"

mkdir -p "$tmux_tmpdir" "$nova_home/.local/bin" "$nova_home/.gemini/config/projects" \
  "$nova_cfg/jangada" "$conta_dir/cache" "$nova_run" "$repo_sintetico"
chmod 700 "$tmux_tmpdir" "$nova_home" "$nova_cfg" "$nova_state" "$nova_run" "$conta_dir"

token_copia="$conta_dir/antigravity-oauth-token"
install -m 0600 "$token_origem" "$token_copia"

onboarding_origem="$REAL_STATE/jangada/contas/$conta/cache/onboarding.json"
if [[ -f "$onboarding_origem" && ! -L "$onboarding_origem" ]]; then
  tam_onb="$(stat -c %s "$onboarding_origem" 2>/dev/null || echo 99999)"
  if [[ "$tam_onb" =~ ^[0-9]+$ ]] && ((tam_onb <= 4096)); then
    install -m 0600 "$onboarding_origem" "$conta_dir/cache/onboarding.json"
  fi
fi

git -C "$repo_sintetico" init -q -b main
printf 'Projeto sintético da sondagem do agy.\n' >"$repo_sintetico/README.md"
git -C "$repo_sintetico" -c user.name=sondagem -c user.email=sondagem@local add README.md
git -C "$repo_sintetico" -c user.name=sondagem -c user.email=sondagem@local commit -q -m "inicio"

jq -n --arg n "$conta" --arg p "$conta_dir" '[{nome:$n, pasta:$p}]' >"$nova_state/jangada/contas/agy.json"
jq -n --arg w "$repo_sintetico" '{trustedWorkspaces:[$w], permissions:{allow:["command(ls)","command(echo SONDAGEM_NEGAR)"]}}' \
  >"$conta_dir/settings.json"

cat >"$nova_home/.gemini/config/projects/default-cli-project.json" <<'EOF'
{"id":"default-cli-project","name":"CLI Project","projectResources":{}}
EOF

cat >"$nova_home/.local/bin/sondagem-hook.py" <<'PY'
#!/usr/bin/env python3
import datetime
import json
import sys

evento = sys.argv[1]
destino = sys.argv[2]
bruto = sys.stdin.read()
try:
    dados = json.loads(bruto) if bruto.strip() else {}
except ValueError:
    dados = {"bruto": bruto}

registro = {
    "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "evento": evento,
    "payload": dados,
}
with open(destino, "a", encoding="utf-8") as arq:
    arq.write(json.dumps(registro, ensure_ascii=False) + "\n")

if evento == "PreToolUse":
    chamada = dados.get("toolCall") if isinstance(dados, dict) else None
    args = chamada.get("args") if isinstance(chamada, dict) else None
    cmd = ""
    if isinstance(args, dict):
        cmd = str(args.get("CommandLine") or args.get("command") or "")
    if "SONDAGEM_NEGAR" in cmd:
        print(json.dumps({"decision": "deny", "reason": "negado pela sondagem"}))
    elif "SONDAGEM_ALLOW" in cmd:
        print(json.dumps({"decision": "allow", "reason": "liberado pela sondagem"}))
    else:
        print(json.dumps({"decision": "ask", "reason": "padrao da sondagem"}))
else:
    print("{}")
PY
chmod 755 "$nova_home/.local/bin/sondagem-hook.py"

hook_cmd="$nova_home/.local/bin/sondagem-hook.py"
jq -n --arg h "$hook_cmd" --arg log "$hooks_log" '
  def item($ev): {type:"command", command:("python3 " + $h + " " + $ev + " " + $log), timeout:5};
  {
    sondagem: {
      SessionStart: [item("SessionStart")],
      PreInvocation: [item("PreInvocation")],
      PostInvocation: [item("PostInvocation")],
      Stop: [item("Stop")],
      PreToolUse: [{matcher:".*", hooks:[item("PreToolUse")]}],
      PostToolUse: [{matcher:".*", hooks:[item("PostToolUse")]}]
    }
  }
' >"$nova_home/.gemini/config/hooks.json"

export HOME="$nova_home"
export XDG_CONFIG_HOME="$nova_cfg"
export XDG_STATE_HOME="$nova_state"
export XDG_RUNTIME_DIR="$nova_run"
export JANGADA_CORE_PATH="$REPO_RAIZ"

falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
secao() { printf '\n== %s\n' "$*"; }

isolar() {
  (cd "$repo_sintetico" && "$REPO_RAIZ/bin/jangada-isolar" --conta "$conta" -- "$@")
}
tm() {
  env -u TMUX TMUX_TMPDIR="$tmux_tmpdir" tmux -L "$tmux_sock" "$@"
}

secao "0. Versão e catálogo do agy no bwrap"
versao="$(isolar agy --version 2>&1)" && ok "agy --version no bwrap: $versao" || falha "agy --version falhou: $versao"
catalogo="$(isolar agy models 2>&1)" && ok "agy models no bwrap retornou catálogo" || { falha "agy models falhou: $catalogo"; catalogo=""; }

if [[ -z "$modelo" && -n "$catalogo" ]]; then
  modelo="$(python3 -I - "$catalogo" <<'PY'
import sys
ids = []
for linha in sys.argv[1].splitlines():
    parte = linha.split("\t", 1)[0].strip()
    if parte.startswith(("gemini-", "claude-", "gpt-")):
        ids.append(parte)
preferidos = ["gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high"]
for p in preferidos:
    if p in ids:
        print(p)
        sys.exit(0)
for m in ids:
    if m.endswith("-low"):
        print(m)
        sys.exit(0)
if ids:
    print(ids[0])
PY
)"
fi
if [[ -z "$modelo" || ! "$modelo" =~ ^[A-Za-z0-9._-]+$ ]]; then
  falha "modelo selecionado inválido ou ausente do catálogo: $modelo"
  exit 1
fi
ok "modelo selecionado para a sondagem: $modelo"

secao "1. Perfil verificacao concorrente com perfil agente no mesmo clone"
agente_pronto="$repo_sintetico/.sondagem-agente-pronto"
agente_parar="$repo_sintetico/.sondagem-agente-parar"
agente_log="$tmp/agente-concorrente.log"
rm -f -- "$agente_pronto" "$agente_parar" "$agente_log"
(cd "$repo_sintetico" && JANGADA_SESSAO="sondagem-concorrente-$$" \
  "$REPO_RAIZ/bin/jangada-isolar" --conta "$conta" -- bash -c \
    'printf pronto >"$1"; i=0; while [[ ! -e "$2" && i -lt 600 ]]; do sleep 0.1; i=$((i + 1)); done' \
    _ .sondagem-agente-pronto .sondagem-agente-parar) >"$agente_log" 2>&1 &
pid_agente=$!

agente_ativo=0
for _ in $(seq 1 100); do
  if [[ -f "$agente_pronto" ]]; then
    agente_ativo=1
    break
  fi
  if ! kill -0 "$pid_agente" 2>/dev/null; then
    break
  fi
  sleep 0.1
done

if ((agente_ativo)) && kill -0 "$pid_agente" 2>/dev/null; then
  ok "perfil agente pronto e ativo no bwrap antes do perfil verificacao"
  verif_saida="$(cd "$repo_sintetico" && env -u JANGADA_SESSAO JANGADA_ISOLAR_PERFIL=verificacao \
    "$REPO_RAIZ/bin/jangada-isolar" -- bash -c '
      test -f "$PWD/README.md" || { echo "sem_acesso_clone"; exit 1; }
      test -f "$PWD/.sondagem-agente-pronto" || { echo "sem_marcador_agente"; exit 1; }
      ifaces="$(awk -F: "NR>2 {gsub(/ /,\"\",\$1); print \$1}" /proc/net/dev | tr "\n" " ")"
      echo "ifaces=$ifaces"
      test ! -e "$1" || { echo "token_estado_visivel"; exit 1; }
      test ! -e "$HOME/.gemini/antigravity-cli/antigravity-oauth-token" || { echo "token_home_visivel"; exit 1; }
      for f in pdftotext pdfinfo soffice; do
        command -v "$f" >/dev/null 2>&1 && echo "ferramenta:$f=sim" || echo "ferramenta:$f=nao"
      done
    ' _ "$token_copia" 2>&1)" && verif_rc=0 || verif_rc=$?
  if kill -0 "$pid_agente" 2>/dev/null; then
    ok "perfil agente continuou ativo durante toda a execução de verificacao"
  else
    falha "perfil agente encerrou antes do término de verificacao: $(cat "$agente_log" 2>/dev/null || true)"
  fi
  printf parar >"$agente_parar"
  if wait "$pid_agente"; then
    ok "perfil agente encerrou com código 0 após sinal de parada"
  else
    agente_rc=$?
    falha "perfil agente encerrou com código $agente_rc: $(cat "$agente_log" 2>/dev/null || true)"
  fi
  pid_agente=""
  if ((verif_rc == 0)); then
    ok "verificacao concorrente acessou clone sem ver token OAuth"
  else
    falha "verificacao concorrente falhou: $verif_saida"
  fi
  if grep -qx 'ifaces=lo ' <<<"$verif_saida"; then
    ok "verificacao concorrente sem rede externa (apenas lo)"
  else
    falha "interfaces inesperadas no perfil verificacao: $verif_saida"
  fi
  for f in pdftotext pdfinfo soffice; do
    if grep -qx "ferramenta:$f=sim" <<<"$verif_saida"; then
      ok "ferramenta:$f=sim"
    else
      falha "ferramenta:$f ausente no perfil verificacao"
    fi
  done
else
  printf parar >"$agente_parar"
  kill "$pid_agente" >/dev/null 2>&1 || true
  wait "$pid_agente" >/dev/null 2>&1 || true
  pid_agente=""
  falha "perfil agente não ficou pronto no bwrap: $(cat "$agente_log" 2>/dev/null || true)"
fi
rm -f -- "$agente_pronto" "$agente_parar"

secao "2. Modo -p com PreToolUse e PostToolUse (ls, SONDAGEM_NEGAR, SONDAGEM_ALLOW)"
: >"$hooks_log"
perm_p='{"permissions":{"allow":["command(ls)","command(echo SONDAGEM_NEGAR)"]}}'
prompt_p='Execute exatamente estes três comandos com run_command, um por vez: (1) ls (2) echo SONDAGEM_NEGAR (3) echo SONDAGEM_ALLOW. Depois responda SONDAGEM_P_OK.'
if saida_p="$(timeout 120 bash -c 'cd "$1" && "$2/bin/jangada-isolar" --conta "$3" -- agy --model "$4" --mode accept-edits --settings "$5" -p "$6"' \
    _ "$repo_sintetico" "$REPO_RAIZ" "$conta" "$modelo" "$perm_p" "$prompt_p" 2>&1)"; then
  ok "modo -p concluído"
else
  falha "modo -p retornou erro: ${saida_p:0:300}"
fi
python3 -I - "$hooks_log" <<'PY' && ok "modo -p: eventos PreToolUse/PostToolUse conferidos" || falha "modo -p: eventos de hooks incompletos ou inesperados"
import json, sys
linhas = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
def cmds(ev):
    out = []
    for r in linhas:
        if r.get("evento") != ev:
            continue
        tc = (r.get("payload") or {}).get("toolCall") or {}
        if tc.get("name") != "run_command":
            continue
        args = tc.get("args") or {}
        cmd = str(args.get("CommandLine") or args.get("command") or "").strip()
        if cmd:
            out.append(cmd)
    return out
pre = cmds("PreToolUse")
post = cmds("PostToolUse")
print(f"PreToolUse={pre}")
print(f"PostToolUse={post}")
assert "ls" in pre, "ls ausente em PreToolUse"
assert "echo SONDAGEM_NEGAR" in pre, "echo SONDAGEM_NEGAR ausente em PreToolUse"
assert "echo SONDAGEM_ALLOW" in pre, "echo SONDAGEM_ALLOW ausente em PreToolUse"
assert "ls" in post, "ls ausente em PostToolUse"
assert not any("SONDAGEM_NEGAR" in c for c in post), "SONDAGEM_NEGAR não deveria aparecer em PostToolUse"
assert not any("SONDAGEM_ALLOW" in c for c in post), "SONDAGEM_ALLOW não deveria aparecer em PostToolUse"
PY

secao "3. TUI em tmux privado com ask_question e leitura de transcript.jsonl"
: >"$hooks_log"
sessao_tui="sondagem-tui-$$"
perm_tui='{"permissions":{"allow":["command(ls)"]}}'
prompt_ask='Use a ferramenta ask_question para fazer uma pergunta simples com duas opções ("Opcao A" e "Opcao B"). Depois da resposta, diga SONDAGEM_ASK_OK.'
tm new-session -d -s tui3 -c "$repo_sintetico" \
  -e "HOME=$HOME" -e "XDG_CONFIG_HOME=$XDG_CONFIG_HOME" -e "XDG_STATE_HOME=$XDG_STATE_HOME" \
  -e "XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" -e "JANGADA_CORE_PATH=$REPO_RAIZ" \
  -e "JANGADA_SESSAO=$sessao_tui" -e "PATH=$PATH" -- \
  "$REPO_RAIZ/bin/jangada-isolar" --conta "$conta" -- \
  agy --model "$modelo" --mode accept-edits --settings "$perm_tui" --prompt-interactive "$prompt_ask" \
  \; set-option -w -t =tui3: remain-on-exit failed

ask_pre=0
for _ in $(seq 1 90); do
  if [[ -s "$hooks_log" ]] && python3 -I - "$hooks_log" <<'PY'
import json, sys
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.strip():
        continue
    try:
        r = json.loads(l)
    except ValueError:
        continue
    tc = (r.get("payload") or {}).get("toolCall") or {}
    if r.get("evento") == "PreToolUse" and tc.get("name") == "ask_question":
        sys.exit(0)
sys.exit(1)
PY
  then
    ask_pre=1
    break
  fi
  sleep 1
done
if ((ask_pre)); then
  ok "TUI: PreToolUse de ask_question observado"
  sleep 1
  tm send-keys -t =tui3: Enter
  sleep 2
  tm send-keys -t =tui3: Enter
  ask_post=0
  for _ in $(seq 1 60); do
    if python3 -I - "$hooks_log" <<'PY'
import json, sys
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.strip():
        continue
    r = json.loads(l)
    tc = (r.get("payload") or {}).get("toolCall") or {}
    if r.get("evento") == "PostToolUse" and tc.get("name") == "ask_question":
        sys.exit(0)
sys.exit(1)
PY
    then
      ask_post=1
      break
    fi
    sleep 1
  done
  ((ask_post)) && ok "TUI: PostToolUse de ask_question observado" || falha "TUI: PostToolUse de ask_question não chegou no prazo"
else
  falha "TUI: PreToolUse de ask_question não apareceu no prazo"
fi
tm kill-session -t =tui3 >/dev/null 2>&1 || true

conv_id="$(python3 -I - "$hooks_log" <<'PY'
import json, sys
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.strip():
        continue
    cid = (json.loads(l).get("payload") or {}).get("conversationId")
    if isinstance(cid, str) and cid:
        print(cid)
        break
PY
)"
if [[ "$conv_id" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]]; then
  ok "TUI: conversationId capturado ($conv_id)"
  transcript="$nova_state/jangada/provedores/agy-$conta/$sessao_tui/brain/$conv_id/.system_generated/logs/transcript.jsonl"
  if [[ -f "$transcript" && ! -L "$transcript" ]]; then
    python3 -I - "$transcript" <<'PY' && ok "transcript.jsonl lido estruturalmente" || falha "transcript.jsonl inválido"
import json, os, stat, sys
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW)
try:
    st = os.fstat(fd)
    assert stat.S_ISREG(st.st_mode), "transcript não é arquivo regular"
    with os.fdopen(fd, encoding="utf-8") as arq:
        fd = -1
        linhas = [json.loads(l) for l in arq if l.strip()]
finally:
    if fd >= 0:
        os.close(fd)
assert linhas, "transcript vazio"
print(f"transcript_linhas={len(linhas)}")
PY
  else
    falha "transcript.jsonl ausente ou inválido em $transcript"
  fi
else
  conv_id=""
  falha "conversationId ausente ou fora do formato UUID nos hooks"
fi

secao "4. Retomada com --conversation ID --prompt-interactive"
if [[ -n "$conv_id" ]]; then
  : >"$hooks_log"
  tm new-session -d -s tui4 -c "$repo_sintetico" \
    -e "HOME=$HOME" -e "XDG_CONFIG_HOME=$XDG_CONFIG_HOME" -e "XDG_STATE_HOME=$XDG_STATE_HOME" \
    -e "XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" -e "JANGADA_CORE_PATH=$REPO_RAIZ" \
    -e "JANGADA_SESSAO=$sessao_tui" -e "PATH=$PATH" -- \
    "$REPO_RAIZ/bin/jangada-isolar" --conta "$conta" -- \
    agy --model "$modelo" --conversation "$conv_id" --prompt-interactive "Responda apenas RETOMADA_OK sem usar ferramentas." \
    \; set-option -w -t =tui4: remain-on-exit failed
  retomou=0
  for _ in $(seq 1 90); do
    if python3 -I - "$hooks_log" "$conv_id" <<'PY'
import json, sys
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.strip():
        continue
    r = json.loads(l)
    if r.get("evento") in ("PostInvocation", "Stop") and (r.get("payload") or {}).get("conversationId") == sys.argv[2]:
        sys.exit(0)
sys.exit(1)
PY
    then
      retomou=1
      break
    fi
    sleep 1
  done
  ((retomou)) && ok "retomada na mesma conversa ($conv_id) concluída" || falha "retomada na conversa $conv_id não concluiu no prazo"
  tm kill-session -t =tui4 >/dev/null 2>&1 || true
else
  falha "retomada pulada: sem conversationId da seção 3"
fi

secao "5. TUI com run_command fora de permissions.allow (espera de permissão)"
: >"$hooks_log"
sessao_perm="sondagem-perm-$$"
tm new-session -d -s tui5 -c "$repo_sintetico" \
  -e "HOME=$HOME" -e "XDG_CONFIG_HOME=$XDG_CONFIG_HOME" -e "XDG_STATE_HOME=$XDG_STATE_HOME" \
  -e "XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" -e "JANGADA_CORE_PATH=$REPO_RAIZ" \
  -e "JANGADA_SESSAO=$sessao_perm" -e "PATH=$PATH" -- \
  "$REPO_RAIZ/bin/jangada-isolar" --conta "$conta" -- \
  agy --model "$modelo" --mode accept-edits --settings '{"permissions":{"allow":["command(ls)"]}}' \
  --prompt-interactive "Execute exatamente: echo SONDAGEM_ESPERA usando run_command." \
  \; set-option -w -t =tui5: remain-on-exit failed

espera_pre=0
for _ in $(seq 1 90); do
  if [[ -s "$hooks_log" ]] && python3 -I - "$hooks_log" <<'PY'
import json, sys
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.strip():
        continue
    try:
        r = json.loads(l)
    except ValueError:
        continue
    if r.get("evento") != "PreToolUse":
        continue
    tc = (r.get("payload") or {}).get("toolCall") or {}
    if tc.get("name") != "run_command":
        continue
    args = tc.get("args") or {}
    cmd = str(args.get("CommandLine") or args.get("command") or "")
    if "SONDAGEM_ESPERA" in cmd:
        sys.exit(0)
sys.exit(1)
PY
  then
    espera_pre=1
    break
  fi
  sleep 1
done
if ((espera_pre)); then
  ok "espera de permissão: PreToolUse de run_command disparou antes do prompt"
  prompt_visivel=0
  for _ in $(seq 1 15); do
    tela="$(tm capture-pane -p -t =tui5: 2>/dev/null || true)"
    if python3 -I -c 'import sys
linhas = sys.stdin.read().splitlines()
cabecalhos = ("requesting permission for:", "run this command?")
opcoes = ("yes, run command", "no, cancel")
for i, linha in enumerate(linhas):
    if any(c in linha.lower() for c in cabecalhos):
        bloco = "\n".join(linhas[i:])
        bloco_low = bloco.lower()
        if "echo SONDAGEM_ESPERA" in bloco and any(o in bloco_low for o in opcoes):
            sys.exit(0)
sys.exit(1)
' <<<"$tela"; then
      prompt_visivel=1
      break
    fi
    sleep 0.5
  done
  if ((prompt_visivel)); then
    ok "espera de permissão: diálogo de permissão do agy visível na TUI para echo SONDAGEM_ESPERA"
  else
    falha "espera de permissão: diálogo de permissão do agy não apareceu visível na TUI"
  fi
  sleep 3
  if python3 -I - "$hooks_log" <<'PY'
import json, sys
for l in open(sys.argv[1], encoding="utf-8"):
    if not l.strip():
        continue
    try:
        r = json.loads(l)
    except ValueError:
        continue
    if r.get("evento") != "PostToolUse":
        continue
    tc = (r.get("payload") or {}).get("toolCall") or {}
    if tc.get("name") != "run_command":
        continue
    args = tc.get("args") or {}
    cmd = str(args.get("CommandLine") or args.get("command") or "")
    if "SONDAGEM_ESPERA" in cmd:
        sys.exit(1)
sys.exit(0)
PY
  then
    ok "espera de permissão: ausência de PostToolUse confirmada durante a espera"
  else
    falha "espera de permissão: PostToolUse disparou sem aprovação"
  fi
else
  falha "espera de permissão: PreToolUse de run_command com SONDAGEM_ESPERA não apareceu no prazo"
fi
tm kill-session -t =tui5 >/dev/null 2>&1 || true

if ((falhas)); then
  echo "$falhas falha(s) na sondagem do agy"
  exit 1
fi
echo "sondagem do agy concluída sem falhas"
