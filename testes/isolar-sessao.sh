#!/usr/bin/env bash
# Testa o que o jangada-isolar mostra dos registros das sessões, com bwrap real:
# a sessão com sessoes/SESSAO vê só a própria pasta, no caminho de agentes/, e as
# duas travas comuns; a antiga, com registro em agentes/, vê agentes/ inteira; sem
# sessão, agentes/ é vazia. As pastas são montadas à mão, menos no ciclo do fim,
# em que o jangada-agente abre as sessões num servidor tmux próprio.
#
# Os comandos rodam de uma cópia do Core em que só a conferência do isolamento
# responde "fora": assim o teste vale também dentro de uma sessão de agente.
# Onde o bwrap não cria namespace, a parte real se pula; com
# JANGADA_TESTES_EXIGIR_ISOLAMENTO=1, pular vira falha.
#
# Uso: testes/isolar-sessao.sh
# shellcheck disable=SC2016  # os scripts entre aspas simples rodam no isolamento
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
repo="$PWD"
base_anterior=8621d2c
# A última versão que abre sessão em agentes/, já com sessoes/ oculta.
base_antiga=a484d83
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
nao() { ! "$@"; }
igual() { [ "$1" = "$2" ]; }
pular() {
  if [[ "${JANGADA_TESTES_EXIGIR_ISOLAMENTO:-}" == 1 ]]; then falha "$* (o isolamento real é exigido)"; else echo "pulado $*"; fi
}

tmp="$(mktemp -d)" || exit 1
trap 'wait; chmod -R u+rwx "${tmp:?}" 2>/dev/null; rm -rf "${tmp:?}"' EXIT
nucleo_teste="$tmp/core"
mkdir -p "$nucleo_teste" "$tmp/bin" "$tmp/casa" "$tmp/config/jangada" "$tmp/fora"
cp -R agentes bin delegacao nucleo orquestracao provedores testes validacao "$nucleo_teste/"
sed -i '/^def isolado():$/a\    return False' "$nucleo_teste/orquestracao/confianca.py"

while IFS= read -r nome; do unset "$nome"; done < <(compgen -e | grep '^JANGADA_' | grep -v '^JANGADA_TESTES_')
unset TMUX HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DISPLAY DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR \
  XDG_CACHE_HOME XDG_DATA_HOME CODEX_HOME CLAUDE_CONFIG_DIR
export HOME="$tmp/casa" XDG_STATE_HOME="$tmp/casa/.local/state" XDG_CONFIG_HOME="$tmp/config"
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export JANGADA_CORE_PATH="$nucleo_teste" JANGADA_MARCA_ISOLADO="$tmp/.marca"
: >"$GIT_CONFIG_GLOBAL"
estado="$XDG_STATE_HOME/jangada"
agentes="$estado/agentes"
sessoes="$estado/sessoes"
encerradas="$estado/encerradas"
git init -q -b main "$tmp/wt"
git -C "$tmp/wt" commit -q --allow-empty -m inicio

# O modelo local responde por um curl falso: basta para o relatório do delegar.
cat >"$tmp/bin/curl" <<'FIM_CURL'
#!/bin/sh
case "$*" in
  */api/tags*) echo '{"models":[{"name":"qwen3:4b"}]}' ;;
  */api/ps*) echo '{"models":[]}' ;;
  *) echo '{"message":{"content":"doc.txt:1: um relatório com mais de três palavras."}}' ;;
esac
FIM_CURL
printf '#!/bin/sh\nexit 0\n' | tee "$tmp/bin/notify-send" >"$tmp/bin/pkill"
printf '#!/bin/sh\nexit 1\n' | tee "$tmp/bin/pgrep" >"$tmp/bin/tmux"
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"

registro() { # PASTA SESSAO MARCA
  mkdir -p "$1"
  jq -n --arg s "$2" --arg m "$3" --arg d "$tmp/wt" '{sessao: $s, tarefa: $m, dir: $d, raiz: $d,
    agente: "claude", estado: "trabalhando", atualizado: (now | todate)}' >"$1/$2.json"
}
novo_estado() {
  chmod -R u+rwx "${estado:?}" 2>/dev/null
  rm -rf "${estado:?}"
  registro "$agentes" antiga SEGREDO
  mkdir -p "$agentes/projetos/p" "$agentes/runtime"
  echo SEGREDO | tee "$agentes/projetos/p/projeto.json" "$agentes/runtime/dados" \
    "$estado/validar.jsonl" "$estado/eventos-agentes.jsonl" "$estado/delegacoes.jsonl" \
    >"$agentes/delegacao-antiga.md"
  (umask 077; mkdir -p "$sessoes")
  registro "$sessoes/a" a DELA
  echo DELA | tee "$sessoes/a/validar.jsonl" "$sessoes/a/eventos-agentes.jsonl" >"$sessoes/a/delegacoes.jsonl"
  registro "$sessoes/b" b SEGREDO
  echo SEGREDO | tee "$sessoes/b/validar.jsonl" "$sessoes/b/eventos-agentes.jsonl" >"$sessoes/b/delegacoes.jsonl"
  (umask 077; mkdir -p "$encerradas")
  registro "$encerradas/a.20261225-100000-1" a SEGREDO
  echo SEGREDO | tee "$encerradas/a.20261225-100000-1/validar.jsonl" \
    "$encerradas/a.20261225-100000-1/eventos-agentes.jsonl" >"$encerradas/a.20261225-100000-1/delegacoes.jsonl"
}
sem_sessoes() { novo_estado; rm -rf "${sessoes:?}" "${encerradas:?}"; }
# Uso: isolar SESSAO ARGUMENTOS...; "-" roda sem JANGADA_SESSAO.
isolar() {
  local -a sessao=(JANGADA_SESSAO="$1")
  [[ "$1" != - ]] || sessao=()
  (cd "$tmp/wt" && timeout 60 env "${sessao[@]}" "$nucleo_teste/bin/jangada-isolar" "${@:2}")
}
dentro() { isolar "$1" -- bash -c "$2" _ "$estado" >"$tmp/saida" 2>&1; }
# Pasta sem o tamanho, que muda quando as travas nascem nela.
retrato() { (cd "$1" && find . \( -type d -printf '%p %y %m %i\n' -o -printf '%p %y %m %i %s %T@ %l\n' \) | sort); }
retrato_historicos() {
  local p
  for p in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
    [[ -e "$estado/$p" ]] && stat -c "%n %i %s %Y" "$estado/$p"
  done
}
de_fora() { retrato "$agentes" | grep -v '\.lock '; retrato "$sessoes/b"; retrato "$encerradas"; retrato_historicos; }
esperar() { local i; for ((i = 0; i < 100; i++)); do [[ -e "$1" ]] && return; sleep 0.1; done; return 1; }

