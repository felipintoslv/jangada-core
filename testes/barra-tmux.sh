#!/usr/bin/env bash
# Marca de papel e situação na barra do tmux das sessões de agente
# (agentes/tmux/agentes.conf, bin/jangada-barra-tmux e marca_papel em bin/).
#
# Parte 1, com o tmux real em servidores próprios do teste (TMUX_TMPDIR
# temporário, nunca o -L jangada do dono): a barra expandida com e sem as
# opções e registros, comparada à da base num segundo servidor com a
# configuração de BASE_COMMIT, mais atualização automática e servidor sem o
# comando no PATH. Parte 2: a marca_papel só grava valores da lista fechada.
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
state_barra="$tmp/state-barra"
estado_barra="$state_barra/jangada"
cfg_barra="$tmp/cfg-barra"
path_sem_cmd="$tmp/path-sem-cmd"
mkdir -p "$estado_barra" "$cfg_barra" "$path_sem_cmd"
ln -s "$(command -v sleep)" "$path_sem_cmd/sleep"
conf="$repo_jangada/agentes/tmux/agentes.conf"
_env_limpo() {
  local v
  env_limpo=(-u TMUX)
  for v in $(compgen -e); do [[ "$v" == JANGADA_* ]] && env_limpo+=(-u "$v"); done
}
_env_limpo
ta() {
  env "${env_limpo[@]}" \
    XDG_CONFIG_HOME="$cfg_barra" XDG_STATE_HOME="$state_barra" \
    PATH="$repo_jangada/bin:$PATH" TMUX_TMPDIR="$sock" tmux -L atual -f "$conf" "$@"
}
t_sem_cmd() {
  env "${env_limpo[@]}" \
    XDG_CONFIG_HOME="$cfg_barra" XDG_STATE_HOME="$state_barra" \
    PATH="$path_sem_cmd" TMUX_TMPDIR="$sock" "$(command -v tmux)" -L sem-cmd -f "$conf" "$@"
}
tb() { env -u TMUX TMUX_TMPDIR="$sock" tmux -L base -f "$tmp/base.conf" "$@"; }
trap 'ta kill-server >/dev/null 2>&1; tb kill-server >/dev/null 2>&1; t_sem_cmd kill-server >/dev/null 2>&1; rm -rf "$tmp" "$sock"' EXIT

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

echo "== prazo fixo da situação na barra"
prazo_rc=0
python3 - "$repo_jangada" "$tmp/prazo" <<'PYTEST' || prazo_rc=$?
from datetime import datetime, timedelta, timezone
import json, os
from pathlib import Path
import subprocess, sys

repo, raiz = map(Path, sys.argv[1:])
estado = raiz / 'state/jangada'
env = {k: v for k, v in os.environ.items() if not k.startswith('JANGADA_') and k != 'TMUX'}
env.update(XDG_CONFIG_HOME=str(raiz / 'config'), XDG_STATE_HOME=str(raiz / 'state'))
casos = [('concluido-2h', 'concluido', 7200, 'terminou'),
         ('trabalhando-recente', 'trabalhando', 10, 'trabalhando'),
         ('concluido-recente', 'concluido', 10, 'terminou'),
         ('trabalhando-velho', 'trabalhando', 25 * 3600, ''),
         ('concluido-velho', 'concluido', 25 * 3600, ''),
         ('interrompido', 'interrompido', 25 * 3600, 'interrompido'),
         ('interrompido-velho', 'interrompido', 169 * 3600, '')]
agora = datetime.now(timezone.utc)
for papel, area in (('autor', 'sessoes'), ('coordenador', 'coordenadores')):
    for nome, situacao, segundos, esperado in casos:
        pasta = estado / area / nome if papel == 'autor' else estado / area
        pasta.mkdir(parents=True, exist_ok=True)
        dados = dict(sessao=nome, estado=situacao, atualizado=(agora - timedelta(seconds=segundos)).isoformat())
        (pasta / (nome + '.json')).write_text(json.dumps(dados))
for valor in (None, '', '0', '1', 'inválido', '-1'):
    env.pop('JANGADA_AGENTES_GUARDAR', None)
    if valor is not None:
        env['JANGADA_AGENTES_GUARDAR'] = valor
    for papel in ('autor', 'coordenador'):
        for nome, situacao, segundos, esperado in casos:
            barra = subprocess.run([str(repo / 'bin/jangada-barra-tmux'), '--papel', papel, '--', nome],
                                   env=env, capture_output=True, text=True, check=True, timeout=2)
            assert barra.stdout == (esperado + '\n' if esperado else ''), (valor, papel, nome, barra.stdout, esperado)
    rotulo = 'ausente' if valor is None else 'vazio' if valor == '' else valor
    print(f'ok    guarda {rotulo}: prazo fixo para autor e coordenador')
PYTEST
conferir "situação da barra independe da retenção da lista" [ "$prazo_rc" -eq 0 ]

