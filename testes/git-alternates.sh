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
for v in $(compgen -v GIT_); do unset "$v"; done
unset CODEX_HOME CLAUDE_CONFIG_DIR XDG_CACHE_HOME HYPRLAND_INSTANCE_SIGNATURE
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

echo "== todo git com -C"
# O git sem -C abre o repositório da pasta atual, até no init e no config --file,
# e um FIFO na cadeia dela o prende. Lê os arquivos dados e mostra cada palavra
# git, ou jangada_git_seguro, que não vem seguida de -C, fora de comentário. Vale
# para continuação de linha, $(...) e lista de Python; opções -c podem vir antes.
git_sem_c() {
  python3 -I - "$@" <<'PY'
import re, sys
EXCECOES = (
    'jangada_git_seguro() (',                 # a definição
    'jangada_git_consulta() (',               # a definição
    'jangada_git_do_dono() {',                # a definição
    'git "${args[@]}" "$@"',                  # o corpo dela: o -C vem de quem chama
    'timeout --kill-after=2 "$prazo" git "${args[@]}" "$@" <&0 &',  # mesmo contrato, com prazo
    'erro="$(jangada_git_seguro "$@" 2>&1 >&"$saida")" || rc=$?',  # consulta usa o mesmo executor
    'for c in "git status" "git diff" "git log" "git show" "git add" "git commit" ls cat jangada-rodar; do',  # permissões do agy
)
# Na prosa das mensagens, a palavra vem depois de uma destas.
PROSA = re.compile(r"\b(o|do|repositório) $")
GIT = re.compile(r"(?<![\w.=-])(?<!\.config/)(jangada_git_seguro|jangada_git_consulta|jangada_git_do_dono|git)(?![\w/-])")
COM_C = re.compile(r"""(\s+--pasta-mensagem\s+\S+)?(\s+-c\s+(\S*"[^"]*"\S*|\S+))*\s+-C\s+\S""")
achou = 0
for nome in sys.argv[1:]:
    texto = open(nome, encoding="utf-8").read()
    for m in GIT.finditer(texto):
        inicio = texto.rfind("\n", 0, m.start()) + 1
        linha = texto[inicio:].split("\n", 1)[0].strip()
        if linha.startswith("#") or linha in EXCECOES or PROSA.search(texto[inicio:m.start()]):
            continue
        resto = texto[m.end():m.end() + 400].replace("\\\n", " ")
        if m.start() and texto[m.start() - 1] in "\"'" and resto[:1] == texto[m.start() - 1]:
            resto = " " + re.sub(r"[\"',]+", " ", resto)
        if not COM_C.match(resto):
            achou = 1
            print("%s:%d: %s" % (nome, texto.count("\n", 0, m.start()) + 1, linha))
sys.exit(achou)
PY
}
for f in config agente agente-fim agentes isolar validar; do
  git_sem_c "bin/jangada-$f" >"$tmp/saida" 2>&1
  conferir "jangada-$f: nenhum git sem -C ($(grep -c . "$tmp/saida"))" test ! -s "$tmp/saida"
done
# A busca acha cada forma, e não acusa as que valem.
while IFS='|' read -r esperado linha; do
  printf '%b\n' "$linha" >"$tmp/linha"
  git_sem_c "$tmp/linha" >"$tmp/saida" 2>&1; rc=$?
  conferir "busca de git sem -C, $esperado: $linha" test "$rc" = "$esperado"
done <<'CASOS'
1|git init -q "$x"
1|x="$(git config --file "$y" --get a.b)"
1|cd "$x" && git status
1|a \\\n  && jangada_git_seguro --git-dir="$x" fetch
1|git -c a.b=c rev-parse HEAD
1|timeout 5 git log -1
1|/usr/bin/git status
1|subprocess.run(["git", "status"])
0|git -C / init -q "$x"
0|git -c a.b=c \\\n  -C "$x" status
0|jangada_git_seguro -c "a.b=c d" -C "$x" status
0|subprocess.run(["git", "-C", pasta, "status"])
0|  # o comentário cita git status
0|erro "o git recusou"; ls "$x/.git"
CASOS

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
  isolar_recusa "$d" "sem seguir link"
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
  if [[ -n "$opcao" ]] || sem_autoridade; then
    conferir "jangada-agente-fim ${opcao:-sem opção} recusa ($rc)" bash -c '[ "$1" = 1 ] && grep -qF "$2" "$3"' _ "$rc" "$alt" "$tmp/saida"
    conferir "jangada-agente-fim ${opcao:-sem opção}: clone e cópia mantidos" test -d "$c/.git" -a -e "$copia"
  else
    conferir "jangada-agente-fim encerra mantendo o clone ($rc)" bash -c '[ "$1" = 0 ] && grep -q "pasta mantida" "$2"' _ "$rc" "$tmp/saida"
    conferir "clone recusado mantido, registros retirados" bash -c '[ -d "$1/.git" ] && [ ! -e "$2" ]' _ "$c" "$copia"
  fi
done
# O agente troca o arquivo depois da primeira conferência: vale a segunda, feita
# com a sessão já parada.
clone_novo morto
printf 'echo "%s" >"%s"\n' "$alheio/.git/objects" "$alt" >"$tmp/ao-matar"
resposta=s fim "$s"; rc=$?
rm "$tmp/ao-matar"
if sem_autoridade; then
  conferir "troca antes do kill-session: preservação exige controlador ($rc)" bash -c '[ "$1" = 1 ] && grep -q "AUTORIZACAO_RECUSADA" "$2"' _ "$rc" "$tmp/saida"
  conferir "troca antes do kill-session: clone e cópia mantidos" test -d "$c/.git" -a -e "$copia"
else
  conferir "troca antes do kill-session: encerra preservando clone ($rc)" bash -c '[ "$1" = 0 ] && grep -q "pasta mantida" "$2"' _ "$rc" "$tmp/saida"
  conferir "troca antes do kill-session: clone mantido e cópia retirada" bash -c '[ -d "$1/.git" ] && [ ! -e "$2" ]' _ "$c" "$copia"
fi

