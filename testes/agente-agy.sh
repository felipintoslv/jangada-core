#!/usr/bin/env bash
# Testa a sessão de autor do agy: abertura, recusas e restauração.
#
# O tmux falso guarda a pasta e o ambiente do new-session e roda num bash o
# texto do send-keys, como o shell da sessão. O agy falso grava os argumentos
# separados por NUL e responde ao "agy models" com o catálogo da conta. O
# isolador, o jangada-projeto e o registro de início também são falsos: os
# reais exigem o controlador de fora, e o teste roda igual dentro de uma
# sessão isolada. Nada chama o agy real nem a rede.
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
trap 'rm -rf "$tmp"' EXIT
core="$tmp/core"; estado="$tmp/state/jangada"; raiz="$tmp/projetos/app"
wts="$tmp/home/.local/share/jangada-worktrees/app"
perfis="$tmp/config/jangada/agentes"
mkdir -p "$core/bin" "$tmp/bin" "$tmp/home" "$perfis" "$estado/contas/conta1" "$estado/contas/conta2" "$raiz"

for f in "$repo_jangada"/*; do
  case "${f##*/}" in bin | orquestracao) ;; *) ln -s "$f" "$core/${f##*/}" ;; esac
done
for f in "$repo_jangada"/bin/*; do ln -s "$f" "$core/bin/${f##*/}"; done
cp -R "$repo_jangada/orquestracao" "$core/orquestracao"
printf 'raise SystemExit(0)\n' >"$core/orquestracao/confianca.py"
rm "$core/bin/jangada-isolar" "$core/bin/jangada-projeto"
printf '#!/bin/sh\necho "{\\"execucao\\":\\"exe-0123456789abcdef\\"}"\n' >"$core/bin/jangada-projeto"
cat >"$core/bin/jangada-isolar" <<'EOF'
#!/usr/bin/env bash
conta=""; delegar=""
while [[ "$1" != -- ]]; do
  case "$1" in --conta) conta="$2" ;; --delegar) delegar="$2" ;; *) exit 9 ;; esac
  shift 2
done
shift
[[ "${2:-}" == models ]] || printf '%s|%s' "$conta" "$delegar" >"$FALSO_DIR/isolar"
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
  *" has-session "*) exit 1 ;;
  *" new-session "*)
    while (($#)); do
      case "$1" in
        -c) printf '%s\n' "$2" >"$FALSO_DIR/tmux.pasta"; shift 2 ;;
        -e) printf '%s\n' "$2" >>"$FALSO_DIR/tmux.ambiente"; shift 2 ;;
        *) shift ;;
      esac
    done ;;
  *" send-keys "*)
    printf '%s\n' "${*: -2:1}" >"$FALSO_DIR/tmux.digitado"
    (cd "$(cat "$FALSO_DIR/tmux.pasta")" && bash -c "${*: -2:1}") ;;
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
  rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar"
  env -u JANGADA_ISOLADO -u JANGADA_SESSAO -u JANGADA_DELEGAR -u JANGADA_VALIDAR_REVISOR -u JANGADA_VALIDAR_MODELO \
    -u JANGADA_VALIDAR_ESFORCO -u JANGADA_AUTOR_MODELO -u JANGADA_AUTOR_ESFORCO \
    -u JANGADA_AGY_SETTINGS -u JANGADA_AGY_CONTA -u JANGADA_AGY_CONTA_MONTADA -u JANGADA_AGY_PASTA \
    -u TMUX -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE \
    HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" PATH="$tmp/bin:$PATH" \
    JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp" JANGADA_AGENTE_ESCOLHER=0 "$@" </dev/null >"$tmp/saida" 2>&1
}
abrir() { rodar "${antes[@]}" "$core/bin/jangada-agente" --projeto "$raiz" "$@"; }
antes=()

permissoes='{"permissions":{"allow":["command(git status)","command(git diff)","command(git log)","command(git show)","command(git add)","command(git commit)","command(ls)","command(cat)"]}}'
# Compara os argumentos recebidos pelo agy, um a um.
recebeu() { printf '%s\0' "$@" | cmp -s - "$tmp/agy.args"; }
registro() { jqok "$2" "$estado/revisoes/app--$1.json"; }

# Abertura com pedido.
pedido=$'Corrija "aspas" e \'simples\'.\n\nSegunda linha: ação, $(touch invadido) `id` $HOME \\ fim'
abrir --agente agy --nome t1 --prompt "$pedido"
conferir "abertura: sai com 0" test "$?" = 0
inicial="$(cat "$estado/agentes/protocolo-app--t1.md"; echo; printf '%s' "$pedido")"
conferir "abertura: modelo, modo, permissões fechadas e protocolo com o pedido intacto" \
  recebeu --model gemini-4-neon-high --mode accept-edits --settings "$permissoes" --prompt-interactive "$inicial"
conferir "abertura: o protocolo traz os subagentes do agy" grep -q invoke_subagent "$estado/agentes/protocolo-app--t1.md"
conferir "abertura: o pedido não é executado pelo shell" test ! -e "$wts/t1/invadido"
conferir "abertura: clone e ramo criados" \
  bash -c 'test -d "$1/.git" && git -C "$2" show-ref --verify --quiet refs/heads/agente/t1' _ "$wts/t1" "$raiz"