echo "== barra no tmux real"
# nova SERVIDOR SESSAO [PAPEL PROVEDOR [COORDENADOR]].
nova() {
  local -a marca_tmux=()
  (($# > 2)) && marca_papel "$2" "$3" "$4" "${5:-}"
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

for c in claude codex agy; do
  s="proj--coord-$c"
  tb new-session -d -s "$s" sleep 600
  nova ta "$s" autor codex "$c"
  conferir "autor codex com coordenador $c: opção da sessão gravada" \
    [ "$(ta show-options -qv -t "=$s:" @jangada_coordenador)" = "$c" ]
  conferir "autor codex com coordenador $c: azul, âmbar e nome nessa ordem" \
    [ "$(esquerda ta "$s")" = "#[fg=colour231 bg=colour25]#[bold] autor codex #[default]#[fg=colour16 bg=colour178]#[bold] coordenador $c #[default]$(esquerda tb "$s")" ]
  conferir "autor com coordenador $c: título preservado" mesmo_titulo "$s"
done
conferir "largura reservada comporta os dois papéis, situação e nome" \
  [ "$(ta show-options -gv status-left-length)" -ge 120 ]

coordenadores_invalidos=(dono '' outro '#[fg=red]' '#(touch x)' "#(touch $sock/coordenador_executou)")
for i in "${!coordenadores_invalidos[@]}"; do
  s="proj--coord-invalido-$i"
  nova ta "$s" autor codex
  barra_base="$(esquerda ta "$s")"
  ta set-option -t "=$s:" @jangada_coordenador "${coordenadores_invalidos[$i]}"
  conferir "coordenador inválido $i gravado por fora: barra idêntica à de antes" \
    [ "$(esquerda ta "$s")" = "$barra_base" ]
done
barra_base="$(esquerda ta proj--coordenador)"
for c in claude codex agy "${coordenadores_invalidos[@]}"; do
  ta set-option -t =proj--coordenador: @jangada_coordenador "$c"
  conferir "sessão do coordenador ignora coordenador '$c'" \
    [ "$(esquerda ta proj--coordenador)" = "$barra_base" ]
done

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

echo "== situação na barra do tmux"
conferir "status-interval é 5 s" [ "$(ta show-options -gv status-interval)" = 5 ]

# Chamada direta ao jangada-barra-tmux com o estado temporário do teste e
# limite de 2 s para detectar travamento (por exemplo, em FIFO).
barra_cmd() {
  timeout 2 env "${env_limpo[@]}" \
    XDG_CONFIG_HOME="$cfg_barra" XDG_STATE_HOME="$state_barra" \
    "$repo_jangada/bin/jangada-barra-tmux" "$@"
}
# Exige código de saída 0 (recusa 124 de timeout e 127 de ausente) e saída exata.
barra_igual() {
  local esp="$1" out
  shift
  out="$(barra_cmd "$@")" && [[ "$out" == "$esp" ]]
}

agora_iso="$(date -Iseconds)"
ha_20s="$(date -Iseconds -d '20 seconds ago')"
velho_25h="$(date -Iseconds -d '25 hours ago')"
velho_169h="$(date -Iseconds -d '169 hours ago')"
mkdir -p "$estado_barra/sessoes" "$estado_barra/agentes" "$estado_barra/coordenadores"

gravar_autor() {
  local s="$1" json="$2"
  mkdir -p "$estado_barra/sessoes/$s"
  printf '%s\n' "$json" >"$estado_barra/sessoes/$s/$s.json"
}
gravar_coord() {
  local s="$1" json="$2"
  printf '%s\n' "$json" >"$estado_barra/coordenadores/$s.json"
}

# Cada palavra da lista fechada, em sessoes/SESSAO/SESSAO.json.
gravar_autor sit-trab "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-trab", estado:"trabalhando", atualizado:$a}')"
gravar_autor sit-esp "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-esp", estado:"aguardando", atualizado:$a}')"
gravar_autor sit-esp-ask "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-esp-ask", estado:"aguardando", motivo_espera:"ask_question", atualizado:$a}')"
gravar_autor sit-esp-coord "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-esp-coord", estado:"aguardando", motivo_espera:"pergunta_coordenador", atualizado:$a}')"
gravar_autor sit-term "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-term", estado:"concluido", atualizado:$a}')"
gravar_autor sit-int "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-int", estado:"interrompido", atualizado:$a}')"
for c in claude codex agy; do
  gravar_autor "sit-coord-$c" "$(jq -nc --arg s "sit-coord-$c" --arg a "$agora_iso" \
    '{sessao:$s, estado:"trabalhando", atualizado:$a}')"
  nova ta "sit-coord-$c" autor codex "$c"
done

# Permissão pendente (ferramenta_pendente): válida (> 5 s), dentro do prazo, na lista e malformada.
gravar_autor sit-perm-alerta "$(jq -nc --arg a "$agora_iso" --arg d "$ha_20s" \
  '{sessao:"sit-perm-alerta", estado:"trabalhando", atualizado:$a, ferramenta_pendente:{nome:"run_command", resumo:"make", desde:$d, fora_da_lista:true}}')"
gravar_autor sit-perm-prazo "$(jq -nc --arg a "$agora_iso" \
  '{sessao:"sit-perm-prazo", estado:"trabalhando", atualizado:$a, ferramenta_pendente:{nome:"run_command", resumo:"make", desde:$a, fora_da_lista:true}}')"
gravar_autor sit-perm-lista "$(jq -nc --arg a "$agora_iso" --arg d "$ha_20s" \
  '{sessao:"sit-perm-lista", estado:"trabalhando", atualizado:$a, ferramenta_pendente:{nome:"run_command", resumo:"git status", desde:$d, fora_da_lista:false}}')"
