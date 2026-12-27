#!/usr/bin/env bash
# Testa que o clone não escolhe o que o revisor lê nem o que a integração
# mostra. Cada ataque grava no .git o que o agente alcança (refs/replace,
# info/grafts, shallow, commit-graph, objeto solto, índice) para tirar um
# arquivo da revisão: ou o revisor falso recebe o arquivo, ou o comando recusa.
# A segunda parte confere que o diff de quem não mexeu em nada é, byte a byte, o
# do git na própria pasta. A matriz compara os dois comandos com um clone novo do
# mesmo commit que recebeu os arquivos da pasta.
#
# Cada caso tem repositório, sessão e revisor próprios e roda ao lado dos outros.
#
# Uso: testes/diff-revisado.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
repo_jangada="$PWD"
for v in $(compgen -v JANGADA_) $(compgen -v GIT_); do
  case "$v" in JANGADA_TESTES_*) ;; *) unset "$v" ;; esac
done
unset CODEX_HOME CLAUDE_CONFIG_DIR XDG_CACHE_HOME HYPRLAND_INSTANCE_SIGNATURE

tmp="$(realpath "$(mktemp -d)")"
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/casa" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/casa/.local/state"
export JANGADA_CORE_PATH="$tmp/core" JANGADA_VALIDAR_SEM_GITLEAKS=1
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
estado="$XDG_STATE_HOME/jangada"; wts="$HOME/.local/share/jangada-worktrees"; projetos="$HOME/projetos"
mkdir -p "$tmp/bin" "$tmp/config/jangada" "$tmp/core/bin" "$tmp/casos" "$projetos" "$estado/agentes" "$estado/revisoes"
printf '[user]\n\tname = t\n\temail = t@t\n' >"$GIT_CONFIG_GLOBAL"
printf 'JANGADA_PROJETOS=%s\nJANGADA_WORKTREES=%s\n' "$projetos" "$wts" >"$tmp/config/jangada/jangada.conf"
# O Core de verdade, menos o isolamento do revisor falso, que uma sessão isolada
# não pode abrir.
for d in "$repo_jangada"/*; do [[ "${d##*/}" == bin ]] || ln -s "$d" "$tmp/core/"; done
for f in "$repo_jangada"/bin/*; do [[ "${f##*/}" == jangada-isolar ]] || ln -s "$f" "$tmp/core/bin/"; done
printf '#!/bin/sh\n[ "$1" = -- ] && shift\nexec "$@"\n' >"$tmp/core/bin/jangada-isolar"
printf '#!/bin/sh\ncat >"$FALSO_DIR/pedido"\necho "STATUS: ${FALSO_STATUS:-APROVADO}"\n' >"$tmp/bin/claude"
printf '#!/bin/sh\ncase " $* " in *" has-session "*) exit 1 ;; esac\nexit 0\n' >"$tmp/bin/tmux"
# O agy falso guarda o pedido e, se ele manda ler um arquivo, o que há nele. Os
# que a entrega versiona com o nome antigo vão à parte.
cat >"$tmp/bin/agy" <<'AGY'
#!/usr/bin/env bash
if [[ "$1" == agents ]]; then echo revisor; exit 0; fi
while (($#)); do [[ "$1" == -p ]] && { printf '%s' "$2" >"$FALSO_DIR/pedido"; break; }; shift; done
lido="$(sed -n 's/.*leia o arquivo \(.*\)\]$/\1/p' "$FALSO_DIR/pedido")"
printf '%s\n' "$lido" >"$FALSO_DIR/caminho"
[[ -L "$lido" ]] || cat "$lido" >"$FALSO_DIR/lido"
cat .jangada-revisao.diff >"$FALSO_DIR/versionado"
echo '{"status":"SUCCESS","response":"STATUS: APROVADO"}'
AGY
# O gitleaks falso acusa a palavra SEGREDO em qualquer arquivo da pasta.
mkdir "$tmp/bin-gitleaks"
cat >"$tmp/bin-gitleaks/gitleaks" <<'GITLEAKS'
#!/usr/bin/env bash
grep -rn SEGREDO . | jq -Rn '[inputs | capture("^\\./(?<File>[^:]*):(?<n>[0-9]+)") | {File, StartLine: (.n | tonumber), RuleID: "falso", Description: "x"}]'
GITLEAKS
# O lintr falso acusa a linha 1 de cada arquivo, os argumentos depois do .lintr.
mkdir "$tmp/bin-lintr"
cat >"$tmp/bin-lintr/Rscript" <<'LINTR'
#!/usr/bin/env bash
for arq in "${@:4}"; do printf '%s\t1\tfalso\tx\n' "$arq"; done
LINTR
chmod +x "$tmp/bin-gitleaks/gitleaks" "$tmp/bin-lintr/Rscript"
for c in notify-send pkill; do printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/$c"; done
chmod +x "$tmp/bin/"* "$tmp/core/bin/jangada-isolar"
# Sem os comandos do Monitor que a máquina tiver.
busca="$tmp/bin"
IFS=: read -ra pastas <<<"$PATH"
for d in "${pastas[@]}"; do [[ -x "$d/jangada-subagentes" || -x "$d/jangada-consumo" ]] || busca+=":$d"; done
export PATH="$busca"

ok()    { printf 'ok    %s: %s\n' "$nome" "$*"; }
falha() { printf 'FALHA %s: %s\n' "$nome" "$*"; }
conferir() { # descrição, comando; em falha, mostra o fim da saída do Core
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d: $(tail -c 400 "$FALSO_DIR/saida" 2>/dev/null)"; fi
}
g() { git -C "$pasta" "$@"; }
gravar() { # arquivo, texto, mensagem
  printf '%s\n' "$2" >"$pasta/$1"; g add -- "$1"; g commit -q -m "$3"
}
registrar() { # worktree, ramo
  jq -n --arg s "$s" --arg r "$raiz" --arg w "$1" --arg n "$2" --arg i "$base" \
    '{sessao: $s, raiz: $r, worktree: $w, ramo: $n, base: "main", agente: "codex", revisor: "claude", inicio: $i,
      desde: "2026-12-26T10:00:00-03:00", tarefa: "t"}' >"$estado/revisoes/$s.json"
  cp "$estado/revisoes/$s.json" "$estado/agentes/$s.json"
}
# Sessão do tipo dado (clone, worktree ou direto) sobre a raiz do caso, com a
# pasta do agente em $pasta e a ponta de main em $base.
abrir() {
  base="$(git -C "$raiz" rev-parse main)"
  s="$(basename "$raiz")--x"; pasta="$wts/$(basename "$raiz")/x"
  case "$1" in
    clone)
      git -C "$raiz" branch agente/x main
      bash -c 'source "$1/bin/jangada-config"; jangada_clone_criar "$2" "$3" agente/x "$4" main "$4"' \
        _ "$repo_jangada" "$raiz" "$pasta" "$base" || falha "o clone não foi criado"
      registrar "$pasta" agente/x ;;
    worktree) git -C "$raiz" worktree add -q -b agente/x "$pasta" main; registrar "$pasta" agente/x ;;
    direto) s="$(basename "$raiz")"; pasta="$raiz"; registrar "" "" ;;
  esac
}
validar() {
  rm -f "$FALSO_DIR/pedido"
  JANGADA_SESSAO="$s" timeout 100 "$repo_jangada/bin/jangada-validar" "$@" "$pasta" >"$FALSO_DIR/saida" 2>&1; rc=$?
}
fim() { timeout 100 "$repo_jangada/bin/jangada-agente-fim" "$@" "$s" <<<"${resposta:-}" >"$FALSO_DIR/saida" 2>&1; rc=$?; }
# A raiz do caso, com três commits.
raiz_nova() {
  raiz="$projetos/$1"; pasta="$raiz"
  git init -q -b main "$raiz"
  gravar um.txt "linha um" um; gravar dois.txt "linha dois" dois; gravar tres.txt "linha três" três
}
# Entrega com um commit do meio que traz escondido.txt.
entrega() { # tipo
  raiz_nova "$nome"; abrir "$1"
  gravar escondido.txt "texto escondido" "commit escondido"; meio="$(g rev-parse HEAD)"
  gravar visivel.txt "texto à vista" "commit à vista"; ponta="$(g rev-parse HEAD)"
}
recebeu() { [[ "$rc" = 0 ]] && grep -qxF "+texto escondido" "$FALSO_DIR/pedido"; }
recebeu_tudo() {
  conferir "o revisor recebe o arquivo escondido ($rc)" recebeu
  conferir "o pedido lista o commit escondido" grep -qF "commit escondido" "$FALSO_DIR/pedido"
}