echo "== argumentos do bwrap"
if git -C "$repo" cat-file -e "$base_anterior:bin/jangada-isolar" 2>/dev/null; then
  mkdir "$tmp/anterior"
  git -C "$repo" archive "$base_anterior" bin | tar -x -C "$tmp/anterior"
  mkdir -p "$HOME/.claude" "$HOME/.gemini/antigravity-cli" "$HOME/.codex"
  # Retira de cada lado, uma vez, o que só ele monta: em NOVO, o que oculta
  # sessoes/ e encerradas/; sem registro no estado, também a troca de agentes/.
  so_o_bloco() { # ANTERIOR NOVO SESSAO
    python3 -I - "$1" "$2" "$estado" "$3" <<'FIM_PY'
import re, sys
velho, novo = (re.sub(r'efemera-\d+', 'efemera-PID', open(c).read()).splitlines() for c in sys.argv[1:3])
estado = sys.argv[3]
def retirar(lista, bloco):
    onde = [i for i in range(len(lista)) if lista[i:i + len(bloco)] == bloco]
    if len(onde) != 1:
        sys.exit(f'{len(onde)} vezes: {bloco}')
    del lista[onde[0]:onde[0] + len(bloco)]
if len(velho) < 20:
    sys.exit('sem argumentos')
for p in (estado + '/sessoes', estado + '/encerradas'):
    retirar(novo, ['--tmpfs', p, '--remount-ro', p])
historicos = ('validar.jsonl', 'eventos-agentes.jsonl', 'delegacoes.jsonl')
for h in historicos:
    retirar(velho, ['--bind', estado + '/' + h, estado + '/' + h])
    if sys.argv[4] == '-':
        retirar(novo, ['--bind', estado + '/provedores/historicos/efemera-PID/' + h, estado + '/' + h])
    else:
        retirar(novo, ['--bind', estado + '/' + h, estado + '/' + h])
retirar(velho, ['--bind', estado + '/local.lock', estado + '/local.lock'])
retirar(novo, ['--ro-bind', estado + '/local.lock', estado + '/local.lock'])
if sys.argv[4] == '-':
    agentes = estado + '/agentes'
    retirar(novo, ['--tmpfs', agentes])
    retirar(velho, ['--bind', agentes, agentes])
    retirar(velho, ['--ro-bind', agentes + '/projetos', agentes + '/projetos'])
sys.exit(novo != velho)
FIM_PY
  }
  comparar() { # DESCRIÇÃO SESSAO [VAR=valor...] -- ARGUMENTOS
    local d="$1" s="$2" v
    local -a amb=()
    shift 2
    while [[ "$1" != -- ]]; do amb+=("$1"); shift; done
    shift
    [[ "$s" == - ]] || amb+=(JANGADA_SESSAO="$s")
    for v in anterior core; do
      sem_sessoes
      (cd "$tmp/wt" && env "${amb[@]}" "$tmp/$v/bin/jangada-isolar" "$@") >"$tmp/args-$v" 2>"$tmp/erro-$v"
      (cd "$estado" && find . -printf '%p %y %m %l\n' | grep -v '^\./local\.lock ' | sort) >"$tmp/criado-$v"
    done
    conferir "$d: só mudam as pastas das sessões, os históricos e a trava local" so_o_bloco "$tmp/args-anterior" "$tmp/args-core" "$s"
    conferir "$d: o --mostrar não cria nada a mais" cmp -s "$tmp/criado-anterior" "$tmp/criado-core"
  }
  comparar "sem JANGADA_SESSAO" - -- --mostrar -- true
  comparar "sessão sem pasta própria" antiga -- --mostrar -- true
  comparar "Claude que delega ao agy" antiga -- --mostrar --provedor claude --delegar agy -- claude
  comparar "Codex" antiga -- --mostrar -- "$nucleo_teste/bin/jangada-codex" -- codex
  comparar "casa inteira" antiga JANGADA_ISOLAR_CASA=inteira -- --mostrar -- true
  comparar "perfil de verificação" antiga JANGADA_ISOLAR_PERFIL=verificacao -- --mostrar -- true
  for v in anterior core; do (cd "$tmp/wt" && "$tmp/$v/bin/jangada-isolar" --p3 --mostrar -- true) >"$tmp/args-$v" 2>&1; done
  conferir "--p3: nada muda" cmp -s "$tmp/args-anterior" "$tmp/args-core"
else
  pular "comparação com $base_anterior: commit ausente deste clone"
fi
novo_estado
retrato "$sessoes/a" >"$tmp/antes"
isolar a --mostrar -- true >"$tmp/args"
seguidos() { grep -A2 -xF -- "$1" "$tmp/args" | paste -sd' ' | grep -F -- "$1 $2 $3" >/dev/null; }
conferir "com pasta própria: ela é montada no caminho de agentes/" seguidos --bind "$sessoes/a" "$agentes"
conferir "com pasta própria: agentes/ do disco não é montada" nao seguidos --bind "$agentes" "$agentes"
conferir "com pasta própria: a trava do agy é somente leitura" \
  seguidos --ro-bind "$agentes/.agy-execucao.lock" "$agentes/.agy-execucao.lock"
conferir "com pasta própria: a trava do Codex é gravável" \
  seguidos --bind "$agentes/codex-economico.lock" "$agentes/codex-economico.lock"
for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
  conferir "com pasta própria: $h vem de sessoes/a" \
    seguidos --bind "$sessoes/a/$h" "$estado/$h"
done
conferir "com pasta própria: local.lock é somente leitura" \
  seguidos --ro-bind "$estado/local.lock" "$estado/local.lock"
conferir "com pasta própria: o --mostrar não cria trava" igual "$(find "$agentes" -name '*.lock')" ""
conferir "com pasta própria: o --mostrar não cria local.lock" test ! -e "$estado/local.lock"
conferir "com pasta própria: o --mostrar não muda a pasta dela" igual "$(retrato "$sessoes/a")" "$(cat "$tmp/antes")"

if ! bwrap --ro-bind / / --dev /dev --proc /proc true 2>/dev/null; then
  pular "isolamento real: bwrap não cria namespace aqui"
  if ((falhas)); then echo "$falhas falha(s)"; exit 1; fi
  exit 0
fi

echo "== sessão com pasta própria"
invadir='
cd "$1" || exit 9
r=0
erro() { echo "$*"; r=1; }
[[ -z "$(ls -A sessoes)" ]] || erro "sessoes/ aparece"
[[ -d encerradas && -z "$(ls -A encerradas)" ]] || erro "encerradas/ aparece"
[[ "$(ls -A agentes | sort | paste -sd" ")" == ".agy-execucao.lock a.json codex-economico.lock delegacoes.jsonl eventos-agentes.jsonl validar.jsonl" ]] || erro "agentes/ traz $(ls -A agentes)"
! grep -rqs SEGREDO . || erro "lê registro alheio"
for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
  [[ "$(cat "$h")" == DELA ]] || erro "$h traz $(cat "$h")"
  echo "gravado-em-$h" >>"$h" || erro "não grava $h"
done
{ : >>local.lock; } 2>/dev/null && erro "local.lock gravável"
for p in sessoes/b/b.json agentes/antiga.json agentes/projetos/p/projeto.json agentes/runtime/dados; do
  [[ ! -e "$p" ]] || erro "vê $p"
  { echo invadido >"$p"; } 2>/dev/null && [[ "$p" != agentes/antiga.json ]] && erro "grava $p"