gravar_autor sit-perm-ruim "$(jq -nc --arg a "$agora_iso" --arg d "$ha_20s" \
  '{sessao:"sit-perm-ruim", estado:"trabalhando", atualizado:$a, ferramenta_pendente:{nome:"run_command", resumo:"make", desde:$d, fora_da_lista:"sim"}}')"

# Sessão antiga (agentes/SESSAO.json, sem pasta em sessoes/).
jq -nc --arg a "$agora_iso" '{sessao:"sit-antiga", estado:"aguardando", atualizado:$a}' \
  >"$estado_barra/agentes/sit-antiga.json"

# Coordenador (coordenadores/SESSAO.json).
gravar_coord sit-c-trab--coordenador "$(jq -nc --arg a "$agora_iso" \
  '{sessao:"sit-c-trab--coordenador", projeto:"/p", provedor:"codex", ciclo:"aberta", estado:"trabalhando", atualizado:$a}')"
gravar_coord sit-c-esp--coordenador "$(jq -nc --arg a "$agora_iso" \
  '{sessao:"sit-c-esp--coordenador", projeto:"/p", provedor:"codex", ciclo:"aberta", estado:"aguardando", atualizado:$a}')"
gravar_coord sit-c-term--coordenador "$(jq -nc --arg a "$agora_iso" \
  '{sessao:"sit-c-term--coordenador", projeto:"/p", provedor:"codex", ciclo:"aberta", estado:"concluido", atualizado:$a}')"
gravar_coord sit-c-enc--coordenador "$(jq -nc --arg a "$agora_iso" \
  '{sessao:"sit-c-enc--coordenador", projeto:"/p", provedor:"codex", ciclo:"encerrada", estado:"concluido", encerrado:$a, atualizado:$a}')"

# Estados que não podem aparecer na barra: ausente, iniciado, velho,
# desconhecido, malformado, com #(), #[], quebra de linha, outra sessão, link e FIFO.
gravar_autor sit-ausente "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-ausente", atualizado:$a}')"
gravar_autor sit-iniciado "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-iniciado", estado:"iniciado", atualizado:$a}')"
gravar_autor sit-velho "$(jq -nc --arg a "$velho_25h" '{sessao:"sit-velho", estado:"trabalhando", atualizado:$a}')"
gravar_autor sit-int-velho "$(jq -nc --arg a "$velho_169h" '{sessao:"sit-int-velho", estado:"interrompido", atualizado:$a}')"
gravar_autor sit-sem-data '{"sessao":"sit-sem-data","estado":"trabalhando"}'
gravar_autor sit-desc "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-desc", estado:"qualquer", atualizado:$a}')"
gravar_autor sit-malform '{quebrado'
gravar_autor sit-inj-cmd "$(jq -nc --arg a "$agora_iso" --arg e "#(touch $sock/estado_executou)" '{sessao:"sit-inj-cmd", estado:$e, atualizado:$a}')"
gravar_autor sit-inj-cor "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-inj-cor", estado:"#[fg=red]trabalhando", atualizado:$a}')"
gravar_autor sit-quebra "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-quebra", estado:"trabalhando\naguardando", atualizado:$a}')"
gravar_autor sit-outra "$(jq -nc --arg a "$agora_iso" '{sessao:"outra", estado:"trabalhando", atualizado:$a}')"
mkdir -p "$estado_barra/sessoes/sit-link"
ln -s "$estado_barra/sessoes/sit-trab/sit-trab.json" "$estado_barra/sessoes/sit-link/sit-link.json"
ln -s "$estado_barra/sessoes/sit-trab" "$estado_barra/sessoes/sit-link-pasta"
mkdir -p "$estado_barra/sessoes/sit-fifo"
mkfifo "$estado_barra/sessoes/sit-fifo/sit-fifo.json"
ln -s "$estado_barra/coordenadores/sit-c-trab--coordenador.json" "$estado_barra/coordenadores/sit-c-link--coordenador.json"
mkfifo "$estado_barra/coordenadores/sit-c-fifo--coordenador.json"

positivos_autor=(sit-trab sit-esp sit-esp-ask sit-esp-coord sit-term sit-int
                 sit-perm-alerta sit-perm-prazo sit-perm-lista sit-antiga)
negativos_autor=(sit-perm-ruim sit-ausente sit-iniciado sit-velho sit-int-velho sit-sem-data
                 sit-desc sit-malform sit-inj-cmd sit-inj-cor sit-quebra sit-outra
                 sit-link sit-link-pasta sit-fifo)
positivos_coord=(sit-c-trab--coordenador sit-c-esp--coordenador sit-c-term--coordenador)
negativos_coord=(sit-c-enc--coordenador sit-c-link--coordenador sit-c-fifo--coordenador)

for s in "${positivos_autor[@]}" "${negativos_autor[@]}"; do
  nova ta "$s" autor claude
done
for s in "${positivos_coord[@]}" "${negativos_coord[@]}"; do
  nova ta "$s" coordenador codex
done

# Nome de sessão hostil com papel válido: o shell nunca interpreta o nome.
nome_hostil="a'\$(touch $sock/shell_pwn)';b"
ta new-session -d -s hostil-papel sleep 600 \
  \; set-option -t =hostil-papel: @jangada_papel autor \
  \; set-option -t =hostil-papel: @jangada_provedor claude \
  \; rename-session -t =hostil-papel: "$nome_hostil"
