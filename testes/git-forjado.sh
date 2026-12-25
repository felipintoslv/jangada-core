#!/usr/bin/env bash
# Testa a conferência do dono do .git (jangada_git_da_pasta): um .git forjado,
# que é link ou que leva a outro repositório é recusado pelo jangada-isolar,
# pelo jangada-agente e pela restauração, sem criar nem alterar nada; os
# repositórios legítimos abrem no bwrap de verdade. As recusas valem também
# dentro do isolamento; as aberturas são puladas ali.
#
# Uso: testes/git-forjado.sh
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
conferir() {
  local d="$1"; shift
  if "$@"; then ok "$d"
  elif ! pulado_se_recusado "${tmp:-}" "$d"; then falha "$d"; fi
}

for v in $(compgen -v JANGADA_); do
  case "$v" in JANGADA_TESTES_*) ;; *) unset "$v" ;; esac
done
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR CODEX_HOME CLAUDE_CONFIG_DIR XDG_CACHE_HOME HYPRLAND_INSTANCE_SIGNATURE
tmp="$(mktemp -d)"
erros_dos_pulados "$tmp"
trap 'rm -rf "$tmp"' EXIT
t="$tmp/t"
mkdir -p "$t/projetos" "$tmp/casa" "$tmp/bin" "$tmp/config/jangada"
export HOME="$tmp/casa" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/casa/.local/state"
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1 JANGADA_CORE_PATH="$repo_jangada"
printf '[user]\n\tname = t\n\temail = t@t\n[protocol "file"]\n\tallow = always\n' >"$GIT_CONFIG_GLOBAL"
printf 'JANGADA_PROJETOS=%s\nJANGADA_WORKTREES=%s\n' "$t/projetos" "$t/wts" >"$tmp/config/jangada/jangada.conf"
estado="$XDG_STATE_HOME/jangada"
cat >"$tmp/bin/tmux" <<'TMUX'
#!/bin/sh
case " $* " in *" has-session "*) exit 1 ;; *" new-session "*) echo aberta >>"$TMUX_FALSO" ;; esac
TMUX
for c in claude agy notify-send pkill; do printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/$c"; done
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH" TMUX_FALSO="$tmp/tmux-aberto"

# Vítima, com um worktree e um submódulo próprios.
v="$t/vitima"
git init -q -b main "$t/lib"
git -C "$t/lib" commit -q --allow-empty -m inicio
git init -q -b main "$v"
git -C "$v" commit -q --allow-empty -m inicio
git -C "$v" submodule add -q "$t/lib" sm 2>/dev/null
git -C "$v" commit -q -m submodulo
git -C "$v" worktree add -q -b outro "$t/vitima-wt"
# Repositórios cujo core.worktree é outra pasta: a própria e um ancestral dos
# projetos.
git init -q -b main "$t/solto"
mkdir "$t/solto-arvore"
git -C "$t/solto" config core.worktree "$t/solto-arvore"
git init -q -b main "$t/ancestral"
git -C "$t/ancestral" config core.worktree "$t"