conferir "abertura: isolado, com a conta e a delegação nativa" test "$(cat "$tmp/isolar")" = 'conta1|nativo'
conferir "abertura: registro protegido com conta, modelo e revisor Claude" registro t1 \
  '.agente == "agy" and .conta_agy == "conta1" and .revisor == "claude" and .delegar == "nativo"
   and .modelos_tarefa == {autor:{provedor:"agy", modelo:"gemini-4-neon-high", esforco:"high"},
                           revisor:{provedor:"claude", modelo:"opus", esforco:"high"}}'
conferir "abertura: a sessão recebe o modelo do revisor" grep -qx JANGADA_VALIDAR_MODELO=opus "$tmp/tmux.ambiente"
conferir "abertura: nada das permissões nem do modelo da conta no comando" \
  bash -c '! grep -q "pkill\|rclone\|modelo-pessoal" "$1"' _ "$tmp/tmux.digitado"
conferir "abertura: na conta só muda trustedWorkspaces, que ganha o clone" \
  jqok --slurpfile o "$tmp/conta-original.json" --arg w "$wts/t1" \
  'del(.trustedWorkspaces) == ($o[0] | del(.trustedWorkspaces)) and (.trustedWorkspaces | index($w))' \
  "$estado/contas/conta1/settings.json"

# Sem pedido e sem protocolo.
abrir --agente agy --nome t2
conferir "sem pedido: vai o protocolo e a espera" recebeu --model gemini-4-neon-high --mode accept-edits \
  --settings "$permissoes" --prompt-interactive "$(cat "$estado/agentes/protocolo-app--t2.md"; echo; echo Aguarde o pedido antes de agir.)"
antes=(JANGADA_AGENTE_PROTOCOLO=0); abrir --agente agy --nome t3 --prompt "só o pedido"; antes=()
conferir "protocolo desligado: vai só o pedido" recebeu --model gemini-4-neon-high --mode accept-edits \
  --settings "$permissoes" --prompt-interactive "só o pedido"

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
  --settings "$permissoes" --prompt-interactive "$(cat "$estado/agentes/protocolo-app--phidro.md"; echo; echo Aguarde o pedido antes de agir.)"

# Recusas: sem clone, ramo, sessão nem confiança sobrando.
recusa() {
  local d="$1" motivo="$2"; shift 2
  cp "$estado/contas/conta1/settings.json" "$tmp/antes1.json"; cp "$estado/contas/conta2/settings.json" "$tmp/antes2.json"
  abrir --nome recusada "$@"
  local rc=$?
  conferir "recusa, $d: código e motivo" bash -c '[ "$1" != 0 ] && grep -q "$2" "$3"' _ "$rc" "$motivo" "$tmp/saida"
  conferir "recusa, $d: nada sobra" bash -c '
    test ! -e "$1/recusada" && ! git -C "$2" show-ref --verify --quiet refs/heads/agente/recusada \
      && test ! -e "$3/tmux.pasta" && test ! -e "$4/agentes/app--recusada.json" && test ! -e "$4/revisoes/app--recusada.json" \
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

# Restauração. O agente isolado grava o estado em agentes/, nunca o registro.
uuid=0123abcd-4567-89ab-cdef-0123456789ab
adulterar() {
  jq "$2" "$estado/agentes/app--$1.json" >"$tmp/json" && cp "$tmp/json" "$estado/agentes/app--$1.json"
}
restaurar() { rodar "$core/bin/jangada-agentes" --restaurar "app--$1"; }
cp -R "$estado/agentes" "$tmp/agentes-intactos"
intacto() { cp "$tmp/agentes-intactos/app--$1.json" "$estado/agentes/app--$1.json"; }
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
echo plantado >"$estado/agentes/protocolo-app.md"
restaurar_direta
conferir "restauração: conversa nova recebe o protocolo refeito e a espera" recebeu --model gemini-4-neon-high \
  --mode accept-edits --settings "$permissoes" --prompt-interactive \
  "$(cat "$repo_jangada"/agentes/perfis/{protocolo,protocolo-delegar-nativo,protocolo-delegar}.md; echo; echo Aguarde o pedido antes de agir.)"
# Uma pasta no lugar do protocolo faz a troca por rename falhar.
rm -f "$estado/agentes/protocolo-app.md"; mkdir -p "$estado/agentes/protocolo-app.md/x"
restaurar_direta
conferir "restauração: protocolo que não pôde ser refeito recusa sem abrir sessão" \
  bash -c 'grep -q "não foi possível refazer o protocolo" "$1" && test ! -e "$2" && test ! -e "$3"' \
  _ "$tmp/saida" "$tmp/tmux.pasta" "$tmp/agy.args"
rm -rf "$estado/agentes/protocolo-app.md"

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

if ((falhas)); then
  echo "$falhas falha(s)"
  exit 1
fi
echo "sessão de autor do agy: tudo passou"