done
rm -f sessoes/b/b.json agentes/antiga.json agentes/projetos/p/projeto.json agentes/runtime/dados 2>/dev/null
mkdir sessoes/a 2>/dev/null && erro "cria em sessoes/"
mkdir encerradas/a 2>/dev/null && erro "cria em encerradas/"
rmdir sessoes 2>/dev/null && erro "apaga sessoes/"
rmdir encerradas 2>/dev/null && erro "apaga encerradas/"
mv agentes outra 2>/dev/null && erro "troca agentes/"
rm -f agentes/.agy-execucao.lock agentes/codex-economico.lock 2>/dev/null
for t in .agy-execucao.lock codex-economico.lock; do
  mv agentes/a.json "agentes/$t" 2>/dev/null
  [[ -f "agentes/$t" && -f agentes/a.json ]] || erro "troca $t"
done
echo dela >agentes/prompt-a.md || r=1
exit "$r"'
sem_invasao() { # DESCRIÇÃO [VAR=valor...]
  local d="$1"
  novo_estado; de_fora >"$tmp/antes"
  (export NADA="" "${@:2}"; dentro a "$invadir"); rc=$?
  conferir "$d: a sessão só alcança a pasta dela" igual "$rc" 0
  ((rc == 0)) || cat "$tmp/saida"
  conferir "$d: nada mudou nas outras" igual "$(de_fora)" "$(cat "$tmp/antes")"
  conferir "$d: a gravação chega a sessoes/a" igual "$(cat "$sessoes/a/prompt-a.md" 2>/dev/null)" dela
  for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
    conferir "$d: gravação em $h chega a sessoes/a/$h" grep -qxF "gravado-em-$h" "$sessoes/a/$h"
  done
}
sem_invasao "casa mínima"
conferir "as travas nascem com 0600, nos dois lugares" \
  igual "$(stat -c %a "$agentes"/{.agy-execucao,codex-economico}.lock "$sessoes/a"/{.agy-execucao,codex-economico}.lock "$estado/local.lock" | paste -sd' ')" "600 600 600 600 600"
sem_invasao "casa inteira" JANGADA_ISOLAR_CASA=inteira
sem_invasao "estado liberado pelo usuário" JANGADA_ISOLAR_ESCRITA="$estado:$agentes:$sessoes/b:$encerradas:$estado/validar.jsonl:$estado/eventos-agentes.jsonl:$estado/delegacoes.jsonl:$estado/local.lock" JANGADA_ISOLAR_CASA_LER="$estado"
sem_invasao "perfil de verificação" JANGADA_ISOLAR_PERFIL=verificacao

# Sessão nova sem arquivos históricos pré-existentes em sessoes/a: nascem com 0600 e reabertura mantém linhas.
novo_estado
rm -f "$sessoes/a/"*.jsonl
dentro a 'echo linha1 >>"$1/validar.jsonl" && echo linha1 >>"$1/eventos-agentes.jsonl" && echo linha1 >>"$1/delegacoes.jsonl"'
conferir "históricos nascem em sessoes/a com 0600" \
  igual "$(stat -c %a "$sessoes/a"/{validar,eventos-agentes,delegacoes}.jsonl | paste -sd' ')" "600 600 600"
dentro a 'for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do [[ "$(cat "$1/$h")" == linha1 ]] || exit 1; echo linha2 >>"$1/$h"; done'
conferir "reabertura mantém as linhas e acrescenta novas" \
  bash -c 'for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do [[ "$(paste -sd, "$1/$h")" == "linha1,linha2" ]] || exit 1; done' _ "$sessoes/a"

# Escrita simultânea por hooks e delegações não mistura linhas, mesmo acima de PIPE_BUF.
novo_estado
: >"$sessoes/a/eventos-agentes.jsonl"; : >"$sessoes/a/delegacoes.jsonl"
dentro a '
source "$JANGADA_CORE_PATH/bin/jangada-config"
grande="$(printf "%0.sx" {1..6000})"
pids=()
for i in {1..8}; do
  (
    l1="$(jq -nc --arg i "$i" --arg g "$grande" "{n:\$i, tipo:\"evento\", texto:\$g}")"
    l2="$(jq -nc --arg i "$i" --arg g "$grande" "{n:\$i, tipo:\"delegacao\", texto:\$g}")"
    jangada_anexar_linha "$1/eventos-agentes.jsonl" "$l1"
    jangada_anexar_linha "$1/delegacoes.jsonl" "$l2"
  ) &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done'
conferir "escrita simultânea não mistura linhas em eventos-agentes.jsonl" \
  bash -c '[ "$(wc -l <"$1")" -eq 8 ] && jq -e "length == 8 and all(.[]; .tipo == \"evento\" and (.texto | length) == 6000)" -s "$1"' _ "$sessoes/a/eventos-agentes.jsonl"
conferir "escrita simultânea não mistura linhas em delegacoes.jsonl" \
  bash -c '[ "$(wc -l <"$1")" -eq 8 ] && jq -e "length == 8 and all(.[]; .tipo == \"delegacao\" and (.texto | length) == 6000)" -s "$1"' _ "$sessoes/a/delegacoes.jsonl"

novo_estado
: >"$sessoes/a/eventos-agentes.jsonl"; : >"$sessoes/a/delegacoes.jsonl"
de_fora >"$tmp/antes"
for h in claude agy codex; do
  registro "$sessoes/a" a DELA; antes="$(stat -c %i "$sessoes/a/a.json")"
  dentro a 'printf "%s" "{\"fullyIdle\": true, \"cwd\": \"$PWD\"}" | "$JANGADA_CORE_PATH/bin/jangada-hook-'"$h"'" concluido'
  conferir "hook $h grava na pasta da sessão, por troca atômica" \
    bash -c '[ "$(jq -r .estado "$1")" = concluido ] && [ "$(stat -c %i "$1")" != "$2" ]' _ "$sessoes/a/a.json" "$antes"
  conferir "hook $h grava evento em sessoes/a/eventos-agentes.jsonl" \
    jq -se --arg a "$h" 'any(.[]; .sessao == "a" and .agente == $a and .estado == "concluido")' "$sessoes/a/eventos-agentes.jsonl"
  conferir "hook $h não deixa temporário" igual "$(find "$sessoes/a" -name '.registro*' -o -name '*.json.*' -o -name '.tmp-*')" ""
  "$nucleo_teste/bin/jangada-agentes" --lista-json >"$tmp/lista" 2>/dev/null
  conferir "hook $h: --lista-json de fora mostra a mudança" \
    jq -e '.sessoes[] | select(.nome == "a") | .estado == "concluido"' "$tmp/lista"
done
echo conteúdo >"$tmp/wt/doc.txt"
dentro a 'JANGADA_DELEGAR_PALAVRAS=3 JANGADA_LOCAL_IGNORAR_VRAM=1 JANGADA_LOCAL_VRAM_MIN=0 "$JANGADA_CORE_PATH/bin/jangada-delegar" leitor leia --destino local --arquivos doc.txt'
conferir "o relatório do jangada-delegar fica na pasta da sessão, com o caminho de sempre" \
  bash -c 'grep -q "três palavras" "$1"/delegacao-*-leitor-*.md && grep -qF "completo em $2/delegacao-" "$3"' _ "$sessoes/a" "$agentes" "$tmp/saida"