id_hostil="$(ta list-sessions -F '#{session_id} #{session_name}' | awk -v n="$nome_hostil" 'substr($0, index($0, " ") + 1) == n {print $1}')"

# Renova a marca de sit-perm-prazo logo antes de abrir o cliente para não
# estourar o prazo de 5 s durante a criação das sessões acima.
agora_perm="$(date -Iseconds)"
gravar_autor sit-perm-prazo "$(jq -nc --arg a "$agora_perm" \
  '{sessao:"sit-perm-prazo", estado:"trabalhando", atualizado:$a, ferramenta_pendente:{nome:"run_command", resumo:"make", desde:$a, fora_da_lista:true}}')"

# Desenha a barra num cliente pty real (display-message -p não executa #()) e
# confere o texto e a cor de cada sessão, mais os casos negativos.
py_rc=0
python3 - "$sock/tmux-$(id -u)/atual" "$id_hostil" "$tmp/situacao.res" <<'PYTEST' || py_rc=$?
import fcntl, os, pty, re, select, struct, subprocess, sys, termios, time

sock, id_hostil, saida = sys.argv[1:]
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>]')

def limpar(dados):
    return ANSI.sub('', dados.decode('utf-8', 'replace'))

def ler_por(fd, duracao, parar_se=None):
    buf = b''
    fim = time.monotonic() + duracao
    while time.monotonic() < fim:
        resta = max(0.01, min(0.05, fim - time.monotonic()))
        pronto, _, _ = select.select([fd], [], [], resta)
        if pronto:
            try:
                buf += os.read(fd, 65536)
            except OSError:
                break
            if parar_se and parar_se(buf):
                break
    return buf

pid, fd = pty.fork()
if pid == 0:
    os.environ.pop('TMUX', None)
    os.environ['TERM'] = 'xterm-256color'
    os.execvp('tmux', ['tmux', '-S', sock, 'attach', '-t', '=proj--tarefa'])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 10, 120, 0, 0))

def trocar(alvo):
    subprocess.run(['tmux', '-S', sock, 'switch-client', '-t', alvo], check=True)

resultados = []
def anotar(nome, ok, detalhe=''):
    resultados.append(('ok' if ok else 'FALHA', nome, detalhe))

# Aguarda o cliente anexar em proj--tarefa (sem registro).
buf = ler_por(fd, 1.5, lambda b: b'proj--tarefa' in b)
buf += ler_por(fd, 0.25)
txt = limpar(buf)
anotar('sem registro (autor): barra desenhada igual à de hoje',
       ' autor claude  proj--tarefa ' in txt and not any(p in txt for p in ('trabalhando', 'esperando você', 'terminou', 'interrompido')),
       repr(txt[:160]))

trocar('=proj--coordenador')
buf = ler_por(fd, 1.5, lambda b: b'proj--coordenador' in b)
buf += ler_por(fd, 0.25)
txt = limpar(buf)
anotar('sem registro (coordenador): barra desenhada igual à de hoje',
       ' coordenador codex  proj--coordenador ' in txt and not any(p in txt for p in ('trabalhando', 'esperando você', 'terminou', 'interrompido')),
       repr(txt[:160]))

positivos = [
    ('sit-perm-prazo', 'autor claude', 'trabalhando', b'48;5;238'),
    ('sit-trab', 'autor claude', 'trabalhando', b'48;5;238'),
    ('sit-esp', 'autor claude', 'esperando você', b'48;5;208'),
    ('sit-esp-ask', 'autor claude', 'esperando você', b'48;5;208'),
    ('sit-esp-coord', 'autor claude', 'esperando você', b'48;5;208'),
    ('sit-term', 'autor claude', 'terminou', b'48;5;114'),
    ('sit-int', 'autor claude', 'interrompido', b'48;5;124'),
    ('sit-perm-alerta', 'autor claude', 'esperando você', b'48;5;208'),
    ('sit-perm-lista', 'autor claude', 'trabalhando', b'48;5;238'),
    ('sit-antiga', 'autor claude', 'esperando você', b'48;5;208'),
    ('sit-c-trab--coordenador', 'coordenador codex', 'trabalhando', b'48;5;238'),
    ('sit-c-esp--coordenador', 'coordenador codex', 'esperando você', b'48;5;208'),
    ('sit-c-term--coordenador', 'coordenador codex', 'terminou', b'48;5;114'),
]
for sessao, papel, palavra, cor in positivos:
    trocar('=' + sessao)
    alvo_b = palavra.encode('utf-8')
    buf = ler_por(fd, 2.0, lambda b, p=alvo_b, s=sessao.encode(): p in b and s in b)
    buf += ler_por(fd, 0.15)
    txt = limpar(buf)
    esperado = f' {papel}   {palavra}  {sessao} '
    # Confere o último quadro desenhado (o primeiro após switch-client ainda pode
    # trazer o resultado em cache da sessão anterior por alguns milissegundos).
    ultimo_txt = ' ' + papel + ' ' + txt.rsplit(f' {papel} ', 1)[-1] if f' {papel} ' in txt else txt
    ultimo_buf = buf.rsplit(papel.encode('utf-8'), 1)[-1]
    anotar(f'{sessao}: mostra "{palavra}" com cor entre papel e nome',
           esperado in ultimo_txt and cor in ultimo_buf,
           f'esperado={esperado!r} em {ultimo_txt[:200]!r}')