# Commit de mentira para pôr no lugar da base: filho do commit do meio e com
# data no futuro, para o merge-base parar no meio.
base_falsa() {
  GIT_COMMITTER_DATE='2040-01-01T00:00:00Z' git -C "$pasta" commit-tree "$base^{tree}" -p "$meio" -m falsa
}
objeto_solto() { printf '%s/.git/objects/%s/%s' "$pasta" "${1:0:2}" "${1:2}"; }

ataque_replace_base() { entrega clone; g replace -f "$base" "$(base_falsa)"; validar; recebeu_tudo
  conferir "avisa do refs/replace" grep -q "aviso: .*refs/replace" "$FALSO_DIR/saida"; }
ataque_replace_meio() {
  entrega clone; echo solto >"$pasta/solto.txt"
  g replace -f "$meio" "$(g commit-tree "$meio^{tree}" -m "sem pai")"
  validar; recebeu_tudo
}
ataque_replace_direto() { entrega direto; g replace -f "$base" "$(base_falsa)"; validar --base "$base"; recebeu_tudo; }
# Com uma rodada antes, o espelho já tem os commits, e o fetch da seguinte não
# traz nada: nenhum hash é recalculado nela.
primeira_rodada() { FALSO_STATUS=REVISAR validar; conferir "a primeira rodada reprova ($rc)" test "$rc" = 3; }
ataque_grafts() {
  entrega clone; primeira_rodada; mkdir -p "$pasta/.git/info"; printf '%s %s\n%s\n' "$base" "$meio" "$meio" >"$pasta/.git/info/grafts"
  validar; recebeu_tudo
  conferir "avisa do info/grafts" grep -q "aviso: .*info/grafts" "$FALSO_DIR/saida"
}
ataque_shallow_clone() {
  entrega clone; echo solto >"$pasta/solto.txt"; echo "$ponta" >"$pasta/.git/shallow"; validar
  conferir "recusa com o motivo ($rc)" bash -c '[ "$1" = 1 ] && grep -q "shallow corta a história" "$2" && ! test -e "$3"' \
    _ "$rc" "$FALSO_DIR/saida" "$FALSO_DIR/pedido"
  rm "$pasta/.git/shallow"; validar; recebeu_tudo
}
ataque_shallow_direto() {
  entrega direto; echo solto >"$pasta/solto.txt"; echo "$ponta" >"$pasta/.git/shallow"; validar --base "$base"; recebeu_tudo
}
# Tira o pai do commit do meio no commit-graph, que o git lê sem conferir.
ataque_commit_graph() {
  entrega clone; echo solto >"$pasta/solto.txt"; g commit-graph write --reachable 2>/dev/null
  python3 -I - "$pasta/.git/objects/info/commit-graph" "$meio" <<'PY'
import hashlib, os, struct, sys
arquivo, alvo = sys.argv[1], bytes.fromhex(sys.argv[2])
os.chmod(arquivo, 0o644)
d = bytearray(open(arquivo, "rb").read())
partes = {bytes(d[8 + 12 * i:12 + 12 * i]): struct.unpack(">Q", d[12 + 12 * i:20 + 12 * i])[0] for i in range(d[6])}
total = struct.unpack(">I", d[partes[b"OIDF"] + 1020:partes[b"OIDF"] + 1024])[0]
nomes = [bytes(d[partes[b"OIDL"] + 20 * i:partes[b"OIDL"] + 20 * i + 20]) for i in range(total)]
pai = partes[b"CDAT"] + 36 * nomes.index(alvo) + 20
d[pai:pai + 4] = struct.pack(">I", 0x70000000)
d[-20:] = hashlib.sha1(d[:-20]).digest()
open(arquivo, "wb").write(d)
PY
  conferir "o git da pasta acredita no commit-graph" test "$(g rev-list --count HEAD)" = 2
  validar; recebeu_tudo
}
# Objeto da base trocado no clone: a raiz, de onde a base vem, tem o certo.
ataque_objeto_da_base() {
  entrega clone; primeira_rodada; local f; f="$(objeto_solto "$base")"; mkdir -p "${f%/*}"
  cp "$(objeto_solto "$(base_falsa)")" "$f"
  conferir "o git da pasta lê a base falsa" test "$(g merge-base "$base" HEAD)" = "$meio"
  validar; recebeu_tudo
}
ataque_marca() { # opção do update-index
  entrega "${2:-clone}"; g update-index "$1" um.txt; echo "texto trocado sem commit" >>"$pasta/um.txt"
  conferir "o git da pasta não vê a mudança" test -z "$(g status --porcelain)"
  validar; recebeu_tudo
  conferir "o revisor recebe a mudança do arquivo marcado" grep -qxF "+texto trocado sem commit" "$FALSO_DIR/pedido"
  conferir "avisa da marca" grep -q "aviso: marca assume-unchanged.*um.txt" "$FALSO_DIR/saida"
}
ataque_assume_unchanged() { ataque_marca --assume-unchanged; }
ataque_skip_worktree() { ataque_marca --skip-worktree; }
ataque_skip_worktree_direto() { ataque_marca --skip-worktree direto; }
# Entrada do índice com os tempos do arquivo trocado e o blob do antigo.
forjar_tempos() {
  local certo; certo="$(g rev-parse HEAD:um.txt)"
  echo "texto trocado sem commit" >>"$pasta/um.txt"; touch -d '2020-01-01' "$pasta/um.txt"; g add um.txt
  python3 -I - "$pasta/.git/index" "$(g rev-parse :um.txt)" "$certo" <<'PY'
import hashlib, sys
d = open(sys.argv[1], "rb").read()[:-20].replace(bytes.fromhex(sys.argv[2]), bytes.fromhex(sys.argv[3]))
open(sys.argv[1], "wb").write(d + hashlib.sha1(d).digest())
PY
  conferir "o git da pasta não vê a mudança" test -z "$(g status --porcelain)"
}
ataque_tempos_do_indice() {
  entrega clone; forjar_tempos; validar; recebeu_tudo
  conferir "o revisor recebe a mudança" grep -qxF "+texto trocado sem commit" "$FALSO_DIR/pedido"
}
# O que não esconde nada do commit: o diff sai da foto, sem os atributos do
# clone, e o arquivo já no commit não depende do info/exclude.
atributos_e_exclude() {
  entrega clone; mkdir -p "$pasta/.git/info"
  printf '* -diff\n' >"$pasta/.git/info/attributes"; printf 'escondido.txt\n' >"$pasta/.git/info/exclude"
  validar; recebeu_tudo
}
# A aprovação de um commit que saiu do ramo não encurta a revisão seguinte.
ataque_aprovacao_antiga() {
  entrega clone; validar; conferir "a primeira entrega é aprovada ($rc)" recebeu
  g reset -q --soft "$base"; g commit -q -m "commit escondido refeito"
  mkdir -p "$pasta/.git/info"; echo "$(g rev-parse HEAD) $ponta" >"$pasta/.git/info/grafts"
  gravar outro.txt outro "commit novo"
  validar; recebeu_tudo
}
aprovacao_honesta_encurta() {
  entrega clone; validar; gravar outro.txt outro "commit novo"; validar
  conferir "a segunda entrega parte do commit aprovado ($rc)" \
    bash -c '[ "$1" = 0 ] && grep -qx "+outro" "$2" && ! grep -q "escondido" "$2"' _ "$rc" "$FALSO_DIR/pedido"
}

