#!/usr/bin/env bash
# Marca de papel na barra do tmux das sessões de agente
# (agentes/tmux/agentes.conf e marca_papel em bin/).
#
# Parte 1, com o tmux real em servidores próprios do teste (TMUX_TMPDIR
# temporário, nunca o -L jangada do dono): a barra expandida com e sem as
# opções, comparada à da base num segundo servidor com a configuração de
# BASE_COMMIT. Parte 2: a marca_papel só grava valores da lista fechada.
# Parte 3, com tmux falso gravando o argv: o new-session e o attach dos três
# comandos que criam sessão ficam iguais aos da base, fora as opções novas.
#
# Uso: testes/barra-tmux.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=testes/isolamento.sh
source testes/isolamento.sh
repo_jangada="$PWD"
BASE_COMMIT=aabeab8
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() {
  local d="$1"; shift
  if "$@"; then ok "$d"
  elif ! pulado_se_recusado "${tmp:-}" "$d"; then falha "$d"; fi
}
# Conferência que só vale com a sessão criada pelo passo NOME.
conferir_do_passo() {
  local pasta="$1" passo="$2" d="$3"; shift 3
  if "$@"; then ok "$d"
  elif ! pulado_sem_o_passo "$pasta" "$passo" "$d"; then falha "$d"; fi
}

tmp="$(mktemp -d)"
erros_dos_pulados "$tmp"
# O socket tem limite de 108 bytes, e o caminho entra num nome de sessão, em
# que o tmux troca "." e ":" por "_": pasta curta e sem ponto.
sock="$(mktemp -d /tmp/jangada-barra-XXXXXX)"
conf="$repo_jangada/agentes/tmux/agentes.conf"
ta() { env -u TMUX TMUX_TMPDIR="$sock" tmux -L atual -f "$conf" "$@"; }
tb() { env -u TMUX TMUX_TMPDIR="$sock" tmux -L base -f "$tmp/base.conf" "$@"; }
trap 'ta kill-server >/dev/null 2>&1; tb kill-server >/dev/null 2>&1; rm -rf "$tmp" "$sock"' EXIT

if ! git -C "$repo_jangada" show "$BASE_COMMIT:agentes/tmux/agentes.conf" >"$tmp/base.conf" 2>/dev/null; then
  echo "FALHA sem o commit $BASE_COMMIT no repositório: a barra da base não pode ser comparada"
  exit 1
fi

# A mesma função nos três comandos; o teste usa a cópia do jangada-agente.
funcao() { sed -n '/^marca_papel() {$/,/^}$/p' "$repo_jangada/bin/$1"; }
f_agente="$(funcao jangada-agente)"
conferir "marca_papel existe no jangada-agente" [ -n "$f_agente" ]
conferir "marca_papel igual no jangada-agentes" [ "$(funcao jangada-agentes)" = "$f_agente" ]
conferir "marca_papel igual no jangada-coordenador" [ "$(funcao jangada-coordenador)" = "$f_agente" ]
eval "$f_agente"

