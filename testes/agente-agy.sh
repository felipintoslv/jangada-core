#!/usr/bin/env bash
# Testa a sessão de autor do agy: abertura, recusas e restauração.
#
# O tmux falso guarda a pasta, o ambiente e as opções do new-session e executa
# diretamente o array argv do comando (sem shell nem send-keys). O agy falso
# grava os argumentos separados por NUL e responde ao "agy models" com o
# catálogo da conta. O isolador, o jangada-projeto e o registro de início
# também são falsos: os reais exigem o controlador de fora, e o teste roda
# igual dentro de uma sessão isolada. Ao fim, casos com tmux real em servidor
# privado conferem remain-on-exit failed e ausência de shell do host. Nada
# chama o agy real nem a rede.
#
# Uso: testes/agente-agy.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
repo_jangada="$PWD"
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; fi; }
jqok() { jq -e "$@" >/dev/null 2>&1; }

tmp="$(realpath "$(mktemp -d)")"
sock="$(mktemp -d /tmp/jangada-agy-tmux-XXXXXX)"
tmp_outro_fs=""
tmux_real="$(command -v tmux)"
trap 'env -u TMUX TMUX_TMPDIR="$sock" "$tmux_real" -L jangada kill-server >/dev/null 2>&1 || true; rm -rf "$tmp" "$sock"; [[ -z "$tmp_outro_fs" ]] || rm -rf "$tmp_outro_fs"' EXIT
core="$tmp/core"; estado="$tmp/state/jangada"; raiz="$tmp/projetos/app"
wts="$tmp/home/.local/share/jangada-worktrees/app"
perfis="$tmp/config/jangada/agentes"
mkdir -p "$core/bin" "$tmp/bin" "$tmp/home" "$perfis" "$estado/contas/conta1" "$estado/contas/conta2" "$raiz"

for f in "$repo_jangada"/*; do
  case "${f##*/}" in bin | orquestracao) ;; *) ln -s "$f" "$core/${f##*/}" ;; esac
done
for f in "$repo_jangada"/bin/*; do ln -s "$f" "$core/bin/${f##*/}"; done
cp -R "$repo_jangada/orquestracao" "$core/orquestracao"
printf 'import os, sys\nsys.exit(1 if os.environ.get("FALSO_CONFIANCA_FALHAR") == "1" else 0)\n' >"$core/orquestracao/confianca.py"
rm "$core/bin/jangada-isolar" "$core/bin/jangada-projeto"
cat >"$core/bin/jangada-projeto" <<'EOF'
#!/usr/bin/env bash
if [[ " $* " == *" sessao-abortar "* ]]; then
  printf '%s\n' "$*" >>"$FALSO_DIR/projeto.abortado"
  exit 0
fi
echo '{"execucao":"exe-0123456789abcdef"}'
EOF
cat >"$core/bin/jangada-isolar" <<'EOF'
#!/usr/bin/env bash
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
if [[ -e "$FALSO_DIR/real.exit" ]]; then
  [[ ! -e "$FALSO_DIR/real.msg" ]] || cat "$FALSO_DIR/real.msg"
  exit "$(cat "$FALSO_DIR/real.exit")"
fi
FALSO_CONTA="$conta" exec "$@"
EOF
cat >"$tmp/bin/agy" <<'EOF'
#!/usr/bin/env bash
if [[ "$*" == models ]]; then
  [[ ! -e "$FALSO_DIR/sem-catalogo" ]] || exit 1
  printf 'Fetching available models...\n'
  [[ "$FALSO_CONTA" == conta2 ]] || printf 'gemini-4-neon-high\tGemini 4 Neon (High)\n'
  printf 'gemini-4-hydrogen-high\tGemini 4 Hydrogen (High)\n'
  exit 0
fi
pwd >"$FALSO_DIR/agy.pasta"
printf '%s\0' "$@" >"$FALSO_DIR/agy.args"
EOF
cat >"$tmp/bin/tmux" <<'EOF'
#!/usr/bin/env bash
case " $* " in
  *" has-session "*)
    if [[ "${FALSO_TMUX_SESSAO_PERSISTE:-0}" == 1 && -f "$FALSO_DIR/tmux.sessao-viva" ]]; then
      exit 0
    fi
    if [[ "${FALSO_TMUX_JA_EXISTE_NA_TRAVA:-0}" != 0 ]]; then
      n=0
      [[ -f "$FALSO_DIR/tmux.has" ]] && n="$(cat "$FALSO_DIR/tmux.has")"
      n=$((n + 1))
      printf '%s\n' "$n" >"$FALSO_DIR/tmux.has"
      ((n < FALSO_TMUX_JA_EXISTE_NA_TRAVA)) || { [[ -z "${FALSO_TMUX_PLANTAR:-}" ]] || bash -c "$FALSO_TMUX_PLANTAR"; exit 0; }
    fi
    exit 1 ;;
  *" send-keys "*)
    printf '%s\n' "$*" >>"$FALSO_DIR/tmux.sendkeys"
    exit 99 ;;
  *" kill-session "*)
    printf '%s\n' "$*" >>"$FALSO_DIR/tmux.killed"
    rm -f "$FALSO_DIR/tmux.sessao-viva"
    exit 0 ;;
  *" new-session "*)
    if [[ -n "${FALSO_ATRASO_NEW:-}" ]]; then
      : >"$FALSO_DIR/tmux.em-andamento"
      sleep "$FALSO_ATRASO_NEW"
    fi
    [[ "${FALSO_TMUX_FALHAR:-0}" == 1 ]] && exit 1
    imprimir_id=0
    pasta=""; cmd=(); opcoes=(); modo=opts
    while (($#)); do
      if [[ "$modo" == opts ]]; then
        case "$1" in
          -P) imprimir_id=1; shift ;;
          -F) printf '%s\n' "$2" >"$FALSO_DIR/tmux.formato"; shift 2 ;;
          -c) pasta="$2"; printf '%s\n' "$2" >"$FALSO_DIR/tmux.pasta"; shift 2 ;;
          -e) printf '%s\n' "$2" >>"$FALSO_DIR/tmux.ambiente"; shift 2 ;;
          --) modo=cmd; shift ;;
          *) shift ;;
        esac
      elif [[ "$modo" == cmd ]]; then
        if [[ "$1" == ';' ]]; then
          modo=pos; shift
        else
          a="$1"
          [[ "$a" == *'\;' ]] && a="${a%\\;};"
          cmd+=("$a"); shift
        fi
      else
        opcoes+=("$1"); shift
      fi
    done
    if [[ "${FALSO_TMUX_FALHAR_POS:-0}" == 1 ]]; then
      : >"$FALSO_DIR/tmux.sessao-viva"
      ((imprimir_id)) && printf '$99\n'
      exit 1
    fi
    if [[ "${FALSO_TMUX_SESSAO_PERSISTE:-0}" == 1 ]]; then
      : >"$FALSO_DIR/tmux.sessao-viva"
    fi
    ((imprimir_id)) && printf '$99\n'
    printf '%s\0' "${cmd[@]}" >"$FALSO_DIR/tmux.cmd"
    printf '%s\n' "${opcoes[*]}" >"$FALSO_DIR/tmux.opcoes"
    (cd "$pasta" && "${cmd[@]}") ;;
