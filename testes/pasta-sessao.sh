#!/usr/bin/env bash
# Testa os comandos de bin/ e os hooks com a pasta sessoes/SESSAO: a abertura
# que a cria e desfaz, o encerramento e a limpeza que a movem para encerradas/,
# e a sessão antiga, com registros em agentes/, que segue como era. Fora da
# seção de abertura, a pasta é montada à mão.
#
# Os comandos rodam de uma cópia do Core em que só a conferência do isolamento
# responde "fora": assim o resultado é o mesmo dentro e fora do jangada-isolar.
# tmux, claude, bwrap e jangada-isolar são falsos.
#
# Uso: testes/pasta-sessao.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
nao() { ! "$@"; }

tmp="$(mktemp -d)"
trap 'chmod -R u+rwx "$tmp" 2>/dev/null; rm -rf "$tmp"' EXIT
nucleo_teste="$tmp/core"
mkdir -p "$nucleo_teste" "$tmp/bin" "$tmp/casa" "$tmp/config/jangada" "$tmp/fora"
cp -R agentes bin delegacao nucleo orquestracao provedores testes validacao "$nucleo_teste/"
sed -i '/^def isolado():$/a\    return False' "$nucleo_teste/orquestracao/confianca.py"

while IFS= read -r nome; do unset "$nome"; done < <(compgen -e | grep '^JANGADA_')
unset TMUX HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DISPLAY
export HOME="$tmp/casa" XDG_STATE_HOME="$tmp/state" XDG_CONFIG_HOME="$tmp/config" XDG_RUNTIME_DIR="$tmp/runtime"
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export JANGADA_CORE_PATH="$nucleo_teste" JANGADA_VALIDAR_SEM_GITLEAKS=1 FALSO_DIR="$tmp"
: >"$GIT_CONFIG_GLOBAL"
estado="$tmp/state/jangada"
agentes="$estado/agentes"
sessoes="$estado/sessoes"
wts="$HOME/.local/share/jangada-worktrees"
printf 'JANGADA_PROJETOS=%s\n' "$tmp/projetos" >"$tmp/config/jangada/jangada.conf"

cat >"$tmp/bin/tmux" <<'FIM'
#!/usr/bin/env bash
case " $* " in
  *" list-sessions "*) cat "$FALSO_DIR/vivas" ;;
  *" has-session "*) s="${*: -1}"; grep -qxF "${s#=}" "$FALSO_DIR/vivas" ;;
  *" new-session "*) echo "$*" >>"$FALSO_DIR/abertas"; [[ ! -e "$FALSO_DIR/falhar-new" ]] || exit 1
    [[ " $* " != *" -P "* ]] || echo '$9' ;;
  *" kill-session "*) s="${*: -1}"; grep -vxF "${s#=}" "$FALSO_DIR/vivas" >"$FALSO_DIR/vivas.novo"; mv "$FALSO_DIR/vivas.novo" "$FALSO_DIR/vivas" ;;
esac
FIM
cat >"$tmp/bin/claude" <<'FIM'
#!/usr/bin/env bash
cat >/dev/null
printf 'STATUS: REVISAR\n1. nada\n'
FIM
printf '#!/bin/sh\nexit 0\n' | tee "$tmp/bin/notify-send" "$tmp/bin/waybar" >"$tmp/bin/pkill"
printf '#!/usr/bin/env bash\n[[ "${1:-}" == -f ]] && shift\nexec "$@"\n' >"$tmp/bin/setsid"
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"

git init -q -b main "$tmp/projetos/proj"
git -C "$tmp/projetos/proj" commit -q --allow-empty -m inicio
proj="$tmp/projetos/proj"

# Comando do Core com prazo: leitura que espere o outro lado de um FIFO falha
# com 124 em vez de parar o teste.
rodar() { timeout 20 "$nucleo_teste/bin/$1" "${@:2}" >"$tmp/saida" 2>&1; rc=$?; }
novo_estado() {
  chmod -R u+rwx "$estado" 2>/dev/null
  rm -rf "$estado"
  mkdir -p "$agentes" "$estado/revisoes"
  : >"$tmp/vivas"; rm -f "$tmp/abertas"
}
# Registro, prompt, protocolo, parecer e aprovação da sessão, com a marca.
gravar() { # PASTA SESSAO MARCA [CAMPOS]
  mkdir -p "$1"
  jq -n --arg s "$2" --arg m "$3" --arg d "$proj" --argjson x "${4:-{\}}" \
    '{sessao: $s, tarefa: $m, dir: $d, raiz: $d, agente: "claude", estado: "trabalhando",
      mensagem: ("mensagem " + $m), atualizado: (now | todate)} + $x' >"$1/$2.json"
  echo "prompt $3" >"$1/prompt-$2.md"
  echo "protocolo $3" >"$1/protocolo-$2.md"
  echo "parecer $3" >"$1/validacao-$2-r1.md"
  echo "$3" >"$1/validacao-$2.aprovado"
}
# Sessão x nos dois lugares; a cópia de agentes/ não pode ser lida nem mudar.
dois() { novo_estado; gravar "$agentes" x ANTIGA; gravar "$sessoes/x" x NOVA "${1:-{\}}"; retrato_antiga; }
# As travas do Core e os globais não são registro de sessão.
digitais() { (cd "$1" && find . -name '*x*' ! -name '.travas' ! -name 'fim-*' -printf '%p %y %m %T@ %l\n' -type f -exec cksum {} + | sort); }
retrato_antiga() { digitais "$agentes" >"$tmp/antes"; }
antiga_intacta() { digitais "$agentes" | cmp -s "$tmp/antes" -; }
sem_antiga() { nao grep -q ANTIGA "$tmp/saida"; }
campo() { jq -r ".$2 // \"\"" "$1/x.json"; }
igual() { [ "$1" = "$2" ]; }
# Os arquivos de encerradas/SESSAO.*, com a única pasta que a sessão pode ter ali.
encerradas="$estado/encerradas"
guardada() { find "$encerradas" -mindepth 1 -maxdepth 1 -name "$1.*" 2>/dev/null; }
guardados() { find "$(guardada "$1")" -type f ! -name 'fim-*' -printf '%f\n' 2>/dev/null | sort | paste -sd' '; }
hook() { # NOME EVENTO JSON [AMBIENTE...]
  printf '%s' "$3" | timeout 20 env JANGADA_SESSAO=x "${@:4}" "$nucleo_teste/bin/jangada-hook-$1" "$2" >"$tmp/saida" 2>&1
  rc=$?
}

echo "== sem sessoes/"
for h in claude codex agy; do
  novo_estado; gravar "$agentes" x ANTIGA
  hook "$h" concluido '{"fullyIdle": true}'
  conferir "hook $h grava em agentes/" igual "$rc $(campo "$agentes" estado)" "0 concluido"