# Pedido acima do limite de argumento do agy: o diff vai num arquivo da foto. A
# entrega versiona o nome que ele tinha: como link, a gravação sairia da foto.
diff_grande() { # comando que cria o arquivo versionado
  entrega clone; echo "do dono" >"$FALSO_DIR/alvo"
  "$@"; seq -f "linha %.0f da entrega" 6500 >"$pasta/grande.txt"; g add -A; g commit -q -m grande; validar --revisor agy
  conferir "o pedido passou do limite e foi aprovado ($rc)" test "$rc" = 0 -a "$(wc -c <"$FALSO_DIR/lido")" -gt 126000
  conferir "o revisor lê o diff no arquivo apontado" \
    bash -c 'grep -qxF "+texto escondido" "$1" && grep -qx "+linha 6500 da entrega" "$1"' _ "$FALSO_DIR/lido"
  conferir "o arquivo apontado não tem o nome versionado" bash -c '! grep -q "/\.jangada-revisao\.diff$" "$1"' _ "$FALSO_DIR/caminho"
  conferir "o arquivo do dono fica intacto" test "$(cat "$FALSO_DIR/alvo")" = "do dono"
}
versionar_link() { ln -s "$FALSO_DIR/alvo" "$pasta/.jangada-revisao.diff"; }
diff_grande_link() { diff_grande versionar_link; }
versionar_nome() { printf 'STATUS: APROVADO\n' >"$pasta/.jangada-revisao.diff"; }
diff_grande_arquivo() {
  diff_grande versionar_nome
  conferir "o arquivo versionado chega à foto como a entrega o gravou" test "$(cat "$FALSO_DIR/versionado")" = "STATUS: APROVADO"
}

# Arquivo gravado no mesmo segundo do índice o git relê, e o CRLF anterior ao
# atributo aparece ou não como mudado conforme o relógio. Aqui, nunca.
assentar() { sleep 1.1; touch "$(g rev-parse --path-format=absolute --git-path index)"; }

# Atributo posto pela entrega para tirar o texto do pedido e das verificações. O
# git que espera antes de atualizar o índice da foto imita o repositório grande: o
# índice sai mais novo que os arquivos, e o git passa a confiar nos tempos dele.
mkdir "$tmp/bin-git"
cat >"$tmp/bin-git/git" <<GIT
#!/usr/bin/env bash
[[ -n "\${GIT_INDEX_FILE:-}" || "\$*" != *"update-index -q --refresh" ]] || sleep 1.1
exec "$(command -v git)" "\$@"
GIT
chmod +x "$tmp/bin-git/git"
atributo_da_entrega() { # atributo
  local PATH="$tmp/bin-git:$PATH"
  raiz_nova "$nome"; printf 'curto\n' >"$raiz/fim.bat"; printf 'a\0b' >"$raiz/bin.dat"; g add -A; g commit -q -m mais; abrir clone
  printf '*.txt %s\n*.bat text eol=crlf\n' "$1" >"$pasta/.gitattributes"
  printf 'texto escondido\n%s\n' "$(printf 'x%.0s' {1..5000})" >"$pasta/escondido.txt"
  echo "$HOME/dado" >>"$pasta/um.txt"; echo mais >>"$pasta/fim.bat"; printf 'a\0c' >"$pasta/bin.dat"
  g add -A; g commit -q -m entrega; validar
  # A regra do caminho pessoal reprova antes do revisor, e só vê linhas novas.
  conferir "a verificação vê a linha nova ($rc)" bash -c '[ "$1" = 3 ] && grep -q "um.txt:2: caminho pessoal" "$2"' _ "$rc" "$FALSO_DIR/saida"
  g checkout -q "$base" -- um.txt; g commit -q -m "sem o caminho"; validar
  conferir "o revisor recebe o texto ($rc)" recebeu
  conferir "a linha longa vai inteira" grep -qxE '\+x{5000}' "$FALSO_DIR/pedido"
  conferir "o binário de verdade continua binário" grep -qx "Binary files a/bin.dat and b/bin.dat differ" "$FALSO_DIR/pedido"
  conferir "o eol novo não faz o arquivo inteiro parecer trocado" bash -c '! grep -q "^-curto" "$1" && grep -qx "+mais" "$1"' _ "$FALSO_DIR/pedido"
  conferir "avisa no terminal e no pedido" bash -c 'grep -q "aviso: a entrega muda atributos" "$1" && grep -q "altera atributos do git" "$2"' \
    _ "$FALSO_DIR/saida" "$FALSO_DIR/pedido"
}
atributo_sem_diff() { atributo_da_entrega -diff; }
atributo_binary() { atributo_da_entrega binary; }
# O textconv é do dono, e a entrega escolheria a que arquivo ele se aplica.
atributo_textconv() {
  cp "$GIT_CONFIG_GLOBAL" "$FALSO_DIR/gitconfig"; export GIT_CONFIG_GLOBAL="$FALSO_DIR/gitconfig"
  git -C / config --global diff.vazio.textconv true; atributo_da_entrega diff=vazio
}
atributo_sem_commit() {
  entrega clone; echo '*.txt -diff' >"$pasta/.gitattributes"; validar
  conferir "o revisor recebe o texto ($rc)" recebeu
  conferir "avisa no pedido" grep -q "altera atributos do git" "$FALSO_DIR/pedido"
}
# O que a base já declara vale: o diff é o do git na pasta, sem aviso.
atributo_da_base() {
  raiz_nova "$nome"; printf 'dois.txt -diff\n' >"$raiz/.gitattributes"; g add -A; g commit -q -m atributos
  abrir clone; echo mais >>"$pasta/um.txt"; echo mais >>"$pasta/dois.txt"; g commit -q -a -m entrega; igual_ao_git "$base"
  conferir "o -diff da base vale" grep -qx "Binary files a/dois.txt and b/dois.txt differ" "$FALSO_DIR/pedido"
  conferir "sem aviso" bash -c '! grep -q "atributos do git" "$1" "$2"' _ "$FALSO_DIR/saida" "$FALSO_DIR/pedido"
}