echo "== barra no tmux real"
# nova SERVIDOR SESSAO [PAPEL PROVEDOR]: cria a sessão com as opções da marca_papel.
nova() {
  local -a marca_tmux=()
  (($# > 2)) && marca_papel "$2" "$3" "$4"
  "$1" new-session -d -s "$2" -x 100 -y 10 sleep 600 "${marca_tmux[@]}"
}
esquerda() { "$1" display-message -p -t "=$2:" '#{T:status-left}'; }
titulo() { "$1" display-message -p -t "=$2:" '#{T:set-titles-string}'; }
mesmo_titulo() { [ "$(titulo ta "$1")" = "$(titulo tb "$1")" ]; }

tb new-session -d -s base-inicial sleep 600
ta new-session -d -s atual-inicial sleep 600
for s in proj--coordenador proj--tarefa proj--sem-marca proj--revisor proj--injecao proj--provedor-estilo proj--vazio; do
  tb new-session -d -s "$s" sleep 600
done
nova ta proj--coordenador coordenador codex
nova ta proj--tarefa autor claude
nova ta proj--sem-marca
conferir "a barra da base é só o nome" [ "$(esquerda tb proj--sem-marca)" = "#[bold] proj--sem-marca " ]
conferir "coordenador codex: marca âmbar antes do nome" \
  [ "$(esquerda ta proj--coordenador)" = "#[fg=colour16 bg=colour178]#[bold] coordenador codex #[default]$(esquerda tb proj--coordenador)" ]
conferir "autor claude: marca azul antes do nome" \
  [ "$(esquerda ta proj--tarefa)" = "#[fg=colour231 bg=colour25]#[bold] autor claude #[default]$(esquerda tb proj--tarefa)" ]
conferir "sem as opções: barra igual à da base" [ "$(esquerda ta proj--sem-marca)" = "$(esquerda tb proj--sem-marca)" ]

# Opções gravadas por fora da marca_papel: a configuração não mostra valor
# fora da lista.
ta new-session -d -s proj--revisor sleep 600 \; set-option -t =proj--revisor: @jangada_papel revisor \
  \; set-option -t =proj--revisor: @jangada_provedor claude
ta new-session -d -s proj--injecao sleep 600 \; set-option -t =proj--injecao: @jangada_papel "autor#(touch $sock/executou)" \
  \; set-option -t =proj--injecao: @jangada_provedor claude
ta new-session -d -s proj--provedor-estilo sleep 600 \; set-option -t =proj--provedor-estilo: @jangada_papel autor \
  \; set-option -t =proj--provedor-estilo: @jangada_provedor '#[fg=red]'
ta new-session -d -s proj--vazio sleep 600 \; set-option -t =proj--vazio: @jangada_papel '' \
  \; set-option -t =proj--vazio: @jangada_provedor ''
for s in proj--revisor proj--injecao proj--provedor-estilo proj--vazio; do
  conferir "$s: valor fora da lista deixa a barra igual à da base" [ "$(esquerda ta "$s")" = "$(esquerda tb "$s")" ]
done
for s in proj--coordenador proj--tarefa proj--sem-marca proj--injecao; do
  conferir "$s: título da janela igual ao da base" mesmo_titulo "$s"
done

# Nome com #( e #[. O rename-session expande o nome como formato: o "##("
# grava "#(", e o "#[" passa como está.
nome="x#(touch $sock/executou)#[fg=red]y"
ta new-session -d -s injecao-nome sleep 600 \; rename-session -t =injecao-nome: "x##(touch $sock/executou)#[fg=red]y"
tb new-session -d -s injecao-nome sleep 600 \; rename-session -t =injecao-nome: "x##(touch $sock/executou)#[fg=red]y"
conferir "o nome com #( e #[ chega ao tmux como está" \
  [ "$(ta list-sessions -F '#{session_name}' | grep -c -xF "$nome")" = 1 ]
id_nome="$(ta list-sessions -F '#{session_id} #{session_name}' | awk -v n="$nome" 'substr($0, index($0, " ") + 1) == n {print $1}')"
conferir "nome com #( e #[: os # entram dobrados na barra" \
  [ "$(ta display-message -p -t "$id_nome:" '#{T:status-left}')" = "#[bold] ${nome//\#/##} " ]
conferir "nome com #( e #[: título igual ao da base" \
  [ "$(ta display-message -p -t "$id_nome:" '#{T:set-titles-string}')" = "$nome" ]
# Um cliente num pseudoterminal desenha a barra: o texto aparece literal e
# nenhum vermelho (SGR 31) é emitido.
python3 - "$sock/tmux-$(id -u)/atual" "$id_nome" "$tmp/desenho" <<'PYTEST'
import os, pty, select, subprocess, sys, time
sock, alvo, saida = sys.argv[1:]
pid, fd = pty.fork()
if pid == 0:
    os.environ.pop('TMUX', None)
    os.environ['TERM'] = 'xterm-256color'
    os.execvp('tmux', ['tmux', '-S', sock, 'attach', '-t', alvo])
lido = b''
fim = time.time() + 5
while time.time() < fim and b'y \x1b' not in lido:
    pronto, _, _ = select.select([fd], [], [], 0.1)
    if pronto:
        try:
            lido += os.read(fd, 65536)
        except OSError:
            break
subprocess.run(['tmux', '-S', sock, 'detach-client', '-s', alvo], check=False)
os.waitpid(pid, 0)
open(saida, 'wb').write(lido)
PYTEST
conferir "nome com #( e #[: a barra desenha o texto literal" grep -qF "touch $sock/executou)#[fg=red]y" "$tmp/desenho"
sem_vermelho() { grep -qF "#[fg=red]y" "$1" && ! grep -qF $'\e[31m' "$1"; }
conferir "nome com #( e #[: a barra não muda o estilo" sem_vermelho "$tmp/desenho"
sleep 1
conferir "nenhum #( do nome ou das opções rodou" [ ! -e "$sock/executou" ]
ta kill-server; tb kill-server

echo "== marca_papel só grava a lista fechada"
mkdir -p "$tmp/falso"
cat >"$tmp/falso/tmux" <<'EOF'
#!/usr/bin/env bash
printf '%q ' "$@" >>"$FALSO_ARGV"; echo >>"$FALSO_ARGV"
EOF
chmod +x "$tmp/falso/tmux"
argv_da_marca() {
  local -a marca_tmux=()
  : >"$tmp/argv"
  marca_papel s "$1" "$2"
  FALSO_ARGV="$tmp/argv" "$tmp/falso/tmux" new-session -d -s s "${marca_tmux[@]}"
  cat "$tmp/argv"
}
for par in coordenador:claude coordenador:codex coordenador:agy autor:claude autor:codex autor:agy; do
  conferir "$par: grava papel e provedor" [ "$(argv_da_marca "${par%%:*}" "${par#*:}")" = \
    "new-session -d -s s \\; set-option -t =s: @jangada_papel ${par%%:*} \\; set-option -t =s: @jangada_provedor ${par#*:} " ]
done
sem_marca() { [ "$(argv_da_marca "$1" "$2")" = "new-session -d -s s " ]; }
conferir "papel com #( não chega ao set-option" sem_marca 'autor#(touch x)' claude
conferir "papel revisor não chega ao set-option" sem_marca revisor claude
conferir "papel vazio não chega ao set-option" sem_marca '' claude
conferir "papel com quebra de linha não chega ao set-option" sem_marca $'autor\n' claude
conferir "papel com curinga não chega ao set-option" sem_marca 'aut*' claude
conferir "provedor fora da lista não chega ao set-option" sem_marca autor true
conferir "provedor vazio não chega ao set-option" sem_marca coordenador ''
conferir "provedor com #[ não chega ao set-option" sem_marca autor 'claude#[fg=red]'

echo "== new-session e attach iguais aos da base"
git -C "$repo_jangada" archive "$BASE_COMMIT" | { mkdir -p "$tmp/c-base" && tar -x -C "$tmp/c-base"; } \
  || { echo "FALHA não extraí a base $BASE_COMMIT"; exit 1; }
cat >"$tmp/falso/tmux" <<'EOF'
#!/usr/bin/env bash
{ printf 'tmux '; printf '%q ' "$@"; echo; } >>"$FALSO_ARGV"
case " $* " in
  *" has-session "* | *" show-environment "*) exit 1 ;;
esac
exit 0
EOF
cat >"$tmp/falso/jangada-terminal" <<'EOF'
#!/usr/bin/env bash
{ printf 'jangada-terminal '; printf '%q ' "$@"; echo; } >>"$FALSO_ARGV"
EOF
cat >"$tmp/falso/codex" <<'EOF'
#!/usr/bin/env bash
for arg in "$@"; do
  [[ "$arg" == app-server ]] && exec python3 "$JANGADA_CORE_PATH/testes/falso-codex-hooks.py" "$@"
done
[[ "${1:-}" == --help ]] && echo --no-daemon
exit 0
EOF
for c in claude agy notify-send pkill hyprctl; do printf '#!/bin/sh\nexit 0\n' >"$tmp/falso/$c"; done
chmod +x "$tmp/falso/"*

# preparar RODADA CORE: pastas próprias de uma rodada, com o projeto git.
preparar() {
  local r="$tmp/$1"
  mkdir -p "$r/config/jangada/agentes" "$r/state/jangada/agentes" "$r/projetos" "$r/codex" "$r/casa"
  git init -q -b main "$r/projetos/proj"
  git -C "$r/projetos/proj" -c user.name=t -c user.email=t@t commit -q --allow-empty -m inicio
  printf 'JANGADA_PROJETOS=%s\nJANGADA_WORKTREES=%s\n' "$r/projetos" "$r/wt" >"$r/config/jangada/jangada.conf"
  python3 - "$r/codex/config.toml" "$2" "$r/projetos/proj" <<'PY'
import json, pathlib, sys
pathlib.Path(sys.argv[1]).write_text(''.join(
    '[projects.' + json.dumps(p) + ']\ntrust_level = "trusted"\n' for p in sys.argv[2:]))
PY
}
# rodar RODADA CORE COMANDO...: o comando do CORE com o tmux falso, sem as
# variáveis JANGADA_* de quem chama, que apontam para a configuração real.
rodar() {
  local r="$tmp/$1" core="$2" v; shift 2
  local -a limpar=(-u TMUX -u DISPLAY)
  for v in $(compgen -e); do [[ "$v" == JANGADA_* ]] && limpar+=(-u "$v"); done
  executar "$r" env "${limpar[@]}" \
    PATH="$tmp/falso:$PATH" FALSO_ARGV="$r/argv" JANGADA_CORE_PATH="$core" HOME="$r/casa" \
    CODEX_HOME="$r/codex" XDG_CONFIG_HOME="$r/config" XDG_STATE_HOME="$r/state" "$@" >"$r/saida" 2>&1 </dev/null
}
# linhas RODADA CORE: new-session e attach do registro, sem os caminhos da
# rodada, do Core e os identificadores sorteados.
linhas() {
  grep -E '^(tmux|jangada-terminal) .*(new-session|attach) ' "$tmp/$1/argv" 2>/dev/null \
    | sed -e "s|$tmp/$1|RODADA|g" -e "s|$2|CORE|g" \
          -e 's/JANGADA_EXECUCAO=[^ ]*/JANGADA_EXECUCAO=ID/' -e 's/JANGADA_ATUACAO_ID=[^ ]*/JANGADA_ATUACAO_ID=ID/'
}
sem_opcoes_novas() {
  sed -E 's/\\; set-option -t [^ ]+ @jangada_papel [a-z]+ \\; set-option -t [^ ]+ @jangada_provedor [a-z]+ //'
}
sem_opcoes_diretas() {
  sed -E \
    -e 's/-P -F \\?#\\?[{]session_id\\?[}] //' \
    -e 's/-e PATH=[^ ]+ //' \
    -e 's/-- .* \\; set-option -w -t [^ ]+ remain-on-exit failed / /' \
    -e 's/\\; set-option -t [^ ]+ @jangada_papel [a-z]+ \\; set-option -t [^ ]+ @jangada_provedor [a-z]+ //' \
    -e 's/  +/ /g'
}
iguais() { [[ -n "$1" && "$1" == "$2" ]]; }
marca_esperada() { printf '\\; set-option -t =%s: @jangada_papel %s \\; set-option -t =%s: @jangada_provedor %s ' "$1" "$2" "$1" "$3"; }

# comparar NOME SESSAO PAPEL PROVEDOR [attach]: o atual é a base mais a
# marca. A restauração não anexa; o attach dela é o do --focar.
comparar() {
  local base atual
  base="$(linhas "b-$1" "$tmp/c-base")"
  atual="$(linhas "a-$1" "$repo_jangada")"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: o registro tem new-session${5:+ e attach}" \
    bash -c '[[ "$1" == *" new-session "* && ( -z "$2" || "$1" == *" attach "* ) ]]' _ "$atual" "${5:-}"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: o new-session leva a marca $3 $4" \
    bash -c '[[ "$1" == *"$2"* ]]' _ "$atual" "$(marca_esperada "$2" "$3" "$4")"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: fora as opções novas, as linhas são as da base" \
    iguais "$base" "$(sem_opcoes_novas <<<"$atual")"
}

# comparar_direto NOME SESSAO PAPEL PROVEDOR [attach]: além da marca, confere
# lançamento direto sem send-keys, -e PATH=... e remain-on-exit failed.
comparar_direto() {
  local base atual
  base="$(linhas "b-$1" "$tmp/c-base")"
  atual="$(linhas "a-$1" "$repo_jangada")"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: o registro tem new-session${5:+ e attach}" \
    bash -c '[[ "$1" == *" new-session "* && ( -z "$2" || "$1" == *" attach "* ) ]]' _ "$atual" "${5:-}"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: não chama send-keys" \
    bash -c '! grep -q " send-keys " "$1"' _ "$tmp/a-$1/argv"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: new-session leva -P -F #{session_id}, -e PATH=..., comando direto e remain-on-exit failed" \
    bash -c '[[ "$1" == *" -e PATH="* && "$1" == *" -- "*"jangada-isolar "* && "$1" == *"\\; set-option -w -t =$2: remain-on-exit failed "* ]] && grep -qE -- "$3" <<<"$1"' \
    _ "$atual" "$2" '-P -F \\?#\\?[{]session_id\\?[}] '
  conferir_do_passo "$tmp/a-$1" "$1" "$1: o new-session leva a marca $3 $4" \
    bash -c '[[ "$1" == *"$2"* ]]' _ "$atual" "$(marca_esperada "$2" "$3" "$4")"
  conferir_do_passo "$tmp/a-$1" "$1" "$1: fora lançamento direto e opções novas, base e attach ficam intactos" \
    iguais "$base" "$(sem_opcoes_diretas <<<"$atual")"
}

for lado in a b; do
  core="$repo_jangada"; [[ "$lado" == b ]] && core="$tmp/c-base"
  preparar "$lado-agente" "$core"
  rodar "$lado-agente" "$core" "$core/bin/jangada-agente" --agente codex --projeto "$tmp/$lado-agente/projetos/proj" \
    --nome tarefa --prompt "Implemente a tarefa"
  guardar_recusa "$tmp/$lado-agente" agente
done
comparar_direto agente proj--tarefa autor codex attach

# Restauração: estado de uma sessão interrompida, refeita pelo jangada-agentes.
for lado in a b; do
  core="$repo_jangada"; [[ "$lado" == b ]] && core="$tmp/c-base"
  preparar "$lado-restaurar" "$core"
  jq -n --arg dir "$tmp/$lado-restaurar/projetos/proj" \
    '{sessao:"s", dir:$dir, agente:"claude", estado:"interrompido", atualizado:(now | todate)}' \
    >"$tmp/$lado-restaurar/state/jangada/agentes/s.json"
  rodar "$lado-restaurar" "$core" "$core/bin/jangada-agentes" --restaurar s
  guardar_recusa "$tmp/$lado-restaurar" restaurar
done
comparar_direto restaurar s autor claude

for lado in a b; do
  core="$repo_jangada"; [[ "$lado" == b ]] && core="$tmp/c-base"
  preparar "$lado-coordenador" "$core"
  rodar "$lado-coordenador" "$core" WAYLAND_DISPLAY=wayland-teste HYPRLAND_INSTANCE_SIGNATURE=teste \
    "$core/bin/jangada-coordenador" --projeto "$tmp/$lado-coordenador/projetos/proj" --provedor codex --janela
  guardar_recusa "$tmp/$lado-coordenador" coordenador
done
comparar coordenador proj--coordenador coordenador codex attach

if ((falhas)); then
  printf '%d falha(s) na barra do tmux\n' "$falhas"
  for r in "$tmp"/[ab]-*/saida; do printf -- '-- %s\n' "$r"; cat "$r"; done
  exit 1
fi
echo "todos os testes da barra do tmux passaram"