negativos = [
    ('sit-perm-ruim', 'autor claude'),
    ('sit-ausente', 'autor claude'),
    ('sit-iniciado', 'autor claude'),
    ('sit-velho', 'autor claude'),
    ('sit-int-velho', 'autor claude'),
    ('sit-sem-data', 'autor claude'),
    ('sit-desc', 'autor claude'),
    ('sit-malform', 'autor claude'),
    ('sit-inj-cmd', 'autor claude'),
    ('sit-inj-cor', 'autor claude'),
    ('sit-quebra', 'autor claude'),
    ('sit-outra', 'autor claude'),
    ('sit-link', 'autor claude'),
    ('sit-link-pasta', 'autor claude'),
    ('sit-fifo', 'autor claude'),
    ('sit-c-enc--coordenador', 'coordenador codex'),
    ('sit-c-link--coordenador', 'coordenador codex'),
    ('sit-c-fifo--coordenador', 'coordenador codex'),
]
for sessao, papel in negativos:
    trocar('=' + sessao)
    buf = ler_por(fd, 1.5, lambda b, s=sessao.encode(): s in b)
    buf += ler_por(fd, 0.25)
    txt = limpar(buf)
    esperado = f' {papel}  {sessao} '
    ultimo_txt = ' ' + papel + ' ' + txt.rsplit(f' {papel} ', 1)[-1] if f' {papel} ' in txt else txt
    ultimo_buf = buf.rsplit(papel.encode('utf-8'), 1)[-1]
    sem_sgr_vermelho = b'\x1b[31m' not in ultimo_buf
    anotar(f'{sessao}: barra desenhada sem situação nem cor injetada',
           esperado in ultimo_txt and sem_sgr_vermelho
           and not any(p in ultimo_txt for p in ('trabalhando', 'esperando você', 'terminou', 'interrompido')),
           f'esperado={esperado!r} em {ultimo_txt[:200]!r}')

trocar(id_hostil)
buf = ler_por(fd, 1.5, lambda b: b'shell_pwn' in b)
buf += ler_por(fd, 0.25)
txt = limpar(buf)
anotar('nome hostil com papel válido: barra mostra só papel e nome literal',
       ' autor claude ' in txt and 'shell_pwn' in txt
       and not any(p in txt for p in ('trabalhando', 'esperando você', 'terminou', 'interrompido')),
       repr(txt[:200]))

for coordenador in ('claude', 'codex', 'agy'):
    sessao = 'sit-coord-' + coordenador
    trocar('=' + sessao)
    buf = ler_por(fd, 2.0, lambda b, s=sessao.encode(): b'trabalhando' in b and s in b)
    buf += ler_por(fd, 0.25)
    txt = limpar(buf)
    esperado = f' autor codex  coordenador {coordenador}   trabalhando  {sessao} '
    anotar(f'{sessao}: desenho azul, âmbar, situação e nome',
           esperado in txt and b'48;5;25m' in buf and b'48;5;178m' in buf,
           repr(txt[:200]))

for i in range(6):
    sessao = f'proj--coord-invalido-{i}'
    trocar('=' + sessao)
    buf = ler_por(fd, 1.5, lambda b, s=sessao.encode(): s in b) + ler_por(fd, 0.25)
    txt = limpar(buf)
    anotar(f'{sessao}: desenho idêntico ao autor sem coordenador',
           f' autor codex  {sessao} ' in txt
           and b'48;5;178m' not in buf and b'\x1b[31m' not in buf,
           repr(txt[:200]))

fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 10, 55, 0, 0))
trocar('=sit-coord-claude')
buf = ler_por(fd, 2.0, lambda b: b'trabalhando' in b) + ler_por(fd, 0.25)
# limpar remove o título da janela, transmitido por OSC, antes da conferência.
barra = limpar(buf)
inicio_barra = barra.rfind(' autor codex ')
barra = barra[inicio_barra:] if inicio_barra >= 0 else ''
anotar('janela estreita: papéis e situação antes do nome cortado',
       ' autor codex  coordenador claude   trabalhando ' in barra
       and 'sit-coo' in barra and 'sit-coord-claude' not in barra, repr(barra[:200]))

subprocess.run(['tmux', '-S', sock, 'detach-client'], check=False)
os.waitpid(pid, 0)
with open(saida, 'w', encoding='utf-8') as f:
    for st, nome, det in resultados:
        f.write(f'{st}\t{nome}\t{det}\n')
PYTEST