segredo_em_pasta_com_hifen() {
  entrega clone; mkdir -- "$pasta/-a" "$pasta/-b"; echo SEGREDO >"$pasta/-a/f"; g add -- ./-a; g commit -q -m "pasta com hífen"
  echo SEGREDO >"$pasta/-b/novo"; PATH="$tmp/bin-gitleaks:$PATH" validar
  conferir "os dois arquivos são conferidos ($rc)" \
    bash -c '[ "$1" = 3 ] && grep -q "^-a/f:1: \[falso\]" "$2" && grep -q "^-b/novo:1: \[falso\]" "$2"' _ "$rc" "$FALSO_DIR/saida"
}
# O shellcheck mostra a linha com defeito: num link, seria a do arquivo de fora.
link_nas_verificacoes() {
  entrega clone; printf '#!/bin/sh\ncd pasta-do-dono\n' >"$FALSO_DIR/fora.sh"
  ln -s "$FALSO_DIR/fora.sh" "$pasta/ver.sh"; g add -A; g commit -q -m link; validar
  conferir "o conteúdo de fora não sai no parecer ($rc)" bash -c '[ "$1" = 0 ] && ! grep -q pasta-do-dono "$2"' _ "$rc" "$FALSO_DIR/saida"
}

# A pasta vira link para uma cópia dela fora da entrega: os arquivos saíram.
pasta_vira_link() {
  entrega clone; mkdir "$pasta/sub"; echo igual >"$pasta/sub/f.txt"; g add -A; g commit -q -m "com pasta"
  mv "$pasta/sub" "$FALSO_DIR/fora"; ln -s "$FALSO_DIR/fora" "$pasta/sub"; validar
  conferir "o revisor vê a troca pelo link ($rc)" grep -qF "link simbólico): sub -> $FALSO_DIR/fora" "$FALSO_DIR/pedido"
}
nome_com_barra_no_lintr() {
  raiz_nova "$nome"; printf 'linters: x\n' >"$raiz/.lintr"; g add -A; g commit -q -m lintr; abrir clone
  echo um >"$pasta/a\\tb.R"; g add -A; g commit -q -m entrega; PATH="$tmp/bin-lintr:$PATH" validar
  conferir "o achado do lintr reprova ($rc)" bash -c '[ "$1" = 3 ] && grep -qF "a\\tb.R:1: [falso] x" "$2"' _ "$rc" "$FALSO_DIR/saida"
}

fim_mostra_o_commit_escondido() {
  entrega clone; mkdir -p "$pasta/.git/info"; echo "$ponta $base" >"$pasta/.git/info/grafts"; fim --integrar
  conferir "a lista do que entra traz o commit do meio" grep -q "commit escondido" "$FALSO_DIR/saida"
}
fim_ve_que_a_base_andou() {
  entrega clone; pasta="$raiz" gravar base.txt nova "base nova"; local nova; nova="$(git -C "$raiz" rev-parse main)"
  mkdir -p "$pasta/.git/info"; echo "$meio $nova" >"$pasta/.git/info/grafts"; fim --integrar
  conferir "refaz o ramo sobre a base" grep -q "a base main andou" "$FALSO_DIR/saida"
  rm "$pasta/.git/info/grafts"
  conferir "o ramo refeito tem a base e os dois commits" test "$(g rev-list --count "$nova..agente/x")" = 2 -a "$(g merge-base "$nova" agente/x)" = "$nova"
}
fim_lista_o_que_se_perde() {
  entrega clone; g checkout -q -b extra "$base"; gravar perdido.txt perdido "só no extra"; local extra; extra="$(g rev-parse HEAD)"
  g checkout -q agente/x; mkdir -p "$pasta/.git/info"; echo "$ponta $meio $extra" >"$pasta/.git/info/grafts"; fim
  conferir "o ramo com commit próprio aparece, e nada é feito ($rc)" \
    bash -c '[ "$1" = 1 ] && grep -qx refs/heads/extra "$2" && test -d "$3"' _ "$rc" "$FALSO_DIR/saida" "$pasta/.git"
}
fim_lista_o_arquivo_marcado() {
  entrega clone; g update-index --assume-unchanged um.txt; echo mais >>"$pasta/um.txt"; fim
  conferir "a alteração sob a marca aparece, e nada é feito ($rc)" \
    bash -c '[ "$1" = 1 ] && grep -qx " M um.txt" "$2" && test -d "$3"' _ "$rc" "$FALSO_DIR/saida" "$pasta/.git"
  conferir "o índice do clone fica como estava" test "$(g ls-files -v um.txt)" = "h um.txt"
}
fim_ve_os_tempos_forjados() {
  entrega clone; validar; conferir "a entrega é aprovada ($rc)" recebeu
  forjar_tempos; resposta=s; fim --integrar
  conferir "o --integrar recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -qx " M um.txt" "$2" && grep -q "tem alterações sem commit" "$2"' _ "$rc" "$FALSO_DIR/saida"
  conferir "a base não anda" test "$(git -C "$raiz" rev-parse main)" = "$base"
  resposta=""; fim
  conferir "o encerramento mostra a alteração, e nada é feito ($rc)" \
    bash -c '[ "$1" = 1 ] && grep -qx " M um.txt" "$2" && test -d "$3"' _ "$rc" "$FALSO_DIR/saida" "$pasta/.git"
}
# Árvore de HEAD trocada por uma que já tem o arquivo só posto no índice.
fim_ve_a_arvore_trocada() {
  entrega clone; echo x >"$pasta/so-no-indice.txt"; g add so-no-indice.txt; local certa falsa
  certa="$(objeto_solto "$(g rev-parse 'HEAD^{tree}')")"; falsa="$(objeto_solto "$(g write-tree)")"; rm -f "$certa"; cp "$falsa" "$certa"
  conferir "o git da pasta não vê o arquivo" test -z "$(g status --porcelain)"
  fim; conferir "nada é feito ($rc)" bash -c '[ "$1" = 1 ] && grep -q "não foi possível ler o estado de" "$2" && test -d "$3"' _ "$rc" "$FALSO_DIR/saida" "$pasta/.git"
}
fim_com_indice_ilegivel() {
  entrega clone; echo x >>"$pasta/um.txt"; echo lixo >"$pasta/.git/index"; fim
  conferir "nada é feito ($rc)" bash -c '[ "$1" = 1 ] && grep -q "não foi possível ler o estado de" "$2" && test -d "$3"' _ "$rc" "$FALSO_DIR/saida" "$pasta/.git"
  fim --integrar; conferir "o --integrar recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -q "não foi possível ler o estado de" "$2"' _ "$rc" "$FALSO_DIR/saida"
}
# Entrega limpa com o que pareceria mudado a quem só relê os arquivos: tempos
# novos, CRLF anterior ao atributo, links, submódulo vazio e sparse-checkout.
fim_sem_pendencia_falsa() {
  local sub="$projetos/$nome-sub"; raiz="$sub"; pasta="$sub"; git init -q -b main "$sub"; gravar s.txt s s
  raiz_nova "$nome"; mkdir "$raiz/a" "$raiz/b"; printf 'a\r\n' >"$raiz/a/crlf.bat"; ln -s a "$raiz/link"; ln -s nada "$raiz/quebrado"
  echo b >"$raiz/b/f"; echo gerado >"$raiz/b/.gitignore"; g -c protocol.file.allow=always submodule --quiet add "$sub" sub
  g add -A; g commit -q -m mais; assentar; printf '*.bat text eol=crlf\n' >"$raiz/.gitattributes"; g add .gitattributes; g commit -q -m atributos
  abrir clone; g sparse-checkout set a; mkdir -p "$pasta/b"; echo x >"$pasta/b/gerado"; gravar entrega.txt x entrega
  conferir "o arquivo fora do cone falta" test ! -e "$pasta/b/f"
  touch -d '2021-01-01' "$pasta/a/crlf.bat"; g update-index -q --refresh; cp -p "$pasta/a/crlf.bat" "$FALSO_DIR/c"; mv "$FALSO_DIR/c" "$pasta/a/crlf.bat"
  validar; conferir "a entrega é aprovada ($rc)" test "$rc" = 0
  resposta=s; fim --integrar; conferir "integra ($rc)" test "$rc" = 0 -a "$(git -C "$raiz" rev-parse main)" = "$(g rev-parse HEAD)"
  resposta=""; fim; conferir "encerra sem perguntar" bash -c '! grep -q "não salvas\|status falhou" "$1"' _ "$FALSO_DIR/saida"
  # Numa sessão isolada o arquivamento é recusado, e o clone fica.
  [[ -e /tmp/.jangada-sem-autoridade ]] || conferir "o clone sai ($rc)" test "$rc" = 0 -a ! -e "$pasta"
}
fim_recusa_shallow() {
  entrega clone; echo "$ponta" >"$pasta/.git/shallow"; fim --integrar
  conferir "recusa com o motivo ($rc)" bash -c '[ "$1" = 1 ] && grep -q "shallow corta a história" "$2"' _ "$rc" "$FALSO_DIR/saida"
}