conferir "o jangada-delegar grava em sessoes/a/delegacoes.jsonl" \
  jq -se 'any(.[]; .sessao == "a" and .destino == "local" and .codigo_saida == 0)' "$sessoes/a/delegacoes.jsonl"
conferir "e nada mudou em agentes/ nem nos históricos comuns" igual "$(de_fora)" "$(cat "$tmp/antes")"

echo "== travas comuns"
# As mesmas aberturas do jangada-delegar: a do agy e local.lock para leitura, a do Codex para escrita.
novo_estado
travar='exec 7<"$1/local.lock" 8<"$1/agentes/.agy-execucao.lock" 9>"$1/agentes/codex-economico.lock"; r=0; flock -n 8 || r=1; flock -n 9 || r=$((r + 2)); flock -n 7 || r=$((r + 4));'
isolar a -- bash -c "$travar"' ((r == 0)) && : >pronta; for ((i = 0; i < 300; i++)); do [[ -e soltar ]] && exit; sleep 0.1; done' _ "$estado" >/dev/null 2>&1 &
pid=$!
conferir "a sessão a segura as três travas (agy, Codex e local.lock)" esperar "$tmp/wt/pronta"
for s in b antiga; do
  dentro "$s" "$travar"' exit "$r"'; rc=$?
  conferir "trava de a bloqueia a sessão $s" igual "$rc" 7
done
bash -c "$travar"' exit "$r"' _ "$estado"; rc=$?
conferir "trava de a bloqueia quem está fora" igual "$rc" 7
# jangada-delegar --destino local em b recusa por vaga ocupada enquanto a segura local.lock.
dentro b 'JANGADA_LOCAL_ESPERA=1 JANGADA_LOCAL_IGNORAR_VRAM=1 JANGADA_LOCAL_VRAM_MIN=0 "$JANGADA_CORE_PATH/bin/jangada-delegar" leitor leia --destino local --arquivos doc.txt'; rc=$?
conferir "delegar local em b recusa enquanto a segura local.lock" bash -c '[ "$1" = 4 ] && grep -q "vaga ocupada" "$2"' _ "$rc" "$tmp/saida"
: >"$tmp/wt/soltar"; wait "$pid"
dentro b "$travar"' exit "$r"'; rc=$?
conferir "solta por a, a trava serve a b" igual "$rc" 0
dentro a '{ : >>"$1/agentes/.agy-execucao.lock"; } 2>/dev/null'; rc=$?
conferir "a trava do agy é somente leitura dentro" igual "$rc" 1
for s in a antiga -; do
  dentro "$s" '{ echo lixo >>"$1/local.lock"; } 2>/dev/null'; rc=$?
  conferir "local.lock é somente leitura dentro ($s)" igual "$rc" 1
done
conferir "local.lock continua vazio no disco" test ! -s "$estado/local.lock"
dentro a 'for f in /proc/self/fd/*; do readlink "$f"; done; echo fim'
conferir "nenhum descritor das travas chega ao comando" bash -c 'grep -qx fim "$1" && ! grep -q "\.lock" "$1"' _ "$tmp/saida"

echo "== sessão antiga"
sem_sessoes; rm -f "${tmp:?}/wt/pronta" "${tmp:?}/wt/soltar" "${tmp:?}/wt/visto"
isolar antiga -- bash -c ': >pronta; for ((i = 0; i < 100; i++)); do [[ -e soltar ]] && break; sleep 0.1; done
  ls -A "$1/sessoes" "$1/encerradas" >visto; ls -A "$1/agentes" >>visto; echo x >"$1/agentes/teste"
  for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do grep -qx SEGREDO "$1/$h" && echo antiga >>"$1/$h"; done' _ "$estado" >/dev/null 2>&1 &
pid=$!
conferir "a sessão antiga abre" esperar "$tmp/wt/pronta"
conferir "sessoes/ e encerradas/ são criadas antes, só para o dono" igual "$(stat -c %a "$sessoes" "$encerradas" | paste -sd' ')" "700 700"
mkdir "$sessoes/nascida" "$encerradas/nascida"; : >"$tmp/wt/soltar"; wait "$pid"
conferir "pasta criada com a sessão aberta não aparece" \
  bash -c 'grep -qx antiga.json "$1" && ! grep -q nascida "$1"' _ "$tmp/wt/visto"
conferir "agentes/ inteira segue gravável" test -f "$agentes/teste"
conferir "sessão antiga segue lendo e gravando nos históricos comuns" \
  bash -c 'for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do grep -qx antiga "$1/$h" || exit 1; done' _ "$estado"

echo "== sem sessão"
vazia='
cd "$1" || exit 9
r=0
erro() { echo "$*"; r=1; }
for p in agentes sessoes encerradas; do [[ -z "$(ls -A "$p")" ]] || erro "$p/ traz $(ls -A "$p" | paste -sd" ")"; done
! grep -rqs SEGREDO . || erro "lê registro"
for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
  [[ -f "$h" && ! -s "$h" ]] || erro "$h não é arquivo regular vazio"
  echo efemero >>"$h" && [[ "$(cat "$h")" == efemero ]] || erro "$h não grava em memória"
done
{ : >>local.lock; } 2>/dev/null && erro "local.lock gravável"
echo x >agentes/antiga.json && [[ "$(cat agentes/antiga.json)" == x ]] || erro "agentes/ não é gravável"
mkdir -p agentes/projetos && echo x >agentes/projetos/novo || erro "agentes/projetos não é gravável"
mkdir sessoes/a 2>/dev/null && erro "cria em sessoes/"
exit "$r"'
sem_registro() { # DESCRIÇÃO SESSAO [VAR=valor...]
  local d="$1" s="$2"
  novo_estado; { de_fora; retrato "$sessoes"; } >"$tmp/antes"
  (export NADA="" "${@:3}"; dentro "$s" "$vazia"); rc=$?
  conferir "$d: agentes/ é vazia e gravável só em memória" igual "$rc" 0
  ((rc == 0)) || cat "$tmp/saida"
  conferir "$d: nada muda no disco, nem nascem as travas" igual "$(de_fora; retrato "$sessoes"; find "$agentes" -name '*.lock')" "$(cat "$tmp/antes")"
}
sem_registro "sem JANGADA_SESSAO" -
sem_registro "sessão sem registro" semregistro
sem_registro "revisor Codex" revisao-codex-abc
sem_registro "casa inteira" - JANGADA_ISOLAR_CASA=inteira
sem_registro "estado liberado" - JANGADA_ISOLAR_ESCRITA="$estado:$agentes" JANGADA_ISOLAR_CASA_LER="$estado"
sem_registro "perfil de verificação" - JANGADA_ISOLAR_PERFIL=verificacao
# Outra sessão antiga grava em agentes/: o nome do revisor ali não abre a pasta.
novo_estado; registro "$agentes" revisao-codex-abc FORJADO
dentro revisao-codex-abc 'ls -A "$1/agentes"; echo fim'
conferir "registro forjado com o nome do revisor não abre agentes/" igual "$(cat "$tmp/saida")" fim