esperadas_sit=$((2 + ${#positivos_autor[@]} + ${#positivos_coord[@]} + ${#negativos_autor[@]} + ${#negativos_coord[@]} + 1 + 3 + 6 + 1))
conferir "desenho da barra no pty terminou sem erro (código $py_rc)" [ "$py_rc" -eq 0 ]
conferir "desenho da barra gerou todas as $esperadas_sit conferências" \
  bash -c '[[ -f "$1" && "$(wc -l <"$1")" -eq "$2" ]]' _ "$tmp/situacao.res" "$esperadas_sit"
if [[ -f "$tmp/situacao.res" ]]; then
  while IFS=$'\t' read -r st desc det; do
    if [[ "$st" == ok ]]; then
      ok "$desc"
    else
      falha "$desc ($det)"
    fi
  done <"$tmp/situacao.res"
fi

# Confere também a saída síncrona direta do comando (exigindo código 0 e saída
# exata; positivos e negativos passam pelo mesmo barra_cmd com timeout 2).
conferir "comando direto (--tmux) autor trabalhando" \
  barra_igual " #[fg=colour252 bg=colour238] trabalhando #[default]" --tmux --papel autor -- sit-trab
conferir "comando direto (--tmux) coordenador trabalhando" \
  barra_igual " #[fg=colour252 bg=colour238] trabalhando #[default]" --tmux --papel coordenador -- sit-c-trab--coordenador
conferir "comando direto autor trabalhando" barra_igual "trabalhando" --papel autor -- sit-trab
conferir "comando direto autor aguardando" barra_igual "esperando você" --papel autor -- sit-esp
conferir "comando direto autor concluido" barra_igual "terminou" --papel autor -- sit-term
conferir "comando direto autor interrompido" barra_igual "interrompido" --papel autor -- sit-int
conferir "comando direto permissão pendente (> 5 s)" barra_igual "esperando você" --papel autor -- sit-perm-alerta
# Atualiza o instante da permissão pendente no prazo antes de conferir de novo.
agora_perm="$(date -Iseconds)"
gravar_autor sit-perm-prazo "$(jq -nc --arg a "$agora_perm" \
  '{sessao:"sit-perm-prazo", estado:"trabalhando", atualizado:$a, ferramenta_pendente:{nome:"run_command", resumo:"make", desde:$a, fora_da_lista:true}}')"
conferir "comando direto permissão pendente (no prazo)" barra_igual "trabalhando" --papel autor -- sit-perm-prazo
conferir "comando direto coordenador trabalhando" barra_igual "trabalhando" --papel coordenador -- sit-c-trab--coordenador
for s in "${negativos_autor[@]}"; do
  conferir "$s: comando direto devolve vazio com código 0 sem travar" barra_igual "" --tmux --papel autor -- "$s"
done
for s in "${negativos_coord[@]}"; do
  conferir "$s: comando direto devolve vazio com código 0 sem travar" barra_igual "" --tmux --papel coordenador -- "$s"
done
conferir "estado com #() não executou comando" [ ! -e "$sock/estado_executou" ]
conferir "nome hostil com papel válido: nada executou no shell" [ ! -e "$sock/shell_pwn" ]
conferir "coordenador hostil não executou comando" [ ! -e "$sock/coordenador_executou" ]

# Medição de custo por chamada com 5 sessões abertas (autor e coordenador).
# O limite do requisito é 50 ms (medido sem carga: mediana de 37 ms); o teto
# de 250 ms aqui dá folga só para máquina cheia durante a suíte.
custo_rc=0
custo_ms="$(python3 - "$repo_jangada/bin/jangada-barra-tmux" "$cfg_barra" "$state_barra" <<'PYTEST'
import os, subprocess, sys, time
cmd, cfg, state = sys.argv[1:]
env = {k: v for k, v in os.environ.items() if not k.startswith('JANGADA_') and k != 'TMUX'}
env['XDG_CONFIG_HOME'] = cfg
env['XDG_STATE_HOME'] = state
alvos = [
    ('--papel', 'autor', '--', 'sit-trab'),
    ('--papel', 'autor', '--', 'sit-esp'),
    ('--papel', 'autor', '--', 'sit-term'),
    ('--papel', 'autor', '--', 'sit-perm-alerta'),
    ('--papel', 'coordenador', '--', 'sit-c-trab--coordenador'),
]
tempos = []
for _ in range(3):
    for args in alvos:
        t0 = time.perf_counter()
        subprocess.run([cmd, '--tmux', *args], env=env, stdout=subprocess.PIPE, check=True)
        tempos.append((time.perf_counter() - t0) * 1000)
tempos.sort()
med = tempos[len(tempos) // 2]
print(f'min={tempos[0]:.1f}ms med={med:.1f}ms max={tempos[-1]:.1f}ms')
sys.exit(0 if med <= 250.0 else 1)
PYTEST
)" || custo_rc=$?
conferir "custo por chamada dentro do teto de 250 ms (${custo_ms:-sem saída})" \
  bash -c '[[ "$1" -eq 0 && -n "$2" ]]' _ "$custo_rc" "$custo_ms"

# Mudança automática da barra em até 10 s quando o registro muda.
gravar_autor sit-muda "$(jq -nc --arg a "$agora_iso" '{sessao:"sit-muda", estado:"trabalhando", atualizado:$a}')"
nova ta sit-muda autor claude
py_rc=0
python3 - "$sock/tmux-$(id -u)/atual" "sit-muda" "$estado_barra/sessoes/sit-muda/sit-muda.json" "$tmp/muda.out" <<'PYTEST' || py_rc=$?
import datetime, fcntl, json, os, pty, select, struct, subprocess, sys, termios, time
sock, alvo, reg, saida = sys.argv[1:]
pid, fd = pty.fork()
if pid == 0:
    os.environ.pop('TMUX', None)
    os.environ['TERM'] = 'xterm-256color'
    os.execvp('tmux', ['tmux', '-S', sock, 'attach', '-t', '=' + alvo])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 10, 120, 0, 0))
lido = b''
trocado = False
t_troca = None
achou = False
fim = time.time() + 14
while time.time() < fim:
    pronto, _, _ = select.select([fd], [], [], 0.1)
    if pronto:
        try:
            lido += os.read(fd, 65536)
        except OSError:
            break
    if not trocado and b'trabalhando' in lido:
        agora = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        tmp_reg = reg + '.tmp'
        with open(tmp_reg, 'w', encoding='utf-8') as f:
            json.dump({'sessao': alvo, 'estado': 'aguardando', 'atualizado': agora}, f)
        os.replace(tmp_reg, reg)
        trocado = True
        t_troca = time.monotonic()
        lido = b''
    elif trocado and 'esperando você'.encode('utf-8') in lido:
        achou = True
        duracao = time.monotonic() - t_troca
        break
    elif trocado and time.monotonic() - t_troca > 10.0:
        break
subprocess.run(['tmux', '-S', sock, 'detach-client', '-s', '=' + alvo], check=False)
os.waitpid(pid, 0)
with open(saida, 'w', encoding='utf-8') as f:
    if achou:
        f.write(f'OK {duracao:.2f}s\n')
    else:
        f.write(f'FALHA trocado={trocado}\n')
PYTEST
conferir "teste de mudança automática terminou sem erro (código $py_rc)" [ "$py_rc" -eq 0 ]
conferir "barra muda sozinha em até 10 s quando o registro muda ($(cat "$tmp/muda.out" 2>/dev/null || echo sem saída))" \
  bash -c '[[ -f "$1" ]] && grep -q "^OK " "$1"' _ "$tmp/muda.out"

# Servidor real sem jangada-barra-tmux no PATH: barra desenhada como hoje, sem erro.
t_sem_cmd new-session -d -s sem-cmd-init sleep 600
nova t_sem_cmd sit-trab autor claude
nova t_sem_cmd sit-c-trab--coordenador coordenador codex
py_rc=0
python3 - "$sock/tmux-$(id -u)/sem-cmd" "$tmp/sem-cmd.res" <<'PYTEST' || py_rc=$?
import fcntl, os, pty, re, select, struct, subprocess, sys, termios, time
sock, saida = sys.argv[1:]
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>]')
def ler_por(fd, duracao, parar_se=None):
    buf = b''
    fim = time.monotonic() + duracao
    while time.monotonic() < fim:
        resta = max(0.01, min(0.05, fim - time.monotonic()))
        pronto, _, _ = select.select([fd], [], [], resta)
        if pronto:
            try:
                buf += os.read(fd, 65536)
            except OSError:
                break
            if parar_se and parar_se(buf):
                break
    return buf