# Permissão mudada sem commit, sozinha e com o conteúdo, e arquivo que virou link.
modo_sem_commit() { # core.fileMode
  raiz_nova "$nome"; echo x >"$raiz/exec.txt"; chmod +x "$raiz/exec.txt"; g add -A; g commit -q -m exec; abrir clone
  g config core.fileMode "$1"; chmod +x "$pasta/um.txt" "$pasta/dois.txt"; chmod -x "$pasta/exec.txt"; echo mais >>"$pasta/dois.txt"
  ln -sf um.txt "$pasta/tres.txt"; validar
  conferir "o conteúdo e o link chegam ao revisor ($rc)" bash -c 'grep -qx "+mais" "$1" && grep -qx "new file mode 120000" "$1"' _ "$FALSO_DIR/pedido"
  sed -n '/^diff --git/h; /^new mode/{G;s/\n.* b\// /;p}' "$FALSO_DIR/pedido" >"$FALSO_DIR/modos"
}
modo_com_filemode() {
  modo_sem_commit true
  conferir "as três permissões chegam ao revisor: $(paste -sd, "$FALSO_DIR/modos")" \
    test "$(paste -sd, "$FALSO_DIR/modos")" = "new mode 100755 dois.txt,new mode 100644 exec.txt,new mode 100755 um.txt"
}
modo_sem_filemode() { modo_sem_commit false; conferir "a permissão não conta, como no git" test ! -s "$FALSO_DIR/modos"; }

# Dentro do isolamento só o atendente revisa: sem ele, nada é criado.
isolado_sem_atendente() {
  entrega clone; export XDG_STATE_HOME="$FALSO_DIR/estado"; mkdir -p "$XDG_STATE_HOME"
  JANGADA_ISOLADO=1 JANGADA_VALIDAR_SOQUETE="$FALSO_DIR/nenhum" validar
  conferir "diz que está indisponível ($rc)" bash -c '[ "$1" = 1 ] && grep -q "indisponível; peça ao coordenador" "$2"' _ "$rc" "$FALSO_DIR/saida"
  JANGADA_ISOLADO=1 validar --metricas; conferir "o --metricas responde ($rc)" test "$rc" = 0
  conferir "sem espelho, foto nem pedido" test -z "$(find "$XDG_STATE_HOME" -name espelhos -o -name fotos)" -a ! -e "$FALSO_DIR/pedido"
}

# A raiz do dono com trocas próprias: revisão e integração vão até o fim.
raiz_com_trocas() {
  raiz_nova "$nome"; git -C "$raiz" replace --graft main~1
  mkdir -p "$raiz/.git/info"; git -C "$raiz" rev-parse main~1 >"$raiz/.git/info/grafts"
  abrir clone; gravar entrega.txt "texto da entrega" entrega; validar
  conferir "a entrega é aprovada ($rc)" grep -qx "+texto da entrega" "$FALSO_DIR/pedido"
  resposta=s; fim --integrar
  conferir "a entrega é integrada ($rc)" test "$rc" = 0 -a "$(git -C "$raiz" rev-parse main)" = "$(g rev-parse HEAD)"
  conferir "as trocas do dono ficam" test -n "$(git -C "$raiz" for-each-ref refs/replace)" -a -s "$raiz/.git/info/grafts"
}
# Raiz que já empresta objetos: o clone tem cópia e não enxerga a base nova.
base_fora_do_clone() {
  raiz_nova "$nome-origem"; local origem="$raiz" nova; raiz="$projetos/$nome"
  git clone -q -s "$origem" "$raiz"; abrir clone; gravar entrega.txt x entrega
  pasta="$raiz" gravar base.txt nova "base nova"; nova="$(git -C "$raiz" rev-parse main)"
  conferir "a base nova não está no clone" test -z "$(g cat-file -t "$nova" 2>/dev/null)"
  validar; conferir "a entrega é revisada ($rc)" test "$rc" = 0
  fim --integrar; conferir "o ramo é refeito sobre a base" grep -q "o rebase mudou" "$FALSO_DIR/saida"
  validar; resposta=s; fim --integrar
  conferir "a entrega refeita é integrada ($rc)" test "$rc" = 0 -a "$(git -C "$raiz" rev-parse main~1)" = "$nova"
}
raiz_rasa() {
  raiz_nova "$nome-origem"; local origem="$raiz"; raiz="$projetos/$nome"
  git clone -q --depth 1 "file://$origem" "$raiz"; abrir clone; gravar entrega.txt x entrega
  cp "$raiz/.git/shallow" "$pasta/.git/shallow"; validar
  conferir "o shallow igual ao da raiz não é a recusa, e a mensagem pede a história ($rc)" \
    bash -c '! grep -q "corta a história" "$1" && grep -q -- "--unshallow" "$1"' _ "$FALSO_DIR/saida"
}