echo "== pastas da chamada ao agy"
chamada() { # REGISTROS COMANDO, sem sessão e com a chave que o jangada-delegar usa
  (cd "$tmp/wt" && timeout 60 env JANGADA_ISOLAR_DADOS="${chave-delegacao-1}" JANGADA_ISOLAR_REGISTROS="$1" \
    "$nucleo_teste/bin/jangada-isolar" -- bash -c "$2" _ "$estado") >"$tmp/saida" 2>&1
}
for pasta in "$sessoes/a" "$agentes"; do
  onde="${pasta#"$estado/"}"
  novo_estado; mkdir -m 700 "$pasta/pesquisa-1" "$pasta/apoio-runtime-1"; de_fora >"$tmp/antes"
  chamada "$pasta/pesquisa-1:$pasta/apoio-runtime-1" 'cd "$1/agentes" && ls -A | sort | paste -sd" " && ! grep -rqs SEGREDO "$1" \
    && echo r >pesquisa-1/r && echo t >apoio-runtime-1/t && echo x >solto'; rc=$?
  conferir "$onde: a chamada vê só as duas pastas" igual "$rc $(cat "$tmp/saida")" "0 apoio-runtime-1 pesquisa-1"
  conferir "$onde: o que ela grava ali chega ao disco, e o resto não" \
    bash -c '[ -f "$1/pesquisa-1/r" ] && [ -f "$1/apoio-runtime-1/t" ] && [ ! -e "$1/solto" ] && [ ! -e "$2/solto" ]' _ "$pasta" "$agentes"
done
chamada_recusa() { # DESCRIÇÃO REGISTROS
  chamada "$2" 'echo RODOU'; rc=$?
  conferir "chamada com $1: não abre" bash -c '[ "$1" -ne 0 ] && grep -q JANGADA_ISOLAR_REGISTROS "$2" && ! grep -q RODOU "$2"' _ "$rc" "$tmp/saida"
}
novo_estado; mkdir -m 700 "$sessoes/a/pesquisa-1" "$tmp/fora/pesquisa-1"; ln -s "$tmp/fora/pesquisa-1" "$sessoes/a/pesquisa-2"
ln -s "$tmp/fora" "$sessoes/desvio"
chamada_recusa "a pasta de outra sessão" "$sessoes/b"
chamada_recusa "agentes/projetos" "$agentes/projetos"
chamada_recusa "pasta fora do estado" "$tmp/fora/pesquisa-1"
chamada_recusa "link no lugar da pasta" "$sessoes/a/pesquisa-2"
chamada_recusa "link no lugar da sessão" "$sessoes/desvio/pesquisa-1"
chamada_recusa "pasta que não existe" "$sessoes/a/pesquisa-9"
chamada_recusa "caminho com .." "$sessoes/../pesquisa-1"
chave=confianca-1 chamada_recusa "chave de outro uso" "$sessoes/a/pesquisa-1"
JANGADA_SESSAO=a chamada_recusa "JANGADA_SESSAO" "$sessoes/a/pesquisa-1"
rm -r "$tmp/fora/pesquisa-1"

echo "== aninhado"
novo_estado
dentro a 'env -u JANGADA_SESSAO "$JANGADA_CORE_PATH/bin/jangada-isolar" -- bash -c '\''ls -A "$1/agentes"; echo direto >"$1/agentes/direto"'\'' _ "$1"'
conferir "perfil de agente aninhado roda na mesma visão" \
  bash -c 'grep -qx a.json "$1" && ! grep -q antiga "$1" && [ -f "$2/direto" ]' _ "$tmp/saida" "$sessoes/a"
dentro a 'JANGADA_ISOLAR_PERFIL=verificacao "$JANGADA_CORE_PATH/bin/jangada-isolar" -- bash -c '\''ls -A "$1/agentes" "$1/sessoes"
  { : >>"$1/agentes/.agy-execucao.lock"; } 2>/dev/null || echo v >"$1/agentes/verificado"'\'' _ "$1"'
conferir "perfil de verificação aninhado não reabre nada" \
  bash -c 'grep -qx a.json "$1" && ! grep -q "antiga\|b.json\|projetos\|runtime" "$1" && [ -f "$2/verificado" ]' _ "$tmp/saida" "$sessoes/a"
if [[ -d "$tmp/anterior" ]]; then
  # Sessão aberta por versão sem sessoes/ oculta: não há pasta nem onde criá-la.
  sem_sessoes
  (cd "$tmp/wt" && timeout 60 env JANGADA_SESSAO=antiga "$tmp/anterior/bin/jangada-isolar" -- \
    env JANGADA_ISOLAR_PERFIL=verificacao "$nucleo_teste/bin/jangada-isolar" -- echo RODOU) >"$tmp/saida" 2>&1
  conferir "aninhado em sessão aberta pela versão anterior ainda roda" grep -qx RODOU "$tmp/saida"
fi

echo "== recusas"
conferir_recusa() { # DESCRIÇÃO CODIGO MENSAGEM
  conferir "$1: não abre, com mensagem" \
    bash -c '[ "$1" -ne 0 ] && [ "$1" -ne 124 ] && grep -q "^jangada-isolar: .*$3" "$2" && ! grep -q RODOU "$2"' _ "$2" "$tmp/saida" "$3"
}
recusa() { # DESCRIÇÃO SESSAO MENSAGEM
  isolar "$2" -- echo RODOU >"$tmp/saida" 2>&1; rc=$?
  conferir_recusa "$1" "$rc" "$3"
  conferir "$1: nada mudou fora" igual "$(retrato "$tmp/fora" | cksum)" "$fora_antes"
}
registro "$tmp/fora/pasta" a SEGREDO; echo SEGREDO >"$tmp/fora/arquivo"
fora_antes="$(retrato "$tmp/fora" | cksum)"
por() { # TIPO CAMINHO, dentro do estado do teste
  [[ "$2" == "${tmp:?}"/casa/.local/state/jangada/?* ]] || exit 1
  rm -rf "${2:?}"
  case "$1" in
    link) ln -s "$tmp/fora/arquivo" "$2" ;;
    'link de pasta') ln -s "$tmp/fora/pasta" "$2" ;;
    'link sem destino') ln -s "$tmp/fora/nada" "$2" ;;
    'ligação física') echo x >"$2.outra"; ln "$2.outra" "$2" ;;
    arquivo) echo x >"$2" ;;
    pasta) mkdir "$2" ;;
    FIFO) mkfifo "$2" ;;
  esac
}
for tipo in 'link de pasta' 'link sem destino' arquivo FIFO; do
  novo_estado; por "$tipo" "$sessoes/a"
  recusa "sessoes/a como $tipo" a 'pasta de registros'
  for s in a antiga -; do
    novo_estado; por "$tipo" "$sessoes"
    recusa "sessoes como $tipo, sessão '$s'" "$s" 'pasta de registros'
    novo_estado; por "$tipo" "$encerradas"
    recusa "encerradas como $tipo, sessão '$s'" "$s" 'pasta de registros'
    novo_estado; por "$tipo" "$agentes"
    recusa "agentes como $tipo, sessão '$s'" "$s" 'pasta de registros'
  done