echo "== FIFO adiante na cadeia"
# O alternates é regular e leva, em um ou mais passos, a um FIFO: nenhum git pode
# rodar na pasta antes da conferência. cadeia N ARQUIVO deixa o FIFO no nível N
# (o próprio ARQUIVO é o nível 0) e mostra a primeira pasta citada.
cadeia() {
  local n="$1" arquivo="$2" base i
  base="$(mktemp -d "$tmp/cadeia.XXXXXX")"
  for ((i = 1; i <= n; i++)); do
    mkdir -p "$base/$i/objects/info"
    rm -f "$arquivo"; echo "$base/$i/objects" >"$arquivo"
    arquivo="$base/$i/objects/info/alternates"
  done
  mkfifo "$arquivo"
}
# Roda COMANDO em segundo plano, a partir de PASTA. Vale a saída com o código
# e o texto pedidos, em menos de 6 s dos 8 do prazo.
lancados=0
lancar() { # descrição, pasta, código, texto, comando...
  local d="$1" pasta="$2" codigo="$3" texto="$4" n=$((++lancados)); shift 4
  (
    cd "$pasta" || exit 1
    antes="${EPOCHREALTIME//[!0-9]/}"
    timeout 8 "$@" <<<s >"$tmp/lancado.$n" 2>&1; rc=$?
    ms=$(((${EPOCHREALTIME//[!0-9]/} - antes) / 1000))
    if ((rc == codigo && ms < 6000)) && { [[ -z "$texto" ]] || grep -qF -- "$texto" "$tmp/lancado.$n"; }; then
      echo "ok    $d ($rc)"
    else
      echo "FALHA $d ($rc em $ms ms): $(head -c 300 "$tmp/lancado.$n")"
    fi
  ) >"$tmp/resultado.$n" 2>&1 &
}
recolher() {
  local n
  wait
  for ((n = 1; n <= lancados; n++)); do
    cat "$tmp/resultado.$n"
    grep -q '^ok ' "$tmp/resultado.$n" || falhas=$((falhas + 1))
  done
  lancados=0
}
b="$repo_jangada/bin"
# Um clone ou repositório por comando: nenhum depende do que outro fez.
comandos_do_clone() { # rótulo, nome, comando que põe o FIFO
  local d="$1" n="$2" por="$3" texto="$4" comando
  for comando in isolar mostrar validar validar-aqui atendido fim integrar restaurar reaproveitar projeto; do
    clone_novo "$n-$comando"
    "$por" "$alt"
    case "$comando" in
      isolar) lancar "$d: jangada-isolar" "$c" 1 "$texto" "$b/jangada-isolar" -- true ;;
      mostrar) lancar "$d: jangada-isolar --mostrar" "$c" 1 "$texto" "$b/jangada-isolar" --mostrar -- true ;;
      validar) lancar "$d: jangada-validar PASTA" / 1 "$texto" "$b/jangada-validar" --base main "$c" ;;
      validar-aqui) lancar "$d: jangada-validar na pasta" "$c" 1 "$texto" "$b/jangada-validar" --base main ;;
      atendido) lancar "$d: jangada-validar do atendente" / 1 "$texto" env JANGADA_SESSAO="$s" "$b/jangada-validar" --atendido "$cabeca" ;;
      fim)
        if sem_autoridade; then
          lancar "$d: jangada-agente-fim" "$c" 1 "$texto" "$b/jangada-agente-fim" "$s"
        else
          lancar "$d: jangada-agente-fim" "$c" 0 "pasta mantida" bash -c \
            '"$1" "$2" && test -d "$3/.git"' _ "$b/jangada-agente-fim" "$s" "$c"
        fi ;;
      integrar) lancar "$d: jangada-agente-fim --integrar" "$c" 1 "$texto" "$b/jangada-agente-fim" --integrar "$s" ;;
      restaurar) lancar "$d: jangada-agentes --restaurar" "$c" 1 "$texto" "$b/jangada-agentes" --restaurar "$s" ;;
      reaproveitar)
        rm "$estado/agentes/$s.json"
        lancar "$d: jangada-agente reaproveita" "$c" 1 "$texto" "$b/jangada-agente" --agente claude --projeto "$proj" --nome "$n-$comando" ;;
      projeto) lancar "$d: jangada-agente --projeto" "$c" 1 "$texto" "$b/jangada-agente" --agente claude --projeto "$c" --direto ;;
    esac
  done
}
nivel_1() { cadeia 1 "$1"; }
nivel_2() { cadeia 2 "$1"; }
nivel_6() { cadeia 6 "$1"; }
rm -f "$tmp/tmux-aberto" "$tmp/chamados"
comandos_do_clone "clone, FIFO no nível 1" n1 nivel_1 "não tem o conteúdo que a criação do clone gravou"
recolher
comandos_do_clone "clone, FIFO no nível 2" n2 nivel_2 "não tem o conteúdo que a criação do clone gravou"
recolher
# Nenhum comando depende da pasta em que o usuário está: com ela presa, a sessão
# honesta em outro caminho abre, volta, é revisada e encerra. O Core daqui é de
# teste, para a abertura ir até o tmux também numa sessão isolada: o cadastro e
# a preservação respondem sim, e o isolamento, que é do revisor, falha logo.
core="$tmp/core"; mkdir -p "$core/bin" "$core/orquestracao"
for f in "$repo_jangada"/* "$b"/* "$repo_jangada"/orquestracao/*; do
  f="${f#"$repo_jangada"/}"
  case "$f" in bin | orquestracao | bin/jangada-projeto | bin/jangada-isolar | orquestracao/confianca.py) ;; *) ln -s "$repo_jangada/$f" "$core/$f" ;; esac
done
printf '#!/bin/sh\necho "{\\"execucao\\":\\"exe-0123456789abcdef\\"}"\n' >"$core/bin/jangada-projeto"
printf '#!/bin/sh\nexit 1\n' >"$core/bin/jangada-isolar"
chmod +x "$core/bin/jangada-projeto" "$core/bin/jangada-isolar"
cat >"$core/orquestracao/confianca.py" <<PY
import os, sys
if sys.argv[1] == "pasta-entrega":
    os.execvp("python3", ["python3", "$repo_jangada/orquestracao/confianca.py", *sys.argv[1:]])
PY
clone_novo preso; preso="$c"; cadeia 1 "$alt"
preso_direto="$casa/projetos/preso-direto"; repositorio "$preso_direto"; cadeia 2 "$preso_direto/.git/objects/info/alternates"
# Numa sessão isolada o Core de verdade não arquiva: o encerramento chega até
# ele e para.
encerra=0; encerrou="clone removido: "; direto_encerrou=""
if sem_autoridade; then encerra=1; encerrou=AUTORIZACAO_RECUSADA; direto_encerrou=AUTORIZACAO_RECUSADA; fi
for onde in clone direto; do
  d="pasta atual presa ($onde)"; aqui="$preso"; [[ "$onde" == clone ]] || aqui="$preso_direto"
  mkdir "$tmp/abrir-$onde" "$tmp/voltar-$onde" "$tmp/revisar-$onde"
  lancar "$d: jangada-config carrega" "$aqui" 0 "" bash -c 'source "$1/jangada-config"' _ "$b"
  lancar "$d: jangada-agente abre sessão nova" "$aqui" 0 "" env JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp/abrir-$onde" \
    "$core/bin/jangada-agente" --agente claude --projeto "$proj" --nome "aberta-$onde"
  clone_novo "voltar-$onde"
  lancar "$d: jangada-agentes --restaurar" "$aqui" 0 "" env JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp/voltar-$onde" \
    "$core/bin/jangada-agentes" --restaurar "$s"
  clone_novo "revisar-$onde"; echo novo >"$c/novo.txt"; git -C "$c" add novo.txt; git -C "$c" commit -q -m novo
  lancar "$d: jangada-validar chega ao revisor" "$aqui" 1 "revisando 1 arquivo(s)" env JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp/revisar-$onde" \
    "$core/bin/jangada-validar" --base main "$c"
  clone_novo "integrar-$onde"; echo novo >"$c/novo.txt"; git -C "$c" add novo.txt; git -C "$c" commit -q -m novo
  lancar "$d: jangada-agente-fim --integrar chega ao parecer" "$aqui" 1 "falta parecer APROVADO" "$b/jangada-agente-fim" --integrar "$s"
  clone_novo "encerrar-$onde"
  lancar "$d: jangada-agente-fim encerra" "$aqui" "$encerra" "$encerrou" "$b/jangada-agente-fim" "$s"
done
recolher
for onde in clone direto; do
  conferir "pasta atual presa ($onde): a sessão nova tem clone e tmux" \
    test -d "$wts/proj/aberta-$onde/.git" -a -s "$tmp/abrir-$onde/tmux-aberto"
  conferir "pasta atual presa ($onde): a sessão restaurada tem tmux" test -s "$tmp/voltar-$onde/tmux-aberto"
done

for nivel in 1 2 6; do
  d="direto, FIFO no nível $nivel"
  for comando in isolar mostrar validar validar-aqui atendido restaurar projeto fim; do
    r="$casa/projetos/d$nivel-$comando"; s="d$nivel-$comando"
    repositorio "$r"; cabeca="$(git -C "$r" rev-parse HEAD)"
    jq -n --arg s "$s" --arg r "$r" '{sessao: $s, raiz: $r, worktree: "", ramo: "main", base: "main", agente: "claude"}' >"$estado/revisoes/$s.json"
    jq '.ramo = "" | .base = "" | . + {dir: .raiz, estado: "encerrado"}' "$estado/revisoes/$s.json" >"$estado/agentes/$s.json"
    [[ "$comando" == atendido ]] || cp "$estado/agentes/$s.json" "$estado/revisoes/$s.json"
    "nivel_$nivel" "$r/.git/objects/info/alternates"
    texto="não é arquivo regular"
    case "$comando" in
      isolar) lancar "$d: jangada-isolar" "$r" 1 "$texto" "$b/jangada-isolar" -- true ;;
      mostrar) lancar "$d: jangada-isolar --mostrar" "$r" 1 "$texto" "$b/jangada-isolar" --mostrar -- true ;;
      validar) lancar "$d: jangada-validar PASTA" / 1 "$texto" "$b/jangada-validar" --base main "$r" ;;
      validar-aqui) lancar "$d: jangada-validar na pasta" "$r" 1 "$texto" "$b/jangada-validar" --base main ;;
      atendido) lancar "$d: jangada-validar do atendente" / 1 "$texto" env JANGADA_SESSAO="$s" "$b/jangada-validar" --atendido "$cabeca" ;;
      restaurar) lancar "$d: jangada-agentes --restaurar" "$r" 1 "$texto" "$b/jangada-agentes" --restaurar "$s" ;;
      projeto) lancar "$d: jangada-agente --projeto" "$r" 1 "$texto" "$b/jangada-agente" --agente claude --projeto "$r" --direto ;;
      # Sem ramo nem pasta de sessão, o encerramento não roda git no repositório.
      fim) lancar "$d: jangada-agente-fim encerra" "$r" "$encerra" "$direto_encerrou" "$b/jangada-agente-fim" "$s" ;;
    esac
  done
  recolher
done
# A raiz é do dono, mas uma sessão direta nela também grava no .git.
repositorio "$casa/projetos/raiz-presa"
for n in isolar validar fim; do sessao "$n" "$casa/projetos/raiz-presa" 2>"$tmp/saida"; done
nivel_2 "$casa/projetos/raiz-presa/.git/objects/info/alternates"
r="$wts/raiz-presa"
lancar "raiz com FIFO no nível 2: jangada-isolar" "$r/isolar" 1 "a raiz do clone" "$b/jangada-isolar" -- true
lancar "raiz com FIFO no nível 2: jangada-validar" / 1 "a raiz do clone" "$b/jangada-validar" --base main "$r/validar"
lancar "raiz com FIFO no nível 2: jangada-agente-fim" / 1 "não é arquivo regular" "$b/jangada-agente-fim" raiz-presa--fim
recolher
conferir "FIFO adiante na cadeia: nenhuma sessão aberta e nenhum revisor chamado" \
  bash -c '[ ! -e "$1" ] && ! grep -qxE "claude|agy|codex" "$2" 2>/dev/null' _ "$tmp/tmux-aberto" "$tmp/chamados"

echo "== caminhos por onde o git chega ao alternates"
# Um caso por linha: 0 passa e 1 recusa, descrição e comando, em $r com o FIFO
# em $f/info/alternates.
while IFS='|' read -r esperado d comando; do
  r="$(mktemp -d "$tmp/caminho.XXXXXX")/r"; f="${r%/r}/f/objects"
  repositorio "$r"; mkdir -p "$f/info"; mkfifo "$f/info/alternates"
  r="$r" f="$f" bash -c "a=\"\$r/.git/objects/info/alternates\"; $comando"
  timeout 5 bash -c 'source "$1/jangada-config"; jangada_alternates_regular "$2" || { echo "$JANGADA_ALTERNATES_MOTIVO"; exit 1; }' _ "$b" "$r" >"$tmp/saida" 2>&1; rc=$?
  conferir "$d ($rc)" test "$rc" = "$esperado"
  # O git é a referência: trava onde se recusa e passa onde se aceita.
  timeout 1 git -C "$r" rev-parse HEAD >/dev/null 2>&1; rc=$?
  conferir "$d: o git confirma ($rc)" test "$((rc == 124))" = "$esperado"
done <<'CASOS'
0|sem alternates|:
0|pasta que não existe|echo /nao/existe/objects >"$a"
0|pasta sem alternates|mkdir -p "$r/x/objects"; echo "$r/x/objects" >"$a"
0|FIFO só num comentário|echo "#$f" >"$a"
0|cadeia em círculo|echo "$r/.git/objects" >"$a"
1|relativo|echo "../../../f/objects" >"$a"
1|entre aspas, com escape|printf '"%s"\n' "${f/objects/obj\\145cts}" >"$a"
1|depois de aspas na mesma linha|printf '"/x"\n%s\n' "$f" >"$a"
1|segunda linha, sem quebra no fim|printf '/x\n%s' "$f" >"$a"
1|link para a pasta|ln -s "$f" "$r/objects"; echo "$r/objects" >"$a"
1|.git arquivo|mv "$r/.git" "$r/g"; echo "gitdir: g" >"$r/.git"; echo "$f" >"$r/g/objects/info/alternates"
1|commondir|mkdir "$r/.git/k"; mv "$r/.git/objects" "$r/.git/refs" "$r/.git/config" "$r/.git/k/"; echo k >"$r/.git/commondir"; echo "$f" >"$r/.git/k/objects/info/alternates"
1|commondir que é FIFO|mkfifo "$r/.git/commondir"
1|bare na própria pasta|cp -R "$r/.git/." "$r/"; rm "$r/.git/HEAD"; echo "$f" >"$r/objects/info/alternates"
CASOS
for n in 6 7; do
  r="$(mktemp -d "$tmp/caminho.XXXXXX")/r"; repositorio "$r"; cadeia "$n" "$r/.git/objects/info/alternates"
  timeout 1 git -C "$r" rev-parse HEAD >/dev/null 2>&1; rc=$?
  bash -c 'source "$1/jangada-config"; jangada_alternates_regular "$2"' _ "$b" "$r"
  conferir "nível $n: a conferência acompanha o git" test "$?" = "$((rc == 124))" -a "$((rc == 124))" = "$((n == 6))"
done

echo "== onde a busca para de subir"
# Um repositório dentro de outro cujo alternates é FIFO. O git para no primeiro
# que usaria, e a conferência também. Cada linha traz o nosso código, o do git
# (124 é travar no pai), a descrição e o comando, com o filho em $f e o .git dele
# em $g. A pasta aberta é $f, ou a que o comando escreve em $caso/alvo.
prende_pai() { # pasta do pai
  repositorio "$1"; repositorio "$1/filho"; mkfifo "$1/.git/objects/info/alternates"
}
parada() { # nosso código, código do git, descrição, comando
  local nosso="$1" dele="$2" d="$3" comando="$4" n=$((++lancados))
  (
    caso="$(mktemp -d "$tmp/parada.XXXXXX")"; prende_pai "$caso/pai"
    export f="$caso/pai/filho" g="$caso/pai/filho/.git" p="$caso/pai" caso
    echo "$f" >"$caso/alvo"
    bash -c "$comando"
    pasta="$(cat "$caso/alvo")"; amb=()
    [[ ! -e "$caso/amb" ]] || amb=("$(cat "$caso/amb")")
    env "${amb[@]}" timeout 8 bash -c 'source "$1/jangada-config"; jangada_alternates_regular "$2"' _ "$b" "$pasta" >"$caso/saida" 2>&1; rc=$?
    env "${amb[@]}" timeout 2 git -C "$pasta" rev-parse HEAD >/dev/null 2>&1; rg=$?
    chmod -R u+rwx "$caso"
    if ((rc == nosso && rg == dele)); then echo "ok    $d ($rc, git $rg)"; else echo "FALHA $d ($rc, git $rg): $(head -c 200 "$caso/saida")"; fi
  ) >"$tmp/resultado.$n" 2>&1 &
}
while IFS='|' read -r nosso dele d comando; do
  parada "$nosso" "$dele" "$d" "$comando"
  ((lancados % 12)) || wait
done <<'CASOS'
0|0|filho válido|:
0|0|subpasta do filho válido|mkdir -p "$f/a/b"; echo "$f/a/b" >"$caso/alvo"
0|0|dentro do .git do filho|echo "$g/refs" >"$caso/alvo"
0|0|HEAD é um commit|git -C "$f" rev-parse HEAD >"$caso/h"; cp "$caso/h" "$g/HEAD"
0|128|HEAD num ramo que não existe|echo "ref: refs/heads/nada" >"$g/HEAD"
0|0|HEAD é link para refs/|rm "$g/HEAD"; ln -s refs/heads/main "$g/HEAD"
0|0|.git arquivo|mv "$g" "$f/g"; echo "gitdir: g" >"$g"
0|0|.git link para pasta|mv "$g" "$f/g"; ln -s g "$g"
0|0|bare na própria pasta|mv "$g"/* "$f/"; rm -rf "$g"
0|0|.git com HEAD ruim e bare válido|cp -R "$g/." "$f/"; echo ruim >"$g/HEAD"
0|0|commondir|mkdir "$g/k"; mv "$g/refs" "$g/objects" "$g/config" "$g/k/"; echo k >"$g/commondir"
0|0|worktree do filho|git -C "$f" worktree add -q "$p/arvore"; echo "$p/arvore" >"$caso/alvo"
0|128|GIT_CEILING_DIRECTORIES no pai|rm -rf "$g"; echo "GIT_CEILING_DIRECTORIES=$p" >"$caso/amb"
1|124|HEAD ruim|echo ruim >"$g/HEAD"
1|124|HEAD vazio|: >"$g/HEAD"
1|124|HEAD fora de refs/|echo "ref: heads/main" >"$g/HEAD"
1|124|sem HEAD|rm "$g/HEAD"
1|124|HEAD é link para outro HEAD válido|mv "$g/HEAD" "$g/H"; ln -s H "$g/HEAD"
1|124|HEAD é link pendente|rm "$g/HEAD"; ln -s nada "$g/HEAD"
1|124|HEAD é pasta|rm "$g/HEAD"; mkdir "$g/HEAD"
1|124|sem refs|rm -rf "$g/refs"
1|124|sem objects|rm -rf "$g/objects"
1|124|objects sem acesso|chmod 600 "$g/objects"
1|124|commondir para o nada|echo nada >"$g/commondir"
1|124|.git vazio|rm -rf "$g"; mkdir "$g"
1|124|.git link pendente|rm -rf "$g"; ln -s nada "$g"
1|124|bare com HEAD ruim|mv "$g"/* "$f/"; rm -rf "$g"; echo ruim >"$f/HEAD"
1|124|subpasta do pai|mkdir "$p/a"; echo "$p/a" >"$caso/alvo"
1|124|GIT_CEILING_DIRECTORIES na própria pasta|echo ruim >"$g/HEAD"; echo "GIT_CEILING_DIRECTORIES=$f" >"$caso/amb"
0|0|filho com HEAD ruim e FIFO, pai são|rm "$p/.git/objects/info/alternates"; echo ruim >"$g/HEAD"; mkfifo "$g/objects/info/alternates"
0|0|filho sem refs e com FIFO no segundo nível, pai são|rm "$p/.git/objects/info/alternates"; rm -rf "$g/refs"; mkdir -p "$caso/o/objects/info"; mkfifo "$caso/o/objects/info/alternates"; echo "$caso/o/objects" >"$g/objects/info/alternates"
0|0|filho com HEAD ruim e commondir FIFO, pai são|rm "$p/.git/objects/info/alternates"; echo ruim >"$g/HEAD"; mkfifo "$g/commondir"
1|124|filho com HEAD bom e commondir FIFO, pai são|rm "$p/.git/objects/info/alternates"; mkfifo "$g/commondir"
1|128|na dúvida: .git arquivo com destino inválido|rm -rf "$g"; echo "gitdir: nada" >"$g"
1|128|na dúvida: .git arquivo com destino sem refs|mv "$g" "$f/g"; rm -rf "$f/g/refs"; echo "gitdir: g" >"$g"
1|128|na dúvida: .git arquivo que não é do git|rm -rf "$g"; echo ruim >"$g"
CASOS
recolher
# Limites da conferência, que o git não tem: ele lê estes sem travar.
while IFS='|' read -r d comando; do
  r="$(mktemp -d "$tmp/limite.XXXXXX")/r"; repositorio "$r"
  a="$r/.git/objects/info/alternates" bash -c "$comando"
  git -C "$r" rev-parse -q --verify HEAD >/dev/null 2>&1; rg=$?
  bash -c 'source "$1/jangada-config"; jangada_alternates_regular "$2"' _ "$b" "$r" >"$tmp/saida" 2>&1; rc=$?
  conferir "limite: $d ($rc, git $rg)" test "$rc$rg" = 10
done <<'CASOS'
alternates que é pasta|mkdir "$a"
alternates acima de 64 KiB|seq -f "/nao/existe/%05g/objects" 3000 >"$a"
mais de mil pastas citadas|seq -f "/n/%g" 1100 >"$a"
CASOS

# Toda forma de filho e de pai, com o FIFO em cada lugar. A semente é fixa: ela
# escolhe, em cada caso, a escrita do HEAD e dos caminhos, o .git que leva o
# FIFO e a subpasta. O git preso é provado, sem depender de prazo: abrir o FIFO para
# escrita, sem esperar, só dá certo se há alguém parado na leitura dele.
cat >"$tmp/concordancia.py" <<'PY'
import collections, concurrent.futures, os, random, shutil, subprocess, sys, threading, time
base, bin_jangada = sys.argv[1:]
SEMENTE, TRABALHADORES, ESPERA = 20261226, 8, 20
modelo = base + "/modelo"
subprocess.run(["git", "init", "-q", "--template=", "-b", "main", modelo], check=True)
subprocess.run(["git", "-C", modelo, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
sha = open(modelo + "/.git/refs/heads/main").read().strip()

HEAD_BOM = ["ref: refs/heads/main\n", "ref:refs/heads/main", "ref: \t\r\n refs/heads/nada\n", "ref: " + " " * 200 + "refs/x",
            sha + "\n", sha.upper(), sha + "lixo", "0" * 64]
HEAD_RUIM = ["", "ruim\n", "ref: heads/main\n", " ref: refs/heads/main\n", "Ref: refs/heads/main\n", "ref: \vrefs/x\n",
             "ref: " + " " * 260 + "refs/x", " " + sha, sha[:39] + "\n"]
# Formas que o git usa, que ele pula e em que ele dá erro: a dúvida da
# conferência, que pode recusar mesmo com o git respondendo.
USADAS = "pasta commondir head-link arquivo arquivo-commondir link bare ruim-e-bare".split()
PULADAS = ("ausente head-ruim head-ausente head-link-ruim head-pasta sem-refs sem-objects objects-sem-acesso refs-sem-acesso "
           "commondir-para-o-nada vazio link-pendente bare-head-ruim").split()
DUVIDA = "arquivo-para-o-nada arquivo-head-ruim arquivo-sem-refs arquivo-lixo commondir-vazio".split()
FORMAS = USADAS + PULADAS + DUVIDA
FIFOS = ["nenhum"] + [q + "-" + onde for q in ("filho", "pai") for onde in ("alternates", "segundo-nivel", "commondir")]

def escrever(caminho, texto):
    if os.path.lexists(caminho):
        os.unlink(caminho)
    with open(caminho, "w", newline="") as f:
        f.write(texto)

def montar(d, forma, fifo, r):
    """Deixa em d a forma pedida, com o FIFO; devolve o caminho dele e o que fechar no fim."""
    os.makedirs(d, exist_ok=True)
    g, fechar, lugares = d + "/.git", [], []
    if forma in ("ausente", "vazio", "link-pendente", "arquivo-para-o-nada", "arquivo-lixo"):
        if forma == "vazio":
            os.mkdir(g)
        elif forma == "link-pendente":
            os.symlink("nada", g)
        elif forma != "ausente":
            escrever(g, "gitdir: nada\n" if forma == "arquivo-para-o-nada" else r.choice(["ruim\n", "", "gitdir:g\n"]))
        return None, fechar
    real = g
    if forma.startswith("arquivo"):
        real = d + "/g"
        escrever(g, "gitdir: " + r.choice(["g\n", "g", "g\r\n", "./g/\n", real + "\n"]))
    elif forma == "link":
        real = d + "/g"
        os.symlink("g", g)
    elif forma.startswith("bare"):
        real = d
    shutil.copytree(modelo + "/.git", real, dirs_exist_ok=True)
    lugares.append(real)
    if forma == "ruim-e-bare":
        shutil.copytree(modelo + "/.git", d, dirs_exist_ok=True)
        lugares.append(d)
    escrever(real + "/HEAD", r.choice(HEAD_RUIM if "head-ruim" in forma or forma == "ruim-e-bare" else HEAD_BOM))
    if forma.startswith("head-") and forma != "head-ruim":
        os.unlink(real + "/HEAD")
        if forma == "head-pasta":
            os.mkdir(real + "/HEAD")
        elif forma != "head-ausente":
            os.symlink("refs/heads/main" if forma == "head-link" else r.choice(["nada", "./refs/heads/main", real + "/refs/heads/main"]), real + "/HEAD")
    comum = {}
    if forma in ("commondir", "arquivo-commondir"):
        os.mkdir(real + "/k")
        for nome in ("objects", "refs", "config"):
            os.rename(real + "/" + nome, real + "/k/" + nome)
        escrever(real + "/commondir", r.choice(["k\n", "k", "k\r\n", "./k/\n", real + "/k\n"]))
        comum[real] = real + "/k"
    elif forma == "commondir-para-o-nada":
        escrever(real + "/commondir", r.choice(["nada\n", " \n"]))
    elif forma == "commondir-vazio":
        escrever(real + "/commondir", r.choice(["", "\n"]))
    if forma.endswith("sem-refs"):
        shutil.rmtree(real + "/refs")
    if forma == "sem-objects":
        shutil.rmtree(real + "/objects")
    for nome in ("objects", "refs"):
        if forma == nome + "-sem-acesso":
            fechar.append(real + "/" + nome)
    if not fifo:
        return None, fechar
    alvo = r.choice(lugares)
    if fifo == "commondir":
        caminho = alvo + "/commondir"
    else:
        objetos = comum.get(alvo, alvo) + "/objects"
        if not os.path.isdir(objetos):
            return None, fechar
        caminho = objetos + "/info/alternates"
        os.makedirs(objetos + "/info", exist_ok=True)
        if fifo == "segundo-nivel":
            escrever(caminho, d + "/outro/objects\n")
            caminho = d + "/outro/objects/info/alternates"
            os.makedirs(os.path.dirname(caminho))
    if os.path.lexists(caminho):
        os.unlink(caminho)
    os.mkfifo(caminho)
    return caminho, fechar

def git_prende(pasta, fifos):
    p = subprocess.Popen(["git", "-C", pasta, "rev-parse", "--git-dir"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fim = time.monotonic() + ESPERA
    while p.poll() is None:
        for f in fifos:
            try:
                fd = os.open(f, os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                continue
            p.kill()
            p.wait()
            os.close(fd)
            return True
        if time.monotonic() > fim:
            p.kill()
            raise RuntimeError("o git não respondeu nem parou no FIFO")
        time.sleep(0.002)
    return False

# Um bash por trabalhador, com o jangada-config carregado uma vez.
local = threading.local()
def conferencia_recusa(pasta):
    if not hasattr(local, "p"):
        local.p = subprocess.Popen(["bash", "-c", """source "$1/jangada-config"
            while IFS= read -r p; do rc=0; jangada_pasta_conferir "$p" || rc=$?; echo "$rc"; done""", "_", bin_jangada],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    local.p.stdin.write(pasta + "\n")
    local.p.stdin.flush()
    return {"1": True, "2": False}[local.p.stdout.readline().strip()]

def caso(numero, filho, pai, fifo):
    r = random.Random(SEMENTE * 10000 + numero)
    raiz = "%s/%d" % (base, numero)
    quem, _, onde = fifo.partition("-")
    f1, x1 = montar(raiz + "/pai", pai, onde if quem == "pai" else "", r)
    f2, x2 = montar(raiz + "/pai/filho", filho, onde if quem == "filho" else "", r)
    pasta = raiz + "/pai/filho" + r.choice(["", "", "/a/b"])
    os.makedirs(pasta, exist_ok=True)
    for p in x1 + x2:
        os.chmod(p, 0o600)
    prende = git_prende(pasta, [f for f in (f1, f2) if f])
    recusa = conferencia_recusa(pasta)
    for p in x1 + x2:
        os.chmod(p, 0o700)
    shutil.rmtree(raiz)
    duvida = filho in DUVIDA or (filho in PULADAS and pai in DUVIDA)
    if prende == recusa:
        return "prende e recusa" if prende else "responde e aceita", None
    if duvida and recusa:
        return "dúvida: responde e recusa", None
    return "difere", "filho %s, pai %s, FIFO %s, caso %d: git %s, conferência %s" % (
        filho, pai, fifo, numero, "prende" if prende else "responde", "recusa" if recusa else "aceita")

casos = [(f, p, x) for f in FORMAS for p in FORMAS for x in FIFOS]
contagem = collections.Counter()
with concurrent.futures.ThreadPoolExecutor(TRABALHADORES) as grupo:
    for resultado, detalhe in grupo.map(lambda c: caso(c[0], *c[1]), enumerate(casos)):
        contagem[resultado] += 1
        if detalhe:
            print(detalhe)
print("total %d: %s" % (len(casos), "; ".join("%s %d" % c for c in sorted(contagem.items()))))
# Sem casos dos dois lados, a concordância não provaria nada.
sys.exit(contagem["difere"] > 0 or min(contagem["prende e recusa"], contagem["responde e aceita"]) < 100)
PY
mkdir "$tmp/concordancia"
timeout 90 python3 -I -B "$tmp/concordancia.py" "$tmp/concordancia" "$b" >"$tmp/saida" 2>&1; rc=$?
conferir "a conferência e o git concordam em toda forma de pai e filho ($(tail -n 1 "$tmp/saida" | head -c 200))" test "$rc" = 0

# O git também não passa do ponto de montagem, salvo com a variável verdadeira.
if bwrap --bind / / --dev /dev --proc /proc true 2>/dev/null; then
  prende_pai "$tmp/montado"; mkdir "$tmp/montado/disco"
  # shellcheck disable=SC2016 # avaliado pelo bash de dentro do bwrap
  bwrap --bind / / --dev /dev --proc /proc --tmpfs "$tmp/montado/disco" bash -c 'source "$1/jangada-config"
    jangada_alternates_regular "$2" || exit 1
    timeout 2 git -C "$2" rev-parse HEAD 2>/dev/null; [ $? = 128 ]' _ "$b" "$tmp/montado/disco" >"$tmp/saida" 2>&1; rc=$?
  conferir "disco montado sob repositório com FIFO, sem repositório próprio ($rc)" test "$rc" = 0
  # Valor, nosso código e o do git com FIFO no pai (124 é travar), e o do git com
  # o pai são, em que a raiz achada tem de ser a dele.
  repositorio "$tmp/montado-bom"; mkdir "$tmp/montado-bom/disco"
  # shellcheck disable=SC2016 # avaliado pelo bash de dentro do bwrap
  bwrap --bind / / --dev /dev --proc /proc --tmpfs "$tmp/montado/disco" --tmpfs "$tmp/montado-bom/disco" bash -c '
    source "$1/jangada-config"
    while IFS="|" read -r v nosso dele bom; do
      (
        export GIT_DISCOVERY_ACROSS_FILESYSTEM="$v"
        jangada_alternates_regular "$2/disco"; a=$?
        timeout 4 git -C "$2/disco" rev-parse HEAD >/dev/null 2>&1; g=$?
        jangada_alternates_regular "$3/disco"; r="$JANGADA_ALTERNATES_RAIZ"
        dita="$(git -C "$3/disco" rev-parse --show-toplevel 2>/dev/null)"; h=$?
        d="GIT_DISCOVERY_ACROSS_FILESYSTEM=\"$v\" no disco montado ($a, git $g; pai são: git $h)"
        # Na dúvida o git dá erro, e a raiz é a do repositório de cima.
        [ "$nosso$dele" != 1128 ] || dita="$3"
        if [ "$a|$g|$h|$r" = "$nosso|$dele|$bom|$dita" ]; then echo "ok    $d"; else echo "FALHA $d: $r"; fi
      ) &
    done
    wait' _ "$b" "$tmp/montado" "$tmp/montado-bom" >"$tmp/saida" 2>&1 <<'VALORES'
|0|128|128
0|0|128|128
false|0|128|128
FALSE|0|128|128
No|0|128|128
off|0|128|128
-0|0|128|128
 0x0k|0|128|128
1|1|124|0
true|1|124|0
YES|1|124|0
2|1|124|0
f|1|128|128
0 |1|128|128
abc|1|128|128
VALORES
  sort "$tmp/saida"
  falhas=$((falhas + $(grep -c '^FALHA' "$tmp/saida")))
  conferir "GIT_DISCOVERY_ACROSS_FILESYSTEM: os 15 valores rodaram" test "$(grep -c '^ok \|^FALHA' "$tmp/saida")" = 15
fi

echo "== variáveis que levam o git a outro repositório"
# Cada uma aponta para um repositório alheio com FIFO, ou para um arquivo FIFO.
# O jangada-validar tem de rever o repositório da pasta, sem travar.
desvio="$casa/projetos/desvio"; repositorio "$desvio"; mkfifo "$desvio/.git/objects/info/alternates" "$tmp/fifo"
mapfile -t locais < <(git rev-parse --local-env-vars)
bash -c 'export "${@:2}"; source "$1/jangada-config"; compgen -v GIT_' _ "$b" "${locais[@]/%/=x}" >"$tmp/sobram"
sort "$tmp/sobram" | tr '\n' ' ' >"$tmp/saida"
# O git diz quais variáveis são de um repositório só. Ficam as de configuração,
# que são do dono, e a que desliga as trocas de objeto.
conferir "das variáveis de repositório do git, só ficam as três esperadas" \
  test "$(grep -v '^GIT_CONFIG_\(GLOBAL\|NOSYSTEM\)$' "$tmp/sobram" | sort | tr '\n' ' ')" = "GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS GIT_NO_REPLACE_OBJECTS "
while IFS='|' read -r var valor; do
  r="$casa/projetos/var-$var"; repositorio "$r"; echo novo >"$r/novo.txt"
  falso="$(mktemp -d "$tmp/var-XXXXXX")"
  valor="${valor//@/$desvio/.git}"; valor="${valor//%/$tmp/fifo}"
  lancar "$var alheia: jangada-validar" / 1 "revisando 1 arquivo(s)" \
    env "$var=$valor" JANGADA_CORE_PATH="$core" FALSO_DIR="$falso" "$core/bin/jangada-validar" --base main "$r"
done <<'VARIAVEIS'
GIT_DIR|@
GIT_COMMON_DIR|@
GIT_WORK_TREE|@/..
GIT_INDEX_FILE|%
GIT_OBJECT_DIRECTORY|@/objects
GIT_ALTERNATE_OBJECT_DIRECTORIES|@/objects
GIT_OBJECT_STORAGE_FORMAT|files://@/objects
GIT_REF_STORAGE_FORMAT|files://@
GIT_REFERENCE_BACKEND|files://@
GIT_SHALLOW_FILE|%
GIT_GRAFT_FILE|%
VARIAVEIS
recolher
# Estas não prendem: trocam o que o git lê. O valor é o do git sem a variável.
trocas="$tmp/trocas"; repositorio "$trocas"; git -C "$trocas" commit -q --allow-empty -m dois
git -C "$trocas" update-ref "refs/outro/$(git -C "$trocas" rev-parse HEAD)" HEAD~1
git init -q --bare "$tmp/destino"
le_trocas() { # variável=valor
  env "$1" timeout 8 bash -c 'source "$1/jangada-config"; git -C "$2" rev-list --count HEAD; git -C "$2" config --get core.bare
    git -C "$3" ls-remote "$2" refs/heads/main' _ "$b" "$trocas" "$tmp/destino" 2>&1
}
certo="$(le_trocas NADA=1)"
for par in GIT_REPLACE_REF_BASE=refs/outro/ GIT_NAMESPACE=x GIT_CONFIG="$tmp/gitconfig"; do
  le_trocas "$par" >"$tmp/saida"
  conferir "${par%%=*} não troca o que o git lê" test "$(cat "$tmp/saida")" = "$certo" -a "$(wc -l <<<"$certo")" = 3
done

# Os comandos, com o filho válido e com o filho que o git pula.
comando_no_filho() { # rótulo, pasta, comando, código, texto
  local d="$1" pasta="$2" comando="$3" codigo="$4" texto="$5" s falso
  falso="$(mktemp -d "$tmp/filho-XXXXXX")"; s="${falso##*/}"
  case "$comando" in
    isolar) lancar "$d: jangada-isolar" "$pasta" "$codigo" "$texto" "$b/jangada-isolar" --provedor nenhum -- true ;;
    mostrar) lancar "$d: jangada-isolar --mostrar" "$pasta" "$codigo" "$texto" "$b/jangada-isolar" --mostrar --provedor nenhum -- true ;;
    validar) lancar "$d: jangada-validar" / 1 "$texto" env JANGADA_CORE_PATH="$core" FALSO_DIR="$falso" "$core/bin/jangada-validar" --base main "$pasta" ;;
    projeto) lancar "$d: jangada-agente --direto" / "$codigo" "$texto" env JANGADA_CORE_PATH="$core" FALSO_DIR="$falso" \
      "$core/bin/jangada-agente" --agente claude --projeto "$pasta" --direto ;;
    sessao) lancar "$d: jangada-agente em clone novo" / "$codigo" "$texto" env JANGADA_CORE_PATH="$core" FALSO_DIR="$falso" \
      "$core/bin/jangada-agente" --agente claude --projeto "$pasta" --nome nova ;;
    restaurar)
      jq -n --arg s "$s" --arg r "$pasta" '{sessao: $s, raiz: $r, worktree: "", ramo: "", base: "", agente: "claude"}' >"$estado/revisoes/$s.json"
      jq '. + {dir: .raiz, estado: "encerrado"}' "$estado/revisoes/$s.json" >"$estado/agentes/$s.json"
      lancar "$d: jangada-agentes --restaurar" / "$codigo" "$texto" env JANGADA_CORE_PATH="$core" FALSO_DIR="$falso" "$core/bin/jangada-agentes" --restaurar "$s" ;;
  esac
}
# O nome do repositório vira o da sessão: um filho por comando.
isola=0; isolou=""
if sem_autoridade && ((!real)); then isola=1; isolou=AUTORIZACAO_RECUSADA; fi
for comando in isolar mostrar validar projeto sessao restaurar; do
  # Sem bwrap e fora de uma sessão, o isolamento falha por outro motivo.
  if [[ "$comando" =~ ^(isolar|mostrar)$ ]] && ((!real && !isola)); then continue; fi
  pai="$casa/projetos/pai-$comando"; prende_pai "$pai"
  mv "$pai/filho" "$pai/bom-$comando"; f="$pai/bom-$comando"
  codigo=0; texto=""
  case "$comando" in
    isolar | mostrar) codigo="$isola"; texto="$isolou" ;;
    validar) echo novo >"$f/novo.txt"; texto="revisando 1 arquivo(s)" ;;
  esac
  comando_no_filho "filho válido, FIFO no pai" "$f" "$comando" "$codigo" "$texto"