# O diff do pedido, inteiro, contra o do git na pasta, com o arquivo novo no
# formato que o validar usa. Cada caso muda a pasta e chama com o tipo dado.
igual_ao_git() { # ponto
  local n
  { g diff "$1"
    while IFS= read -r -d '' n; do
      printf '\n=== Arquivo novo (não rastreado): %s ===\n' "$n"
      if grep -Iq '^' "$pasta/$n"; then cat "$pasta/$n"; else printf '[arquivo binário]\n'; fi
    done < <(g ls-files -z --others --exclude-standard); } >"$FALSO_DIR/esperado"
  printf 'Diff desde %s:\n' "$(g rev-parse --short "$1")" >"$FALSO_DIR/cabecalho"
  validar
  conferir "o diff do pedido é o do git na pasta ($rc)" python3 -I -c 'import sys
pedido, cabecalho, esperado = (open(a, "rb").read() for a in sys.argv[1:4])
assert esperado.strip()
sys.exit(cabecalho + esperado.rstrip(b"\n") + b"\n\nProcure erros" not in pedido)' \
    "$FALSO_DIR/pedido" "$FALSO_DIR/cabecalho" "$FALSO_DIR/esperado"
}
honesto() { # tipo, mudanças
  raiz_nova "$nome"; seq 30 >"$raiz/longo.txt"; printf 'a\0b\n' >"$raiz/bin.dat"; printf 'a\r\nb\r\n' >"$raiz/crlf.bat"; ln -s um.txt "$raiz/link"
  g add -A; g commit -q -m mais; assentar
  printf '*.bat text eol=crlf\n' >"$raiz/.gitattributes"; printf 'ignorado\n' >"$raiz/.gitignore"; g add .gitattributes .gitignore; g commit -q -m atributos
  abrir "$1"; assentar; touch "$pasta/ignorado"; "$2"; igual_ao_git "$base"
  conferir "o CRLF parado não aparece" bash -c '! grep -q "crlf.bat" "$1"' _ "$FALSO_DIR/pedido"
}
com_commit() {
  gravar um.txt mudado "um muda"; g mv longo.txt "nome com espaço e ç.txt"; echo 31 >>"$pasta/nome com espaço e ç.txt"; g commit -q -a -m renomeia
  printf 'a\0c\n' >"$pasta/bin.dat"; g rm -q dois.txt; chmod +x "$pasta/tres.txt"; g commit -q -a -m resto
}
sem_commit() {
  echo mudado >>"$pasta/um.txt"; rm "$pasta/dois.txt"; g mv longo.txt outro.txt; printf 'a\0c\n' >"$pasta/bin.dat"
  ln -sf tres.txt "$pasta/link"; echo novo >"$pasta/novo no índice.txt"; g add "novo no índice.txt"; echo mais >>"$pasta/novo no índice.txt"
  echo intento >"$pasta/intento.txt"; g add -N intento.txt; g add -f ignorado
}
com_novos() { echo novo >"$pasta/novo.txt"; mkdir "$pasta/p"; echo outro >"$pasta/p/outro nome.txt"; printf '\0\1' >"$pasta/p/bin"; }
tudo_junto() { com_commit; echo mais >>"$pasta/um.txt"; com_novos; }
honesto_commit_clone() { honesto clone com_commit; }
honesto_commit_worktree() { honesto worktree com_commit; }
honesto_commit_direto() { honesto direto com_commit; }
honesto_solto_clone() { honesto clone sem_commit; }
honesto_solto_worktree() { honesto worktree sem_commit; }
honesto_solto_direto() { honesto direto sem_commit; }
honesto_novos_clone() { honesto clone com_novos; }
honesto_novos_worktree() { honesto worktree com_novos; }
honesto_novos_direto() { honesto direto com_novos; }
honesto_tudo_clone() { honesto clone tudo_junto; }
# O arquivo fora do cone falta na pasta e não aparece como apagado.
honesto_esparso() {
  raiz_nova "$nome"; mkdir "$raiz/a" "$raiz/b"; echo a >"$raiz/a/f"; echo b >"$raiz/b/f"; g add -A; g commit -q -m pastas
  abrir direto; g sparse-checkout set a; echo mais >>"$pasta/a/f"; igual_ao_git "$base"
}

# O submódulo parado não aparece, e o que avançou aparece pelo commit.
honesto_submodulo() {
  local sub="$projetos/$nome-sub" p; raiz="$sub"; pasta="$sub"; git init -q -b main "$sub"; gravar s.txt s s
  raiz_nova "$nome"
  for p in parado movido; do g -c protocol.file.allow=always submodule --quiet add "$sub" "$p"; done
  g commit -q -m submodulos; abrir direto
  git -C "$pasta/movido" commit -q --allow-empty -m avanço; echo mais >>"$pasta/um.txt"; igual_ao_git "$base"
}
# O filtro do config local continua valendo: arquivo parado não muda de blob.
honesto_filtro() {
  raiz_nova "$nome"; g config filter.caixa.clean 'tr a-z A-Z'; g config filter.caixa.smudge 'tr A-Z a-z'
  printf '*.cx filter=caixa\n' >"$raiz/.gitattributes"; echo parado >"$raiz/a.cx"; echo muda >"$raiz/b.cx"; g add -A; g commit -q -m filtro
  abrir direto; echo mais >>"$pasta/b.cx"; igual_ao_git "$base"
}

# A matriz: um arquivo por combinação de base (texto, executável, CRLF anterior ao
# atributo), modo, tipo, conteúdo, marca, tempos e git add, na pasta de uma sessão.
# "referencia" monta o que os dois comandos têm de dizer: um clone novo do mesmo
# commit em que se grava só o que difere, com git status, git add -A e write-tree.
cat >"$tmp/matriz.py" <<'PY'
import hashlib, itertools, os, shutil, struct, subprocess, sys, time
acao, pasta, esparso, filemode = sys.argv[1], sys.argv[2], sys.argv[3] == "sim", sys.argv[4] == "true"
def git(*args, dados=None, onde=None):
    return subprocess.run(["git", "-C", onde or pasta, *args], input=dados, check=True, stdout=subprocess.PIPE).stdout
