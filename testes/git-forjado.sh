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
  find "$t" "$tmp/casa" -printf '%p %y %m %s %T@ %l\n' 2>/dev/null | sort
  find "$t" "$tmp/casa" -type f -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum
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
# Uso: link_recusado DESCRICAO PASTA LINK ALVO. Põe o link no lugar do que houver
# em LINK, exige a recusa por ele e o remove. A mensagem tem de citar o caminho
# exato: a busca cobre o .git inteiro, e outro link também causaria a recusa.
link_recusado() {
  mkdir -p "$(dirname "$3")"
  rm -rf "${3:?}"
  ln -s "$4" "$3"
  recusado "$1" "$2" "recusado: $3 é link para $4. Se"
  rm "$3"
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
  link_recusado "$d" "$p" "$p/.git" "$destino"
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
  link_recusado "$nome como link para fora" "$p" "$p/.git/$nome" "$t/fora/$nome"
done
conferir "config.worktree: o link quebrado não criou arquivo fora" test ! -e "$t/fora/config.worktree"
for nome in hooks logs refs worktrees modules objects; do
  repo_novo
  mkdir -p "$p/.git/$nome"; mv "$p/.git/$nome" "$t/fora/$nome"
  link_recusado "$nome como link para fora" "$p" "$p/.git/$nome" "$t/fora/$nome"
done
repo_novo
link_recusado "hooks como link quebrado" "$p" "$p/.git/hooks" "$t/fora/ausente"
# O agente de um worktree grava em refs/heads/agente e no HEAD: o link levaria
# a montagem gravável às refs inteiras.
repo_novo
git -C "$p" worktree add -q -b agente/w "$t/projetos/w-ref"
echo "ref: refs/heads/agente/x/heads/main" >"$p/.git/worktrees/w-ref/HEAD"
link_recusado "link na pasta do ramo de um worktree" "$t/projetos/w-ref" "$p/.git/refs/heads/agente/x" ../..

# O git branch do jangada-agente roda fora do isolamento e seguiria o link.
for nome in logs/refs/heads/agente/x refs/heads/agente packed-refs index; do
  repo_novo
  link_recusado "$nome como link para fora" "$p" "$p/.git/$nome" "$t/fora/alvo"
done

# No gitdir, o git de fora (o rebase e o fetch do jangada-agente-fim, um commit
# do usuário) regrava estes arquivos seguindo o link. Num worktree o gitdir é
# separado do .git comum; num clone é o próprio .git. Nome com / no fim é
# pasta: o link vai no lugar dela e, depois, num arquivo dentro dela.
link_no_gitdir() { # descrição, pasta aberta, gitdir, nome, alvo
  link_recusado "$1: $4 como link para fora" "$2" "$3/$4" "$5"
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
    link_no_gitdir worktree "$w" "$g" "${nome}HEAD" "$t/fora/gravado"
  else
    link_no_gitdir worktree "$w" "$g" "$nome" "$t/fora/gravado"
  fi
done
for nome in FETCH_HEAD MERGE_MSG rebase-merge/done sequencer/todo; do
  repo_novo
  link_no_gitdir clone "$p" "$p/.git" "$nome" "$t/fora/gravado"
done

# Regra única: nenhum link, em nome nem nível algum. O alvo tem conteúdo, para
# aparecer o que o git de fora gravaria ou apagaria.
mkdir "$t/fora/cheia"; echo vitima >"$t/fora/cheia/dado"
while read -r nome alvo; do
  repo_novo
  link_no_gitdir .git "$p" "$p/.git" "$nome" "$t/fora/$alvo"
done <<EOF2
objects/ab cheia
objects/pack cheia
objects/info/commit-graph gravado
objects/pack/multi-pack-index gravado
worktrees/x cheia
rr-cache/0123456789012345678901234567890123456789 cheia
nome-que-nenhuma-lista-cita gravado
um/dois/tres/quatro cheia
EOF2
repo_novo; rm "$p/.git/HEAD"; ln -s refs/heads/main "$p/.git/HEAD"
conferir "HEAD como link simbólico: o git o lê" git -C "$p" rev-parse -q --verify HEAD
link_recusado "HEAD como link simbólico" "$p" "$p/.git/HEAD" refs/heads/main
if ((EUID)); then
  repo_novo; mkdir -m 000 "$p/.git/fechada"
  recusado "pasta sem leitura no .git" "$p" "não foi possível ler $p/.git por inteiro"
  chmod 700 "$p/.git/fechada"
fi

# O git branch e o worktree prune do jangada-agente rodam fora: um gravaria no
# alvo, o outro apagaria o conteúdo dele.
for nome in refs/heads/agente worktrees/x; do
  repo_novo; mkdir -p "$(dirname "$p/.git/$nome")"; ln -s "$t/fora/cheia" "$p/.git/$nome"
  antes="$(retrato)"
  "$repo_jangada/bin/jangada-agente" --agente claude --projeto "$p" --nome x </dev/null >"$tmp/saida" 2>&1; rc=$?
  conferir "jangada-agente com $nome como link: recusa ($rc)" \
    bash -c '[ "$1" = 1 ] && grep -qF "recusado: $2 é link para $3. Se" "$4"' _ "$rc" "$p/.git/$nome" "$t/fora/cheia" "$tmp/saida"
  conferir "jangada-agente com $nome como link: destino intacto" test "$(retrato)" = "$antes"
  rm "$p/.git/$nome"
done

echo "== link em modules e nas pastas hooks"
com_submodulo() { # nome do submódulo
  repo_novo
  git -C "$p" submodule add -q --name "$1" "$t/lib" sm 2>/dev/null
  g="$p/.git/modules/$1"
}
com_submodulo sm; mv "$g" "$t/fora/sm"
link_recusado "modules/sm como link para fora" "$p" "$g" "$t/fora/sm"
com_submodulo sm
link_no_gitdir modules "$p" "$g" objects/pack "$t/fora/cheia"
for nome in logs/refs/heads/hooks/x refs/hooks/x hooks/pasta; do
  com_submodulo sm
  alvo="$t/fora/gravado"; [[ "$nome" != hooks/pasta ]] || alvo="$t/fora/cheia"
  link_no_gitdir modules "$p" "$g" "$nome" "$alvo"
done
# Submódulo e worktree chamados hooks: a pasta é um gitdir, não a de scripts.
com_submodulo libs/hooks
link_no_gitdir "submódulo libs/hooks" "$p" "$g" FETCH_HEAD "$t/fora/gravado"
repo_novo; git -C "$p" worktree add -q -b agente/hooks "$t/projetos/hooks"
link_no_gitdir "worktree hooks" "$t/projetos/hooks" "$p/.git/worktrees/hooks" FETCH_HEAD "$t/fora/gravado"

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
# Link para script é livre nas pastas hooks da raiz, dos submódulos e dos worktrees.
mkdir -p "$l/repo/.git/hooks" "$l/super/.git/modules/sm/hooks" "$l/repo/.git/worktrees/wt/hooks"
for g in "$l/repo/.git" "$l/super/.git/modules/sm" "$l/repo/.git/worktrees/wt"; do
  ln -s "$t/fora/gravado" "$g/hooks/post-merge"
done
while IFS='|' read -r d pasta; do
  conferir "link para script em hooks, $d: aceito" aceita "$pasta" "$pasta"
done <<EOF2
repositório|$l/repo
repositório com submódulo|$l/super
submódulo|$l/super/sm
worktree|$l/wt
EOF2

# Repositório com LFS e rebase parado num conflito, na raiz e num worktree.
mkdir -p "$l/repo/.git/lfs/objects/ab/cd" "$l/repo/.git/lfs/tmp"
echo dado >"$l/repo/.git/lfs/objects/ab/cd/abcd"
divergir() { # pasta
  git init -q -b main "$1"
  echo a >"$1/f"; git -C "$1" add f; git -C "$1" commit -q -m a
  git -C "$1" checkout -q -b agente/r; echo b >"$1/f"; git -C "$1" commit -q -a -m b
  git -C "$1" checkout -q main; echo c >"$1/f"; git -C "$1" commit -q -a -m c
}
divergir "$l/rebase"; git -C "$l/rebase" worktree add -q "$l/rebase-wt" agente/r
git -C "$l/rebase" checkout -q -b agente/raiz agente/r
for pasta in rebase rebase-wt; do
  git -C "$l/$pasta" rebase main >/dev/null 2>&1
  conferir "$pasta: rebase em andamento" test -d "$(git -C "$l/$pasta" rev-parse --absolute-git-dir)/rebase-merge"
  conferir "$pasta: aceito" aceita "$l/$pasta" "$l/$pasta"
done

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
    # Os objetos do clone estão no /tmp, que o isolamento não mostra: o dono os
    # declara (testes/git-alternates.sh cobre as recusas).
    if [[ "$pasta" == clone ]]; then export JANGADA_ISOLAR_CASA_LER="$l/repo/.git/objects"; else unset JANGADA_ISOLAR_CASA_LER; fi
    isolar "$l/$pasta" -- git -c user.name=t -c user.email=t@t commit -q --allow-empty -m "de dentro"
    conferir "$pasta: abre e aceita commit" test "$(git -C "$l/$pasta" log -1 --format=%s 2>/dev/null)" = "de dentro"
  done
  for pasta in rebase rebase-wt; do
    isolar "$l/$pasta" -- sh -c 'echo resolvido >f && git add f && GIT_EDITOR=true git -c user.name=t -c user.email=t@t rebase --continue'
    conferir "$pasta: abre e conclui o rebase" test "$(git -C "$l/$pasta" show HEAD:f) $(git -C "$l/$pasta" log --format=%s | paste -sd' ')" = "resolvido b c a"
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
