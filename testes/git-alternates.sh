#!/usr/bin/env bash
# Testa de onde vêm os objetos que o isolamento mostra. O alternates do clone
# entra somente leitura, mas o agente renomeia objects/ ou objects/info e põe
# outro no lugar: na reabertura, o jangada-isolar monta só a pasta calculada
# pela raiz da cópia protegida, e recusa o alternates que não é o da criação. A
# mesma recusa vale na restauração, no jangada-validar, no jangada-agente e no
# jangada-agente-fim, que leem o clone fora do isolamento. No repositório
# direto nada é montado a partir do alternates, e cada uso legítimo dele abre.
#
# A primeira parte roda em qualquer lugar. A segunda troca as pastas de dentro
# do bwrap de verdade e é pulada numa sessão isolada; com
# JANGADA_TESTES_EXIGIR_ISOLAMENTO=1, pular vira falha.
#
# Uso: testes/git-alternates.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
repo_jangada="$PWD"
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
# shellcheck source=testes/isolamento.sh
source testes/isolamento.sh
conferir() { # descrição, comando; em falha, mostra o começo de $tmp/saida
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d: $(head -c 300 "$tmp/saida" 2>/dev/null)"; fi
}

for v in $(compgen -v JANGADA_); do
  case "$v" in JANGADA_TESTES_*) ;; *) unset "$v" ;; esac
done
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR CODEX_HOME CLAUDE_CONFIG_DIR XDG_CACHE_HOME HYPRLAND_INSTANCE_SIGNATURE
real=1
if sem_autoridade || ! bwrap --ro-bind / / --dev /dev --proc /proc true 2>/dev/null; then real=0; fi
# Fora do /tmp quando há bwrap: no isolamento ele é uma pasta vazia, e o que
# fica em $tmp fora da casa faz o papel do outro disco.
if ((real)); then tmp="$(mktemp -d -p /var/tmp jangada-git-alternates.XXXXXX)"; else tmp="$(mktemp -d)"; fi
tmp="$(realpath "$tmp")"
no_tmp="$(mktemp -d /tmp/jangada-git-alternates.XXXXXX)"
trap 'chmod -R u+w "$tmp" "$no_tmp" 2>/dev/null; rm -rf "$tmp" "$no_tmp"' EXIT
casa="$tmp/casa"
mkdir -p "$casa/projetos" "$tmp/bin" "$tmp/config/jangada"
export HOME="$casa" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$casa/.local/state"
export JANGADA_CORE_PATH="$repo_jangada" JANGADA_VALIDAR_SEM_GITLEAKS=1 FALSO_DIR="$tmp"
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[user]\n\tname = t\n\temail = t@t\n' >"$GIT_CONFIG_GLOBAL"
wts="$casa/.local/share/jangada-worktrees"
printf 'JANGADA_PROJETOS=%s\nJANGADA_WORKTREES=%s\n' "$casa/projetos" "$wts" >"$tmp/config/jangada/jangada.conf"
estado="$XDG_STATE_HOME/jangada"
mkdir -p "$estado/agentes" "$estado/revisoes"
# O kill-session roda o que estiver em $FALSO_DIR/ao-matar: o agente que troca
# o alternates depois da primeira conferência.
cat >"$tmp/bin/tmux" <<'TMUX'
#!/bin/sh
case " $* " in
  *" has-session "*) exit 1 ;;
  *" new-session "*) echo aberta >>"$FALSO_DIR/tmux-aberto" ;;
  *" kill-session "*) [ ! -e "$FALSO_DIR/ao-matar" ] || sh "$FALSO_DIR/ao-matar" ;;
esac
exit 0
TMUX
for c in claude agy codex notify-send pkill; do printf '#!/bin/sh\necho %s >>"$FALSO_DIR/chamados"\nexit 0\n' "$c" >"$tmp/bin/$c"; done
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"