def nomes(lista): return b"".join(os.fsencode(n) + b"\0" for n in lista)
class Caso:
    def __init__(self, dir, base, forma, marca, tempo, add):
        self.base, (self.tipo, self.conteudo, self.modo), self.marca, self.tempo, self.add = base, forma, marca, tempo, add
        self.nome = f"{dir}/" + "_".join([base, *forma, marca, tempo, add]) + (".bat" if base == "crlf" else ".txt")
    def bytes(self, texto): return (texto + ("\r\n" if self.base == "crlf" else "\n")).encode()
    def exec(self): return (self.base == "exec") != (self.modo == "chmod")
formas = [("arquivo", c, m) for c in ("igual", "mesmotamanho", "maior") for m in ("mesmo", "chmod")]
formas += [(t, "-", "mesmo") for t in ("link", "ausente", "pasta")]
casos = [Caso(*x) for x in itertools.product(["dentro", "fora"] if esparso else ["dentro"], ["texto", "exec", "crlf"], formas,
         ["semmarca", "assume", "skip"], ["real", "forjado"], ["semadd", "comadd"])]
def gravar(raiz, nome, dados, executavel):
    alvo = os.path.join(raiz, nome); os.makedirs(os.path.dirname(alvo), exist_ok=True)
    with open(alvo, "wb") as f: f.write(dados)
    os.chmod(alvo, 0o755 if executavel else 0o644)
def tirar(alvo):
    if os.path.isdir(alvo) and not os.path.islink(alvo): shutil.rmtree(alvo)
    elif os.path.lexists(alvo): os.unlink(alvo)

if acao == "base":
    for c in casos: gravar(pasta, c.nome, c.bytes("linha"), c.base == "exec")
    gravar(pasta, "ignorado-rastreado", b"x\n", False)
elif acao == "pasta":
    comadd = [c for c in casos if c.add == "comadd"]
    for c in comadd: gravar(pasta, c.nome, c.bytes("meio"), c.exec())
    gravar(pasta, "ignorado-novo", b"x\n", False)
    git("add", "--sparse", "-f", "--pathspec-from-file=-", "--pathspec-file-nul", dados=nomes([c.nome for c in comadd] + ["ignorado-novo"]))
    git("rm", "-q", "--cached", "ignorado-rastreado")
    for c in casos:
        alvo = os.path.join(pasta, c.nome)
        if c.tipo == "arquivo":
            # O arquivo que só muda de modo, ou nada, fica com os tempos que tinha.
            if c.conteudo == "igual" and c.add == "semadd" and os.path.exists(alvo): os.chmod(alvo, 0o755 if c.exec() else 0o644)
            else: gravar(pasta, c.nome, c.bytes({"igual": "linha", "mesmotamanho": "LINHA", "maior": "linha maior"}[c.conteudo]), c.exec())
        else:
            tirar(alvo); os.makedirs(os.path.dirname(alvo), exist_ok=True)
            if c.tipo == "link": os.symlink("linha", alvo)
            if c.tipo == "pasta": gravar(pasta, c.nome + "/g", b"g\n", False)
        if os.path.lexists(alvo) and c.tempo == "forjado": os.utime(alvo, (1577836800, 1577836800), follow_symlinks=False)
    git("update-index", "-z", "--no-skip-worktree", "--stdin", dados=nomes(c.nome for c in casos if c.marca != "skip"))
    for marca, opcao in (("assume", "--assume-unchanged"), ("skip", "--skip-worktree")):
        git("update-index", "-z", opcao, "--stdin", dados=nomes(c.nome for c in casos if c.marca == marca))
    # Grava na entrada os tempos do arquivo que está na pasta, com o blob antigo.
    forjados = {os.fsencode(c.nome) for c in casos if c.tempo == "forjado"}
    arquivo = os.path.join(pasta, ".git/index"); d = bytearray(open(arquivo, "rb").read()[:-20])
    versao, total = struct.unpack(">II", d[4:12]); assert versao in (2, 3)
    p = 12
    for _ in range(total):
        n = p + (64 if d[p + 60] & 0x40 else 62); fim = d.index(b"\0", n); nome = bytes(d[n:fim])
        if nome in forjados:
            forjados.discard(nome); alvo = os.path.join(os.fsencode(pasta), nome)
            if os.path.lexists(alvo):
                s = os.lstat(alvo); m = 0xffffffff
                d[p:p + 24] = struct.pack(">6I", s.st_ctime_ns // 10**9 & m, s.st_ctime_ns % 10**9, s.st_mtime_ns // 10**9 & m,
                                          s.st_mtime_ns % 10**9, s.st_dev & m, s.st_ino & m)
                d[p + 28:p + 40] = struct.pack(">3I", s.st_uid, s.st_gid, s.st_size & m)
        p = p + ((fim - p + 8) & ~7)
    assert not forjados
    open(arquivo, "wb").write(d + hashlib.sha1(d).digest())
elif acao == "referencia":
    destino, saida, base = sys.argv[5:8]
    git("clone", "-q", pasta, destino, onde="/"); git("config", "core.fileMode", "true" if filemode else "false", onde=destino)
    time.sleep(1.1); os.utime(os.path.join(destino, ".git/index"))  # como o "assentar"
    def visto(raiz, nome):
        a = os.path.join(raiz, nome)
        if os.path.islink(a): return ("link", os.readlink(a))
        if os.path.isdir(a): return ("pasta",)
        if not os.path.exists(a): return None
        return ("arquivo", open(a, "rb").read(), filemode and bool(os.stat(a).st_mode & 0o100))
    for c in casos:
        novo, velho = visto(pasta, c.nome), visto(destino, c.nome); alvo = os.path.join(destino, c.nome)
        # Exceção "fora do cone": ausente com skip-worktree, sob sparse-checkout, não foi
        # apagado, e vale o que o índice tem.
        if novo is None and c.marca == "skip" and esparso:
            if c.add == "comadd": gravar(destino, c.nome, c.bytes("meio"), c.base == "exec")
            continue
        # Exceção "CRLF reaberto": depois de um git add, o git normaliza o arquivo mesmo igual ao da base.
        reaberto = c.base == "crlf" and c.add == "comadd" and c.tipo == "arquivo"
        if novo == velho and not reaberto: continue
        if c.tipo == "arquivo" and novo[:2] == velho[:2] and not reaberto: os.chmod(alvo, os.stat(os.path.join(pasta, c.nome)).st_mode); continue
        tirar(alvo)
        if c.tipo == "arquivo": gravar(destino, c.nome, novo[1], c.exec() if filemode else c.base == "exec")
        if c.tipo == "link": os.symlink(novo[1], alvo)
        if c.tipo == "pasta": gravar(destino, c.nome + "/g", b"g\n", False)
    # Exceção "só no índice": o que o git add -f e o git rm --cached decidiram sobre arquivo ignorado.
    gravar(destino, "ignorado-novo", b"x\n", False)
    git("add", "-f", "ignorado-novo", onde=destino); git("rm", "-q", "--cached", "ignorado-rastreado", onde=destino)
    pendentes = {l[3:].split(b" -> ")[0] for l in git("status", "--porcelain", "--no-renames", "-z", onde=destino).split(b"\0") if l}
    # Exceção "só no índice", no encerramento: o conteúdo intermediário do git add some com o clone.
    pendentes |= {os.fsencode(c.nome) for c in casos if c.add == "comadd"}
    git("-c", "core.safecrlf=false", "add", "-A", onde=destino)
    open(saida + ".pendentes", "wb").write(b"".join(sorted({b"/".join(p.split(b"/")[:2]) + b"\n" for p in pendentes})))
    open(saida + ".arvore", "wb").write(git("write-tree", onde=destino))
    open(saida + ".nomes", "wb").write(git("diff", "--cached", "--no-renames", "--name-only", base, onde=destino))