done
# O contrário: o git pula o filho e usa o pai. O jangada-validar o segue; os que
# abrem sessão recusam pelo dono do .git, como antes, e não pelo FIFO.
for comando in isolar mostrar validar projeto restaurar; do
  pai="$casa/projetos/pai-bom-$comando"; repositorio "$pai"; f="$pai/filho"; repositorio "$f"
  echo ruim >"$f/.git/HEAD"; mkfifo "$f/.git/objects/info/alternates"; echo novo >"$pai/novo.txt"
  texto="não registra"; [[ "$comando" != validar ]] || texto="arquivo(s)..."
  comando_no_filho "HEAD ruim e FIFO no filho, pai válido" "$f" "$comando" 1 "$texto"
done
recolher
for comando in isolar mostrar validar projeto restaurar; do
  for defeito in "HEAD ruim" "sem refs" "sem objects" "subpasta do pai"; do
    pai="$casa/projetos/pai-$comando-${defeito// /-}"; prende_pai "$pai"; f="$pai/filho"
    case "$defeito" in
      "HEAD ruim") echo ruim >"$f/.git/HEAD" ;;
      "sem refs") rm -rf "$f/.git/refs" ;;
      "sem objects") rm -rf "$f/.git/objects" ;;
      *) mkdir "$pai/a"; f="$pai/a" ;;
    esac
    comando_no_filho "$defeito, FIFO no pai" "$f" "$comando" 1 "não é arquivo regular"
  done
  recolher
done
# As duas funções olham o mesmo repositório. Abaixo de um clone preso, o próprio
# repositório da subpasta vale; o que o git pula leva de volta ao clone.
clone_novo acima; cadeia 1 "$alt"; repositorio "$c/bom"; repositorio "$c/ruim"; echo ruim >"$c/ruim/.git/HEAD"
for par in "bom 2 $c/bom" "ruim 1 $c"; do
  read -r nome esperado raiz_dita <<<"$par"
  bash -c 'source "$1/jangada-config"; jangada_alternates_regular "$2"; echo "$JANGADA_ALTERNATES_RAIZ"; jangada_pasta_conferir "$2"' _ "$b" "$c/$nome" >"$tmp/saida" 2>&1; rc=$?
  conferir "repositório $nome dentro de clone preso ($rc)" test "$rc" = "$esperado" -a "$(head -n 1 "$tmp/saida")" = "$raiz_dita"
done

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