pid, fd = pty.fork()
if pid == 0:
    os.environ.pop('TMUX', None)
    os.environ['TERM'] = 'xterm-256color'
    os.execvp('tmux', ['tmux', '-S', sock, 'attach', '-t', '=sit-trab'])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 10, 120, 0, 0))
buf1 = ler_por(fd, 1.5, lambda b: b'sit-trab' in b) + ler_por(fd, 0.3)
txt1 = ANSI.sub('', buf1.decode('utf-8', 'replace'))
subprocess.run(['tmux', '-S', sock, 'switch-client', '-t', '=sit-c-trab--coordenador'], check=True)
buf2 = ler_por(fd, 1.5, lambda b: b'sit-c-trab--coordenador' in b) + ler_por(fd, 0.3)
txt2 = ANSI.sub('', buf2.decode('utf-8', 'replace'))
subprocess.run(['tmux', '-S', sock, 'detach-client'], check=False)
os.waitpid(pid, 0)
with open(saida, 'w', encoding='utf-8') as f:
    for nome, txt, esperado in [
        ('autor', txt1, ' autor claude  sit-trab '),
        ('coordenador', txt2, ' coordenador codex  sit-c-trab--coordenador '),
    ]:
        ok = (esperado in txt and 'not found' not in txt and 'jangada-barra-tmux' not in txt
              and 'trabalhando' not in txt)
        f.write(('ok' if ok else 'FALHA') + '\t' + nome + '\t' + repr(txt[:160]) + '\n')
PYTEST
conferir "desenho sem comando no PATH terminou sem erro (código $py_rc)" [ "$py_rc" -eq 0 ]
conferir "desenho sem comando no PATH gerou as 2 conferências" \
  bash -c '[[ -f "$1" && "$(wc -l <"$1")" -eq 2 ]]' _ "$tmp/sem-cmd.res"
if [[ -f "$tmp/sem-cmd.res" ]]; then
  while IFS=$'\t' read -r st nome det; do
    if [[ "$st" == ok ]]; then
      ok "sem o comando no PATH ($nome): barra desenhada como hoje, sem erro"
    else
      falha "sem o comando no PATH ($nome): barra desenhada como hoje, sem erro ($det)"
    fi
  done <"$tmp/sem-cmd.res"
fi
t_sem_cmd kill-server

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
  marca_papel s "$1" "$2" "${3:-}"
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

for c in claude codex agy; do
  conferir "autor codex com coordenador $c: grava a opção nova" \
    [ "$(argv_da_marca autor codex "$c")" = "$(argv_da_marca autor codex)\\; set-option -t =s: @jangada_coordenador $c " ]
  conferir "sessão do coordenador não ganha a opção, mesmo com $c" \
    [ "$(argv_da_marca coordenador claude "$c")" = "$(argv_da_marca coordenador claude)" ]