done
novo_estado; gravar "$agentes" x ANTIGA
rodar jangada-agentes --lista-json
conferir "a lista mostra a sessão" jq -e '.sessoes | length == 1 and .[0].nome == "x"' "$tmp/saida"
rodar jangada-agentes --previa x
conferir "a prévia mostra o parecer" grep -q 'parecer ANTIGA' "$tmp/saida"
rodar jangada-agente-fim x
conferir "o encerramento apaga os registros" igual "$rc $(find "$agentes" -name '*x*' ! -path '*/.travas*')" "0 "
conferir "nada criou sessoes/" test ! -e "$sessoes"

echo "== sessoes/x e agentes/x.json"
for h in claude codex agy; do
  dois
  hook "$h" concluido '{"fullyIdle": true}'
  conferir "hook $h grava em sessoes/x" igual "$rc $(campo "$sessoes/x" estado)" "0 concluido"
  conferir "hook $h não toca agentes/x.json" antiga_intacta
  conferir "hook $h não deixa temporário" igual "$(find "$estado" -name '*.json.*' -o -name '.registro*' -o -name '.tmp-*')" ""
done
# Sem X.json na pasta, o Claude cria o registro ali e não aproveita o antigo.
dois; rm "$sessoes/x/x.json"
hook claude trabalhando '{"cwd": "/w/x"}'
conferir "hook claude cria o registro em sessoes/x" igual "$(campo "$sessoes/x" estado) $(campo "$sessoes/x" dir) $(campo "$sessoes/x" tarefa)" "trabalhando /w/x "
conferir "e agentes/x.json fica como estava" antiga_intacta
for h in codex agy; do
  dois; rm "$sessoes/x/x.json"
  hook "$h" concluido '{"fullyIdle": true}'
  conferir "hook $h sem registro em sessoes/x não grava" igual "$rc $(ls "$sessoes/x"/x.json 2>/dev/null)" "0 "
  conferir "hook $h sem registro não toca agentes/x.json" antiga_intacta
done
# O hook do agente isolado: o temporário fica na pasta da sessão, única que ele grava.
dois; chmod a-w "$estado" "$agentes"
hook claude concluido '{}' JANGADA_ISOLADO=1
conferir "hook claude isolado grava em sessoes/x" igual "$rc $(campo "$sessoes/x" estado)" "0 concluido"
conferir "hook claude isolado não deixa temporário" igual "$(find "$estado" -name '.registro*')" ""
chmod u+w "$estado" "$agentes"

dois '{"execucao": "exe-0123456789abcdef"}'
# shellcheck disable=SC2016
bash -c 'source "$1"; jangada_registrar_evento x proj claude trabalhando' _ "$nucleo_teste/bin/jangada-config"
conferir "o evento leva a execução de sessoes/x" grep -rq exe-0123456789abcdef "$estado" --include='*.jsonl'

dois
for forma in --lista --lista-json; do
  rodar jangada-agentes "$forma"
  conferir "$forma traz a sessão uma vez, de sessoes/x" igual "$rc $(grep -oE '"nome": "x"|	x	' "$tmp/saida" | wc -l) $(grep -c NOVA "$tmp/saida")" "0 1 1"
  conferir "$forma não lê agentes/x.json" sem_antiga
done
gravar "$agentes" y ANTIGA
rodar jangada-agentes --lista
conferir "a lista junta os dois lugares" igual "$(cut -f2 "$tmp/saida" | sort | paste -sd' ')" "x y"

dois
rodar jangada-agentes --previa x
conferir "a prévia usa sessoes/x" bash -c 'grep -q "mensagem NOVA" "$1" && grep -q "parecer NOVA" "$1"' _ "$tmp/saida"
conferir "a prévia não lê agentes/x.json" sem_antiga

dois '{"agente": "", "dir": "/nada"}'
rodar jangada-agentes --limpar-orfaos
conferir "a limpeza move sessoes/x inteira para encerradas/" igual "$rc $(ls "$sessoes") $(guardados x)" \
  "0  prompt-x.md protocolo-x.md validacao-x-r1.md validacao-x.aprovado x.json"
conferir "encerradas/ é só do dono" igual "$(stat -c %a "$encerradas")" 700
conferir "a limpeza não apaga nada de agentes/x" igual "$(find "$agentes" -name '*x*' -type f ! -path '*/.travas*' | wc -l)" 5
for modo in lista vazio ausente; do
  dois
  case "$modo" in lista) echo '[]' >"$sessoes/x/x.json" ;; vazio) : >"$sessoes/x/x.json" ;; *) rm "$sessoes/x/x.json" ;; esac
  rodar jangada-agentes --limpar-orfaos
  conferir "registro $modo: a pasta recente fica" igual "$rc $(ls "$sessoes") $(guardada x)" "0 x "
  touch -d '-167 hours' "$sessoes/x"; rodar jangada-agentes --limpar-orfaos
  conferir "registro $modo: no prazo, ainda fica" test -d "$sessoes/x"
  touch -d '-169 hours' "$sessoes/x"; rodar jangada-agentes --limpar-orfaos
  conferir "registro $modo: vencida, a pasta vai para encerradas/" igual "$(ls "$sessoes") $(guardada x | wc -l)" " 1"
done
# O registro válido da primeira não decide pelas ilegíveis que vêm depois.
for modo in lista vazio pasta; do
  novo_estado; gravar "$sessoes/a" a V '{"agente": "", "dir": "/nada"}'
  for s in b c; do
    gravar "$sessoes/$s" $s I
    case "$modo" in lista) echo '[]' >"$sessoes/$s/$s.json" ;; vazio) : >"$sessoes/$s/$s.json" ;;
      *) rm "$sessoes/$s/$s.json"; mkdir "$sessoes/$s/$s.json" ;; esac
  done
  touch -d '-169 hours' "$sessoes/b"; rodar jangada-agentes --limpar-orfaos
  conferir "válida seguida de ilegível ($modo): a vencida sai, a recente fica" \
    igual "$rc $(ls "$sessoes" | paste -sd' ') $(ls "$encerradas" | sed 's/\..*//' | paste -sd' ')" "0 c a b"