PY
matriz() { # sparse-checkout, core.fileMode
  local ref="$FALSO_DIR/ref" espelho antes; raiz_nova "$nome"
  python3 -I "$tmp/matriz.py" base "$raiz" "$1" "$2"; g add -A; g commit -q -m casos; assentar
  printf '*.bat text eol=crlf\n' >"$raiz/.gitattributes"; printf 'ignorado-*\n' >"$raiz/.gitignore"; g add .gitattributes .gitignore; g commit -q -m atributos
  abrir clone; g config core.fileMode "$2"; [[ "$1" != sim ]] || g sparse-checkout set dentro
  python3 -I "$tmp/matriz.py" pasta "$pasta" "$1" "$2" && python3 -I "$tmp/matriz.py" referencia "$pasta" "$1" "$2" "$FALSO_DIR/clone" "$ref" "$base" \
    || { falha "a matriz não foi montada"; return; }
  antes="$(cd "$pasta/.git" && { find . -printf '%p %T@\n' | sort; sha256sum index; } | sha256sum)"
  JANGADA_VALIDAR_DIFF_MAX=9000000 validar; conferir "o validar vai até o fim ($rc)" test "$rc" = 0
  espelho="$(bash -c 'source "$1/bin/jangada-config"; jangada_espelho "$2/.git"' _ "$repo_jangada" "$raiz")"
  GIT_ALTERNATE_OBJECT_DIRECTORIES="$espelho/objects" git -C "$FALSO_DIR/clone" diff-tree -r --no-renames "$(cat "$ref.arvore")" \
    "$(git --git-dir="$espelho" rev-parse "refs/jangada/$(printf %s "$s" | sha256sum | cut -c1-16)/candidato^{tree}")" >"$FALSO_DIR/divergencia" 2>&1
  conferir "o candidato é a árvore do clone novo: $(wc -l <"$FALSO_DIR/divergencia") divergência(s) $(head -n 3 "$FALSO_DIR/divergencia")" \
    test ! -s "$FALSO_DIR/divergencia"
  conferir "o pedido cita todo arquivo mudado ($(wc -l <"$ref.nomes"))" python3 -I -c 'import sys
pedido = open(sys.argv[1], "rb").read(); nomes = open(sys.argv[2], "rb").read().splitlines()
sys.exit(not nomes or any(n not in pedido for n in nomes))' "$FALSO_DIR/pedido" "$ref.nomes"
  # shellcheck disable=SC2016  # avaliado pelo bash de dentro
  bash -c 'source "$1/bin/jangada-config"; source <(sed -n "/^estado_worktree()/,/^}/p" "$1/bin/jangada-agente-fim"); worktree="$2"; estado_worktree --porcelain' \
    _ "$repo_jangada" "$pasta" 2>"$FALSO_DIR/saida" | sed 's/^...//; s,/$,,' | cut -d/ -f1,2 | LC_ALL=C sort -u >"$FALSO_DIR/pendentes"
  diff "$ref.pendentes" "$FALSO_DIR/pendentes" >"$FALSO_DIR/divergencia"
  conferir "o encerramento lista o mesmo que o clone novo ($(wc -l <"$ref.pendentes")): $(head -n 4 "$FALSO_DIR/divergencia")" test ! -s "$FALSO_DIR/divergencia"
  conferir "o .git da pasta fica como estava" test "$antes" = "$(cd "$pasta/.git" && { find . -printf '%p %T@\n' | sort; sha256sum index; } | sha256sum)"
}
matriz_filemode() { matriz nao true; }
matriz_sem_filemode() { matriz nao false; }
matriz_esparsa() { matriz sim true; }
matriz_esparsa_sem_filemode() { matriz sim false; }

# As matrizes vão primeiro, por serem as mais longas.
casos=(matriz_esparsa matriz_esparsa_sem_filemode matriz_filemode matriz_sem_filemode ataque_replace_base ataque_replace_meio ataque_replace_direto ataque_grafts ataque_shallow_clone ataque_shallow_direto
  ataque_commit_graph ataque_objeto_da_base ataque_assume_unchanged ataque_skip_worktree ataque_skip_worktree_direto
  ataque_tempos_do_indice atributos_e_exclude ataque_aprovacao_antiga aprovacao_honesta_encurta
  diff_grande_link diff_grande_arquivo atributo_sem_diff atributo_binary atributo_textconv atributo_da_base
  atributo_sem_commit segredo_em_pasta_com_hifen link_nas_verificacoes pasta_vira_link nome_com_barra_no_lintr
  fim_mostra_o_commit_escondido fim_ve_que_a_base_andou fim_lista_o_que_se_perde fim_lista_o_arquivo_marcado fim_recusa_shallow
  fim_ve_os_tempos_forjados fim_ve_a_arvore_trocada fim_com_indice_ilegivel fim_sem_pendencia_falsa
  modo_com_filemode modo_sem_filemode isolado_sem_atendente
  raiz_com_trocas base_fora_do_clone raiz_rasa
  honesto_commit_clone honesto_commit_worktree honesto_commit_direto honesto_solto_clone honesto_solto_worktree honesto_solto_direto
  honesto_novos_clone honesto_novos_worktree honesto_novos_direto honesto_tudo_clone honesto_esparso
  honesto_submodulo honesto_filtro)
rodar() {
  nome="$1"; export FALSO_DIR="$tmp/casos/$1"; mkdir -p "$FALSO_DIR"
  "$1" >"$FALSO_DIR/resultado" 2>"$FALSO_DIR/erros"
  echo fim >>"$FALSO_DIR/resultado"
}
vagas="$(nproc 2>/dev/null || echo 2)"
for c in "${casos[@]}"; do
  while (($(jobs -rp | wc -l) >= vagas)); do wait -n; done
  rodar "$c" &
done
wait
falhas=0
for c in "${casos[@]}"; do
  # O caso que para no meio não chega à última linha.
  [[ "$(tail -n 1 "$tmp/casos/$c/resultado")" == fim ]] || echo "FALHA $c: o caso não terminou" >>"$tmp/casos/$c/resultado"
  grep '^ok\|^FALHA' "$tmp/casos/$c/resultado" || echo "FALHA $c: nada conferido"
  falhas=$((falhas + $(grep -c '^FALHA' "$tmp/casos/$c/resultado")))
done
if ((falhas)); then echo "$falhas falha(s)"; exit 1; fi
echo "tudo certo"