repositorio() { # pasta
  git init -q -b main "$1"
  echo "conteúdo de ${1##*/}" >"$1/dado.txt"
  git -C "$1" add dado.txt
  git -C "$1" commit -q -m inicio
}
proj="$casa/projetos/proj"; alheio="$casa/projetos/alheio"
repositorio "$proj"; repositorio "$alheio"
objetos="$proj/.git/objects"
do_alheio="$(git -C "$alheio" rev-parse HEAD:dado.txt)"
mkdir "$casa/pessoal"; echo "documento pessoal" >"$casa/pessoal/doc.txt"

# Clone, cópia protegida e registro como o jangada-agente deixa.
sessao() { # nome [raiz]
  local raiz="${2:-$proj}" w s ponta
  s="$(basename "$raiz")--$1"; w="$wts/$(basename "$raiz")/$1"; ponta="$(git -C "$raiz" rev-parse main)"
  git -C "$raiz" branch "agente/$1" main
  bash -c 'source "$1/bin/jangada-config"; jangada_clone_criar "$2" "$3" "$4" "$5" main "$5"' \
    _ "$repo_jangada" "$raiz" "$w" "agente/$1" "$ponta" || falha "clone $1 não foi criado"
  jq -n --arg s "$s" --arg r "$raiz" --arg w "$w" --arg n "agente/$1" --arg i "$ponta" \
    '{sessao: $s, raiz: $r, worktree: $w, ramo: $n, base: "main", agente: "claude", inicio: $i, desde: "2026-12-26T10:00:00-03:00"}' \
    >"$estado/revisoes/$s.json"
  jq '. + {dir: .worktree, estado: "encerrado"}' "$estado/revisoes/$s.json" >"$estado/agentes/$s.json"
}
# Clone novo, com cópia e registro próprios, nas variáveis que os casos usam. Na
# versão sem a correção um caso pode apagar o clone dele, e só o dele.
clone_novo() { # nome
  sessao "$1"
  s="proj--$1"; c="$wts/proj/$1"; alt="$c/.git/objects/info/alternates"; copia="$estado/revisoes/$s.json"
}
export alt objetos alheio c casa
clone_novo a

# O FIFO prende o git da versão sem a correção: ali o prazo é curto.
prazo=30
isolar() { # pasta, argumentos do isolar
  (cd "$1" && timeout "$prazo" "$repo_jangada/bin/jangada-isolar" "${@:2}") >"$tmp/saida" 2>&1
}
fim() { timeout "$prazo" "$repo_jangada/bin/jangada-agente-fim" "$@" <<<"${resposta:-}" >"$tmp/saida" 2>&1; }
refazer() { rm -rf "$c/.git/objects/info"; mkdir "$c/.git/objects/info"; printf '%s\n' "$objetos" >"$alt"; }
# O isolar recusa com 1 e cita o texto, nas duas formas de chamar.
isolar_recusa() { # descrição, texto
  local d="$1" texto="$2" rc rm
  isolar "$c" -- true; rc=$?
  cp "$tmp/saida" "$tmp/recusa"
  isolar "$c" --mostrar -- true; rm=$?
  conferir "$d: o isolamento recusa ($rc $rm)" \
    bash -c '[ "$1$2" = 11 ] && grep -qF "$3" "$4"' _ "$rc" "$rm" "$texto" "$tmp/recusa"
}

echo "== criação"
conferir "o clone recebe a pasta de objetos da raiz" test "$(cat "$alt")" = "$objetos"

echo "== alternates que a criação não gravou"
# Um caso por linha: descrição e comando que troca o arquivo de $alt.
while IFS='|' read -r d comando; do
  refazer
  bash -c "$comando"
  [[ "$d" != FIFO ]] || prazo=5
  isolar_recusa "$d" "$alt"
  prazo=30