done
dois '{"agente": "", "dir": "/nada"}'; echo x >"$tmp/vivas"
rodar jangada-agentes --limpar-orfaos
conferir "a limpeza não move sessão viva" test -f "$sessoes/x/x.json"
dois '{"agente": "", "dir": "/nada"}'; mkdir -p "$estado/revisoes/travas/x"
exec {preso_fim}<"$estado/revisoes/travas/x"; flock "$preso_fim"
rodar jangada-agentes --limpar-orfaos
conferir "a limpeza não move a pasta de um encerramento em curso" test -f "$sessoes/x/x.json"
exec {preso_fim}<&-
dois
rodar jangada-agentes --limpar-orfaos
conferir "a limpeza marca a restaurável em sessoes/x" igual "$rc $(campo "$sessoes/x" estado)" "0 interrompido"
conferir "a marca não vai para agentes/x.json" antiga_intacta
dois; rm "$sessoes/x/x.json"
rodar jangada-agentes --limpar-orfaos
conferir "sem registro em sessoes/x, agentes/x.json é pulado" antiga_intacta
novo_estado
for s in .x ..a ...b; do gravar "$sessoes/$s" "$s" ORFA '{"agente": "", "dir": "/nada"}'; done
for s in .p ..q; do gravar "$sessoes/$s" "$s" PARADA; done
gravar "$agentes" .z ORFA '{"agente": "", "dir": "/nada"}'
rodar jangada-agentes --limpar-orfaos
conferir "a limpeza move .x, ..a e ...b" igual "$(find "$encerradas" -name '*.json' -printf '%f\n' | sort | paste -sd' ')" "...b.json ..a.json .x.json"
conferir "e só elas saem de sessoes/" \
  igual "$rc $(find "$sessoes" -name '*.json' -printf '%f\n' | sort | paste -sd' ')" "0 ..q.json .p.json"
conferir "a limpeza marca .p e ..q como interrompidas" \
  igual "$(jq -r .estado "$sessoes/.p/.p.json" "$sessoes/..q/..q.json" | paste -sd' ')" "interrompido interrompido"
conferir "a limpeza não avisa sobre . nem .." test ! -s "$tmp/saida"
conferir "agentes/.z.json segue fora da limpeza, como na base" test -f "$agentes/.z.json"

dois '{"estado": "interrompido"}'
rodar jangada-agentes --restaurar x
conferir "a restauração grava em sessoes/x ($rc)" igual "$rc $(campo "$sessoes/x" estado)" "0 iniciado"
conferir "o protocolo refeito vai para sessoes/x" nao grep -q 'protocolo NOVA' "$sessoes/x/protocolo-x.md"
conferir "a restauração não toca agentes/" antiga_intacta

for propria in "" x; do
  dois
  JANGADA_SESSAO="$propria" rodar jangada-agente-fim x
  modo="${propria:+em processo separado}"; modo="${modo:-direto}"
  for ((i = 0; i < 80; i++)); do [[ ! -e "$sessoes/x" ]] && break; sleep 0.1; done
  conferir "encerramento $modo move sessoes/x inteira" igual "$rc $(ls "$sessoes") $(guardados x)" \
    "0  prompt-x.md protocolo-x.md validacao-x-r1.md validacao-x.aprovado x.json"
  conferir "encerramento $modo não toca agentes/" antiga_intacta
done
terminou() { local i; for ((i = 0; i < 80; i++)); do grep -q '^sessão encerrada' "$(guardada x)/fim-x.log" 2>/dev/null && return; sleep 0.1; done; return 1; }
conferir "o registro do encerramento vai com a pasta, até a última linha" terminou
conferir "e nenhum fica em agentes/" test ! -e "$agentes/fim-x.log"

# A recusa do jangada-delegar tem uma frase a mais quando a sessão é do Codex.
dois '{"agente": "codex"}'
JANGADA_SESSAO=x rodar jangada-delegar explorador p --destino agy
conferir "jangada-delegar lê o agente de sessoes/x ($rc)" grep -q "nesta sessão do Codex" "$tmp/saida"
conferir "jangada-delegar não altera registro" bash -c '[ "$(jq -r .estado "$1")" = trabalhando ]' _ "$sessoes/x/x.json"
conferir "jangada-delegar não toca agentes/" antiga_intacta

# A verificação local reprova o marcador de conflito antes de chamar o revisor.
git -C "$proj" worktree add -q -b agente/x "$wts/proj/x"
printf '%s\n' '<<<<<<< a' 1 ======= 2 '>>>>>>> b' >"$wts/proj/x/c.txt"
git -C "$wts/proj/x" add c.txt; git -C "$wts/proj/x" commit -q -m c
dois '{"base": "main"}'
(cd "$wts/proj/x" && JANGADA_SESSAO=x rodar jangada-validar)
conferir "jangada-validar grava o resultado em sessoes/x" igual "$(campo "$sessoes/x" validacao)" "r1: REVISAR (local)"
conferir "jangada-validar não toca agentes/" antiga_intacta
conferir "jangada-validar não deixa temporário" igual "$(find "$estado" -name '*.json.*' -o -name '.registro*')" ""

# O bwrap falso faz o papel do agente isolado: grava o registro e espera o aviso.
mkdir -p "$tmp/bwrap"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bwrap/bwrap"; chmod +x "$tmp/bwrap/bwrap"
conversa_trazida() { [[ -f "$estado/provedores/claude/x/projects/$conversas/c.jsonl" ]]; }
conversas="$(realpath "$wts/proj/x")"; conversas="${conversas//[^A-Za-z0-9]/-}"
mkdir -p "$HOME/.claude/projects/$conversas"; echo c >"$HOME/.claude/projects/$conversas/c.jsonl"
abrir_isolado() { (cd "$wts/proj/x" && PATH="$tmp/bwrap:$PATH" JANGADA_SESSAO=x rodar jangada-isolar --provedor claude -- true); }
dois; rm "$agentes/x.json"
abrir_isolado
conferir "jangada-isolar traz a conversa da sessão registrada em sessoes/x" conversa_trazida
conta="$HOME/.gemini/antigravity-cli"
mkdir -p "$conta/conversations"; echo n >"$conta/conversations/conv-nova.db"; echo a >"$conta/conversations/conv-antiga.db"
dois '{"conversa": "conv-nova"}'
jq '.conversa = "conv-antiga"' "$agentes/x.json" >"$tmp/j" && cat "$tmp/j" >"$agentes/x.json"
(cd "$wts/proj/x" && PATH="$tmp/bwrap:$PATH" JANGADA_SESSAO=x rodar jangada-isolar --provedor agy -- true)
conferir "jangada-isolar traz do agy a conversa gravada em sessoes/x" \
  igual "$(find "$estado/provedores" -name 'conv-*' -printf '%f\n')" conv-nova.db
dois; rm "$sessoes/x/x.json"
abrir_isolado
conferir "e não a traz só pelo registro antigo em agentes/" bash -c '[ -d "$1" ] && [ ! -e "$2" ]' _ \
  "$estado/provedores/claude/x" "$estado/provedores/claude/x/projects/$conversas/c.jsonl"

if command -v inotifywait >/dev/null 2>&1; then
  cat >"$tmp/bwrap/bwrap" <<FIM