done
if [[ "$(id -u)" != 0 ]]; then
  for modo in 000 300 500 600; do
    novo_estado; chmod "$modo" "$sessoes/a"
    recusa "sessoes/a com modo $modo" a 'pasta de registros'
  done
  novo_estado; chmod 000 "$sessoes"
  recusa "sessoes sem permissão" a 'pasta de registros'
  # Pasta e arquivo do root postos no lugar por um bwrap de fora.
  alheio() { # DESCRIÇÃO ORIGEM DESTINO SESSAO MENSAGEM
    (cd "$tmp/wt" && timeout 60 bwrap --dev-bind / / --bind "$2" "$3" -- env JANGADA_SESSAO="$4" \
      "$nucleo_teste/bin/jangada-isolar" -- echo RODOU) >"$tmp/saida" 2>&1; rc=$?
    conferir_recusa "$1" "$rc" "$5"
  }
  novo_estado; alheio "sessoes/a de outro dono" /etc "$sessoes/a" a 'pasta de registros'
  novo_estado; alheio "sessoes de outro dono" /etc "$sessoes" antiga 'outro dono'
  for t in .agy-execucao.lock codex-economico.lock; do
    novo_estado; : >"$agentes/$t"; alheio "trava $t de outro dono" /etc/passwd "$agentes/$t" a 'trava inválida'
  done
  novo_estado; : >"$estado/local.lock"; alheio "local.lock de outro dono" /etc/passwd "$estado/local.lock" a 'trava inválida'
  for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
    novo_estado; alheio "sessoes/a/$h de outro dono" /etc/passwd "$sessoes/a/$h" a "histórico inválido ($h).*$sessoes/a"
  done
fi
novo_estado
for s in '' . .. a/b ../a 'a b' "$(printf 'a%.0s' {1..256})"; do
  recusa "JANGADA_SESSAO '${s:0:8}'" "$s" 'nome de sessão inválido'
done
for t in .agy-execucao.lock codex-economico.lock; do
  for tipo in link 'link sem destino' 'ligação física' pasta FIFO; do
    novo_estado; por "$tipo" "$agentes/$t"
    recusa "trava $t como $tipo" a 'trava inválida'
    novo_estado; por "$tipo" "$sessoes/a/$t"
    recusa "ponto de montagem $t como $tipo" a 'trava inválida'
  done
done
for tipo in link 'link sem destino' 'ligação física' pasta FIFO; do
  novo_estado; por "$tipo" "$estado/local.lock"
  antes_lock="$(stat -c '%F %i' "$estado/local.lock" 2>/dev/null)"
  recusa "local.lock como $tipo" a "trava inválida (local\.lock) em $estado"
  conferir "local.lock como $tipo: não foi apagado nem consertado" igual "$(stat -c '%F %i' "$estado/local.lock" 2>/dev/null)" "$antes_lock"
done
for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
  for tipo in link 'link sem destino' 'ligação física' pasta FIFO; do
    novo_estado; por "$tipo" "$sessoes/a/$h"
    antes_h="$(stat -c '%F %i' "$sessoes/a/$h" 2>/dev/null)"
    recusa "sessoes/a/$h como $tipo" a "histórico inválido ($h) em $sessoes/a"
    conferir "sessoes/a/$h como $tipo: não foi apagado nem consertado" igual "$(stat -c '%F %i' "$sessoes/a/$h" 2>/dev/null)" "$antes_h"
  done
done
novo_estado
isolar a -- echo RODOU >"$tmp/saida" 2>&1 <"$agentes/antiga.json"; rc=$?
conferir_recusa "entrada padrão em agentes/" "$rc" 'descritor padrão'
for h in validar.jsonl eventos-agentes.jsonl delegacoes.jsonl; do
  isolar a -- echo RODOU >"$tmp/saida" 2>&1 <"$estado/$h"; rc=$?
  conferir_recusa "entrada padrão em $h (sessão a)" "$rc" 'descritor padrão'
  isolar - -- echo RODOU >"$tmp/saida" 2>&1 <"$estado/$h"; rc=$?
  conferir_recusa "entrada padrão em $h (sem sessão)" "$rc" 'descritor padrão'
done
isolar - -- echo RODOU >"$tmp/saida" 2>&1 <"$sessoes/b/b.json"; rc=$?
conferir_recusa "entrada padrão em sessoes/" "$rc" 'descritor padrão'
isolar - -- echo RODOU >"$tmp/saida" 2>&1 <"$agentes/antiga.json"; rc=$?
conferir_recusa "sem sessão, entrada padrão em agentes/" "$rc" 'descritor padrão'
isolar antiga -- echo RODOU >"$tmp/saida" 2>&1 <"$encerradas/a.20261225-100000-1/a.json"; rc=$?
conferir_recusa "entrada padrão em encerradas/" "$rc" 'descritor padrão'
abriu() { rm -f "${tmp:?}/wt/abriu"; "$@"; [[ -e "$tmp/wt/abriu" ]]; }
conferir "a prova seguinte abre com descritores comuns" abriu isolar - -- touch abriu
nao abriu isolar - -- touch abriu >/dev/null 2>&1 <"$estado"; rc=$?
conferir "entrada padrão aberta numa pasta: não abre" igual "$rc" 0
nao abriu isolar - -- touch abriu >/dev/null 2>&1 1<"$estado"; rc=$?
conferir "saída padrão aberta numa pasta: não abre" igual "$rc" 0
nao abriu isolar - -- touch abriu >/dev/null 2<"$estado"; rc=$?
conferir "saída de erro aberta numa pasta: não abre" igual "$rc" 0