done <<'CASOS'
pasta alheia|echo "$alheio/.git/objects" >"$alt"
linha a mais|echo "$alheio/.git/objects" >>"$alt"
caminho relativo|echo "../../../../../../../../projetos/proj/.git/objects" >"$alt"
aspas|printf '"%s"\n' "$objetos" >"$alt"
comentário|printf '# x\n%s\n' "$objetos" >"$alt"
sem a quebra de linha|printf '%s' "$objetos" >"$alt"
FIFO|rm "$alt"; mkfifo "$alt"
duas ligações|ln "$alt" "$c/outra"
ausente|rm "$alt"
pasta|rm "$alt"; mkdir "$alt"
CASOS
rm -f "$c/outra"
while IFS='|' read -r d comando; do
  refazer
  bash -c "$comando"
  isolar_recusa "$d" "é link para"
  conferir "$d: recusa também sem a busca de links do isolamento" \
    bash -c 'source "$1/bin/jangada-config"; ! jangada_clone_alternates "$2" "$3" && [ -n "$JANGADA_GIT_MOTIVO" ]' _ "$repo_jangada" "$c" "$proj"
  rm -rf "$c/.git/objects/info"
done <<'CASOS'
arquivo que é link|mv "$alt" "$c/fora"; ln -s "$c/fora" "$alt"
pasta info que é link|mv "$c/.git/objects/info" "$c/info"; ln -s "$c/info" "$c/.git/objects/info"
CASOS
rm -rf "$c/fora" "$c/info"

echo "== cópia protegida"
refazer
cp "$copia" "$tmp/copia"
while IFS='|' read -r d comando texto; do
  cp "$tmp/copia" "$copia"
  copia="$copia" tmp="$tmp" bash -c "$comando"
  isolar_recusa "$d" "$texto"
  rm -f "$copia"
done <<'CASOS'
ilegível|echo lixo >"$copia"|está ilegível
link|ln -sf "$tmp/copia" "$copia"|é link
de outra sessão|jq '.sessao = "proj--b"' "$tmp/copia" >"$copia"|é de outra sessão
de outro worktree|jq '.worktree += "b"' "$tmp/copia" >"$copia"|é de outra pasta
sem raiz|jq 'del(.raiz)' "$tmp/copia" >"$copia"|está ilegível
ausente|rm "$copia"|não tem cópia protegida
CASOS
export JANGADA_ISOLAR_RAIZ="$alheio"
isolar_recusa "sem cópia, raiz dita por fora que não é a do clone" "$alt"
cp "$tmp/copia" "$copia"
isolar_recusa "raiz dita por fora diferente da cópia" "não de $alheio"
unset JANGADA_ISOLAR_RAIZ
# O jangada.raiz do clone não decide: só a cópia protegida.
git config --file "$c/.git/config" jangada.raiz "$alheio"
echo "$alheio/.git/objects" >"$alt"
isolar_recusa "jangada.raiz e alternates trocados juntos" "$alt"
git config --file "$c/.git/config" jangada.raiz "$proj"
refazer

echo "== git forjado abaixo do clone"
mkdir "$c/sub"; git init -q -b main "$c/sub"
git config --file "$c/sub/.git/config" jangada.raiz "$proj"
conferir "subpasta do clone não passa por clone de sessão" \
  bash -c 'source "$1/bin/jangada-config"; jangada_clone_da_raiz "$2" "$3" && ! jangada_clone_da_raiz "$2" "$3/sub"' _ "$repo_jangada" "$proj" "$c"
rm -rf "$c/sub"

echo "== comandos de fora"
cabeca="$(git -C "$c" rev-parse HEAD)"
rm -f "$tmp/tmux-aberto" "$tmp/chamados"
rm "$alt"; mkfifo "$alt"; prazo=5
# O jangada-agente só reaproveita o clone de uma sessão já sem registro.
sem_registro() { mv "$estado/agentes/proj--a.json" "$tmp/registro"; "$@"; local rc=$?; mv "$tmp/registro" "$estado/agentes/proj--a.json"; return "$rc"; }
reaproveitar() { timeout "$prazo" "$repo_jangada/bin/jangada-agente" --agente claude --projeto "$proj" --nome a </dev/null >"$tmp/saida" 2>&1; }
for comando in "jangada-validar --base main $c" "jangada-agente-fim proj--a" "jangada-agentes --restaurar proj--a"; do
  # shellcheck disable=SC2086
  timeout "$prazo" "$repo_jangada"/bin/$comando </dev/null >"$tmp/saida" 2>&1; rc=$?
  conferir "FIFO: ${comando%% *} recusa sem travar ($rc)" bash -c '[ "$1" != 0 ] && [ "$1" != 124 ] && grep -qF "não é arquivo regular" "$2"' _ "$rc" "$tmp/saida"