#!/usr/bin/env bash
[[ "\${*: -1}" == ponto-do-teste ]] || exit 1
sleep 0.3
echo '{"sessao": "x"}' >"$sessoes/x/x.json"
for ((i = 0; i < 50; i++)); do [[ -s "$tmp/sinais" ]] && break; sleep 0.1; done
FIM
  printf '#!/bin/sh\necho "$*" >>"%s"\n' "$tmp/sinais" >"$tmp/bwrap/pkill"
  chmod +x "$tmp/bwrap/"*
  dois; rm -f "$tmp/sinais"
  (cd "$wts/proj/x" && PATH="$tmp/bwrap:$PATH" WAYLAND_DISPLAY=w JANGADA_SESSAO=x JANGADA_MARCA_ISOLADO="$tmp/.marca" \
    rodar jangada-isolar -- ponto-do-teste)
  conferir "o vigia do jangada-isolar avisa a mudança em sessoes/x" grep -q RTMIN+10 "$tmp/sinais"
else
  echo "pulado o vigia do jangada-isolar: sem inotifywait"
fi

echo "== trava da pasta dos registros"
# Segura a trava da PASTA até soltar.
prender() { exec {preso}<"$1" && flock "$preso" && presos+=("$preso"); }
soltar() { local fd; for fd in "${presos[@]}"; do exec {fd}<&-; done; presos=(); }
presos=()
# Espera haver N processos parados na trava da PASTA: já fizeram a primeira
# leitura. O /proc/locks não mostra a fila dentro do isolamento; o flock do
# jangada_com_trava_dir se acha pelo descritor 9, e o pasta_sessao.py, que tenta
# de novo a cada 0,1 s, por qualquer um.
na_fila() {
  local i p n fd
  for ((i = 0; i < 40; i++)); do
    n=0
    for p in $(pgrep -x flock); do [[ "/proc/$p/fd/9" -ef "$1" ]] && n=$((n + 1)); done
    for p in $(pgrep -f "pasta_sessao.py --encerrar $estado "); do
      for fd in "/proc/$p/fd"/*; do [[ "$fd" -ef "$1" ]] && { n=$((n + 1)); break; }; done
    done
    ((n >= $2)) && return 0
    sleep 0.1
  done
  return 1
}
# Os descritores presos não passam aos comandos: herdados, manteriam a trava.
em_fundo() { # NOME COMANDO...
  local nome="$1" fd; shift
  ( for fd in "${presos[@]}"; do exec {fd}<&-; done
    timeout 30 "$@" </dev/null >"$tmp/$nome.saida" 2>&1; echo "$?" >"$tmp/$nome.rc" ) &
}
gancho() { echo '{"cwd": "/w/x"}' | JANGADA_SESSAO="$1" "$nucleo_teste/bin/jangada-hook-claude" "$2"; }
resultado() { cat "$tmp/$1.rc"; }
for lugar in agentes sessoes; do
  onde() { if [[ "$lugar" == agentes ]]; then echo "$agentes"; else echo "$sessoes/$1"; fi; }
  sessoes_da_trava() { # orfa e parada: limpeza; enc: encerramento; nova e fim: hook
    novo_estado
    printf 'enc\nnova\nsai\n' >"$tmp/vivas"
    gravar "$(onde orfa)" orfa ORFA '{"agente": "", "dir": "/nada"}'
    gravar "$(onde parada)" parada PARADA
    gravar "$(onde enc)" enc ENC
    jq -n --arg d "$proj" '{sessao: "enc", raiz: $d}' >"$estado/revisoes/enc.json"
    mkdir -p "$(onde nova)"; gravar "$(onde sai)" sai SAI
    if [[ "$lugar" == agentes ]]; then prender "$agentes"
    else for s in orfa parada enc nova sai; do prender "$sessoes/$s"; done; fi
  }
  iniciar() {
    em_fundo limpeza "$nucleo_teste/bin/jangada-agentes" --limpar-orfaos
    em_fundo enc "$nucleo_teste/bin/jangada-agente-fim" enc
    export -f gancho; export nucleo_teste
    em_fundo nova bash -c 'gancho nova trabalhando'
    em_fundo sai bash -c 'gancho sai fim'
  }

  sessoes_da_trava; iniciar; wait
  conferir "$lugar, trava presa: a limpeza pula as sessões com aviso" \
    igual "$(resultado limpeza) $(grep -c 'pulada na limpeza' "$tmp/limpeza.saida")" "0 2"
  conferir "$lugar, trava presa: a limpeza não altera os registros" \
    igual "$(jq -r .estado "$(onde orfa)/orfa.json" "$(onde parada)/parada.json" | paste -sd' ')" "trabalhando trabalhando"
  conferir "$lugar, trava presa: o encerramento avisa e sai com 1" \
    bash -c '[ "$1" = 1 ] && grep -q "registros mantidos" "$2" && ! grep -q "sessão encerrada" "$2"' _ "$(resultado enc)" "$tmp/enc.saida"
  conferir "$lugar, trava presa: o encerramento mantém os registros" \
    igual "$(find "$(onde enc)" "$estado/revisoes/enc.json" -maxdepth 1 -name '*enc*' -type f ! -name 'fim-*' | wc -l)" 6
  conferir "$lugar, trava presa: o hook sai com 0 sem criar registro" \
    igual "$(resultado nova) $(find "$estado" -name 'nova.json*')" "0 "
  soltar
  rodar jangada-agente-fim enc
  conferir "$lugar: repetido com a trava livre, o encerramento termina" \
    igual "$rc $(find "$estado" -type f -name '*enc*' ! -path '*/revisoes/arquivo/*' ! -path "$encerradas/*" ! -path '*/.travas/*')" "0 "

  sessoes_da_trava; iniciar
  if [[ "$lugar" == agentes ]]; then conferir "$lugar: os quatro esperam a trava" na_fila "$agentes" 4
  else for s in orfa enc nova sai; do conferir "$lugar: $s espera a trava" na_fila "$sessoes/$s" 1; done; fi
  for s in orfa parada; do gravar "$(onde "$s")" "$s" MUDOU '{"agente": "", "dir": "/nada", "estado": "concluido"}'; done
  gravar "$(onde enc)" enc OUTRA '{"desde": "2026-12-25T10:00:00-03:00"}'
  gravar "$(onde nova)" nova PUBLICADA
  rm "$(onde sai)/sai.json"
  soltar; wait
  conferir "$lugar, registro mudou: a limpeza mantém o resultado novo" \
    igual "$(resultado limpeza) $(jq -r .estado "$(onde orfa)/orfa.json" "$(onde parada)/parada.json" | paste -sd' ')" "0 concluido concluido"
  conferir "$lugar, registro mudou: o encerramento não apaga o da outra abertura" \
    igual "$(resultado enc) $(jq -r .tarefa "$(onde enc)/enc.json") $(ls "$estado/revisoes/enc.json")" "1 OUTRA $estado/revisoes/enc.json"
  conferir "$lugar, registro mudou: o encerramento avisa" grep -q 'mudou durante o encerramento' "$tmp/enc.saida"
  conferir "$lugar, registro mudou: o hook aproveita o publicado" \
    igual "$(resultado nova) $(jq -r '.tarefa + " " + .estado' "$(onde nova)/nova.json")" "0 PUBLICADA trabalhando"
  conferir "$lugar, registro apagado: o hook do fim não o recria" igual "$(resultado sai) $(find "$estado" -name 'sai.json*')" "0 "
done

echo "== nome de sessão inválido"
novo_estado
for nome in a/b ../x .. 'a b' "$(printf 'a%.0s' {1..256})"; do
  curto="${nome:0:8}"
  (cd "$proj" && JANGADA_SESSAO="$nome" rodar jangada-validar; echo "$rc" >"$tmp/rc")
  conferir "jangada-validar recusa '$curto'" bash -c '[ "$(cat "$1")" = 1 ] && grep -q "nome de sessão inválido" "$2"' _ "$tmp/rc" "$tmp/saida"
  (cd "$proj" && JANGADA_SESSAO="$nome" rodar jangada-delegar explorador p --destino local; echo "$rc" >"$tmp/rc")
  conferir "jangada-delegar recusa '$curto'" bash -c '[ "$(cat "$1")" = 4 ] && grep -q "nome de sessão inválido" "$2"' _ "$tmp/rc" "$tmp/saida"
done
conferir "nome inválido não deixa arquivo" igual "$(find "$estado" -type f)" ""
printf '#!/bin/sh\nexit 0\n' >"$tmp/bwrap/bwrap"
(cd "$wts/proj/x" && PATH="$tmp/bwrap:$PATH" JANGADA_SESSAO=a/b rodar jangada-isolar --provedor claude -- true; echo "$rc" >"$tmp/rc")
conferir "jangada-isolar recusa" igual "$(cat "$tmp/rc") $(grep -c 'nome de sessão' "$tmp/saida")" "1 1"

echo "== abertura"
novo_estado; mkdir -p "$sessoes/proj--t"
find "$tmp/projetos" "$estado" -printf '%p %y %T@\n' | sort >"$tmp/antes-abrir"
(cd "$proj" && rodar jangada-agente --projeto "$proj" --nome t --agente claude; echo "$rc" >"$tmp/rc")
conferir "abertura com sessoes/SESSAO recusa" igual "$(cat "$tmp/rc")" 1
conferir "a recusa diz a pasta" grep -q "$sessoes/proj--t" "$tmp/saida"
conferir "a recusa não muda nada" bash -c 'find "$1" "$2" -printf "%p %y %T@\n" | sort | cmp -s "$3" -' _ "$tmp/projetos" "$estado" "$tmp/antes-abrir"

# A sessão nova nasce em sessoes/SESSAO, e a falha em qualquer etapa só desfaz o
# que esta abertura criou. O python3 e o gravar_atomico daqui falham quando o
# comando ou o destino contém FALSO_FALHAR.
mkdir "$tmp/falhas"
cat >"$tmp/falhas/python3" <<FIM
#!/bin/sh
case " \$* " in *"\${FALSO_FALHAR:-/nada/}"*) [ -z "\${FALSO_ESPERAR:-}" ] || { : >"\$FALSO_ESPERAR"; sleep 30; }; exit 1 ;; esac
exec "$(command -v python3)" "\$@"
FIM
chmod +x "$tmp/falhas/python3"
sed -i '/^gravar_atomico() {$/a\  [[ "$1" != *"${FALSO_FALHAR:-/nada/}"* ]] || return 1' "$nucleo_teste/bin/jangada-agente"
abrir_t() { (cd "$proj" && PATH="$tmp/falhas:$PATH" rodar jangada-agente --projeto "$proj" --nome t --agente claude --prompt pedido; echo "$rc" >"$tmp/rc"); rc="$(cat "$tmp/rc")"; }
sem_sobra() { # nem pasta, nem clone, nem ramo, nem arquivo com o nome da sessão
  [[ -z "$(ls -A "$sessoes" 2>/dev/null)" && ! -e "$wts/proj/t" && ! -e "$encerradas" ]] \
    && ! git -C "$proj" show-ref --verify --quiet refs/heads/agente/t \
    && [[ -z "$(find "$estado" -name '*proj--t*' ! -path '*/.travas/*' ! -path '*/arquivo/*' ! -path '*/inicios/*')" ]]
}
novo_estado; abrir_t
conferir "a abertura cria sessoes/SESSAO com 0700 ($rc)" igual "$rc $(stat -c %a "$sessoes" "$sessoes/proj--t" | paste -sd' ')" "0 700 700"
conferir "registro, prompt e protocolo nascem ali" igual "$(ls "$sessoes/proj--t" | paste -sd' ')" "proj--t.json prompt-proj--t.md protocolo-proj--t.md"
conferir "e nada em agentes/" igual "$(find "$agentes" -name '*proj--t*')" ""
retrato_t() { find "$estado" "$wts" "$proj" ! -name '*.lock' -printf '%p %y %i %s %T@ %l\n' | sort | cksum; }
antes="$(retrato_t)"; abrir_t
conferir "aberta de novo com o tmux morto: recusa sem mudar nada" igual "$rc $(retrato_t)" "1 $antes"
rodar jangada-agente-fim proj--t
conferir "encerrada, a pasta vai para encerradas/ ($rc)" igual "$rc $(ls "$sessoes") $(guardada proj--t | wc -l)" "0  1"
git -C "$proj" branch -D agente/t >/dev/null 2>&1; abrir_t
conferir "o nome fica livre para outra sessão ($rc)" igual "$rc $(ls "$sessoes") $(guardada proj--t | wc -l)" "0 proj--t 1"
limpar_t() { rm -rf "${wts:?}/proj/t"; git -C "$proj" branch -D agente/t >/dev/null 2>&1; novo_estado; }
# O agente pode apagar o próprio registro: a cópia protegida ainda diz qual clone sai.
limpar_t; abrir_t; rm "$sessoes/proj--t/proj--t.json"
rodar jangada-agente-fim proj--t
conferir "sem o registro, o encerramento ainda remove o clone ($rc)" \
  igual "$rc $(ls "$sessoes") $(guardada proj--t | wc -l) $(ls -d "$wts/proj/t" 2>/dev/null)" "0  1 "
# Enquanto a pergunta espera, o nome é encerrado e reaberto por outra chamada.
fim_na_pergunta() { # MUDANÇA: roda enquanto o encerramento espera a resposta
  echo pendente >"$wts/proj/t/novo.txt"
  echo proj--t >"$tmp/vivas"; rm -f "$tmp/resposta"; mkfifo "$tmp/resposta"
  timeout 40 "$nucleo_teste/bin/jangada-agente-fim" proj--t <"$tmp/resposta" >"$tmp/saida-fim" 2>&1 &
  pid=$!
  exec 7>"$tmp/resposta"
  for ((i = 0; i < 100; i++)); do grep -q novo.txt "$tmp/saida-fim" && break; sleep 0.1; done
  "$1" 7>&-
  lista_t >"$tmp/retrato-lista"
  echo s >&7; exec 7>&-; wait "$pid"; rc=$?
}
# Sem as travas, que o encerramento cria. A pasta fechada aparece pelo próprio modo.
lista_t() {
  { find "$estado" "$wts" "$proj" ! -name '*.lock' ! -path '*/revisoes/travas*' ! -path '*/revisoes' \
    -printf '%p %y %m %i %s %T@ %l\n' 2>/dev/null || true; } | sort
}
nada_mudou() { # a sessão nova segue viva e nada no disco mudou
  igual "$rc $(cat "$tmp/vivas") $(cat "$wts/proj/t/novo.txt")" "1 proj--t pendente" \
    && lista_t | cmp -s "$tmp/retrato-lista" - \
    && grep -q 'mudou durante o encerramento' "$tmp/saida-fim"
}
reabrir() { # encerra e abre de novo com o mesmo nome; o clone tem trabalho novo
  : >"$tmp/vivas"
  rm "$wts/proj/t/novo.txt"
  rodar jangada-agente-fim proj--t
  git -C "$proj" branch -D agente/t >/dev/null 2>&1
  abrir_t
  echo pendente >"$wts/proj/t/novo.txt"; echo proj--t >"$tmp/vivas"
}
reabrir_sem_registro() { reabrir; rm "$sessoes/proj--t/proj--t.json"; }
reabrir_fechada() { reabrir_sem_registro; chmod 000 "$sessoes/proj--t"; }
trocar_registro() {
  jq '.desde = "2001-01-01T00:00:00-03:00"' "$sessoes/proj--t/proj--t.json" >"$tmp/outra.json"
  cp "$tmp/outra.json" "$sessoes/proj--t/proj--t.json"
}
# A mesma abertura com os registros em agentes/, como a versão anterior deixava.
para_agentes() { mv "$sessoes/proj--t/"* "$agentes/"; rmdir "$sessoes/proj--t"; }
trocar_copia() { rm "$agentes/proj--t.json"; jq '.execucao = "exe-0123456789abcdef"' "$estado/revisoes/proj--t.json" >"$tmp/outra.json"; cp "$tmp/outra.json" "$estado/revisoes/proj--t.json"; }
sumir_copia() { rm "$agentes/proj--t.json" "$estado/revisoes/proj--t.json"; }
for mudanca in trocar_registro reabrir reabrir_sem_registro reabrir_fechada; do
  limpar_t; abrir_t; fim_na_pergunta "$mudanca"
  conferir "$mudanca durante a pergunta: a sessão nova fica inteira ($rc)" nada_mudou