esac
exit 0
EOF
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/claude"
cp "$tmp/bin/claude" "$tmp/bin/codex"
chmod +x "$tmp/bin"/* "$core/bin/jangada-isolar" "$core/bin/jangada-projeto"
git -C "$raiz" init -q -b main
git -C "$raiz" -c user.name=t -c user.email=t@t commit -qm inicio --allow-empty

printf '[{"nome":"conta1","pasta":"%s"},{"nome":"conta2","pasta":"%s"}]\n' \
  "$estado/contas/conta1" "$estado/contas/conta2" >"$estado/contas/agy.json"
contas_novas() {
  local c
  for c in conta1 conta2; do
    jq -n --arg w "$raiz" '{model:"modelo-pessoal", permissions:{allow:["command(pkill)","command(rclone)"]},
      trustedWorkspaces:[$w]}' >"$estado/contas/$c/settings.json"
  done
}
contas_novas
cp "$estado/contas/conta1/settings.json" "$tmp/conta-original.json"

# rodar [VAR=valor...] COMANDO...
rodar() {
  rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar" "$tmp/projeto.abortado"
  env -u JANGADA_ISOLADO -u JANGADA_SESSAO -u JANGADA_DELEGAR -u JANGADA_VALIDAR_REVISOR -u JANGADA_VALIDAR_MODELO \
    -u JANGADA_VALIDAR_ESFORCO -u JANGADA_AUTOR_MODELO -u JANGADA_AUTOR_ESFORCO \
    -u JANGADA_AGY_SETTINGS -u JANGADA_AGY_CONTA -u JANGADA_AGY_CONTA_MONTADA -u JANGADA_AGY_PASTA \
    -u TMUX -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE \
    HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" PATH="$tmp/bin:$PATH" \
    JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp" JANGADA_AGENTE_ESCOLHER=0 "$@" </dev/null >"$tmp/saida" 2>&1
}
abrir() { rodar "${antes[@]}" "$core/bin/jangada-agente" --projeto "$raiz" "$@"; }
antes=()

permissoes='{"permissions":{"allow":["command(git status)","command(git diff)","command(git log)","command(git show)","command(git add)","command(git commit)","command(ls)","command(cat)","command(jangada-rodar)"]}}'
# Compara os argumentos recebidos pelo agy, um a um.
recebeu() { printf '%s\0' "$@" | cmp -s - "$tmp/agy.args"; }
registro() { jqok "$2" "$estado/revisoes/app--$1.json"; }

# Abertura com pedido.
pedido=$'Corrija "aspas" e \'simples\'.\n\nSegunda linha: ação, $(touch invadido) `id` $HOME \\ fim'
abrir --agente agy --nome t1 --prompt "$pedido"
conferir "abertura: sai com 0" test "$?" = 0
inicial="$(cat "$estado/sessoes/app--t1/protocolo-app--t1.md"; echo; printf '%s' "$pedido")"
conferir "abertura: modelo, modo, permissões fechadas e protocolo com o pedido intacto" \
  recebeu --model gemini-4-neon-high --mode accept-edits --settings "$permissoes" --prompt-interactive "$inicial"
conferir "abertura: o protocolo traz os subagentes do agy" grep -q invoke_subagent "$estado/sessoes/app--t1/protocolo-app--t1.md"
conferir "abertura: o pedido não é executado pelo shell" test ! -e "$wts/t1/invadido"
conferir "abertura: clone e ramo criados" \
  bash -c 'test -d "$1/.git" && git -C "$2" show-ref --verify --quiet refs/heads/agente/t1' _ "$wts/t1" "$raiz"
conferir "abertura: isolado, com a conta e a delegação nativa" test "$(cat "$tmp/isolar")" = 'conta1|nativo'
conferir "abertura: registro protegido com conta, modelo e revisor Claude" registro t1 \
  '.agente == "agy" and .conta_agy == "conta1" and .revisor == "claude" and .delegar == "nativo"
   and .modelos_tarefa == {autor:{provedor:"agy", modelo:"gemini-4-neon-high", esforco:"high"},
                           revisor:{provedor:"claude", modelo:"opus", esforco:"high"}}'
conferir "abertura: a sessão recebe o modelo do revisor" grep -qx JANGADA_VALIDAR_MODELO=opus "$tmp/tmux.ambiente"
conferir "abertura: a sessão recebe PATH explícito" grep -q '^PATH=' "$tmp/tmux.ambiente"
conferir "abertura: new-session aplica remain-on-exit failed" grep -q 'set-option -w -t =app--t1: remain-on-exit failed' "$tmp/tmux.opcoes"
conferir "abertura: nenhum send-keys é chamado" test ! -e "$tmp/tmux.sendkeys"
conferir "abertura: nada das permissões nem do modelo da conta no comando" \
  bash -c '! tr "\0" "\n" <"$1" | grep -q "pkill\|rclone\|modelo-pessoal"' _ "$tmp/tmux.cmd"
conferir "abertura: na conta só muda trustedWorkspaces, que ganha o clone" \
  jqok --slurpfile o "$tmp/conta-original.json" --arg w "$wts/t1" \
  'del(.trustedWorkspaces) == ($o[0] | del(.trustedWorkspaces)) and (.trustedWorkspaces | index($w))' \
  "$estado/contas/conta1/settings.json"

# Sem pedido e sem protocolo.
abrir --agente agy --nome t2
conferir "sem pedido: vai o protocolo e a espera" recebeu --model gemini-4-neon-high --mode accept-edits \
  --settings "$permissoes" --prompt-interactive "$(cat "$estado/sessoes/app--t2/protocolo-app--t2.md"; echo; echo Aguarde o pedido antes de agir.)"
antes=(JANGADA_AGENTE_PROTOCOLO=0); abrir --agente agy --nome t3 --prompt "só o pedido"; antes=()
conferir "protocolo desligado: vai só o pedido" recebeu --model gemini-4-neon-high --mode accept-edits \
  --settings "$permissoes" --prompt-interactive "só o pedido"
antes=(JANGADA_AGENTE_PROTOCOLO=0); abrir --agente agy --nome t3b --prompt 'termina com \;'; antes=()
conferir 'argumento terminado em \; preserva a barra invertida' recebeu --model gemini-4-neon-high --mode accept-edits \
  --settings "$permissoes" --prompt-interactive 'termina com \;'

# Modelo e conta pedidos; perfil do usuário.
abrir --agente agy --nome hidro --conta-agy conta2 --autor-modelo gemini-4-hydrogen-high --revisor codex
conferir "Hydrogen na conta2 com revisor Codex abre" registro hidro \
  '.conta_agy == "conta2" and .modelos_tarefa.autor.modelo == "gemini-4-hydrogen-high" and .modelos_tarefa.revisor.modelo == "gpt-6.1-sol"'
printf 'COMANDO=agy\nDO_PERFIL=certo\n' >"$perfis/meu-agy.conf"
printf 'COMANDO=agy\nDO_PERFIL=trocado\nJANGADA_ISOLAR_ESCRITA=/\n' >"$perfis/outro-agy.conf"
printf 'COMANDO=agy\nARGS=--dangerously-skip-permissions\n' >"$perfis/com-args.conf"
printf 'COMANDO=agy --dangerously-skip-permissions\n' >"$perfis/no-comando.conf"
abrir --perfil meu-agy --nome perfil
conferir "perfil sem argumentos abre e fica no registro protegido" registro perfil '.perfil == "meu-agy"'

# Perfis padrão do agy: revisor de outro provedor, delegação nativa e modelo da seleção.
abrir --perfil agy-claude --nome pclaude
conferir "perfil agy-claude: abre com neon, conta, delegação nativa e revisor Claude" bash -c '
  [ "$(cat "$1/isolar")" = "conta1|nativo" ]' _ "$tmp"
conferir "perfil agy-claude: modelo neon e revisor opus no registro protegido" registro pclaude \
  '.agente == "agy" and .perfil == "agy-claude" and .revisor == "claude" and .delegar == "nativo"
   and .modelos_tarefa == {autor:{provedor:"agy", modelo:"gemini-4-neon-high", esforco:"high"},
                           revisor:{provedor:"claude", modelo:"opus", esforco:"high"}}'
conferir "perfil agy-claude: o agy recebe o modelo e as permissões fechados" \
  bash -c 'tr "\0" "\n" <"$1" | head -6 | cmp -s - <(printf "%s\n" --model gemini-4-neon-high --mode accept-edits --settings "$2")' \
  _ "$tmp/agy.args" "$permissoes"
abrir --perfil agy-codex --nome pcodex
conferir "perfil agy-codex: abre e registra revisor Codex com Sol" registro pcodex \
  '.agente == "agy" and .perfil == "agy-codex" and .revisor == "codex" and .delegar == "nativo"
   and .modelos_tarefa.autor.modelo == "gemini-4-neon-high"
   and .modelos_tarefa.revisor == {provedor:"codex", modelo:"gpt-6.1-sol", esforco:"high"}'
abrir --perfil agy-claude --nome phidro --autor-modelo gemini-4-hydrogen-high
conferir "perfil agy-claude com --autor-modelo hydrogen abre" registro phidro \
  '.modelos_tarefa.autor.modelo == "gemini-4-hydrogen-high" and .modelos_tarefa.revisor.modelo == "opus"'
conferir "perfil agy-claude com hydrogen: o agy recebe hydrogen" recebeu --model gemini-4-hydrogen-high --mode accept-edits \
  --settings "$permissoes" --prompt-interactive "$(cat "$estado/sessoes/app--phidro/protocolo-app--phidro.md"; echo; echo Aguarde o pedido antes de agir.)"

# Recusas: sem clone, ramo, sessão nem confiança sobrando.
recusa() {
  local d="$1" motivo="$2"; shift 2
  cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"; cp "$estado/contas/conta2/settings.json" "$tmp/antes2.json"
  abrir --nome recusada "$@"
  local rc=$?
  conferir "recusa, $d: código e motivo" bash -c '[ "$1" != 0 ] && grep -q "$2" "$3"' _ "$rc" "$motivo" "$tmp/saida"
  conferir "recusa, $d: nada sobra" bash -c '
    test ! -e "$1/recusada" && ! git -C "$2" show-ref --verify --quiet refs/heads/agente/recusada \
      && test ! -e "$3/tmux.pasta" && test ! -e "$4/sessoes/app--recusada" && test ! -e "$4/agentes/app--recusada.json" && test ! -e "$4/revisoes/app--recusada.json" \
      && cmp -s <(jq -S . "$3/antes1.json") <(jq -S . "$4/contas/conta1/settings.json") \
      && cmp -s <(jq -S . "$3/antes2.json") <(jq -S . "$4/contas/conta2/settings.json")' _ "$wts" "$raiz" "$tmp" "$estado"
}
recusa "revisor agy" 'provedores diferentes' --agente agy --revisor agy
recusa "revisor mesmo" 'provedores diferentes' --agente agy --revisor mesmo
antes=(JANGADA_VALIDAR_REVISOR=agy); recusa "revisor agy global" 'provedores diferentes' --agente agy; antes=()
recusa "modelo fora da lista" 'modelo do autor incompatível' --agente agy --autor-modelo gemini-3.8-flash-high
recusa "modelo fora do catálogo da conta" 'gemini-4-neon-high ausente do catálogo do agy na conta conta2' --agente agy --conta-agy conta2
touch "$tmp/sem-catalogo"; recusa "catálogo indisponível" 'catálogo indisponível' --agente agy; rm "$tmp/sem-catalogo"
recusa "argumento extra" 'argumentos extras' --agente agy -- --dangerously-skip-permissions
recusa "argumento extra vazio" 'argumentos extras' --agente agy -- ''
recusa "argumento junto do nome" 'argumentos extras' --agente 'agy --yolo'
echo JANGADA_AGENTE_ARGS=--mode=plan >"$tmp/config/jangada/jangada.conf"
recusa "JANGADA_AGENTE_ARGS" 'argumentos do autor vazios' --agente agy
rm "$tmp/config/jangada/jangada.conf"
recusa "ARGS do perfil" 'argumentos do autor vazios' --perfil com-args
recusa "argumento no COMANDO do perfil" 'argumentos extras' --perfil no-comando
for p in agy-claude agy-codex; do
  recusa "$p com revisor agy" 'provedores diferentes' --perfil "$p" --revisor agy
  recusa "$p com revisor mesmo" 'provedores diferentes' --perfil "$p" --revisor mesmo
  recusa "$p com argumento extra" 'argumentos extras' --perfil "$p" -- --dangerously-skip-permissions
  recusa "$p com modelo fora da lista" 'modelo do autor incompatível' --perfil "$p" --autor-modelo gemini-3.8-flash-high
done

# Restauração. O agente isolado grava o estado na pasta da sessão, nunca o registro.
uuid=0123abcd-4567-89ab-cdef-0123456789ab
adulterar() {
  jq "$2" "$estado/sessoes/app--$1/app--$1.json" >"$tmp/json" && cp "$tmp/json" "$estado/sessoes/app--$1/app--$1.json"
}
restaurar() { rodar "$core/bin/jangada-agentes" --restaurar "app--$1"; }
cp -R "$estado/sessoes" "$tmp/sessoes-intactas"
intacto() { cp "$tmp/sessoes-intactas/app--$1/app--$1.json" "$estado/sessoes/app--$1/app--$1.json"; }
mkdir -p "$tmp/projetos/alheio"; git -C "$tmp/projetos/alheio" init -q

adulterar t1 ".conversa = \"$uuid\" | .conta_agy = \"conta2\" | .revisor = \"agy\" | .perfil = \"outro-agy\"
  | .modelos_tarefa.autor.modelo = \"gemini-4-hydrogen-high\" | .comando = \"agy --yolo\" | .isolar = false
  | .dir = \"$tmp/projetos/alheio\" | .worktree = \"$tmp/projetos/alheio\""
restaurar t1
conferir "restauração: estado adulterado não muda modelo nem permissões, e o protocolo não é reenviado" \
  recebeu --model gemini-4-neon-high --mode accept-edits --settings "$permissoes" --conversation "$uuid"
conferir "restauração: a conta é a do registro" test "$(cat "$tmp/isolar")" = 'conta1|nativo'
conferir "restauração: a pasta é a do registro" test "$(cat "$tmp/agy.pasta")" = "$wts/t1"
conferir "restauração: o perfil do estado não traz ambiente" \
  bash -c 'test -s "$1" && ! grep -q "DO_PERFIL\|ISOLAR_ESCRITA" "$1"' _ "$tmp/tmux.ambiente"
conferir "restauração: o revisor é o do registro" grep -qx JANGADA_VALIDAR_REVISOR=claude "$tmp/tmux.ambiente"
intacto perfil; adulterar perfil '.perfil = "outro-agy"'; restaurar perfil
conferir "restauração: vale o perfil do registro" grep -qx DO_PERFIL=certo "$tmp/tmux.ambiente"
# Canal de perguntas: a permissão vem da política congelada, na abertura e na
# restauração, e o estado que o agente grava não a liga.
mkdir -p "$tmp/config/jangada/projetos"
(umask 077; jq -n --arg r "$raiz" '{versao:1, raiz:$r, mediacao:true}' >"$tmp/config/jangada/projetos/app.json")
com_canal="${permissoes/%\]\}\}/,\"command(jangada-perguntar)\"]\}\}}"
com_canal="${com_canal//\\/}"
abrir --agente agy --nome canal
conferir "canal: aberto com mediação, o jangada-perguntar entra na lista" bash -c \
  'tr "\0" "\n" <"$1" | grep -qxF -- "$2"' _ "$tmp/agy.args" "$com_canal"
abrir --agente agy --nome semcanal --sem-mediacao
conferir "canal: --sem-mediacao mantém a lista de antes" bash -c \
  'tr "\0" "\n" <"$1" | grep -qxF -- "$2"' _ "$tmp/agy.args" "$permissoes"
rm "$tmp/config/jangada/projetos/app.json"
restaurar canal
conferir "canal: a restauração segue a cópia protegida" bash -c \
  'tr "\0" "\n" <"$1" | grep -qxF -- "$2"' _ "$tmp/agy.args" "$com_canal"
intacto t1; adulterar t1 '.mediacao = true | .politica_sessao = {mediacao:true}'; restaurar t1
conferir "canal: mediação forjada no estado não vale na restauração" bash -c \
  'tr "\0" "\n" <"$1" | grep -qxF -- "$2"' _ "$tmp/agy.args" "$permissoes"

intacto t2; restaurar t2
conferir "restauração: clone sem id de conversa usa --continue, sem protocolo" \
  recebeu --model gemini-4-neon-high --mode accept-edits --settings "$permissoes" --continue
for outro in claude codex 'agy --yolo; touch invadido'; do
  intacto t1; adulterar t1 ".agente = \"$outro\""; restaurar t1
  if [[ "$outro" == agy* ]]; then
    conferir "restauração: argumento junto do nome no estado é ignorado" \
      recebeu --model gemini-4-neon-high --mode accept-edits --settings "$permissoes" --continue
  else
    conferir "restauração: trocar o autor para $outro é recusado" \
      bash -c 'grep -q "seleção protegida de modelos inválida" "$1" && test ! -e "$2"' _ "$tmp/saida" "$tmp/tmux.pasta"
  fi
done
intacto t1; echo JANGADA_AGENTE_ARGS=--mode=plan >"$tmp/config/jangada/jangada.conf"; restaurar t1
rm "$tmp/config/jangada/jangada.conf"
conferir "restauração: JANGADA_AGENTE_ARGS é recusado" \
  bash -c 'grep -q "sem caminho nem argumentos" "$1" && test ! -e "$2"' _ "$tmp/saida" "$tmp/tmux.pasta"
printf 'COMANDO=agy\nARGS=--yolo\n' >"$perfis/meu-agy.conf"
intacto perfil; restaurar perfil
conferir "restauração: ARGS posto depois no perfil é recusado" \
  bash -c 'grep -q "sem caminho nem argumentos" "$1" && test ! -e "$2"' _ "$tmp/saida" "$tmp/tmux.pasta"

# Restauração dos perfis padrão do agy: vale o registro, não o estado gravável.
for p in pclaude:claude:neon pcodex:codex:neon phidro:claude:hydrogen; do
  IFS=: read -r nome rev modelo <<<"$p"
  restaurar "$nome"
  conferir "restauração do perfil $nome: modelo $modelo, revisor $rev e delegação nativa" bash -c '
    grep -qx "JANGADA_VALIDAR_REVISOR=$1" "$2" && [ "$(cat "$3")" = "conta1|nativo" ] &&
    tr "\0" "\n" <"$4" | head -2 | tail -1 | grep -qx "gemini-4-$5-high"' _ "$rev" "$tmp/tmux.ambiente" "$tmp/isolar" "$tmp/agy.args" "$modelo"
done
adulterar pclaude '.revisor = "agy"'; restaurar pclaude
conferir "restauração do perfil: revisor agy forjado no estado não vale" grep -qx JANGADA_VALIDAR_REVISOR=claude "$tmp/tmux.ambiente"

# Sessão direta na raiz, sem id: conversa nova recebe o protocolo de novo.
abrir --agente agy --direto --prompt "tarefa direta"
restaurar_direta() { rodar "$core/bin/jangada-agentes" --restaurar app; }
echo plantado >"$estado/sessoes/app/protocolo-app.md"
restaurar_direta
conferir "restauração: conversa nova recebe o protocolo refeito e a espera" recebeu --model gemini-4-neon-high \
  --mode accept-edits --settings "$permissoes" --prompt-interactive \
  "$(cat "$repo_jangada"/agentes/perfis/{protocolo,protocolo-delegar-nativo,protocolo-delegar}.md; echo; echo Aguarde o pedido antes de agir.)"
# Uma pasta no lugar do protocolo faz a troca por rename falhar.
rm -f "$estado/sessoes/app/protocolo-app.md"; mkdir -p "$estado/sessoes/app/protocolo-app.md/x"
restaurar_direta
conferir "restauração: protocolo que não pôde ser refeito recusa sem abrir sessão" \
  bash -c 'grep -q "não foi possível refazer o protocolo" "$1" && test ! -e "$2" && test ! -e "$3"' \
  _ "$tmp/saida" "$tmp/tmux.pasta" "$tmp/agy.args"
rm -rf "$estado/sessoes/app/protocolo-app.md"

# Estado forjado, sem registro protegido: modelo padrão e nada do perfil.
printf 'COMANDO=agy\nDO_PERFIL=trocado\nJANGADA_AGY_CONTA=conta2\n' >"$perfis/outro-agy.conf"
jq -n --arg d "$raiz" '{sessao:"app--forjada", agente:"agy", dir:$d, perfil:"outro-agy", estado:"interrompido", atualizado:(now | todate)}' \
  >"$estado/agentes/app--forjada.json"
restaurar forjada
conferir "restauração: estado sem registro não escolhe conta pelo perfil" \
  bash -c 'test -s "$1" && ! grep -q "DO_PERFIL\|AGY_CONTA" "$1"' _ "$tmp/tmux.ambiente"
conferir "restauração: estado sem registro fica no modelo e nas permissões fechados" bash -c '
  tr "\0" "\n" <"$1" | head -6 | cmp -s - <(printf "%s\n" --model gemini-4-neon-high --mode accept-edits --settings "$2")' \
  _ "$tmp/agy.args" "$permissoes"

# Confiança pedida à parte: autor agy conta como uso do agy.
contas_novas
rodar "$core/bin/jangada-agentes" --confianca app--t1
conferir "--confianca: autor agy sincroniza o clone" \
  jqok --arg w "$wts/t1" '.trustedWorkspaces | index($w)' "$estado/contas/conta1/settings.json"

# Sem catálogo de contas, a consulta e a sessão seguem isoladas, sem --conta.
rm "$estado/contas/agy.json"
abrir --agente agy --nome semcatalogo --prompt x
conferir "sem catálogo de contas: abre isolado, sem conta" test "$(cat "$tmp/isolar" 2>/dev/null)" = '|nativo'

# Link no lugar do registro antigo é registro com o mesmo nome: recusa. Os
# outros, em agentes/, a sessão nova não toca; o de revisoes/ é substituído.
printf '[{"nome":"conta1","pasta":"%s"},{"nome":"conta2","pasta":"%s"}]\n' \
  "$estado/contas/conta1" "$estado/contas/conta2" >"$estado/contas/agy.json"
contas_novas
echo "ALVO-INTACTO" >"$tmp/alvo-intacto"
ln -sf "$tmp/alvo-intacto" "$estado/agentes/protocolo-app--lnk.md"
ln -sf "$tmp/alvo-intacto" "$estado/agentes/prompt-app--lnk.md"
ln -sf "$tmp/alvo-intacto" "$estado/agentes/app--lnk.json"
ln -sf "$tmp/alvo-intacto" "$estado/revisoes/app--lnk.json"
abrir --agente agy --nome lnk --prompt "pedido link"; rc=$?
conferir "link em agentes/SESSAO.json: recusa sem pasta nem clone" bash -c '
  [ "$1" != 0 ] && grep -q "já há o registro da sessão app--lnk" "$2" && test ! -e "$3/sessoes/app--lnk" \
    && test ! -e "$4/lnk" && [ -L "$3/agentes/app--lnk.json" ] && [ -L "$3/revisoes/app--lnk.json" ]' \
  _ "$rc" "$tmp/saida" "$estado" "$wts"
rm "$estado/agentes/app--lnk.json"
abrir --agente agy --nome lnk --prompt "pedido link"
conferir "gravação atômica: substitui o link de revisoes/ sem alterar o alvo nem agentes/" bash -c '
  [ -L "$1/agentes/protocolo-app--lnk.md" ] && [ -L "$1/agentes/prompt-app--lnk.md" ] \
    && [ -f "$1/sessoes/app--lnk/app--lnk.json" ] && [ -f "$1/revisoes/app--lnk.json" ] && [ ! -L "$1/revisoes/app--lnk.json" ] \
    && [ "$(cat "$2")" = ALVO-INTACTO ]' _ "$estado" "$tmp/alvo-intacto"
rm "$estado/agentes/protocolo-app--lnk.md" "$estado/agentes/prompt-app--lnk.md"

# Reversão completa em falha de revisoes/SESSAO.json, registrar-inicio, new-session e prompt > 100 KiB.
checar_limpo() {
  local n="$1"
  test ! -e "$wts/$n" \
    && ! git -C "$raiz" show-ref --verify --quiet "refs/heads/agente/$n" \
    && test ! -e "$estado/sessoes/app--$n" \
    && test -z "$(find "$estado/agentes" -name "*app--$n*" -print)" \
    && cmp -s <(jq -S . "$tmp/antes1.json") <(jq -S . "$estado/contas/conta1/settings.json")
}
cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"
mkdir -p "$estado/revisoes/app--falha-rev.json/x"
abrir --agente agy --nome falha-rev --prompt "teste"
rc=$?
conferir "falha em revisoes/SESSAO.json: aborta com erro e desfaz tudo" bash -c '
  [ "$1" != 0 ] && grep -q "sessao-abortar" "$2"' _ "$rc" "$tmp/projeto.abortado"
conferir "falha em revisoes/SESSAO.json: sem clone, ramo, estado ou confiança órfã" checar_limpo falha-rev
rm -rf "$estado/revisoes/app--falha-rev.json"

cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"
antes=(FALSO_CONFIANCA_FALHAR=1); abrir --agente agy --nome falha-conf --prompt "teste"; rc=$?; antes=()
conferir "falha em registrar-inicio: aborta, cancela execução e não cria sessão" bash -c '
  [ "$1" != 0 ] && grep -q "sessao-abortar" "$2" && test ! -e "$3/tmux.pasta" && test ! -e "$4/revisoes/app--falha-conf.json"' \
  _ "$rc" "$tmp/projeto.abortado" "$tmp" "$estado"
conferir "falha em registrar-inicio: sem clone, ramo, estado ou confiança órfã" checar_limpo falha-conf

cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"
antes=(FALSO_TMUX_FALHAR=1); abrir --agente agy --nome falha-tmux --prompt "teste"; rc=$?; antes=()
conferir "falha em new-session: aborta sem kill-session, cancela execução e remove revisoes" bash -c '
  [ "$1" != 0 ] && test ! -e "$2/tmux.killed" && grep -q "sessao-abortar" "$2/projeto.abortado" \
    && test ! -e "$3/revisoes/app--falha-tmux.json"' \
  _ "$rc" "$tmp" "$estado"
conferir "falha em new-session: sem clone, ramo, estado ou confiança órfã" checar_limpo falha-tmux

cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"
antes=(FALSO_TMUX_FALHAR_POS=1); abrir --agente agy --nome falha-pos --prompt "teste"; rc=$?; antes=()
conferir "falha pós new-session: chama kill-session pelo session_id, aborta execução e remove revisoes" bash -c '
  [ "$1" != 0 ] && grep -qF '\''kill-session -t $99'\'' "$2/tmux.killed" \
    && ! grep -qF "=app--falha-pos" "$2/tmux.killed" \
    && test ! -e "$2/tmux.sessao-viva" && grep -q "sessao-abortar" "$2/projeto.abortado" \
    && test ! -e "$3/revisoes/app--falha-pos.json"' _ "$rc" "$tmp" "$estado"
conferir "falha pós new-session: sem clone, ramo, estado ou confiança órfã" checar_limpo falha-pos

# Corrida na trava em abertura: a sessão surge antes do new-session, e a pasta
# desta abertura já foi trocada pela da vencedora; nenhum dos 4 arquivos dela
# pode ser sobrescrito nem apagado.
cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"
mkdir -p "$estado/revisoes"
plantar="cd '$estado/sessoes' && rm -r app--corrida && mkdir -m 700 app--corrida && cd app--corrida
printf '{\"estado\":\"trabalhando\",\"mensagem\":\"sessao-ativa\"}\n' >app--corrida.json
printf 'PROTOCOLO-VENCEDOR\n' >protocolo-app--corrida.md; printf 'PROMPT-VENCEDOR\n' >prompt-app--corrida.md"
printf '{"sessao":"app--corrida","origem":"vencedora"}\n' >"$estado/revisoes/app--corrida.json"
antes=(FALSO_TMUX_JA_EXISTE_NA_TRAVA=5 FALSO_TMUX_PLANTAR="$plantar"); abrir --agente agy --nome corrida --prompt "teste"; rc=$?; antes=()
conferir "corrida na trava em abertura: preserva os 4 arquivos da sessão vencedora sem criar nem matar sessão" bash -c '
  [ "$1" != 0 ] && grep -q "já existe" "$2/saida" && [ "$(cat "$2/tmux.has")" = 5 ] \
    && test ! -e "$2/tmux.pasta" && test ! -e "$2/tmux.killed" \
    && [ "$(cat "$3/sessoes/app--corrida/app--corrida.json")" = "{\"estado\":\"trabalhando\",\"mensagem\":\"sessao-ativa\"}" ] \
    && [ "$(cat "$3/sessoes/app--corrida/protocolo-app--corrida.md")" = PROTOCOLO-VENCEDOR ] \
    && [ "$(cat "$3/sessoes/app--corrida/prompt-app--corrida.md")" = PROMPT-VENCEDOR ] \
    && [ "$(cat "$3/revisoes/app--corrida.json")" = "{\"sessao\":\"app--corrida\",\"origem\":\"vencedora\"}" ] \
    && grep -q "sessao-abortar" "$2/projeto.abortado" \
    && test ! -e "$4/corrida" \
    && ! git -C "$5" show-ref --verify --quiet refs/heads/agente/corrida' \
  _ "$rc" "$tmp" "$estado" "$wts" "$raiz"
rm -rf "$estado/sessoes/app--corrida" "$estado/revisoes/app--corrida.json"

# Corrida real com duas chamadas jangada-agente intercaladas para o mesmo nome.
rodar_par() {
  local saida="$1"; shift
  env -u JANGADA_ISOLADO -u JANGADA_SESSAO -u JANGADA_DELEGAR -u JANGADA_VALIDAR_REVISOR -u JANGADA_VALIDAR_MODELO \
    -u JANGADA_VALIDAR_ESFORCO -u JANGADA_AUTOR_MODELO -u JANGADA_AUTOR_ESFORCO \
    -u JANGADA_AGY_SETTINGS -u JANGADA_AGY_CONTA -u JANGADA_AGY_CONTA_MONTADA -u JANGADA_AGY_PASTA \
    -u TMUX -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE \
    HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" PATH="$tmp/bin:$PATH" \
    JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp" JANGADA_AGENTE_ESCOLHER=0 "$@" </dev/null >"$saida" 2>&1
}
# Caso A: vencedora em andamento + perdedora concorrente preserva clone, confiança e metadados da vencedora.
rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar" "$tmp/projeto.abortado" "$tmp/saida-a" "$tmp/saida-b"
rodar_par "$tmp/saida-a" FALSO_TMUX_SESSAO_PERSISTE=1 FALSO_ATRASO_NEW=0.4 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome inter --prompt "vencedora" &
pid_a=$!
for _ in $(seq 1 100); do [[ -e "$tmp/tmux.em-andamento" ]] && break; sleep 0.05; done
rodar_par "$tmp/saida-b" FALSO_TMUX_SESSAO_PERSISTE=1 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome inter --prompt "perdedora" &
pid_b=$!
wait "$pid_a"; rc_a=$?
wait "$pid_b"; rc_b=$?
conferir "concorrência real (vencedora + perdedora): preserva clone, ramo, confiança e metadados da vencedora" bash -c '
  [ "$1" = 0 ] && [ "$2" = 0 ] && [ -e "$3/tmux.em-andamento" ] \
    && [ -d "$4/inter/.git" ] && git -C "$5" show-ref --verify --quiet refs/heads/agente/inter \
    && jq -e --arg w "$(realpath "$4/inter")" ".trustedWorkspaces | index(\$w) != null" "$6/contas/conta1/settings.json" >/dev/null \
    && [ "$(cat "$6/sessoes/app--inter/prompt-app--inter.md")" = vencedora ] \
    && [ -s "$6/sessoes/app--inter/protocolo-app--inter.md" ] \
    && jq -e ".sessao == \"app--inter\" and .tarefa == \"vencedora\"" "$6/sessoes/app--inter/app--inter.json" >/dev/null \
    && jq -e ".sessao == \"app--inter\" and .tarefa == \"vencedora\"" "$6/revisoes/app--inter.json" >/dev/null \
    && grep -q "já existe" "$3/saida-b"' \
  _ "$rc_a" "$rc_b" "$tmp" "$wts" "$raiz" "$estado"

# Caso B: abertura A falha e reverte enquanto B aguarda na trava da sessão e depois abre intacta.
rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar" "$tmp/projeto.abortado" "$tmp/saida-a" "$tmp/saida-b"
rodar_par "$tmp/saida-a" FALSO_TMUX_SESSAO_PERSISTE=1 FALSO_TMUX_FALHAR=1 FALSO_ATRASO_NEW=0.4 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome inter-falha --prompt "falha-a" &
pid_a=$!
for _ in $(seq 1 100); do [[ -e "$tmp/tmux.em-andamento" ]] && break; sleep 0.05; done
rodar_par "$tmp/saida-b" FALSO_TMUX_SESSAO_PERSISTE=1 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome inter-falha --prompt "sucesso-b" &
pid_b=$!
wait "$pid_a"; rc_a=$?
wait "$pid_b"; rc_b=$?
conferir "concorrência real (falha + reversão): B espera reversão de A e abre clone, ramo, confiança e estado intactos" bash -c '
  [ "$1" != 0 ] && [ "$2" = 0 ] && [ -e "$3/tmux.em-andamento" ] \
    && [ -d "$4/inter-falha/.git" ] && git -C "$5" show-ref --verify --quiet refs/heads/agente/inter-falha \
    && jq -e --arg w "$(realpath "$4/inter-falha")" ".trustedWorkspaces | index(\$w) != null" "$6/contas/conta1/settings.json" >/dev/null \
    && [ "$(cat "$6/sessoes/app--inter-falha/prompt-app--inter-falha.md")" = sucesso-b ] \
    && jq -e ".sessao == \"app--inter-falha\" and .tarefa == \"sucesso-b\"" "$6/sessoes/app--inter-falha/app--inter-falha.json" >/dev/null \
    && jq -e ".sessao == \"app--inter-falha\" and .tarefa == \"sucesso-b\"" "$6/revisoes/app--inter-falha.json" >/dev/null' \
  _ "$rc_a" "$rc_b" "$tmp" "$wts" "$raiz" "$estado"

# Caso C: desambiguação (desamb -> desamb-2) migra a trava do fd 8 para o nome definitivo.
git -C "$raiz" checkout -q -b agente/desamb
git -C "$raiz" -c user.name=t -c user.email=t@t commit -qm desamb --allow-empty
git -C "$raiz" checkout -q main
rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar" "$tmp/projeto.abortado" "$tmp/saida-a" "$tmp/saida-b"
rodar_par "$tmp/saida-a" FALSO_TMUX_SESSAO_PERSISTE=1 FALSO_ATRASO_NEW=0.4 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome desamb --prompt "desambiguada" &
pid_a=$!
for _ in $(seq 1 100); do [[ -e "$tmp/tmux.em-andamento" ]] && break; sleep 0.05; done
rodar_par "$tmp/saida-b" FALSO_TMUX_SESSAO_PERSISTE=1 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome desamb-2 --prompt "explicita" &
pid_b=$!
wait "$pid_a"; rc_a=$?
wait "$pid_b"; rc_b=$?
conferir "concorrência real (desambiguação): trava migra para desamb-2 e preserva vencedora" bash -c '
  [ "$1" = 0 ] && [ "$2" = 0 ] && [ -e "$3/tmux.em-andamento" ] \
    && [ -d "$4/desamb-2/.git" ] && git -C "$5" show-ref --verify --quiet refs/heads/agente/desamb-2 \
    && jq -e --arg w "$(realpath "$4/desamb-2")" ".trustedWorkspaces | index(\$w) != null" "$6/contas/conta1/settings.json" >/dev/null \
    && [ "$(cat "$6/sessoes/app--desamb-2/prompt-app--desamb-2.md")" = desambiguada ] \
    && jq -e ".sessao == \"app--desamb-2\" and .tarefa == \"desambiguada\"" "$6/sessoes/app--desamb-2/app--desamb-2.json" >/dev/null \
    && jq -e ".sessao == \"app--desamb-2\" and .tarefa == \"desambiguada\"" "$6/revisoes/app--desamb-2.json" >/dev/null \
    && grep -q "já existe" "$3/saida-b"' \
  _ "$rc_a" "$rc_b" "$tmp" "$wts" "$raiz" "$estado"

# Caso D: abertura A concorre com --restaurar B da mesma sessão.
rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar" "$tmp/projeto.abortado" "$tmp/saida-a" "$tmp/saida-b"
rodar_par "$tmp/saida-a" FALSO_TMUX_SESSAO_PERSISTE=1 FALSO_ATRASO_NEW=0.4 \
  "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome inter-rest --prompt "abertura-vencedora" &
pid_a=$!
for _ in $(seq 1 100); do [[ -e "$tmp/tmux.em-andamento" ]] && break; sleep 0.05; done
rodar_par "$tmp/saida-b" FALSO_TMUX_SESSAO_PERSISTE=1 \
  "$core/bin/jangada-agentes" --restaurar app--inter-rest &
pid_b=$!
wait "$pid_a"; rc_a=$?
wait "$pid_b"; rc_b=$?
conferir "concorrência real (abertura vs restaurar): preserva abertura vencedora" bash -c '
  [ "$1" = 0 ] && [ "$2" = 0 ] && [ -e "$3/tmux.em-andamento" ] \
    && [ -d "$4/inter-rest/.git" ] && git -C "$5" show-ref --verify --quiet refs/heads/agente/inter-rest \
    && jq -e --arg w "$(realpath "$4/inter-rest")" ".trustedWorkspaces | index(\$w) != null" "$6/contas/conta1/settings.json" >/dev/null \
    && [ "$(cat "$6/sessoes/app--inter-rest/prompt-app--inter-rest.md")" = abertura-vencedora ] \
    && jq -e ".sessao == \"app--inter-rest\" and .tarefa == \"abertura-vencedora\"" "$6/sessoes/app--inter-rest/app--inter-rest.json" >/dev/null \
    && jq -e ".sessao == \"app--inter-rest\" and .tarefa == \"abertura-vencedora\"" "$6/revisoes/app--inter-rest.json" >/dev/null' \
  _ "$rc_a" "$rc_b" "$tmp" "$wts" "$raiz" "$estado"

# Recusa de gravar_atomico fora do isolamento sem staging protegido no mesmo filesystem.
chamar_gravar() {
  local script="$1" est_env="$2" dest="$3"
  sed -n '/^gravar_atomico() {$/,/^}$/p' "$script" >"$tmp/gravar-fn.sh"
  printf 'NOVO-CONTEUDO\n' | env -u JANGADA_ISOLADO JANGADA_ESTADO="$est_env" \
    bash -c 'source "$1"; gravar_atomico "$2"' _ "$tmp/gravar-fn.sh" "$dest" >/dev/null 2>&1
}
est_stg="$tmp/est-staging"
mkdir -p "$est_stg/agentes" "$est_stg/revisoes" "$tmp/alvo-stg"
printf 'ORIGINAL\n' >"$est_stg/agentes/alvo.json"
ln -s "$tmp/alvo-stg" "$est_stg/revisoes/.tmp"
for bin_nome in jangada-agente jangada-agentes; do
  chamar_gravar "$repo_jangada/bin/$bin_nome" "$est_stg" "$est_stg/agentes/alvo.json"; rc=$?
  conferir "$bin_nome: recusa gravar_atomico quando revisoes/.tmp é link simbólico" bash -c '
    [ "$1" != 0 ] && [ "$(cat "$2/alvo.json")" = ORIGINAL ] && [ -z "$(find "$2" -maxdepth 1 -name ".tmp-*" -print)" ]' \
    _ "$rc" "$est_stg/agentes"
done
rm -f "$est_stg/revisoes/.tmp"
printf 'arquivo\n' >"$est_stg/revisoes/.tmp"
for bin_nome in jangada-agente jangada-agentes; do
  chamar_gravar "$repo_jangada/bin/$bin_nome" "$est_stg" "$est_stg/agentes/alvo.json"; rc=$?
  conferir "$bin_nome: recusa gravar_atomico quando revisoes/.tmp é arquivo regular" bash -c '
    [ "$1" != 0 ] && [ "$(cat "$2/alvo.json")" = ORIGINAL ] && [ -z "$(find "$2" -maxdepth 1 -name ".tmp-*" -print)" ]' \
    _ "$rc" "$est_stg/agentes"
done
rm -f "$est_stg/revisoes/.tmp"
for bin_nome in jangada-agente jangada-agentes; do
  chamar_gravar "$repo_jangada/bin/$bin_nome" "" "$est_stg/agentes/alvo.json"; rc=$?
  conferir "$bin_nome: recusa gravar_atomico fora do isolamento com JANGADA_ESTADO vazio" bash -c '
    [ "$1" != 0 ] && [ "$(cat "$2/alvo.json")" = ORIGINAL ] && [ -z "$(find "$2" -maxdepth 1 -name ".tmp-*" -print)" ]' \
    _ "$rc" "$est_stg/agentes"
done
if [[ -d /dev/shm && -w /dev/shm ]] && [[ "$(stat -c %d /dev/shm 2>/dev/null || true)" != "$(stat -c %d "$tmp" 2>/dev/null || true)" ]]; then
  tmp_outro_fs="$(realpath "$(mktemp -d /dev/shm/jangada-stg-XXXXXX)")"
  mkdir -p "$tmp_outro_fs/revisoes"
  for bin_nome in jangada-agente jangada-agentes; do
    chamar_gravar "$repo_jangada/bin/$bin_nome" "$tmp_outro_fs" "$est_stg/agentes/alvo.json"; rc=$?
    conferir "$bin_nome: recusa gravar_atomico quando revisoes/.tmp está em outro filesystem" bash -c '
      [ "$1" != 0 ] && [ "$(cat "$2/alvo.json")" = ORIGINAL ] && [ -z "$(find "$2" -maxdepth 1 -name ".tmp-*" -print)" ]' \
      _ "$rc" "$est_stg/agentes"
    chamar_gravar "$repo_jangada/bin/$bin_nome" "$tmp_outro_fs" "$est_stg/agentes/novo.json"; rc=$?
    conferir "$bin_nome: recusa destino novo quando revisoes/.tmp está em outro filesystem" bash -c '
      [ "$1" != 0 ] && test ! -e "$2/novo.json" && [ -z "$(find "$2" -maxdepth 1 -name ".tmp-*" -print)" ]' \
      _ "$rc" "$est_stg/agentes"
  done
  rm -rf "$tmp_outro_fs"
  tmp_outro_fs=""
fi

# Pasta preexistente sem .git no caminho do worktree é preservada intacta na recusa.
mkdir -p "$wts/preexistente"
printf 'SENTINELA-INTACTA\n' >"$wts/preexistente/sentinela"
abrir --agente agy --nome preexistente --prompt "teste"; rc=$?
conferir "pasta preexistente no worktree: recusa e preserva pasta e arquivo sentinela" bash -c '
  [ "$1" != 0 ] && grep -q "já existe" "$2" \
    && [ -d "$3/preexistente" ] && [ "$(cat "$3/preexistente/sentinela")" = SENTINELA-INTACTA ] \
    && ! git -C "$4" show-ref --verify --quiet refs/heads/agente/preexistente \
    && test ! -e "$5/tmux.pasta"' _ "$rc" "$tmp/saida" "$wts" "$raiz" "$tmp"
rm -rf "$wts/preexistente"

cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"
python3 -c 'print("a" * 105000, end="")' >"$tmp/prompt-grande.txt"
abrir --agente agy --nome falha-grande --prompt-arquivo "$tmp/prompt-grande.txt"; rc=$?
conferir "prompt acima de 100 KiB: recusa com erro claro e sem sobras" bash -c '
  [ "$1" != 0 ] && grep -q "100 KiB" "$2" && test ! -e "$3/tmux.pasta"' _ "$rc" "$tmp/saida" "$tmp"
conferir "prompt acima de 100 KiB: sem clone, ramo, estado ou confiança órfã" checar_limpo falha-grande

# Restauração com falha em registrar-inicio ou new-session preserva estado anterior.
intacto t1
jq '.estado = "interrompido" | .mensagem = "antes"' "$estado/sessoes/app--t1/app--t1.json" >"$tmp/r.json" \
  && mv "$tmp/r.json" "$estado/sessoes/app--t1/app--t1.json"
antes_estado="$(cat "$estado/sessoes/app--t1/app--t1.json")"
rodar FALSO_CONFIANCA_FALHAR=1 "$core/bin/jangada-agentes" --restaurar app--t1; rc=$?
conferir "restauração com falha em registrar-inicio: retorna erro sem abrir sessão e mantém estado" bash -c '
  [ "$1" != 0 ] && test ! -e "$2/tmux.pasta" && [ "$(cat "$3")" = "$4" ]' _ "$rc" "$tmp" "$estado/sessoes/app--t1/app--t1.json" "$antes_estado"
rodar FALSO_TMUX_FALHAR=1 "$core/bin/jangada-agentes" --restaurar app--t1; rc=$?
conferir "restauração com falha em new-session: retorna erro sem kill-session e restaura estado anterior" bash -c '
  [ "$1" != 0 ] && test ! -e "$2/tmux.killed" && [ "$(cat "$3")" = "$4" ]' _ "$rc" "$tmp" "$estado/sessoes/app--t1/app--t1.json" "$antes_estado"
rodar FALSO_TMUX_FALHAR_POS=1 "$core/bin/jangada-agentes" --restaurar app--t1; rc=$?
conferir "restauração com falha pós new-session: chama kill-session pelo session_id e restaura estado anterior" bash -c '
  [ "$1" != 0 ] && grep -qF '\''kill-session -t $99'\'' "$2/tmux.killed" \
    && ! grep -qF "=app--t1" "$2/tmux.killed" \
    && test ! -e "$2/tmux.sessao-viva" && [ "$(cat "$3")" = "$4" ]' \
  _ "$rc" "$tmp" "$estado/sessoes/app--t1/app--t1.json" "$antes_estado"
rodar FALSO_TMUX_JA_EXISTE_NA_TRAVA=2 "$core/bin/jangada-agentes" --restaurar app--t1; rc=$?
conferir "restauração com corrida na trava: retorna 0 sem new-session, kill-session ou alteração do estado" bash -c '
  [ "$1" = 0 ] && [ "$(cat "$2/tmux.has")" = 2 ] && test ! -e "$2/tmux.pasta" \
    && test ! -e "$2/tmux.killed" && [ "$(cat "$3")" = "$4" ]' \
  _ "$rc" "$tmp" "$estado/sessoes/app--t1/app--t1.json" "$antes_estado"

# Teste com tmux real em servidor privado (TMUX_TMPDIR temporário, nunca -L jangada do dono).
mkdir -p "$tmp/bin-real"
for c in agy claude codex; do ln -s "$tmp/bin/$c" "$tmp/bin-real/$c"; done
cat >"$tmp/bin-real/tmux" <<EOF
#!/usr/bin/env bash
for ((i = 1; i <= \$#; i++)); do
  case "\${!i}" in
    -L|-f) i=\$((i + 1)) ;;
    attach) exit 0 ;;
    *) break ;;
  esac
done
exec env -u TMUX TMUX_TMPDIR="$sock" "$tmux_real" "\$@"
EOF
chmod +x "$tmp/bin-real/tmux"
tr_tmux() { env -u TMUX TMUX_TMPDIR="$sock" "$tmux_real" -L jangada "$@"; }

rodar_real() {
  rm -f "$tmp"/isolar "$tmp/projeto.abortado"
  env -u JANGADA_ISOLADO -u JANGADA_SESSAO -u JANGADA_DELEGAR -u JANGADA_VALIDAR_REVISOR -u JANGADA_VALIDAR_MODELO \
    -u JANGADA_VALIDAR_ESFORCO -u JANGADA_AUTOR_MODELO -u JANGADA_AUTOR_ESFORCO \
    -u JANGADA_AGY_SETTINGS -u JANGADA_AGY_CONTA -u JANGADA_AGY_CONTA_MONTADA -u JANGADA_AGY_PASTA \
    -u TMUX -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE \
    HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" \
    PATH="$tmp/bin-real:$PATH" JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp" \
    JANGADA_AGENTE_ESCOLHER=0 "$@" </dev/null >"$tmp/saida" 2>&1
}

# (a) saída código 0 encerra o painel sem deixar shell do host.
printf '0\n' >"$tmp/real.exit"; rm -f "$tmp/real.msg"
rodar_real "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome real-ok --prompt "ok"
conferir "tmux real (abertura, saída 0): comando retorna 0" test "$?" = 0
for _ in $(seq 1 40); do
  tr_tmux has-session -t =app--real-ok 2>/dev/null || break
  sleep 0.1
done
conferir "tmux real (abertura, saída 0): sessão encerra sem shell do host" bash -c '
  ! env -u TMUX TMUX_TMPDIR="$1" "$2" -L jangada has-session -t =app--real-ok 2>/dev/null' _ "$sock" "$tmux_real"

# (b) saída não zero retém o painel morto por remain-on-exit failed, sem shell vivo.
printf '42\n' >"$tmp/real.exit"; printf 'falha-simulada-42\n' >"$tmp/real.msg"
rodar_real "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome real-erro --prompt "erro"
conferir "tmux real (abertura, saída 42): comando retorna 0" test "$?" = 0
dead=""; status_dead=""; cap=""
for _ in $(seq 1 50); do
  dead="$(tr_tmux display-message -p -t =app--real-erro: '#{pane_dead}' 2>/dev/null || true)"
  status_dead="$(tr_tmux display-message -p -t =app--real-erro: '#{pane_dead_status}' 2>/dev/null || true)"
  cap="$(tr_tmux capture-pane -p -S - -t =app--real-erro: 2>/dev/null || true)"
  [[ "$dead" == 1 && "$cap" == *"falha-simulada-42"* ]] && break
  sleep 0.1
done
conferir "tmux real (abertura, saída 42): painel retido morto (pane_dead=1, status=42) com mensagem" \
  bash -c '[ "$1" = 1 ] && [ "$2" = 42 ] && [[ "$3" == *"falha-simulada-42"* ]]' _ "$dead" "$status_dead" "$cap"
tr_tmux kill-session -t =app--real-erro >/dev/null 2>&1 || true

# (c) restauração no tmux real: saída 0 encerra sem shell; saída 17 retém painel morto.
jq '.estado = "interrompido"' "$estado/sessoes/app--real-ok/app--real-ok.json" >"$tmp/r.json" && mv "$tmp/r.json" "$estado/sessoes/app--real-ok/app--real-ok.json"
printf '0\n' >"$tmp/real.exit"; rm -f "$tmp/real.msg"
rodar_real "$core/bin/jangada-agentes" --restaurar app--real-ok
conferir "tmux real (restauração, saída 0): retorna 0" test "$?" = 0
for _ in $(seq 1 40); do
  tr_tmux has-session -t =app--real-ok 2>/dev/null || break
  sleep 0.1
done
conferir "tmux real (restauração, saída 0): sessão encerra sem shell do host" bash -c '
  ! env -u TMUX TMUX_TMPDIR="$1" "$2" -L jangada has-session -t =app--real-ok 2>/dev/null' _ "$sock" "$tmux_real"

jq '.estado = "interrompido"' "$estado/sessoes/app--real-erro/app--real-erro.json" >"$tmp/r.json" && mv "$tmp/r.json" "$estado/sessoes/app--real-erro/app--real-erro.json"
printf '17\n' >"$tmp/real.exit"; printf 'falha-restaurar-17\n' >"$tmp/real.msg"
rodar_real "$core/bin/jangada-agentes" --restaurar app--real-erro
conferir "tmux real (restauração, saída 17): retorna 0" test "$?" = 0
dead=""; status_dead=""; cap=""
for _ in $(seq 1 50); do
  dead="$(tr_tmux display-message -p -t =app--real-erro: '#{pane_dead}' 2>/dev/null || true)"
  status_dead="$(tr_tmux display-message -p -t =app--real-erro: '#{pane_dead_status}' 2>/dev/null || true)"
  cap="$(tr_tmux capture-pane -p -S - -t =app--real-erro: 2>/dev/null || true)"
  [[ "$dead" == 1 && "$cap" == *"falha-restaurar-17"* ]] && break
  sleep 0.1
done
conferir "tmux real (restauração, saída 17): painel retido morto (pane_dead=1, status=17) com mensagem" \
  bash -c '[ "$1" = 1 ] && [ "$2" = 17 ] && [[ "$3" == *"falha-restaurar-17"* ]]' _ "$dead" "$status_dead" "$cap"
rm -f "$tmp/real.exit" "$tmp/real.msg" "$tmp/agy.args"
rodar_real JANGADA_AGENTE_PROTOCOLO=0 "$core/bin/jangada-agente" --projeto "$raiz" --agente agy --nome real-esc --prompt 'termina com \;'
for _ in $(seq 1 40); do
  [[ -s "$tmp/agy.args" ]] && break
  sleep 0.1
done
conferir 'tmux real: argumento terminado em \; preserva a barra invertida' recebeu --model gemini-4-neon-high \
  --mode accept-edits --settings "$permissoes" --prompt-interactive 'termina com \;'
tr_tmux kill-server >/dev/null 2>&1 || true

# A lista é só do agy: os outros autores abrem e voltam sem ela.
sem_lista() { bash -c 'test -s "$1" && ! grep -qaE "command\(|--settings|accept-edits" "$1"' _ "$tmp/tmux.cmd"; }
for outro in claude codex; do
  abrir --agente "$outro" --nome "lista-$outro" --prompt "pedido"
  conferir "abertura do $outro: nada da lista de permissões do agy" sem_lista
  rodar "$core/bin/jangada-agentes" --restaurar "app--lista-$outro"
  conferir "restauração do $outro: nada da lista de permissões do agy" sem_lista
done

if ((falhas)); then
  echo "$falhas falha(s)"
  exit 1
fi
echo "sessão de autor do agy: tudo passou"