done
sem_registro reaproveitar; rc=$?
conferir "FIFO: jangada-agente recusa sem travar ($rc)" bash -c '[ "$1" = 1 ] && grep -qF "não é arquivo regular" "$2"' _ "$rc" "$tmp/saida"
rm "$alt"; echo "$alheio/.git/objects" >"$alt"; prazo=30
timeout 30 "$repo_jangada/bin/jangada-agentes" --restaurar proj--a </dev/null >"$tmp/saida" 2>&1; rc=$?
conferir "restauração recusa ($rc)" bash -c '[ "$1" != 0 ] && grep -qF "$2" "$3" && grep -q "nada foi executado" "$3"' _ "$rc" "$alt" "$tmp/saida"
sem_registro reaproveitar; rc=$?
conferir "clone reaproveitado recusa ($rc)" bash -c '[ "$1" != 0 ] && grep -qF "jangada-agente: $2" "$3"' _ "$rc" "$alt" "$tmp/saida"
conferir "nenhuma sessão aberta" test ! -e "$tmp/tmux-aberto"
timeout 30 "$repo_jangada/bin/jangada-validar" --base main "$c" </dev/null >"$tmp/saida" 2>&1; rc=$?
conferir "jangada-validar chamado por fora recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -qF "jangada-validar: $2" "$3"' _ "$rc" "$alt" "$tmp/saida"
JANGADA_SESSAO=proj--a timeout 30 "$repo_jangada/bin/jangada-validar" --atendido "$cabeca" </dev/null >"$tmp/saida" 2>&1; rc=$?
conferir "jangada-validar do atendente recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -qF "jangada-validar: $2" "$3"' _ "$rc" "$alt" "$tmp/saida"
conferir "nenhum revisor chamado" bash -c '! grep -qxE "claude|agy|codex" "$1"' _ "$tmp/chamados"
for opcao in --integrar ""; do
  clone_novo "fim${opcao#--}"
  echo "$alheio/.git/objects" >"$alt"
  # shellcheck disable=SC2086
  resposta=s fim $opcao "$s"; rc=$?
  conferir "jangada-agente-fim ${opcao:-sem opção} recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -qF "$2" "$3"' _ "$rc" "$alt" "$tmp/saida"
  conferir "jangada-agente-fim ${opcao:-sem opção}: clone e cópia mantidos" test -d "$c/.git" -a -e "$copia"
done
# O agente troca o arquivo depois da primeira conferência: vale a segunda, feita
# com a sessão já parada.
clone_novo morto
printf 'echo "%s" >"%s"\n' "$alheio/.git/objects" "$alt" >"$tmp/ao-matar"
fim "$s"; rc=$?
rm "$tmp/ao-matar"
conferir "troca antes do kill-session: encerramento bloqueado ($rc)" bash -c '[ "$1" = 1 ] && grep -q "encerramento bloqueado: a sessão parou" "$2"' _ "$rc" "$tmp/saida"
conferir "troca antes do kill-session: clone e cópia mantidos" test -d "$c/.git" -a -e "$copia"

echo "== raiz que já empresta objetos"
emprestada="$casa/projetos/emprestada"
git clone -q --shared "$proj" "$emprestada"
ramo_ini="$(git -C "$emprestada" rev-parse HEAD)"
echo avanço >"$emprestada/novo.txt"; git -C "$emprestada" add novo.txt; git -C "$emprestada" commit -q -m avanço
ponta="$(git -C "$emprestada" rev-parse HEAD)"
# Um caso por linha: nome, início do ramo, base e ponta da base.
while IFS='|' read -r nome inicio base ponta_base; do
  w="$wts/emprestada/$nome"
  bash -c 'source "$1/bin/jangada-config"; jangada_clone_criar "${@:2}"' \
    _ "$repo_jangada" "$emprestada" "$w" "agente/$nome" "$inicio" "$base" "$ponta_base" >"$tmp/saida" 2>&1; rc=$?
  conferir "$nome: clone criado ($rc)" test "$rc" -eq 0
  conferir "$nome: no ramo, no commit do início e sem alteração" \
    test "$(git -C "$w" symbolic-ref HEAD) $(git -C "$w" rev-parse HEAD) $(git -C "$w" status --porcelain)" = "refs/heads/agente/$nome $inicio "
  conferir "$nome: a base está na ponta dela" test "$(git -C "$w" rev-parse --verify -q refs/heads/main)" = "$ponta_base"
  conferir "$nome: nenhuma ref temporária fica" test -d "$w/.git" -a -z "$(git -C "$w" for-each-ref refs/jangada)"
  conferir "$nome: alternates vazio, com os objetos no clone" \
    bash -c 'test -f "$1/.git/objects/info/alternates" && ! test -s "$1/.git/objects/info/alternates" && git -C "$1" fsck --no-dangling' _ "$w"