done
for mudanca in reabrir reabrir_sem_registro trocar_copia sumir_copia; do
  limpar_t; abrir_t; para_agentes; fim_na_pergunta "$mudanca"
  conferir "sessão antiga, $mudanca durante a pergunta: a sessão nova fica inteira ($rc)" nada_mudou
done
limpar_t; abrir_t; para_agentes; fim_na_pergunta true
conferir "sessão antiga, sem mudança: encerra ($rc)" igual "$rc $(cat "$tmp/vivas") $(find "$agentes" -name '*proj--t*' ! -path '*/.travas*') $(ls -d "$wts/proj/t" 2>/dev/null)" "0   "
apagar_registro() { rm "$agentes/proj--t.json"; }
limpar_t; abrir_t; para_agentes; fim_na_pergunta apagar_registro
conferir "sessão antiga que só apagou o registro: encerra pela cópia ($rc)" igual "$rc $(cat "$tmp/vivas") $(ls -d "$wts/proj/t" 2>/dev/null)" "0  "
limpar_t; abrir_t
exec 7>>"$estado/revisoes/.travas/proj--t.lock"; flock 7; echo proj--t >"$tmp/vivas"
timeout 40 "$nucleo_teste/bin/jangada-agente-fim" proj--t >"$tmp/saida" 2>&1 7>&-; rc=$?; exec 7>&-
conferir "em abertura ou restauração, o encerramento não fecha o tmux ($rc)" \
  igual "$rc $(cat "$tmp/vivas") $(grep -c 'sendo aberta ou restaurada' "$tmp/saida") $(ls "$sessoes")" "1 proj--t 1 proj--t"