# Nome, tipo, tamanho, data e alvo de tudo, mais o conteúdo dos arquivos.
retrato() {
  find "$t" "$tmp/casa" -printf '%p %y %m %s %T@ %l\n' | sort
  find "$t" "$tmp/casa" -type f -print0 | sort -z | xargs -0 -r sha256sum
}
isolar() { # pasta, comando...
  (cd "$1" && executar "$tmp" "$repo_jangada/bin/jangada-isolar" "${@:2}") >"$tmp/saida" 2>&1
}
# Uso: recusado DESCRICAO PASTA DESTINO. O isolar recusa com 1, diz a pasta, o
# destino e o que fazer, e nada muda no disco; nem o --mostrar escapa.
recusado() {
  local d="$1" pasta="$2" destino="$3" antes rc rc_m
  antes="$(retrato)"
  isolar "$pasta" -- sh -c 'echo x >"$1/plantado"' _ "$v/.git"; rc=$?
  cp "$tmp/saida" "$tmp/recusa"
  isolar "$pasta" --mostrar -- true; rc_m=$?
  novo_comando "$tmp"
  if [[ "$rc $rc_m" == "1 1" ]] && grep -qF "o git de $pasta foi recusado" "$tmp/recusa" \
     && grep -qF "$destino" "$tmp/recusa" && grep -q 'apague-o.*docs/isolamento.md' "$tmp/recusa"; then
    ok "$d: recusado"
  else
    falha "$d: recusado ($rc $rc_m): $(head -c 400 "$tmp/recusa")"
  fi
  if [[ "$(retrato)" == "$antes" ]]; then ok "$d: nada criado nem alterado"; else falha "$d: nada criado nem alterado"; fi
}
n=0
pasta_nova() { n=$((n + 1)); p="$t/projetos/p$n"; mkdir "$p"; }
# Repositório próprio e aceito, para receber um link no .git.
repo_novo() { pasta_nova; git init -q -b main "$p"; git -C "$p" commit -q --allow-empty -m inicio; }

echo "== .git forjado"
while IFS='|' read -r d destino; do
  pasta_nova
  echo "gitdir: $destino" >"$p/.git"
  recusado "$d" "$p" "$destino"
done <<EOF2
arquivo para repositório comum|$v/.git
arquivo para worktree alheio|$v/.git/worktrees/vitima-wt
arquivo para submódulo alheio|$v/.git/modules/sm
arquivo para repositório com core.worktree próprio|$t/solto/.git
arquivo para repositório com core.worktree num ancestral|$t/ancestral/.git
EOF2
pasta_nova; mkdir "$p/sub"; echo "gitdir: $v/.git" >"$p/.git"
recusado "arquivo forjado visto da subpasta" "$p/sub" "$v/.git"
while IFS='|' read -r d destino; do
  pasta_nova
  ln -s "$destino" "$p/.git"
  recusado "$d" "$p" "$destino"
done <<EOF2
link para o .git de repositório|$v/.git
link para o .git de worktree alheio|$t/vitima-wt/.git
link quebrado|$t/nao-existe
EOF2
repo_novo; echo "$v/.git" >"$p/.git/commondir"
recusado "commondir para fora" "$p" "$v/.git"
pasta_nova; git init -q -b main "$p/falso"; echo "$v/.git" >"$p/falso/.git/commondir"; echo "gitdir: falso/.git" >"$p/.git"
recusado "arquivo para dentro da pasta, com commondir para fora" "$p" "$v/.git"
git init -q -b main "$t/projetos/pai"; mkdir -p "$t/projetos/pai/filho/.git"
recusado ".git vazio numa subpasta de outro repositório" "$t/projetos/pai/filho" "$t/projetos/pai/.git"

echo "== link dentro do .git aceito"
mkdir "$t/fora"; : >"$t/fora/arquivo"
for nome in commondir config config.worktree; do
  repo_novo
  [[ "$nome" != config ]] || cp "$p/.git/config" "$t/fora/config"
  [[ "$nome" != commondir ]] || echo . >"$t/fora/commondir"
  [[ "$nome" != config.worktree ]] || git -C "$p" config extensions.worktreeConfig true
  rm -f "$p/.git/$nome"; ln -s "$t/fora/$nome" "$p/.git/$nome"
  recusado "$nome como link para fora" "$p" "$t/fora/$nome"
done
conferir "config.worktree: o link quebrado não criou arquivo fora" test ! -e "$t/fora/config.worktree"
for nome in hooks logs refs worktrees modules objects; do
  repo_novo
  mkdir -p "$p/.git/$nome"; mv "$p/.git/$nome" "$t/fora/$nome"; ln -s "$t/fora/$nome" "$p/.git/$nome"
  recusado "$nome como link para fora" "$p" "$t/fora/$nome"