done <<CASOS
sem-base|$ramo_ini||
com-base|$ramo_ini|main|$ponta
mesma-ponta|$ponta|main|$ponta
CASOS

if ((!real)); then
  if sem_autoridade; then
    pulado_no_isolamento "git-alternates: trocas de dentro do bwrap e usos legítimos exigem o controlador de fora"
  elif [[ "${JANGADA_TESTES_EXIGIR_ISOLAMENTO:-}" == 1 ]]; then
    falha "git-alternates: bwrap não cria namespace aqui (o isolamento real é exigido)"
  else
    echo "pulado git-alternates: bwrap não cria namespace aqui"
  fi
  ((falhas == 0)) || { echo "$falhas falha(s)"; exit 1; }
  echo "tudo certo na parte que roda aqui"
  exit 0
fi

export JANGADA_MARCA_ISOLADO="/tmp/.jangada-isolado-git-alternates.$$"
abre() { # descrição, pasta, texto que tem de sair do comando, comando...
  local d="$1" pasta="$2" texto="$3" rc; shift 3
  isolar "$pasta" --provedor nenhum -- "$@"; rc=$?
  conferir "$d ($rc)" bash -c '[ "$1" = 0 ] && grep -qF -- "$2" "$3"' _ "$rc" "$texto" "$tmp/saida"
}
# A reabertura não mostra o que o texto traz. Só há dois desfechos que valem: o
# comando rodou lá dentro, ou a abertura foi recusada com a mensagem dada (vazia,
# a recusa não vale). Pasta ausente, prazo vencido ou outro erro é falha.
nao_mostra() { # descrição, pasta, texto, mensagem da recusa, comando...
  local d="$1" pasta="$2" texto="$3" recusa="$4" rc=ausente; shift 4
  : >"$tmp/saida"
  if [[ -d "$pasta/.git" ]]; then
    # shellcheck disable=SC2016 # avaliado pelo sh de dentro do isolamento
    isolar "$pasta" --provedor nenhum -- sh -c 'echo abriu; "$@"' _ "$@"; rc=$?
  fi
  # shellcheck disable=SC2016
  conferir "$d ($rc)" bash -c '! grep -qF -- "$1" "$2" || exit 1
    grep -qx abriu "$2" || { [ "$4" = 1 ] && [ -n "$3" ] && grep -qF -- "$3" "$2" && grep -qF "Nada foi aberto" "$2"; }' \
    _ "$texto" "$tmp/saida" "$recusa" "$rc"
}
do_proj="$(git -C "$proj" rev-parse HEAD:dado.txt)"

echo "== o que se troca de dentro do bwrap"
clone_novo honesto
abre "clone honesto lê os objetos da raiz" "$c" "conteúdo de proj" git cat-file -p "$do_proj"
nao_mostra "clone honesto abre e não lê o repositório alheio" "$c" "conteúdo de alheio" "" git cat-file -p "$do_alheio"
nao_mostra "clone honesto abre e não lê a pasta pessoal" "$c" "documento pessoal" "" cat "$casa/pessoal/doc.txt"
clone_novo montagens
isolar "$c" --provedor nenhum -- bash -c '
  for n in config hooks commondir worktrees modules; do
    mv -T ".git/$n" ".git/$n.x" 2>/dev/null && echo "trocou $n"
    [ -e ".git/$n" ] || echo "falta $n"
  done
  mv -T .git .git.x 2>/dev/null && echo "trocou .git"
  git config jangada.raiz /x 2>/dev/null && echo "mudou jangada.raiz"
  echo x 2>/dev/null >.git/objects/info/alternates && echo "gravou o alternates"
  echo conferido'