rodar jangada-agente-fim proj--t
conferir "com a trava solta, encerra e não a deixa presa ($rc)" \
  igual "$rc $(ls "$sessoes") $(flock -n "$estado/revisoes/.travas/proj--t.lock" echo livre)" "0  livre"

# A cópia protegida traz o pedido, que pode passar do limite de uma variável no exec.
pedido_grande() {
  head -c 300000 /dev/zero | tr '\0' p >"$tmp/pedido"
  jq --rawfile p "$tmp/pedido" '.tarefa = $p' "$estado/revisoes/proj--t.json" >"$tmp/outra.json"
  cp "$tmp/outra.json" "$estado/revisoes/proj--t.json"
}
for lugar in sessoes agentes; do
  limpar_t; abrir_t; pedido_grande; [[ "$lugar" == sessoes ]] || para_agentes
  JANGADA_SESSAO=proj--t rodar jangada-agente-fim proj--t
  registro_fim() { if [[ "$lugar" == agentes ]]; then echo "$agentes/fim-proj--t.log"; else echo "$(guardada proj--t)/fim-proj--t.log"; fi; }
  for ((i = 0; i < 100; i++)); do grep -qs '^sessão encerrada' "$(registro_fim)" && break; sleep 0.1; done
  conferir "pedido de 300 KB, registros em $lugar/: a sessão se encerra de dentro ($rc)" \
    igual "$rc $(grep -c '^sessão encerrada' "$(registro_fim)") $(ls -d "$wts/proj/t" "$estado/revisoes/proj--t.json" 2>/dev/null)" "0 1 "
done