done
repo_novo; rm -rf "$p/.git/hooks"; ln -s "$t/fora/ausente" "$p/.git/hooks"
recusado "hooks como link quebrado" "$p" "$t/fora/ausente"
# O agente de um worktree grava em refs/heads/agente e no HEAD: o link levaria
# a montagem gravável às refs inteiras.
repo_novo
git -C "$p" worktree add -q -b agente/w "$t/projetos/w-ref"
ln -s ../.. "$p/.git/refs/heads/agente/x"
echo "ref: refs/heads/agente/x/heads/main" >"$p/.git/worktrees/w-ref/HEAD"
recusado "link na pasta do ramo de um worktree" "$t/projetos/w-ref" "$p/.git/refs/heads/agente/x"

# O git branch do jangada-agente roda fora do isolamento e seguiria o link.
for nome in logs/refs/heads/agente/x refs/heads/agente packed-refs index; do
  repo_novo
  rm -f "$p/.git/$nome"; mkdir -p "$(dirname "$p/.git/$nome")"
  ln -s "$t/fora/alvo" "$p/.git/$nome"
  recusado "$nome como link para fora" "$p" "$t/fora/alvo"
done
antes="$(retrato)"
"$repo_jangada/bin/jangada-agente" --agente claude --projeto "$p" --nome x </dev/null >"$tmp/saida" 2>&1; rc=$?
conferir "jangada-agente com link no .git: recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -q "é link para" "$2"' _ "$rc" "$tmp/saida"
conferir "jangada-agente com link no .git: nada muda" test "$(retrato)" = "$antes"


# No gitdir, o git de fora (o rebase e o fetch do jangada-agente-fim, um commit
# do usuário) regrava estes arquivos seguindo o link. Num worktree o gitdir é
# separado do .git comum; num clone é o próprio .git. Nome com / no fim é
# pasta: o link vai no lugar dela e, depois, num arquivo dentro dela.
link_no_gitdir() { # descrição, pasta aberta, gitdir, nome, alvo
  mkdir -p "$(dirname "$3/$4")"
  rm -rf "${3:?}/$4"
  ln -s "$5" "$3/$4"
  recusado "$1: $4 como link para fora" "$2" "$5"
}
echo vitima >"$t/fora/gravado"; mkdir "$t/fora/pasta"; echo vitima >"$t/fora/pasta/HEAD"
repo_novo; molde="$p"
for nome in index FETCH_HEAD COMMIT_EDITMSG MERGE_MSG MERGE_MODE MERGE_RR SQUASH_MSG info/sparse-checkout \
            logs/ refs/ rebase-merge/ rebase-apply/ sequencer/; do
  n=$((n + 1)); w="$t/projetos/w$n"
  git -C "$molde" worktree add -q -b "agente/w$n" "$w"
  g="$molde/.git/worktrees/w$n"
  if [[ "$nome" == */ ]]; then
    link_no_gitdir worktree "$w" "$g" "${nome%/}" "$t/fora/pasta"
    rm "$g/${nome%/}"
    link_no_gitdir worktree "$w" "$g" "${nome}HEAD" "$t/fora/gravado"
  else
    link_no_gitdir worktree "$w" "$g" "$nome" "$t/fora/gravado"
  fi
done
for nome in FETCH_HEAD MERGE_MSG rebase-merge/done sequencer/todo; do
  repo_novo
  link_no_gitdir clone "$p" "$p/.git" "$nome" "$t/fora/gravado"
done

echo "== --separate-git-dir"
git init -q -b main --separate-git-dir="$t/separado" "$t/projetos/sep"
recusado "--separate-git-dir" "$t/projetos/sep" "$t/separado"