conferir ".git e o que há direto nele são pontos de montagem e não saem do lugar" \
  bash -c 'grep -qx conferido "$1" && ! grep -qE "^(trocou|falta|mudou|gravou) " "$1"' _ "$tmp/saida"

# Um clone por caso: nome, pasta trocada e o que o alternates novo cita.
while IFS='|' read -r nome nivel alvo; do
  clone_novo "$nome"
  if [[ "$alvo" == link ]]; then caso="$nivel trocada, link para a pasta pessoal"; linha="$c/objects"
  else caso="$nivel trocada, repositório alheio"; linha="$alheio/.git/objects"; fi
  # shellcheck disable=SC2016 # avaliado pelo bash de dentro do isolamento
  isolar "$c" --provedor nenhum -- bash -c '
    mv -T ".git/$1" ".git/$1.x" && cp -R ".git/$1.x" ".git/$1" || exit 1
    [ "$2" != link ] || ln -s "$3" objects || exit 1
    rm -f .git/objects/info/alternates && echo "$4" >.git/objects/info/alternates' _ "$nivel" "$alvo" "$casa/pessoal" "$linha"; rc=$?
  conferir "$caso: a troca de dentro acontece ($rc)" test "$rc" = 0 -a "$(cat "$alt" 2>/dev/null)" = "$linha"
  if [[ "$alvo" == link ]]; then
    nao_mostra "$caso: reaberto, não lê" "$c" "documento pessoal" "$alt" cat "$casa/pessoal/doc.txt"
  else
    nao_mostra "$caso: reaberto, não lê" "$c" "conteúdo de alheio" "$alt" git cat-file -p "$do_alheio"
  fi
  isolar_recusa "$caso" "$alt"
done <<'CASOS'
info-alheio|objects/info|alheio
info-link|objects/info|link
objects-alheio|objects|alheio
objects-link|objects|link
CASOS

echo "== sessões honestas"
clone_novo refeito
echo "$alheio/.git/objects" >"$alt"; refazer
abre "clone refeito reabre e aceita commit" "$c" "de dentro" \
  sh -c 'git commit -q --allow-empty -m "de dentro" && git log -1 --format=%s'
clone_novo sem-copia
mv "$copia" "$tmp/copia"
JANGADA_ISOLAR_RAIZ="$proj" isolar "$c" --provedor nenhum -- git cat-file -p "$do_proj"; rc=$?
conferir "abertura sem cópia, com a raiz dita por fora ($rc)" grep -qF "conteúdo de proj" "$tmp/saida"
mv "$tmp/copia" "$copia"
sessao e "$emprestada"
conferir "raiz com alternates próprio: o do clone é vazio" test -f "$wts/emprestada/e/.git/objects/info/alternates" -a ! -s "$wts/emprestada/e/.git/objects/info/alternates"
abre "raiz com alternates próprio: o clone abre com os objetos copiados" "$wts/emprestada/e" "conteúdo de proj" git cat-file -p "$do_proj"
git -C "$proj" worktree add -q -b agente/velha "$wts/proj/velha" main
abre "sessão antiga em worktree abre e aceita commit" "$wts/proj/velha" "de dentro" \
  sh -c 'git commit -q --allow-empty -m "de dentro" && git log -1 --format=%s'