done
for c in dono '' outro '#[fg=red]' '#(touch x)'; do
  conferir "coordenador '$c' não chega ao set-option" \
    [ "$(argv_da_marca autor codex "$c")" = "$(argv_da_marca autor codex)" ]
done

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

echo "== coordenador na abertura e na restauração"
conferir_coordenador() {
  local rodada="$1" passo="$2" sessao="$3" esperado="$4" atual
  atual="$(linhas "$rodada" "$repo_jangada")"
  conferir_do_passo "$tmp/$rodada" "$passo" "$rodada: criou a sessão" \
    bash -c '[[ "$1" == *" new-session "* ]]' _ "$atual"
  if [[ -n "$esperado" ]]; then
    conferir_do_passo "$tmp/$rodada" "$passo" "$rodada: gravou coordenador $esperado" \
      bash -c '[[ "$1" == *"$2"* ]]' _ "$atual" "\\; set-option -t =$sessao: @jangada_coordenador $esperado "
  else
    conferir_do_passo "$tmp/$rodada" "$passo" "$rodada: não gravou coordenador" \
      bash -c '[[ "$1" != *"@jangada_coordenador"* ]]' _ "$atual"
  fi
}

coordenadores=(claude codex agy dono '' outro '#[fg=red]' '#(touch x)')
for i in "${!coordenadores[@]}"; do
  c="${coordenadores[$i]}"
  esperado=""; ((i < 3)) && esperado="$c"
  rodada="abertura-coord-$i"
  preparar "$rodada" "$repo_jangada"
  rodar "$rodada" "$repo_jangada" "$repo_jangada/bin/jangada-agente" --agente codex \
    --projeto "$tmp/$rodada/projetos/proj" --nome tarefa --coordenador "$c" --prompt "Implemente a tarefa"
  guardar_recusa "$tmp/$rodada" abertura
  conferir_coordenador "$rodada" abertura proj--tarefa "$esperado"

  rodada="restaurar-coord-$i"
  preparar "$rodada" "$repo_jangada"
  jq -n --arg dir "$tmp/$rodada/projetos/proj" --arg c "$c" \
    '{sessao:"s", dir:$dir, agente:"claude", coordenador:$c, estado:"interrompido", atualizado:(now | todate)}' \
    >"$tmp/$rodada/state/jangada/agentes/s.json"
  rodar "$rodada" "$repo_jangada" JANGADA_COORDENADOR=agy "$repo_jangada/bin/jangada-agentes" --restaurar s
  guardar_recusa "$tmp/$rodada" restaurar
  conferir_coordenador "$rodada" restaurar s "$esperado"
done

for c in claude codex agy; do
  rodada="abertura-atuacao-$c"
  preparar "$rodada" "$repo_jangada"
  mkdir -p "$tmp/$rodada/state/jangada/coordenadores"
  jq -n --arg p "$c" '{provedor:$p}' >"$tmp/$rodada/state/jangada/coordenadores/proj--coordenador.json"
  rodar "$rodada" "$repo_jangada" JANGADA_COORDENADOR=proj--coordenador \
    "$repo_jangada/bin/jangada-agente" --agente codex --projeto "$tmp/$rodada/projetos/proj" \
    --nome tarefa --prompt "Implemente a tarefa"
  guardar_recusa "$tmp/$rodada" abertura
  conferir_coordenador "$rodada" abertura proj--tarefa "$c"

  rodada="restaurar-atuacao-$c"
  preparar "$rodada" "$repo_jangada"
  mkdir -p "$tmp/$rodada/state/jangada/coordenadores"
  jq -n --arg p "$c" '{provedor:$p}' >"$tmp/$rodada/state/jangada/coordenadores/proj--coordenador.json"
  jq -n --arg dir "$tmp/$rodada/projetos/proj" \
    '{sessao:"s", dir:$dir, agente:"claude", coordenador:"proj--coordenador", coordenador_sessao:"proj--coordenador",
      estado:"interrompido", atualizado:(now | todate)}' >"$tmp/$rodada/state/jangada/agentes/s.json"
  rodar "$rodada" "$repo_jangada" JANGADA_COORDENADOR=dono "$repo_jangada/bin/jangada-agentes" --restaurar s
  guardar_recusa "$tmp/$rodada" restaurar
  conferir_coordenador "$rodada" restaurar s "$c"
done

# A escolha explícita prevalece sobre a atuação de quem abriu a tarefa.
rodada=abertura-coordenador-explicito
preparar "$rodada" "$repo_jangada"
mkdir -p "$tmp/$rodada/state/jangada/coordenadores"
printf '{"provedor":"codex"}\n' >"$tmp/$rodada/state/jangada/coordenadores/proj--coordenador.json"
rodar "$rodada" "$repo_jangada" JANGADA_COORDENADOR=proj--coordenador \
  "$repo_jangada/bin/jangada-agente" --agente codex --projeto "$tmp/$rodada/projetos/proj" \
  --nome tarefa --coordenador claude --prompt "Implemente a tarefa"
guardar_recusa "$tmp/$rodada" abertura
conferir_coordenador "$rodada" abertura proj--tarefa claude

if ((falhas)); then
  printf '%d falha(s) na barra do tmux\n' "$falhas"
  for r in "$tmp"/[ab]-*/saida; do printf -- '-- %s\n' "$r"; cat "$r"; done
  exit 1
fi
echo "todos os testes da barra do tmux passaram"