echo "== jangada-agente"
pasta_nova; pf="$p"; echo "gitdir: $v/.git" >"$pf/.git"
for modo in "--nome tarefa" --direto; do
  antes="$(retrato)"
  # shellcheck disable=SC2086
  "$repo_jangada/bin/jangada-agente" --agente claude --projeto "$pf" $modo </dev/null >"$tmp/saida" 2>&1; rc=$?
  conferir "${modo%% *}: recusa com motivo ($rc)" bash -c '[ "$1" = 1 ] && grep -qF "jangada-agente: o git de $2 foi recusado" "$3"' _ "$rc" "$pf" "$tmp/saida"
  conferir "${modo%% *}: sem clone, ramo nem estado" test "$(retrato)" = "$antes"
  conferir "${modo%% *}: nenhuma sessão" test ! -e "$TMUX_FALSO"
done
repo_novo
mkdir -p "$t/wts/${p##*/}/velha"; echo "gitdir: $v/.git" >"$t/wts/${p##*/}/velha/.git"
executar "$tmp" "$repo_jangada/bin/jangada-agente" --agente claude --projeto "$p" --nome velha </dev/null >"$tmp/saida" 2>&1; rc=$?
conferir "pasta de sessão reaproveitada com .git forjado: recusa ($rc)" \
  bash -c '[ "$1" = 1 ] && grep -qF "o git de $2 foi recusado" "$3"' _ "$rc" "$t/wts/${p##*/}/velha" "$tmp/saida"
conferir "reaproveitada: sem ramo, estado nem sessão" \
  bash -c '[ -z "$(git -C "$1" branch --list "agente/*")" ] && [ ! -e "$2/agentes/${1##*/}--velha.json" ] && [ ! -e "$3" ]' _ "$p" "$estado" "$TMUX_FALSO"

echo "== restauração"
mkdir -p "$estado/agentes" "$t/outro"
echo "gitdir: $v/.git" >"$t/outro/.git"
antes="$(find "$v" -printf '%p %y %s %T@\n' | sort)"
for dir in "$pf" "$t/outro"; do
  jq -n --arg d "$dir" '{agente: "claude", dir: $d, estado: "encerrado"}' >"$estado/agentes/forjada.json"
  "$repo_jangada/bin/jangada-agentes" --restaurar forjada </dev/null >"$tmp/saida" 2>&1; rc=$?
  conferir "restauração de ${dir##*/}: recusa com motivo ($rc)" \
    bash -c '[ "$1" != 0 ] && grep -qF "o git de $2 foi recusado" "$3" && grep -q "nada foi executado" "$3"' _ "$rc" "$dir" "$tmp/saida"
  conferir "restauração de ${dir##*/}: nenhuma sessão" test ! -e "$TMUX_FALSO"
done
conferir "restauração: vítima intacta" test "$(find "$v" -printf '%p %y %s %T@\n' | sort)" = "$antes"

echo "== repositórios legítimos"
aceita() { bash -c 'source "$1/bin/jangada-config"; jangada_git_da_pasta "$2" && [ "$JANGADA_GIT_RAIZ" = "$3" ]' _ "$repo_jangada" "$1" "$2"; }
l="$t/legitimos"; mkdir -p "$l/sem-git" "$l/ilegivel"
echo lixo >"$l/ilegivel/.git"
git init -q -b main "$l/repo"
mkdir "$l/repo/sub"
git -C "$l/repo" commit -q --allow-empty -m inicio
git -C "$l/repo" worktree add -q -b agente/a "$l/wt"
git -C "$l/repo" worktree add -q -b agente/b "$l/wt-relativo"
echo "gitdir: ../repo/.git/worktrees/wt-relativo" >"$l/wt-relativo/.git"
echo "../../../../wt-relativo/.git" >"$l/repo/.git/worktrees/wt-relativo/gitdir"
git clone -q --shared "$l/repo" "$l/clone"
for s in super super-esparso; do
  git init -q -b main "$l/$s"
  git -C "$l/$s" submodule add -q "$t/lib" sm 2>/dev/null