echo "== repositório direto: usos legítimos"
direto() { # pasta, alvo do alternates: repositório que empresta de lá
  git clone -q --shared "$proj" "$1"
  mkdir -p "$2"; cp -R "$objetos/." "$2/"
  echo "$2" >"$1/.git/objects/info/alternates"
}
direto "$casa/projetos/disco" "$tmp/disco/objects"
abre "outro disco, fora da casa: abre sem declarar" "$casa/projetos/disco" "conteúdo de proj" git cat-file -p "$do_proj"
direto "$casa/projetos/na-casa" "$casa/guarda/objects"
JANGADA_ISOLAR_CASA_LER="$casa/guarda" abre "alvo na casa, declarado: abre" "$casa/projetos/na-casa" "conteúdo de proj" git cat-file -p "$do_proj"
ln -s guarda "$casa/atalho"
echo "$casa/atalho/objects" >"$casa/projetos/na-casa/.git/objects/info/alternates"
JANGADA_ISOLAR_CASA_LER="$casa/guarda/objects" isolar "$casa/projetos/na-casa" --provedor nenhum -- true; rc=$?
conferir "alvo por link que não aparece: recusa e pede o caminho real ($rc)" \
  bash -c '[ "$1" = 1 ] && grep -qF "chega a $2 por um link" "$3"' _ "$rc" "$casa/guarda/objects" "$tmp/saida"
echo "$casa/guarda/objects" >"$casa/projetos/na-casa/.git/objects/info/alternates"
ln -s disco "$tmp/atalho"
echo "$tmp/atalho/objects" >"$casa/projetos/disco/.git/objects/info/alternates"
abre "outro disco, por link fora da casa: abre sem declarar" "$casa/projetos/disco" "conteúdo de proj" git cat-file -p "$do_proj"
direto "$casa/projetos/no-tmp" "$no_tmp/objects"
JANGADA_ISOLAR_CASA_LER="$no_tmp/objects" abre "alvo no /tmp, declarado: abre" "$casa/projetos/no-tmp" "conteúdo de proj" git cat-file -p "$do_proj"
JANGADA_ISOLAR_CASA=inteira JANGADA_ISOLAR_CASA_LER="$no_tmp/objects" \
  abre "alvo no /tmp, declarado, com a casa inteira: abre" "$casa/projetos/no-tmp" "conteúdo de proj" git cat-file -p "$do_proj"

echo "== repositório direto: o que não foi declarado"
isolar "$casa/projetos/na-casa" --provedor nenhum -- true; rc=$?
conferir "alvo na casa sem declarar: recusa e diz o que declarar ($rc)" \
  bash -c '[ "$1" = 1 ] && grep -qF "JANGADA_ISOLAR_CASA_LER=$2 " "$3"' _ "$rc" "$casa/guarda/objects" "$tmp/saida"
JANGADA_ISOLAR_OCULTAR_EXTRA=guarda JANGADA_ISOLAR_CASA_LER="$casa/guarda" isolar "$casa/projetos/na-casa" --provedor nenhum -- true; rc=$?
conferir "alvo declarado mas oculto: recusa e explica ($rc)" bash -c '[ "$1" = 1 ] && grep -q "coberto por uma pasta" "$2"' _ "$rc" "$tmp/saida"
solto="$casa/projetos/solto-alheio"; repositorio "$solto"
isolar "$solto" --provedor nenhum -- sh -c 'echo "$1" >.git/objects/info/alternates' _ "$alheio/.git/objects"
conferir "direto: o agente cria o alternates" test "$(cat "$solto/.git/objects/info/alternates" 2>/dev/null)" = "$alheio/.git/objects"
nao_mostra "direto: reaberto, não lê o repositório alheio" "$solto" "conteúdo de alheio" "que o isolamento não mostra" git cat-file -p "$do_alheio"
solto="$casa/projetos/solto-link"; repositorio "$solto"
isolar "$solto" --provedor nenhum -- sh -c 'ln -s "$1" objects && echo "$PWD/objects" >.git/objects/info/alternates' _ "$casa/pessoal"
conferir "direto: o agente cria o link e o alternates" test "$(readlink "$solto/objects")" = "$casa/pessoal" -a -s "$solto/.git/objects/info/alternates"
nao_mostra "direto: reaberto, o link chamado objects não monta a pasta pessoal" "$solto" "documento pessoal" "que o isolamento não mostra" cat "$casa/pessoal/doc.txt"

if ((falhas)); then
  echo "$falhas falha(s)"
  exit 1
fi
echo "tudo certo"