# O agente é dono da pasta e pode tirar a permissão dela.
if [[ "$(id -u)" != 0 ]]; then
  vencido='{"agente": "", "dir": "/nada", "atualizado": "2001-01-01T00:00:00Z"}'
  for modo in 000 100 300; do
    limpar_t; abrir_t; chmod "$modo" "$sessoes/proj--t"
    rodar jangada-agente-fim proj--t
    conferir "pasta em $modo: encerra, remove o clone e guarda os registros ($rc)" \
      igual "$rc $(ls "$sessoes") $(guardados proj--t) $(ls -d "$wts/proj/t" 2>/dev/null)" "0  proj--t.json prompt-proj--t.md protocolo-proj--t.md "
    conferir "pasta em $modo: as evidências da pasta foram arquivadas" \
      jq -se 'any(.[]; .sessao == "proj--t" and (.documentos | has("agentes/proj--t.json") and has("agentes/prompt-proj--t.md")))' "$estado/revisoes/arquivo"/*.json
    limpar_t; abrir_t; fechar() { chmod "$modo" "$sessoes/proj--t"; }; fim_na_pergunta fechar
    conferir "pasta em $modo durante a pergunta: encerra ($rc)" igual "$rc $(ls "$sessoes") $(guardados proj--t)" "0  proj--t.json prompt-proj--t.md protocolo-proj--t.md"

    novo_estado
    gravar "$sessoes/velha" velha V "$vencido"; gravar "$sessoes/recente" recente R '{"estado": "interrompido"}'
    gravar "$sessoes/viva" viva V "$vencido"; echo viva >"$tmp/vivas"
    mkdir "$sessoes/vazia" "$sessoes/semreg"; touch -d '8 days ago' "$sessoes/semreg"
    chmod "$modo" "$sessoes"/*
    rodar jangada-agentes --limpar-orfaos
    conferir "pasta em $modo: a limpeza move só as vencidas ($rc)" \
      igual "$rc $(ls "$sessoes" | paste -sd' ') $(ls "$encerradas" | sed 's/\..*//' | paste -sd' ')" "0 recente vazia viva semreg velha"
    conferir "pasta em $modo: a limpeza não mexe na viva" igual "$(stat -c %a "$sessoes/viva")" "${modo#00}"
    conferir "pasta em $modo: a guardada fica inteira" igual "$(ls "$(guardada velha)" | wc -l)" 5
  done
fi
limpar_t; gravar "$agentes" proj--t ANTIGA; antes="$(retrato_t)"; abrir_t
conferir "registro em agentes/ com o mesmo nome: recusa sem mudar nada" igual "$rc $(retrato_t)" "1 $antes"
conferir "a recusa diz o que fazer" grep -q 'jangada-agentes --restaurar proj--t' "$tmp/saida"
for etapa in --criar protocolo-proj--t.md prompt-proj--t.md revisoes/proj--t.json registrar-inicio sessoes/proj--t/proj--t.json; do
  limpar_t; export FALSO_FALHAR="$etapa"; abrir_t; unset FALSO_FALHAR
  conferir "falha em $etapa: a abertura falha ($rc) e não deixa nada" bash -c '[ "$1" = 1 ]' _ "$rc"
  conferir "falha em $etapa: sem pasta, clone, ramo nem registro" sem_sobra
done
limpar_t; : >"$tmp/falhar-new"; abrir_t; rm "$tmp/falhar-new"
conferir "falha em new-session: sem pasta, clone, ramo nem registro ($rc)" sem_sobra
if [[ "$(id -u)" != 0 ]]; then
  limpar_t; mkdir -m 500 "$sessoes"; abrir_t
  conferir "sessoes/ sem escrita: recusa sem sobra ($rc)" bash -c '[ "$1" = 1 ]' _ "$rc"
  chmod 700 "$sessoes"; conferir "sessoes/ sem escrita: nada criado" sem_sobra
fi
# Sinal no meio da abertura, com a pasta já criada.
limpar_t; rm -f "$tmp/no-meio"
(cd "$proj" && exec env PATH="$tmp/falhas:$PATH" FALSO_FALHAR=registrar-inicio FALSO_ESPERAR="$tmp/no-meio" \
  "$nucleo_teste/bin/jangada-agente" --projeto "$proj" --nome t --agente claude --prompt pedido >"$tmp/saida" 2>&1) &
pid=$!
for ((i = 0; i < 100; i++)); do [[ -e "$tmp/no-meio" ]] && break; sleep 0.1; done
conferir "no meio da abertura a pasta existe" test -d "$sessoes/proj--t"
pkill_filho() { local f; for f in $(pgrep -P "$1"); do pkill_filho "$f"; kill "$f" 2>/dev/null; done; }
kill "$pid"; pkill_filho "$pid"; wait "$pid" 2>/dev/null
conferir "interrompida por sinal, a abertura desfaz a pasta" test ! -e "$sessoes/proj--t"
limpar_t

# Hostil: cada comando sai antes do prazo, sem mostrar nem mudar o que está
# atrás do link, e sem voltar a agentes/.
echo "== pasta inválida"
segredo="$tmp/fora/segredo"
comandos_recusam() { # DESCRIÇÃO
  local d="$1" c
  find "$tmp/fora" -printf '%p %y %T@ %s\n' | sort >"$tmp/fora-antes"
  for c in "jangada-agentes --previa x" "jangada-agentes --focar x" "jangada-agentes --restaurar x" \
    "jangada-agente-fim x" "jangada-agente --projeto $proj --nome t --agente claude"; do
    # shellcheck disable=SC2086
    rodar $c
    conferir "$d: $c recusa com mensagem" bash -c '((($1 > 0 && $1 < 124))) && [ -s "$2" ]' _ "$rc" "$tmp/saida"
    conferir "$d: $c não lê a cópia antiga nem o destino" nao grep -q 'ANTIGA\|SEGREDO' "$tmp/saida"
  done
  (cd "$proj" && JANGADA_SESSAO=x rodar jangada-validar; echo "$rc" >"$tmp/rc")
  conferir "$d: jangada-validar recusa" bash -c '[ "$(cat "$1")" = 1 ] && grep -q "pasta de registros" "$2"' _ "$tmp/rc" "$tmp/saida"
  (cd "$proj" && JANGADA_SESSAO=x rodar jangada-delegar explorador p --destino local; echo "$rc" >"$tmp/rc")
  conferir "$d: jangada-delegar recusa com 4" bash -c '[ "$(cat "$1")" = 4 ] && grep -q "pasta de registros" "$2"' _ "$tmp/rc" "$tmp/saida"
  (cd "$proj" && JANGADA_SESSAO=x rodar jangada-isolar -- true; echo "$rc" >"$tmp/rc")
  conferir "$d: jangada-isolar recusa" bash -c '[ "$(cat "$1")" = 1 ] && grep -q "pasta de registros" "$2"' _ "$tmp/rc" "$tmp/saida"
  for c in claude codex agy; do
    hook "$c" concluido '{"fullyIdle": true}'
    conferir "$d: hook $c sai com 0" igual "$rc" 0
  done
  conferir "$d: agentes/ intacta" antiga_intacta
  conferir "$d: nada mudou fora" bash -c 'find "$1" -printf "%p %y %T@ %s\n" | sort | cmp -s "$2" -' _ "$tmp/fora" "$tmp/fora-antes"
}
por() { # TIPO CAMINHO: põe no lugar um link, arquivo ou FIFO
  rm -rf "$2"
  case "$1" in
    link) ln -s "$tmp/fora/pasta" "$2" ;;
    arquivo) echo SEGREDO >"$2" ;;
    fifo) mkfifo "$2" ;;
  esac
}
gravar "$tmp/fora/pasta" x SEGREDO; gravar "$tmp/fora/pasta/x" x SEGREDO
gravar "$tmp/fora/pasta/proj--t" proj--t SEGREDO
for tipo in link arquivo fifo; do
  dois; por "$tipo" "$sessoes"
  gravar "$agentes" vencida ANTIGA '{"agente": "", "dir": "/nada"}'
  comandos_recusam "sessoes como $tipo"
  rodar jangada-agentes --limpar-orfaos
  conferir "sessoes como $tipo: a limpeza para inteira" bash -c '[ "$1" -ne 0 ] && [ -f "$2" ]' _ "$rc" "$agentes/vencida.json"
  rodar jangada-agentes --lista-json
  conferir "sessoes como $tipo: --lista-json recusa" igual "$rc $(grep -c ANTIGA "$tmp/saida")" "1 0"
  rodar jangada-agentes --lista
  conferir "sessoes como $tipo: --lista avisa e não lê agentes/" \
    bash -c '[ "$1" -eq 0 ] && grep -q "sessoes" "$2" && ! grep -q ANTIGA "$2"' _ "$rc" "$tmp/saida"
  dois; por "$tipo" "$sessoes/x"; por "$tipo" "$sessoes/proj--t"
  gravar "$agentes" vencida ANTIGA '{"agente": "", "dir": "/nada"}'
  gravar "$sessoes/y" y OUTRA
  comandos_recusam "sessoes/x como $tipo"
  rodar jangada-agentes --lista
  conferir "sessoes/x como $tipo: --lista mostra as outras" \
    bash -c '[ "$1" -eq 0 ] && grep -q OUTRA "$2" && ! grep -q "SEGREDO\|ANTIGA" "$2"' _ "$rc" "$tmp/saida"
  rodar jangada-agentes --lista-json
  conferir "sessoes/x como $tipo: --lista-json recusa" igual "$rc" 1
  rodar jangada-agentes --limpar-orfaos
  conferir "sessoes/x como $tipo: a limpeza segue e pula x" \
    bash -c '[ "$1" -eq 0 ] && [ ! -e "$2" ]' _ "$rc" "$agentes/vencida.json"
  conferir "sessoes/x como $tipo: agentes/x.json fica" antiga_intacta