done
git -C "$l/super-esparso/sm" sparse-checkout init 2>/dev/null
git clone -q --bare "$l/repo" "$l/nu/.bare"
echo "gitdir: ./.bare" >"$l/nu/.git"
git -C "$l/nu" worktree add -q -b agente/n "$l/nu/wt" main
git -C "$t/separado" config core.worktree "$t/projetos/sep"
while IFS='|' read -r d pasta raiz; do
  conferir "$d: aceito" aceita "$pasta" "$raiz"
done <<EOF2
repositório|$l/repo|$l/repo
subpasta|$l/repo/sub|$l/repo
clone com alternates|$l/clone|$l/clone
worktree|$l/wt|$l/wt
worktree com caminho relativo|$l/wt-relativo|$l/wt-relativo
submódulo|$l/super/sm|$l/super/sm
submódulo com sparse-checkout|$l/super-esparso/sm|$l/super-esparso/sm
repositório nu|$l/nu|$l/nu
worktree de repositório nu|$l/nu/wt|$l/nu/wt
sem git|$l/sem-git|
.git que o git não lê|$l/ilegivel|
--separate-git-dir com core.worktree gravado|$t/projetos/sep|$t/projetos/sep
EOF2
mkdir -p "$l/repo/ganchos"; rm -rf "$l/repo/.git/hooks"; ln -s ../ganchos "$l/repo/.git/hooks"
conferir "hooks como link para pasta do próprio repositório: aceito" aceita "$l/repo" "$l/repo"
rm "$l/repo/.git/hooks"

# Repositório nu aberto direto: o safe.bareRepository=explicit do
# jangada_git_seguro faz o git não o reconhecer, e ele abre como pasta sem git.
git init -q --bare -b main "$l/nu-direto"
git init -q --bare -b main "$l/repo/nu-interno"
for pasta in nu-direto repo/nu-interno; do
  conferir "$pasta: repositório nu aberto direto abre sem git" \
    bash -c 'source "$1/bin/jangada-config"; jangada_git_da_pasta "$2" && [ -z "$JANGADA_GIT_RAIZ$JANGADA_GIT_DIR$JANGADA_GIT_COMUM" ]' _ "$repo_jangada" "$l/$pasta"
  antes="$(find "$l" -printf '%p %y %s %T@\n' | sort)"
  isolar "$l/$pasta" --mostrar -- true
  # Da árvore do teste, só a própria pasta: --bind PASTA PASTA e --chdir PASTA.
  conferir "$pasta: só a pasta aberta é montada, nada do git nem de fora" \
    test "$(grep -F "$l" "$tmp/saida")" = "$(printf '%s\n' "$l/$pasta" "$l/$pasta" "$l/$pasta")"
  conferir "$pasta: nada criado" test "$(find "$l" -printf '%p %y %s %T@\n' | sort)" = "$antes"
done

if ! bwrap --ro-bind / / --dev /dev --proc /proc true 2>/dev/null; then
  if [[ "${JANGADA_TESTES_EXIGIR_ISOLAMENTO:-}" == 1 ]]; then
    falha "git-forjado: bwrap não cria namespace aqui (o isolamento real é exigido)"
  else
    echo "pulado git-forjado: bwrap não cria namespace aqui"
  fi
else
  export JANGADA_MARCA_ISOLADO="/tmp/.jangada-isolado-git-forjado.$$"
  for pasta in repo repo/sub clone wt wt-relativo super/sm super-esparso/sm nu/wt; do
    isolar "$l/$pasta" -- git -c user.name=t -c user.email=t@t commit -q --allow-empty -m "de dentro"
    conferir "$pasta: abre e aceita commit" test "$(git -C "$l/$pasta" log -1 --format=%s 2>/dev/null)" = "de dentro"
  done
  for pasta in nu sem-git ilegivel; do
    isolar "$l/$pasta" -- sh -c 'echo x >de-dentro'
    conferir "$pasta: abre e grava na pasta" test -e "$l/$pasta/de-dentro"
  done
fi

if ((falhas)); then
  echo "$falhas falha(s)"
  exit 1
fi
echo "tudo certo"