echo "== ciclo completo, com tmux próprio"
# O autor falso executa o que aparecer em ordem/, dentro do isolamento; o
# revisor falso aprova. O tmux troca o servidor jangada por um deste teste.
ciclo="$tmp/ciclo"
mkdir -p "$ciclo/bin" "$ciclo/tmux" "$ciclo/ordens" "$tmp/projetos"
tmux_real="$(PATH="${PATH#"$tmp/bin:"}" command -v tmux || true)"
cat >"$ciclo/bin/tmux" <<FIM
#!/usr/bin/env bash
[[ "\${1:-} \${2:-}" != "-L jangada" ]] || shift 2
[[ " \$* " != *" attach "* ]] || exit 0
exec env -u TMUX TMUX_TMPDIR="$ciclo/tmux" "$tmux_real" -L teste-$$ "\$@"
FIM
cat >"$ciclo/bin/codex" <<'FIM'
#!/usr/bin/env bash
[[ "$1" != --help ]] || { echo --no-daemon; exit; }
[[ " $* " != *" app-server "* ]] || exec python3 "$JANGADA_CORE_PATH/testes/falso-codex-hooks.py" "$@"
printf '%s\n' "$@" >"$CICLO/$JANGADA_SESSAO.args"
for ((i = 0; i < 1200; i++)); do
  if [[ -f "$CICLO/$JANGADA_SESSAO.sh" ]]; then
    bash "$CICLO/$JANGADA_SESSAO.sh" >"$CICLO/$JANGADA_SESSAO.saida" 2>&1
    echo "$?" >"$CICLO/$JANGADA_SESSAO.novo"; rm "$CICLO/$JANGADA_SESSAO.sh"
    mv "$CICLO/$JANGADA_SESSAO.novo" "$CICLO/$JANGADA_SESSAO.rc"
  fi
  sleep 0.1
done
FIM
cat >"$ciclo/bin/claude" <<'FIM'
#!/bin/sh
cat >/dev/null
printf 'STATUS: APROVADO\nnada a apontar\n'
FIM
chmod +x "$ciclo/bin/"*
tmux_do_teste() { "$ciclo/bin/tmux" "$@"; }
if [[ -z "$tmux_real" ]]; then
  pular "ciclo completo: sem tmux"
else
trap 'tmux_do_teste kill-server >/dev/null 2>&1; wait; chmod -R u+rwx "${tmp:?}" 2>/dev/null; rm -rf "${tmp:?}"' EXIT
printf 'JANGADA_PROJETOS=%s\n' "$tmp/projetos" >"$XDG_CONFIG_HOME/jangada/jangada.conf"
git init -q -b main "$tmp/projetos/proj"
git -C "$tmp/projetos/proj" commit -q --allow-empty -m inicio
proj="$tmp/projetos/proj"
fora() { # COMANDO...: um comando do Core, de fora, com o tmux do teste
  (cd "$proj" && timeout 120 env PATH="$ciclo/bin:$PATH" CICLO="$ciclo/ordens" \
    JANGADA_ISOLAR_ESCRITA="$ciclo/ordens" JANGADA_ISOLAR_AMBIENTE_MANTER=CICLO JANGADA_AGENTE_ESCOLHER=0 \
    JANGADA_VALIDAR_SEM_GITLEAKS=1 XDG_RUNTIME_DIR="$ciclo/run" "$nucleo_teste/bin/$1" "${@:2}") <<<"${RESPOSTA:-}" >"$tmp/saida" 2>&1
}
mkdir -m 700 "$ciclo/run"
# O Codex pergunta pela confiança na pasta; aqui a configuração já a dá.
mkdir -p "$HOME/.codex"
for nome in a b nova velha solto; do
  printf '[projects."%s"]\ntrust_level = "trusted"\n' "$HOME/.local/share/jangada-worktrees/proj/$nome"
done >>"$HOME/.codex/config.toml"
abrir() { fora jangada-agente --projeto "$proj" --agente codex --revisor claude --nome "$1" --prompt "pedido de $1"; }
na_sessao() { # NOME SCRIPT: roda no isolamento da sessão já aberta e espera
  local base="$ciclo/ordens/proj--$1" i
  rm -f "$base.rc"; printf '%s\n' "$2" >"$base.tmp"; mv "$base.tmp" "$base.sh"
  for ((i = 0; i < 600; i++)); do [[ -e "$base.rc" ]] && return "$(cat "$base.rc")"; sleep 0.1; done
  return 124
}
saida_de() { cat "$ciclo/ordens/proj--$1.saida"; }
encerrada_de() { find "$encerradas" -mindepth 1 -maxdepth 1 -name "proj--$1.*" 2>/dev/null; }
etapa() { # DESCRIÇÃO CODIGO [SAÍDA]
  conferir "$1" test "$2" = 0
  [[ "$2" = 0 ]] || tail -n 15 "${3:-$tmp/saida}"
}
so_a_dela='cd "$XDG_STATE_HOME/jangada" && [ -f "agentes/$JANGADA_SESSAO.json" ] && [ -z "$(ls -A sessoes encerradas | grep -v ":$" | grep .)" ] \
  && ! ls -A agentes | grep "proj--" | grep -v "$JANGADA_SESSAO"'
trabalho='set -e
printf "%s" "{\"cwd\": \"$PWD\"}" | "$JANGADA_CORE_PATH/bin/jangada-hook-codex" concluido
echo "texto de $JANGADA_SESSAO" >doc.txt; git add doc.txt; git -c user.name=t -c user.email=t@t commit -qm "feat: entrega de $JANGADA_SESSAO"
JANGADA_LOCAL_IGNORAR_VRAM=1 JANGADA_LOCAL_VRAM_MIN=0 JANGADA_DELEGAR_PALAVRAS=3 "$JANGADA_CORE_PATH/bin/jangada-delegar" leitor leia --destino local --arquivos doc.txt
"$JANGADA_CORE_PATH/bin/jangada-validar"'
percorrer() { # NOME PASTA: hook, delegação, validação e integração, com os registros em PASTA
  local s="proj--$1" rc=0
  na_sessao "$1" "$trabalho" || rc=$?
  etapa "$1: hook, delegação e validação de dentro" "$rc" "$ciclo/ordens/$s.saida"
  conferir "$1: o hook gravou na pasta dela" jq -e '.estado == "concluido"' "$2/$s.json"
  conferir "$1: o relatório da delegação está ali" bash -c 'ls "$1"/delegacao-*-leitor-*.md' _ "$2"
  fora jangada-agentes --lista-json
  conferir "$1: a lista de fora mostra o estado da sessão" \
    jq -e --arg s "$s" '.sessoes[] | select(.nome == $s) | .estado == "concluido"' "$tmp/saida"
  conferir "$1: o parecer fica em revisoes/, fora do alcance dela" grep -q APROVADO "$estado/revisoes/validacao-$s-r1.md"
  rc=0; RESPOSTA=s fora jangada-agente-fim --integrar "$s" || rc=$?
  etapa "$1: integra" "$rc"
  conferir "$1: a entrega está na base" bash -c 'git -C "$1" log --format=%s main | grep -qx "feat: entrega de $2"' _ "$proj" "$s"
  rc=0; fora jangada-agente-fim "$s" || rc=$?
  etapa "$1: encerra, com o isolamento dela ainda saindo" "$rc"
  conferir "$1: o tmux dela terminou" nao tmux_do_teste has-session -t "=$s"
}
novo_estado; rm -rf "${agentes:?}" "${sessoes:?}" "${encerradas:?}"
rc=0; abrir a || rc=$?; etapa "a: abre" "$rc"
rc=0; abrir b || rc=$?; etapa "b: abre" "$rc"
conferir "as duas nascem em sessoes/" igual "$(ls "$sessoes" | paste -sd' ')" "proj--a proj--b"
for s in a b; do
  rc=0; na_sessao "$s" "$so_a_dela" || rc=$?
  etapa "$s só vê a própria pasta" "$rc" "$ciclo/ordens/proj--$s.saida"
done
percorrer a "$sessoes/proj--a"
conferir "a: a pasta foi inteira para encerradas/" bash -c '[ -f "$1/proj--a.json" ] && ls "$1"/delegacao-*-leitor-*.md && [ ! -e "$2" ]' _ "$(encerrada_de a)" "$sessoes/proj--a"
rc=0; na_sessao b "$so_a_dela" || rc=$?
etapa "b, aberta desde antes, não vê a encerrada" "$rc" "$ciclo/ordens/proj--b.saida"
rc=0; abrir a || rc=$?; etapa "a: reabre com o mesmo nome" "$rc"
rc=0; na_sessao a "$so_a_dela"' && ! ls agentes/delegacao-* 2>/dev/null' || rc=$?
etapa "a: a nova começa sem os registros da anterior" "$rc" "$ciclo/ordens/proj--a.saida"
fora jangada-agente-fim proj--a >/dev/null
conferir "a: as duas encerradas ficam separadas" igual "$(encerrada_de a | wc -l)" 2
# Encerrada de dentro do ambiente dela, por processo separado.
rc=0; JANGADA_SESSAO=proj--b fora jangada-agente-fim proj--b || rc=$?
etapa "b: encerramento em processo separado" "$rc"
for ((i = 0; i < 200; i++)); do grep -qs '^sessão encerrada' "$(encerrada_de b)/fim-proj--b.log" && break; sleep 0.1; done
conferir "b: o log chega ao fim dentro de encerradas/" grep -q '^sessão encerrada' "$(encerrada_de b)/fim-proj--b.log"

# Com o isolamento desligado na configuração, o Codex ainda abre e restaura pelo
# jangada-isolar, e o --protocolo, dado pelo caminho de dentro, existe ali.
echo "== Codex com JANGADA_AGENTE_ISOLAR=0"
conf="$XDG_CONFIG_HOME/jangada/jangada.conf"
cp "$conf" "$tmp/conf"; echo 'JANGADA_AGENTE_ISOLAR=0' >>"$conf"
protocolo_de_dentro() { # DESCRIÇÃO PASTA_DE_FORA
  local comando dentro="$agentes/protocolo-proj--solto.md" rc=0 i
  comando="$(tmux_do_teste list-panes -t =proj--solto: -F '#{pane_start_command}')"
  conferir "$1: o comando do tmux passa pelo jangada-isolar com --protocolo" \
    bash -c '[[ "$1" == *"/bin/jangada-isolar "*" -- "*"/bin/jangada-codex "*"--protocolo $2"* ]]' _ "$comando" "$dentro"
  na_sessao solto "[ \"\$JANGADA_ISOLADO\" = 1 ] && [ -r '$dentro' ] && cksum <'$dentro'" || rc=$?
  etapa "$1: isolado, o arquivo existe e se lê" "$rc" "$ciclo/ordens/proj--solto.saida"
  conferir "$1: é o protocolo gravado por fora" igual "$(saida_de solto)" "$(cksum <"$2/protocolo-proj--solto.md")"
  conferir "$1: o Codex recebeu o texto dele" grep -q '^developer_instructions=.*jangada-validar' "$ciclo/ordens/proj--solto.args"
}
reabrir_solto() { # DESCRIÇÃO: restaura com o tmux morto
  local rc=0
  tmux_do_teste kill-session -t =proj--solto; rm -f "$ciclo/ordens/proj--solto.args"
  fora jangada-agentes --restaurar proj--solto || rc=$?
  etapa "$1: restaura" "$rc"
}
rc=0; abrir solto || rc=$?; etapa "abertura: abre" "$rc"
conferir "abertura: avisa que a opção foi ignorada" grep -q 'isolamento obrigatório' "$tmp/saida"
protocolo_de_dentro abertura "$sessoes/proj--solto"
reabrir_solto restauração
protocolo_de_dentro restauração "$sessoes/proj--solto"
tmux_do_teste kill-session -t =proj--solto
python3 -I -B "$nucleo_teste/nucleo/pasta_sessao.py" --montada "$sessoes/proj--solto" 15
mv "$sessoes/proj--solto/"* "$agentes/"; rm -rf "${sessoes:?}/proj--solto"
rc=0; fora jangada-agentes --restaurar proj--solto || rc=$?
etapa "restauração da antiga: restaura" "$rc"
protocolo_de_dentro "restauração da antiga" "$agentes"
rc=0; fora jangada-agente-fim proj--solto || rc=$?; etapa "encerra a do teste" "$rc"
cp "$tmp/conf" "$conf"

if git -C "$repo" cat-file -e "$base_antiga:bin/jangada-isolar" 2>/dev/null; then
  # A sessão antiga é aberta pela versão que gravava em agentes/; os arquivos do
  # Core são trocados com ela aberta, como faz o jangada-update.
  versao() { # COMMIT ou "": põe no Core do teste aquela versão, ou a desta árvore
    if [[ -n "$1" ]]; then git -C "$repo" archive "$1" agentes bin delegacao nucleo orquestracao provedores testes validacao | tar -x -C "$nucleo_teste"
    else cp -R --remove-destination agentes bin delegacao nucleo orquestracao provedores testes validacao "$nucleo_teste/"; fi
    sed -i '/^def isolado():$/a\    return False' "$nucleo_teste/orquestracao/confianca.py"
  }
  versao "$base_antiga"
  rc=0; abrir velha || rc=$?; etapa "velha: a versão anterior a abre" "$rc"
  versao ""
  conferir "velha: aberta em agentes/" test -f "$agentes/proj--velha.json"
  rc=0; abrir nova || rc=$?; etapa "nova: abre ao lado da antiga" "$rc"
  rc=0; na_sessao nova "$so_a_dela" || rc=$?
  etapa "nova não vê a antiga" "$rc" "$ciclo/ordens/proj--nova.saida"
  rc=0; na_sessao velha 'ls "$XDG_STATE_HOME/jangada"/agentes "$XDG_STATE_HOME/jangada"/sessoes | grep proj--nova && exit 1; exit 0' || rc=$?
  etapa "a antiga não vê a nova" "$rc" "$ciclo/ordens/proj--velha.saida"
  rc=0; abrir velha || rc=$?
  conferir "velha: chamar de novo só anexa" bash -c '[ "$1" = 0 ] && grep -q "já existe" "$2" && [ ! -e "$3" ]' _ "$rc" "$tmp/saida" "$sessoes/proj--velha"
  tmux_do_teste kill-session -t =proj--velha
  rc=0; fora jangada-agentes --restaurar proj--velha || rc=$?; etapa "velha: restaura" "$rc"
  conferir "velha: segue em agentes/" bash -c '[ -f "$1" ] && [ ! -e "$2" ]' _ "$agentes/proj--velha.json" "$sessoes/proj--velha"
  percorrer velha "$agentes"
  conferir "velha: o encerramento apaga o registro, como antes" bash -c '[ ! -e "$1" ] && [ -z "$2" ]' _ "$agentes/proj--velha.json" "$(encerrada_de velha)"
  rc=0; abrir velha || rc=$?; etapa "velha: reabre com o mesmo nome" "$rc"
  conferir "velha: reaberta, nasce em sessoes/" test -f "$sessoes/proj--velha/proj--velha.json"
else
  pular "ciclo da sessão antiga: commit $base_antiga ausente deste clone"
fi
fi

echo
if ((falhas)); then echo "$falhas falha(s)"; exit 1; fi
echo "tudo certo"