done

echo "== registro hostil"
hostil() { # TIPO: troca x.json; "outra" é o registro que se diz da sessão y
  rm -f "$sessoes/x/x.json"
  case "$1" in
    link) ln -s "$tmp/fora/pasta/x.json" "$sessoes/x/x.json" ;;
    fifo) mkfifo "$sessoes/x/x.json" ;;
    outra) jq '.sessao = "y" | .tarefa = "SEGREDO"' "$tmp/fora/pasta/x.json" >"$sessoes/x/x.json" ;;
  esac
}
for tipo in link fifo outra; do
  find "$tmp/fora" -printf '%p %y %T@ %s\n' | sort >"$tmp/fora-antes"
  for c in "--previa x" "--focar x" "--restaurar x" "--lista" "--lista-json"; do
    dois; hostil "$tipo"
    # shellcheck disable=SC2086
    rodar jangada-agentes $c
    conferir "x.json $tipo: jangada-agentes $c não trava nem mostra" \
      bash -c '[ "$1" -ne 124 ] && [ -s "$2" ] && ! grep -q "SEGREDO\|ANTIGA" "$2" && [ ! -e "$3" ]' _ "$rc" "$tmp/saida" "$tmp/abertas"
    conferir "x.json $tipo: jangada-agentes $c não toca agentes/" antiga_intacta
  done
  for h in claude codex agy; do
    dois; hostil "$tipo"
    antes="$(stat -c '%i %y' "$sessoes/x/x.json")"
    hook "$h" concluido '{"fullyIdle": true}'
    conferir "x.json $tipo: hook $h sai com 0 sem gravar" igual "$rc $(stat -c '%i %y' "$sessoes/x/x.json")" "0 $antes"
  done
  dois; hostil "$tipo"
  rodar jangada-agente-fim x
  conferir "x.json $tipo: o encerramento recusa e nada sai" \
    bash -c '[ "$1" = 1 ] && grep -q "ilegível" "$2" && [ -f "$3/prompt-x.md" ]' _ "$rc" "$tmp/saida" "$sessoes/x"
  (cd "$proj" && JANGADA_SESSAO=x rodar jangada-validar; echo "$rc" >"$tmp/rc")
  conferir "x.json $tipo: jangada-validar recusa" bash -c '[ "$(cat "$1")" = 1 ] && grep -q "ilegível" "$2"' _ "$tmp/rc" "$tmp/saida"
  conferir "x.json $tipo: nada mudou fora" \
    bash -c 'find "$1" -printf "%p %y %T@ %s\n" | sort | cmp -s "$2" -' _ "$tmp/fora" "$tmp/fora-antes"
done

dois; cp "$tmp/fora/pasta/x.json" "$sessoes/x/y.json"
rodar jangada-agentes --lista
conferir "y.json dentro de sessoes/x não entra na lista" igual "$(cut -f2 "$tmp/saida")" x
rodar jangada-agentes --limpar-orfaos
conferir "y.json dentro de sessoes/x não é apagado" test -f "$sessoes/x/y.json"

for tipo in link fifo; do
  documentos() {
    local f
    for f in validacao-x-r1.md prompt-x.md protocolo-x.md validacao-x.aprovado; do
      rm "$sessoes/x/$f"
      if [[ "$tipo" == link ]]; then ln -s "$segredo" "$sessoes/x/$f"; else mkfifo "$sessoes/x/$f"; fi
    done
  }
  echo SEGREDO >"$segredo"
  dois '{"estado": "interrompido"}'; documentos
  rodar jangada-agentes --previa x
  conferir "parecer $tipo: a prévia não trava nem mostra" \
    bash -c '[ "$1" -eq 0 ] && grep -q "parecer ilegível" "$2" && ! grep -q SEGREDO "$2"' _ "$rc" "$tmp/saida"
  rodar jangada-agentes --restaurar x
  conferir "protocolo $tipo: a restauração troca a entrada, sem gravar no destino" \
    bash -c '[ "$1" -ne 124 ] && [ "$(cat "$2")" = SEGREDO ] && ! grep -rq SEGREDO "$3"' _ "$rc" "$segredo" "$estado"
  dois; documentos
  rodar jangada-agente-fim x
  conferir "documentos $tipo: o encerramento não trava nem lê o destino" \
    bash -c '[ "$1" -ne 124 ] && [ "$(cat "$2")" = SEGREDO ] && ! grep -rq U0VHUkVETw "$3"' _ "$rc" "$segredo" "$estado/revisoes"
done

echo
if ((falhas)); then echo "$falhas falha(s)"; exit 1; fi
echo "tudo certo"
