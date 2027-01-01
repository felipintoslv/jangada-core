#!/usr/bin/env bash
# Testa o executor da política do projeto: o jangada-isolar --p3, o rodar.sock
# do atendente, o registro das execuções, o encerramento e o jangada-rodar.
# Os grupos são independentes e rodam em paralelo.
#
# O grupo do protocolo usa um isolador falso, que só roda o comando recebido.
# Os outros usam o bwrap real; onde ele não cria o namespace, são pulados (com
# JANGADA_TESTES_EXIGIR_ISOLAMENTO=1, isso vira falha). O mesmo vale para os
# casos do jangada-rodar dentro da sessão quando o repositório está em /tmp.
#
# Para dar o mesmo resultado dentro e fora de uma sessão de agente, a sessão
# inteira e o encerramento rodam numa árvore temporária em que confianca.py é
# uma cópia que se diz fora do isolamento. O estado é todo temporário.
#
# Uso: testes/rodar.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=testes/isolamento.sh
source testes/isolamento.sh
repo_jangada="$(pwd -P)"
exigir="${JANGADA_TESTES_EXIGIR_ISOLAMENTO:-}"
for v in $(compgen -e); do
  case "$v" in
    JANGADA_TESTES_PULADOS) ;;
    JANGADA_* | CLAUDE* | ANTHROPIC_* | CODEX_* | GEMINI_* | ANTIGRAVITY_* | DBUS_SESSION_BUS_ADDRESS) unset "$v" ;;
  esac
done
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; }
conferir() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
pular() {
  if [[ "$exigir" == 1 ]]; then falha "$* (o isolamento real é exigido)"; else pulado_no_isolamento "$*"; fi
}

tmp="$(mktemp -d)"
trap 'pkill -KILL -f "atendente\.py $tmp/" 2>/dev/null; rm -rf "$tmp"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

mkdir -p "$tmp/core/orquestracao"
for p in "$repo_jangada"/*; do [[ "${p##*/}" == orquestracao ]] || ln -s "$p" "$tmp/core/"; done
for p in "$repo_jangada"/orquestracao/*; do [[ "${p##*/}" == confianca.py ]] || ln -s "$p" "$tmp/core/orquestracao/"; done
sed 's/^def isolado():$/&\n    return False/' orquestracao/confianca.py >"$tmp/core/orquestracao/confianca.py"

# Uso: gravar_registro ARQUIVO PASTA REGRAS [FILTRO_JQ], a cópia protegida com
# a política congelada, como o jangada-agente a grava.
gravar_registro() {
  python3 -I -B - "$repo_jangada/nucleo" "$1" "$2" "$3" <<'PY'
import json, sys
sys.path.append(sys.argv[1])
import politica
p = politica.conferir({'versao': 1, 'raiz': sys.argv[3], 'executar': json.loads(sys.argv[4])}, sys.argv[3])
r = {'sessao': 't', 'raiz': sys.argv[3], 'agente': 'claude', 'execucao': 'exe-0123456789abcdef',
     'politica_sessao': p, 'politica_sha256': politica.resumo(p)}
open(sys.argv[2], 'w').write(json.dumps(r))
PY
  [[ -z "${4:-}" ]] || { jq "$4" "$1" >"$1.novo" && mv "$1.novo" "$1"; }
}

# Uso: preparar NOME: pasta própria do grupo, com casa, estado e um clone.
preparar() {
  t="$tmp/$1"; casa="$t/casa"; estado="$t/estado/jangada"; wt="$t/wt"
  mkdir -p "$casa/.cache" "$estado/agentes" "$estado/revisoes" "$t/config/jangada" "$t/bin"
  mkdir -m 0700 "$t/run"
  git init -q -b main "$wt"
  git -C "$wt" commit -q --allow-empty -m inicio
  ambiente=(HOME="$casa" XDG_STATE_HOME="$t/estado" XDG_CONFIG_HOME="$t/config" XDG_RUNTIME_DIR="$t/run"
    JANGADA_CORE_PATH="$tmp/core" JANGADA_MARCA_ISOLADO="$t/.marca" PATH="$t/bin:$PATH")
}

grupo_p3() {
  preparar p3
  local isolar="$tmp/core/bin/jangada-isolar" rc fora
  mkdir -p "$casa"/{.ssh,.segredo,.claude,.codex,.cache/pacote} "$t"/{escrita,fora/.git} "$t/config/jangada"
  echo segredo | tee "$casa/.ssh/id" "$casa/.segredo/x" "$casa/.claude/login" "$casa/.codex/login" \
    "$casa/.netrc" "$estado/revisoes/parecer" "$estado/agentes/outra.json" >/dev/null
  echo cache >"$casa/.cache/pacote/x"; echo doc >"$casa/doc"
  mkdir "$casa/.cache/cliphist"
  # O jangada.conf vem depois do ambiente e tenta abrir tudo.
  printf '%s\n' JANGADA_AGENTE_ISOLAR=0 JANGADA_ISOLAR_PERFIL=agente JANGADA_ISOLAR_CASA=inteira JANGADA_ISOLAR_AMBIENTE=herdado \
    "JANGADA_ISOLAR_ESCRITA=$t/escrita" JANGADA_ISOLAR_AMBIENTE_MANTER=COMUM:MEU_TOKEN JANGADA_ISOLAR_PROVEDORES=claude:codex \
    "JANGADA_ISOLAR_FOTO=$t/x" JANGADA_ISOLAR_DADOS=invalido JANGADA_ISOLAR_KEYRING=servico \
    "JANGADA_ISOLAR_CASA_LER=$casa:$t/estado" JANGADA_ISOLAR_OCULTAR=.segredo >"$t/config/jangada/jangada.conf"
  p3() { (cd "${pasta:-$wt}" && env "${ambiente[@]}" JANGADA_AGENTE_ISOLAR=0 JANGADA_ISOLAR_PERFIL=verificacao-rede "JANGADA_ISOLAR_ESCRITA=$t/escrita" \
    COMUM=x MEU_TOKEN=x ANTHROPIC_API_KEY=x JANGADA_SESSAO=t JANGADA_RODAR_SOQUETE=/velho "$isolar" "${@}" </dev/null); }
  lista() { (cd "$t" && find . -path ./wt -prune -o -path ./p3.out -prune -o -printf '%p %m %s\n' | sort); }
  lista >"$t/../p3.antes"
  p3 --p3 -- bash -c '
    echo ok >novo && echo grava
    for p in "$1/escrita/x" "$2/agentes/x" "$2/validar.jsonl" .git/config .git/hooks/x .git/novo; do
      { echo x >>"$p"; } 2>/dev/null && [[ "$p" != "$2"/* ]] && echo "gravou $p"; done
    find "$2" -type f ! -name x ! -name validar.jsonl | sed "s/^/estado /"
    cat "$3"/{.ssh/id,.segredo/x,.claude/login,.codex/login,.netrc} 2>/dev/null
    cat "$3/.cache/pacote/x" "$3/doc"
    env | grep -E "^(COMUM|MEU_TOKEN|ANTHROPIC_API_KEY|JANGADA_SESSAO|JANGADA_RODAR_SOQUETE)=" | sed "s/^/variavel /"
    echo "redes $(($(wc -l </proc/net/dev) - 2))"
    mv .git .git2 2>/dev/null && echo "moveu o .git"
    exit 9' _ "$t" "$estado" "$casa" >"$tmp/p3.out" 2>"$tmp/p3.err"; rc=$?
  lista >"$t/../p3.depois"
  conferir "p3: grava na pasta, lê a casa pedida e o cache, e nada mais, com jangada.conf hostil" \
    diff "$tmp/p3.out" <(printf '%s\n' grava cache doc "redes 1")
  conferir "p3: o código do comando volta ($rc)" [ "$rc" = 9 ]
  conferir "p3: nada criado nem alterado fora da pasta, nem registro de falha" diff "$tmp/p3.antes" "$tmp/p3.depois"
  conferir "p3: o arquivo novo fica na pasta" [ "$(cat "$wt/novo")" = ok ]

  # Estado ausente dentro da pasta gravável: o bwrap criaria a pasta no disco.
  (cd "$wt" && env "${ambiente[@]}" XDG_STATE_HOME="$wt/st" "$isolar" --p3 -- true </dev/null) >/dev/null 2>&1
  conferir "p3: estado ausente não é criado pela montagem" test ! -e "$wt/st"

  p3 --p3 --mostrar -- true >"$tmp/p3.args" 2>/dev/null
  fora="$(grep -nxF -e --tmpfs -e --bind -e --ro-bind -e --overlay-src "$tmp/p3.args" | tail -n1 | cut -d: -f1)"
  conferir "p3: a última montagem é o estado em memória" [ "$(sed -n "${fora},$((fora + 1))p" "$tmp/p3.args" | paste -sd' ')" = "--tmpfs $estado" ]
  conferir "p3: só a pasta entra gravável" [ "$(grep -A1 -xF -- --bind "$tmp/p3.args" | paste -sd' ')" = "--bind $wt" ]

  # Oculto dentro da configuração: a pasta em memória não muda as duas regras acima.
  echo segredo >"$t/config/jangada/url"; cp "$t/config/jangada/jangada.conf" "$t/jangada.conf"
  echo "JANGADA_ISOLAR_OCULTAR_EXTRA=nada:$t/config/jangada/url" >>"$t/config/jangada/jangada.conf"
  p3 --p3 -- sh -c 'cat "$1/url" 2>/dev/null; grep -c . "$1/jangada.conf"; touch "$1/x" 2>/dev/null || echo fechada' _ "$t/config/jangada" >"$tmp/p3.out" 2>"$tmp/p3.err"
  conferir "p3: oculto dentro da configuração não é lido, e o resto dela é só leitura" \
    diff "$tmp/p3.out" <(grep -c . "$t/config/jangada/jangada.conf"; echo fechada)
  p3 --p3 --mostrar -- true >"$tmp/p3.args" 2>/dev/null
  fora="$(grep -nxF -e --tmpfs -e --bind -e --ro-bind -e --symlink -e --remount-ro -e --overlay-src "$tmp/p3.args" | tail -n1 | cut -d: -f1)"
  conferir "p3: com oculto na configuração, a última montagem segue o estado em memória" \
    [ "$(sed -n "${fora},$((fora + 1))p" "$tmp/p3.args" | paste -sd' ')" = "--tmpfs $estado" ]
  conferir "p3: com oculto na configuração, só a pasta entra gravável" \
    [ "$(grep -A1 -xF -- --bind "$tmp/p3.args" | paste -sd' ')" = "--bind $wt" ]
  mv "$t/jangada.conf" "$t/config/jangada/jangada.conf"; rm "$t/config/jangada/url"

  # .git forjado: arquivo que aponta para fora, e link para fora.
  mkdir "$t/forjado" "$t/ligado"
  echo "gitdir: $t/fora/.git" >"$t/forjado/.git"
  pasta="$t/forjado" p3 --p3 -- sh -c 'echo x >.git' >/dev/null 2>&1
  conferir "p3: o .git arquivo fica somente leitura" grep -qx "gitdir: $t/fora/.git" "$t/forjado/.git"
  conferir "p3: nada é criado no git para onde ele aponta" [ -z "$(ls -A "$t/fora/.git")" ]
  ln -s "$t/fora/.git" "$t/ligado/.git"
  pasta="$t/ligado" p3 --p3 -- true >"$tmp/p3.out" 2>&1; rc=$?
  conferir "p3: .git que é link é recusado" bash -c '[ "$1" = 1 ] && grep -q "recusa .git" "$2"' _ "$rc" "$tmp/p3.out"
  mkdir "$t/falso"; printf '#!/bin/sh\nprintf "%%s\\n" "$@"\n' >"$t/falso/bwrap"; chmod +x "$t/falso/bwrap"
  (cd "$wt" && env "${ambiente[@]}" PATH="$t/falso:$PATH" "$isolar" --p3 -- true </dev/null) >"$tmp/p3.args" 2>/dev/null
  conferir "p3: o .git entra pelo descritor já conferido" grep -qxF -- --ro-bind-fd "$tmp/p3.args"

  for o in "--conta x" "--provedor claude" "--delegar agy"; do
    # shellcheck disable=SC2086
    p3 --p3 $o -- true >"$tmp/p3.out" 2>&1; rc=$?
    conferir "p3: recusa ${o% *}" bash -c '[ "$1" = 1 ] && grep -q "não aceita" "$2"' _ "$rc" "$tmp/p3.out"
  done
  (cd "$wt" && env "${ambiente[@]}" JANGADA_ISOLADO=1 "$isolar" --p3 -- true </dev/null) >"$tmp/p3.out" 2>&1
  conferir "p3: recusa dentro do isolamento" grep -q "não vale dentro do isolamento" "$tmp/p3.out"
  (cd "$wt" && env "${ambiente[@]}" python3 -I -c 'import socket, subprocess, sys
a, b = socket.socketpair()
sys.exit(subprocess.run([*sys.argv[1:], "--p3", "--", "true"], stdin=a, stderr=subprocess.DEVNULL).returncode)' "$isolar")
  conferir "p3: soquete na entrada padrão é recusado" [ $? = 1 ]
  # SIGTERM no grupo: o comando limpa e sai com o código dele.
  (cd "$wt" && env "${ambiente[@]}" python3 -I -c 'import os, signal, subprocess, sys
p = subprocess.Popen([sys.argv[1], "--p3", "--", "sh", "-c", "trap \"sleep 0.3; echo limpou; exit 7\" TERM; echo pronto; while :; do sleep 0.05; done"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, start_new_session=True)
p.stdout.readline()
os.killpg(p.pid, signal.SIGTERM)
sys.exit(p.communicate()[0] != b"limpou\n" or p.returncode != 7)' "$isolar")
  conferir "p3: com SIGTERM no grupo, o comando ainda limpa antes de sair" [ $? = 0 ]
}

# Parte do grupo_sessao, com as variáveis dele.
sessao_de_dentro() {
  # shellcheck disable=SC2016
  sessao t bash -c 'r="$1"; echo "$JANGADA_RODAR_SOQUETE $JANGADA_VALIDAR_SOQUETE"
    "$r" --cwd sub -- s "a b" "\$(id)" 2>erros; echo "rc $?"
    "$r" --cwd ligada -- py -c "import os; print(os.getcwd()); open(\"x\", \"w\")" 2>/dev/null; echo "link $?"
    "$r" -- l >/dev/null 2>&1; echo "script $?"
    "$r" -- ls -A "$2"; echo "estado $?"
    "$r" -- ls /tmp/.jangada-atendente >/dev/null 2>&1; echo "soquete $?"
    "$r" -- py -c "import socket; socket.create_connection((\"1.1.1.1\", 53), 2)" >/dev/null 2>&1; echo "rede $?"
    "$r" --listar | cut -f1 | tail -n +2 | paste -sd" "
    "$r" -- outro; echo "fora $?"' _ "$rodar" "$estado" >"$tmp/s.out" 2>"$tmp/s.err"; rc=$?
  conferir "sessão: jangada-rodar de dentro, com link em --cwd e no script contidos ($rc)" diff "$tmp/s.out" <(printf '%s\n' \
    "/tmp/.jangada-atendente/rodar.sock /tmp/.jangada-atendente/soquete" "$wt/sub" "fixo a b \$(id)" "rc 5" "$t/alvo" "link 1" "script 3" \
    "estado 0" "soquete 2" "rede 1" "s l py ls" "fora 1")
  conferir "sessão: o stderr do comando volta no stderr" grep -qx aviso "$wt/erros"
  conferir "sessão: o alvo dos links não muda" [ "$(cat "$t/alvo/x")" = intacto ]
  conferir "sessão: falha do comando não vira falha de isolamento" test ! -e "$estado/revisoes/falhas-isolamento"
  conferir "sessão: seis execuções, com início e fim" \
    jq -es 'map([.numero, .fase]) == [range(1; 7) | [., "inicio"], [., "fim"]]' "$estado/revisoes/execucoes-t.jsonl"
}

grupo_sessao() {
  preparar sessao
  local isolar="$tmp/core/bin/jangada-isolar" rodar="$tmp/core/bin/jangada-rodar" rc
  mkdir -p "$t/alvo" "$wt/sub"; echo intacto >"$t/alvo/x"
  ln -s "$t/alvo" "$wt/ligada"
  # Visível lá dentro: o que barra a escrita é a montagem, não a ausência.
  echo "JANGADA_ISOLAR_CASA_LER=$t/alvo" >"$t/config/jangada/jangada.conf"
  printf '#!/bin/sh\npwd\necho "$@"\necho aviso >&2\nexit 5\n' >"$wt/script.sh"; chmod +x "$wt/script.sh"
  printf '#!/bin/sh\necho x >"%s/x" || exit 3\n' "$t/alvo" >"$t/alvo/fora.sh"; chmod +x "$t/alvo/fora.sh"
  ln -s "$t/alvo/fora.sh" "$wt/ligado.sh"
  gravar_registro "$estado/revisoes/t.json" "$wt" '[{"id":"s","script_relativo":"script.sh","prefixo_obrigatorio":["fixo"]},
    {"id":"l","script_relativo":"ligado.sh"},{"id":"py","binario":"python3"},{"id":"ls","binario":"ls"}]'
  sessao() { (cd "$wt" && env "${ambiente[@]}" JANGADA_VALIDAR_SOQUETE=/velho JANGADA_RODAR_SOQUETE=/velho JANGADA_SESSAO="$1" \
    "$isolar" -- "${@:2}" </dev/null); }
  # Com o repositório em /tmp, o jangada-rodar some lá dentro, onde o /tmp é
  # outro; o que não muda nem aparece passaria sem prova.
  if [[ "$repo_jangada/" == /tmp/* ]]; then
    for d in "jangada-rodar de dentro, com link em --cwd e no script contidos" "o stderr do comando volta no stderr" \
      "o alvo dos links não muda" "falha do comando não vira falha de isolamento" "seis execuções, com início e fim"; do
      pular "sessão: $d (repositório em /tmp)"
    done
  else
    sessao_de_dentro
  fi

  # shellcheck disable=SC2016
  local mostra='echo "${JANGADA_RODAR_SOQUETE:-nenhum} ${JANGADA_VALIDAR_SOQUETE:-nenhum}"'
  gravar_registro "$estado/revisoes/r.json" "$wt" '[{"id":"a","binario":"ls"}]' '.politica_sessao.timeout_max_s = 9'
  sessao r bash -c "$mostra" >"$tmp/s.out" 2>"$tmp/s.err"; rc=$?
  conferir "sessão: política que não confere não abre" \
    bash -c '[ "$1" = 1 ] && [ ! -s "$2" ] && grep -q "hash da política congelada divergente; a sessão não abre" "$3"' _ "$rc" "$tmp/s.out" "$tmp/s.err"
  (ambiente+=(XDG_RUNTIME_DIR="$t/ausente"); sessao t true) >/dev/null 2>"$tmp/s.err"; rc=$?
  conferir "sessão: com política e sem lugar para o soquete não abre" \
    bash -c '[ "$1" = 1 ] && grep -q "a sessão não abre" "$2"' _ "$rc" "$tmp/s.err"
  gravar_registro "$estado/revisoes/v.json" "$wt" '[]'
  gravar_registro "$estado/revisoes/n.json" "$wt" '[]' 'del(.politica_sessao, .politica_sha256)'
  echo '{' >"$estado/revisoes/i.json"
  for s in v n; do
    sessao "$s" bash -c "$mostra" >"$tmp/s.out" 2>/dev/null
    conferir "sessão: registro $s, sem regras, abre só com a revisão" grep -qx "nenhum /tmp/.jangada-atendente/soquete" "$tmp/s.out"
  done
  sessao i bash -c "$mostra" >"$tmp/s.out" 2>"$tmp/s.err"; rc=$?
  conferir "sessão: registro i, ilegível, não abre" \
    bash -c '[ "$1" = 1 ] && [ ! -s "$2" ] && grep -q "a cópia protegida da sessão i não serve" "$3" && grep -q "Nada foi aberto" "$3"' \
    _ "$rc" "$tmp/s.out" "$tmp/s.err"
  conferir "sessão: sem regras não há registro nem trava" \
    bash -c '! ls "$1"/execucoes-[vni].jsonl "$1"/travas-rodar/[vni].lock' _ "$estado/revisoes"
  mkdir "$t/core"; cp -a "$tmp/core/." "$t/core/"; rm "$t/core/nucleo"; mkdir "$t/core/nucleo"
  (ambiente+=(JANGADA_CORE_PATH="$t/core"); sessao n bash -c "$mostra") >"$tmp/s.out" 2>"$tmp/s.err"
  conferir "sessão: sem política e sem atendente segue o aviso de hoje" \
    bash -c 'grep -qx "nenhum nenhum" "$1" && grep -q "o atendente da revisão não abriu" "$2"' _ "$tmp/s.out" "$tmp/s.err"
}

grupo_fim() {
  preparar fim
  local revisoes="$estado/revisoes" soquetes="$t/run/a" pid rc
  mkdir -p "$soquetes" "$t/config/jangada/ganchos/pos-agente-fim.d" "$t/isolador"
  # O fim de verdade: o kill-session derruba o jangada-isolar, que manda
  # SIGTERM ao atendente. O tmux falso faz só essa última parte.
  cat >"$t/bin/tmux" <<'EOF'
#!/usr/bin/env bash
case " $* " in *" kill-session "*) kill -TERM "$(cat "$FALSO_DIR/pid")" 2>/dev/null ;; esac
exit 0
EOF
  chmod +x "$t/bin/tmux"
  printf '#!/bin/sh\nshift 2\nexec "$@"\n' >"$t/isolador/jangada-isolar"; chmod +x "$t/isolador/jangada-isolar"
  gravar_registro "$revisoes/t.json" "$wt" '[{"id":"sh","binario":"python3"}]'
  jq -n --arg r "$wt" '{raiz:$r, estado:"trabalhando"}' >"$estado/agentes/t.json"
  echo forjado >"$estado/agentes/execucoes-t.jsonl"
  python3 -I -c 'import subprocess, sys, os, time
p = subprocess.Popen(["python3", "-I", "-B", *sys.argv[2:6], str(os.getpid()), sys.argv[6]], stdout=subprocess.PIPE)
assert p.stdout.readline() == b"pronto\n"
open(sys.argv[1], "w").write(str(p.pid))
p.wait()' "$t/pid" "$repo_jangada/nucleo/atendente.py" "$soquetes" t "$t/isolador/jangada-validar" "$estado" &
  pid=$!
  for _ in $(seq 50); do [[ -s "$t/pid" ]] && break; sleep 0.1; done
  env JANGADA_ISOLADO=1 JANGADA_RODAR_SOQUETE="$soquetes/rodar.sock" "$repo_jangada/bin/jangada-rodar" -- sh -c \
    'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); open("vivo", "w"); time.sleep(60)' >/dev/null 2>&1 &
  for _ in $(seq 50); do [[ -e "$wt/vivo" ]] && break; sleep 0.1; done
  # O gancho roda depois das travas soltas.
  cat >"$t/config/jangada/ganchos/pos-agente-fim.d/travas" <<EOF
#!/bin/sh
flock -n "$revisoes/travas-rodar/t.lock" flock -n "$revisoes/travas/t" touch "$t/soltas"
EOF
  chmod +x "$t/config/jangada/ganchos/pos-agente-fim.d/travas"
  fim() { env "${ambiente[@]}" FALSO_DIR="$t" "$tmp/core/bin/jangada-agente-fim" "$1" </dev/null >"$t/$1.saida" 2>&1; }
  fim t; rc=$?
  wait "$pid"
  local arquivo; arquivo="$(find "$revisoes/arquivo" -name '*.json')"
  conferir "fim: encerra com execução ativa ($rc)" [ "$rc" = 0 ]
  conferir "fim: o arquivo guarda o início e o fim da execução encerrada" bash -c \
    'jq -r ".documentos[\"revisoes/execucoes-t.jsonl\"].conteudo_base64" "$1" | base64 -d \
      | jq -es "map(.fase) == [\"inicio\", \"fim\"] and .[1].codigo == 137 and .[1].timeout == false"' _ "$arquivo"
  conferir "fim: o homônimo de agentes/ fica fora do arquivo" jq -e '.documentos | has("agentes/execucoes-t.jsonl") | not' "$arquivo"
  conferir "fim: o registro sai e a trava fica" bash -c '[ ! -e "$1/execucoes-t.jsonl" ] && [ ! -e "$1/t.json" ] && [ -f "$1/travas-rodar/t.lock" ]' _ "$revisoes"
  conferir "fim: as travas estão soltas no gancho" test -e "$t/soltas"

  # Trava que não solta: nada é arquivado nem apagado.
  gravar_registro "$revisoes/p.json" "$wt" '[{"id":"a","binario":"ls"}]' '.sessao = "p"'
  jq -n --arg r "$wt" '{raiz:$r}' >"$estado/agentes/p.json"; echo '{}' >"$revisoes/execucoes-p.jsonl"
  : >"$revisoes/travas-rodar/p.lock"
  flock "$revisoes/travas-rodar/p.lock" sleep 25 & pid=$!
  sleep 0.2; SECONDS=0; fim p; rc=$?
  conferir "fim: trava presa bloqueia depois de 15 s ($SECONDS s)" bash -c \
    '[ "$1" != 0 ] && (($2 >= 14 && $2 <= 20)) && grep -q "encerramento bloqueado" "$3"' _ "$rc" "$SECONDS" "$t/p.saida"
  conferir "fim: trava presa mantém as evidências" bash -c '[ -f "$1/p.json" ] && [ -f "$1/execucoes-p.jsonl" ] && [ -f "$2" ]' _ \
    "$revisoes" "$estado/agentes/p.json"
  kill "$pid"; wait "$pid" 2>/dev/null
  # O wait devolve o sinal do flock, morto aqui de propósito.
  return 0
}

grupo_uso() {
  local rodar="$repo_jangada/bin/jangada-rodar" rc caso
  conferir "uso: --ajuda sai com 0 fora do isolamento" bash -c '"$1" --ajuda | grep -q "^Uso: jangada-rodar"' _ "$rodar"
  for caso in "" "--listar x" "--listar --cwd a" "ID" "--" "--cwd" "--timeout 0 -- a" "--timeout x -- a" "--outra -- a" "--listar -- a"; do
    # shellcheck disable=SC2086
    JANGADA_ISOLADO=1 "$rodar" $caso >/dev/null 2>&1; rc=$?
    conferir "uso: [$caso] sai com 2" [ "$rc" = 2 ]
  done
  "$rodar" --listar >/dev/null 2>&1; rc=$?
  conferir "uso: fora do isolamento sai com 1" [ "$rc" = 1 ]
  JANGADA_ISOLADO=1 "$rodar" --listar >/dev/null 2>"$tmp/uso.err"; rc=$?
  conferir "uso: sem política sai com 1 e explica" bash -c '[ "$1" = 1 ] && grep -q "não tem política de execução" "$2"' _ "$rc" "$tmp/uso.err"
}

grupo_protocolo() {
  mkdir "$tmp/protocolo"
  python3 -I -B - "$repo_jangada" "$tmp/protocolo" <<'PY'
import concurrent.futures, fcntl, importlib.util, json, os, pathlib, signal, socket, subprocess, sys, time

repo, tmp = map(pathlib.Path, sys.argv[1:])
modulo = repo / 'nucleo/atendente.py'
spec = importlib.util.spec_from_file_location('atendente', modulo)
at = importlib.util.module_from_spec(spec)
spec.loader.exec_module(at)
politica = at.politica_projeto
SHA = 'a' * 40


class Caso:
    """Uma sessão com atendente próprio, isolador e validar falsos."""

    def __init__(self, nome, regras=None, validar='exit 0', motorista=None, muda=None, antes=None, **limites):
        self.t = tmp / nome
        self.wt, self.estado, self.s = self.t / 'wt', self.t / 'estado', self.t / 's'
        for p in (self.wt / 'sub', self.estado / 'revisoes', self.s, self.t / 'bin'):
            p.mkdir(parents=True)
        self.revisoes = self.estado / 'revisoes'
        self.log = self.revisoes / 'execucoes-t.jsonl'
        for arquivo, texto in (('jangada-isolar', '[ "$1 $2" = "--p3 --" ] || exit 99\nshift 2\nexec "$@"'),
                               ('jangada-validar', validar)):
            (self.t / 'bin' / arquivo).write_text('#!/bin/sh\n' + texto + '\n')
            (self.t / 'bin' / arquivo).chmod(0o755)
        p = politica.conferir({'versao': 1, 'raiz': str(self.wt), **limites,
                               'executar': [{'id': 'py', 'binario': 'python3'}] if regras is None else regras}, self.wt)
        self.registro = {'sessao': 't', 'raiz': str(self.wt), 'execucao': 'exe-1',
                         'politica_sessao': p, 'politica_sha256': politica.resumo(p)}
        if muda:
            muda(self.registro)
        (self.revisoes / 't.json').write_text(json.dumps(self.registro))
        if antes:
            antes(self)
        self.p = subprocess.Popen(
            ['python3', '-I', '-B', *(['-c', motorista] if motorista else []), str(modulo), str(self.s), 't',
             str(self.t / 'bin/jangada-validar'), str(os.getpid()), str(self.estado)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=dict(os.environ, JANGADA_SESSAO='herdada', JANGADA_ISOLADO='1', JANGADA_VALIDAR_SOQUETE='x', JANGADA_RODAR_SOQUETE='x'))
        self.partida = self.p.stdout.readline().strip()

    def conectar(self, bruto, nome='rodar.sock'):
        con = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        con.settimeout(30)
        con.connect(str(self.s / nome))
        con.sendall(bruto if isinstance(bruto, bytes) else json.dumps(bruto).encode() + b'\n')
        return con

    def pedir(self, bruto):
        with self.conectar(bruto) as con:
            return json.loads(con.makefile('rb').readline() or 'null')

    def py(self, codigo, *args, sub='', prazo=30):
        return dict(acao='executar', id='py', args=['-c', codigo, *args], cwd_rel=sub, timeout_s=prazo)

    def linhas(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def esperar(self, nome):
        ate(lambda: (self.wt / nome).exists() and (self.wt / nome).read_text())
        return int((self.wt / nome).read_text())

    def fim(self, *sinais):
        for s in sinais or (signal.SIGTERM,):
            self.p.send_signal(s)
            time.sleep(0.02)
        self.p.wait(15)


def ate(condicao, prazo=10):
    limite = time.monotonic() + prazo
    while time.monotonic() < limite:
        if condicao():
            return True
        time.sleep(0.02)
    return False


def morto(pid):
    try:
        return pathlib.Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0] == 'Z'
    except (FileNotFoundError, ProcessLookupError):
        return True


TEIMOSO = ('import os,signal,sys,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); '
           'open(sys.argv[1],"w").write(str(os.getpid())); time.sleep(60)')
OBEDIENTE = 'import os,sys,time; open(sys.argv[1],"w").write(str(os.getpid())); time.sleep(60)'


def caso_execucao():
    c = Caso('execucao', [{'id': 'py', 'binario': 'python3', 'prefixo_obrigatorio': ['-B'], 'proibir_flags': ['--perigo', '-x']},
                          {'id': 'sc', 'script_relativo': 'sub/s.sh'}])
    (c.wt / 'sub/s.sh').write_text('#!/bin/sh\npwd; printf "%s|" "$@"; exit 4\n')
    (c.wt / 'sub/s.sh').chmod(0o755)
    r = c.pedir({'acao': 'listar'})
    yield 'listar devolve as regras e os limites', r['ok'] and [x['comando'] for x in r['regras']] == [
        ['python3', '-B'], [f'{c.wt}/sub/s.sh']] and r['timeout_max_s'] == 180
    r = c.pedir(dict(acao='executar', id='sc', args=['a b', '$(id)', ';', ''], cwd_rel='sub', timeout_s=9))
    yield 'o script roda na subpasta, com os argumentos literais e o código dele', r == dict(
        ok=True, codigo=4, saida=f'{c.wt}/sub\na b|$(id)|;||', erros='', cortado=False, timeout=False)
    r = c.pedir(c.py('import os,sys; print(sorted(k for k in os.environ if k in sys.argv[1:]), os.getpgid(0) != int(sys.argv[1]), '
                     'os.read(0, 1), file=sys.stderr)', str(os.getpgid(c.p.pid)), *at.FORA_DA_EXECUCAO))
    yield 'entrada vazia, grupo próprio e ambiente sem a sessão', r['erros'] == "[] True b''\n"
    l = c.linhas()
    yield 'cada execução tem início e fim, com os campos do contrato', len(l) == 4 and l[0] == dict(
        data=l[0]['data'], sessao='t', execucao='exe-1', numero=1, fase='inicio', id='sc',
        argv=[f'{c.wt}/sub/s.sh', 'a b', '$(id)', ';', ''], cwd_rel='sub') and l[1] == dict(
        l[0], fase='fim', data=l[1]['data'], codigo=4, duracao_ms=l[1]['duracao_ms'], cortado=False, timeout=False)
    yield 'o registro e a trava são 0600', all(p.stat().st_mode & 0o777 == 0o600 for p in (c.log, c.revisoes / 'travas-rodar/t.lock'))
    outra = dict(c.registro['politica_sessao'], executar=[{'id': 'novo', 'binario': 'ls'}])
    (c.revisoes / 't.json').write_text(json.dumps(dict(c.registro, politica_sessao=outra)))
    yield 'a política trocada em disco não vale na sessão aberta', [x['id'] for x in c.pedir({'acao': 'listar'})['regras']] == ['py', 'sc']
    c.fim()
    yield 'o atendente apaga os soquetes e a pasta', c.p.returncode == 0 and not c.s.exists()
    c.s.mkdir()
    (c.revisoes / 't.json').write_text(json.dumps(c.registro))
    c.p = subprocess.Popen(c.p.args, stdout=subprocess.PIPE, text=True)
    c.p.stdout.readline()
    c.pedir(c.py('0'))
    yield 'o número continua na reabertura', c.linhas()[-1]['numero'] == 3
    c.fim()


def caso_recusas():
    c = Caso('recusas', [{'id': 'py', 'binario': 'python3', 'proibir_flags': ['--perigo']}])
    bom = c.py('open("rodou","w")')
    ruins = {
        'sem JSON': b'{\n', 'fora do UTF-8': b'{"acao":"listar\xff"}\n', 'chave repetida': b'{"acao":"listar","acao":"listar"}\n',
        'chave extra': dict(bom, extra=1), 'listar com extra': {'acao': 'listar', 'id': 'py'}, 'lista no lugar do objeto': [],
        'acao desconhecida': {'acao': 'x'}, 'acao que não é texto': {'acao': []},
        'chave ausente': {k: v for k, v in bom.items() if k != 'timeout_s'}, 'duas linhas': json.dumps(bom).encode() + b'\n{}\n',
        'mais de 16 KiB': dict(bom, args=['a' * 16384]), 'mais de 16 KiB sem quebra': b'a' * 20000,
        'id fora da política': dict(bom, id='ls'), 'id que não é texto': dict(bom, id=['py']), 'NUL': dict(bom, args=['a\0b']),
        'substituto solto': dict(bom, args=['\ud800']), 'args que não é lista': dict(bom, args='a'), 'args com número': dict(bom, args=[1]),
        'timeout zero': dict(bom, timeout_s=0), 'timeout booleano': dict(bom, timeout_s=True), 'timeout texto': dict(bom, timeout_s='1'),
        'flag proibida': dict(bom, args=['--perigo=1']),
        **{f'cwd_rel {s!r}': dict(bom, cwd_rel=s) for s in ('/', '/tmp', '..', 'a/../b', './a', 'a//b', 'a/', '-', 'a\0', 1, None)}}
    respostas = {n: c.pedir(b) for n, b in ruins.items()}
    erradas = [n for n, r in respostas.items() if not r or r['ok'] or r['erro'] != 'RECUSADO']
    yield f'{len(ruins)} pedidos inválidos são recusados {erradas or ""}', not erradas
    yield 'nenhuma recusa executa nem registra', not (c.wt / 'rodou').exists() and not c.linhas()
    # O prazo é do pedido inteiro, não de cada pedaço.
    con, inicio = c.conectar(b'{'), time.monotonic()
    for _ in range(4):
        time.sleep(1)
        con.sendall(b' ')
    r = json.loads(con.makefile('rb').readline())
    yield 'pedido em pedaços vence em 5 s', not r['ok'] and 4.5 < time.monotonic() - inicio < 6.5
    c.fim()


def caso_flags():
    f = at.flag_proibida
    sim = [('--perigo', a) for a in ('--perigo', '--perigo=1', '--per', '--per=1', '-perigo', '-pe', '--perigo=')]
    sim += [('-x', a) for a in ('-x', '-xvf', '-vxf', '-xvalor', '-x=1', '--x')]
    sim += [('-exec', a) for a in ('-exec', '--exec', '-exec=1', '-ex', '-execfoo')]
    sim += [('saida', a) for a in ('saida', '--saida', 'saida=1', '--sai')] + [('--a_b', '--a-b'), ('--perigo=1', '--perigo=2')]
    nao = [('--perigo', a) for a in ('perigo', '--perigoso', '--outra', '-p', '-', '--', 'arquivo', '')]
    nao += [('-x', a) for a in ('x', '-v', '--extra', '-', 'max')] + [('', '-a'), ('-', '-a'), ('--', '--a'), ('saida', 'saidas')]
    erros = [p for p in sim if f(p[1], [p[0]]) is None] + [p for p in nao if f(p[1], [p[0]]) is not None]
    yield f'proibir_flags: exata, com valor, abreviada, agrupada e colada {erros or ""}', not erros


def caso_uma_por_vez():
    c = Caso('ocupado', validar='echo revisou; exit 3')
    con = c.conectar(c.py(OBEDIENTE, 'pid'))
    pid = c.esperar('pid')
    yield 'a segunda execução recebe OCUPADO', c.pedir(c.py('0')) == dict(
        ok=False, erro='OCUPADO', motivo='outra execução desta sessão está em curso')
    cliente = subprocess.run([repo / 'bin/jangada-rodar', '--', 'py', '-c', '0'], capture_output=True, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, JANGADA_ISOLADO='1', JANGADA_RODAR_SOQUETE=str(c.s / 'rodar.sock')))
    yield 'o jangada-rodar sai com 75', cliente.returncode == 75
    with c.conectar(SHA.encode() + b'\n', 'soquete') as rev:
        rev.shutdown(socket.SHUT_WR)
        yield 'a revisão é atendida durante a execução', rev.makefile().read() == (
            'ACEITO\n{"codigo": 3, "saida": "revisou\\n", "erros": ""}\n')
    con.close()
    yield 'desconectar encerra a execução', ate(lambda: morto(pid), 3) and ate(lambda: len(c.linhas()) == 2)
    yield 'a desistência fica no registro sem prazo vencido', c.linhas()[1]['codigo'] == 143 and not c.linhas()[1]['timeout']
    yield 'depois dela outra execução entra', c.pedir(c.py('0'))['codigo'] == 0
    c.fim()


def caso_prazo():
    c = Caso('prazo', timeout_max_s=1)
    # O filho do comando também ignora o SIGTERM e fica no grupo.
    codigo = 'import subprocess,sys; subprocess.Popen([sys.executable,"-c",sys.argv[1],"neto"]); exec(sys.argv[1].replace("argv[1]","argv[2]"))'
    inicio = time.monotonic()
    r = c.pedir(c.py(codigo, TEIMOSO, 'pid', prazo=500))
    gasto = time.monotonic() - inicio
    yield 'vale o prazo da política, e quem ignora SIGTERM morre 3 s depois', r['timeout'] and r['codigo'] == 137 and 3.9 < gasto < 5.5
    yield 'o grupo inteiro morre', morto(c.esperar('pid')) and morto(c.esperar('neto'))
    yield 'o prazo vencido fica no registro', c.linhas()[1]['timeout'] and c.linhas()[1]['duracao_ms'] >= 3900
    cliente = subprocess.run([repo / 'bin/jangada-rodar', '--timeout', '1', '--', 'py', '-c', 'import time; print("a", flush=True); time.sleep(9)'],
                             capture_output=True, stdin=subprocess.DEVNULL, text=True,
                             env=dict(os.environ, JANGADA_ISOLADO='1', JANGADA_RODAR_SOQUETE=str(c.s / 'rodar.sock')))
    yield 'o jangada-rodar sai com 124 e repassa o que saiu', cliente.returncode == 124 and cliente.stdout == 'a\n'
    r = c.pedir(c.py('import subprocess; subprocess.Popen(["sleep","50"])'))
    yield 'filho deixado em segundo plano não segura a resposta', r['codigo'] == 0 and not r['timeout']
    c.fim()


def caso_saida():
    c = Caso('saida', saida_max_bytes=1024)
    r = c.pedir(c.py('import sys\nfor _ in range(3000): sys.stdout.write("x" * 65536)\nprint("fim"); print("e", file=sys.stderr)'))
    memoria = int(next(l for l in pathlib.Path(f'/proc/{c.p.pid}/status').read_text().splitlines() if l.startswith('VmHWM')).split()[1])
    yield f'fica o final de cada fluxo, sem acumular 190 MiB ({memoria} KiB)', (
        len(r['saida']) == 1024 and r['saida'].endswith('xfim\n') and r['erros'] == 'e\n' and r['cortado'] and memoria < 60000)
    r = c.pedir(c.py('import sys; sys.stdout.buffer.write(b"\\xff" + b"a" * 1023)'))
    yield 'no limite exato não há corte, e byte inválido não derruba', not r['cortado'] and r['saida'] == '\ufffd' + 'a' * 1023
    cliente = subprocess.run([repo / 'bin/jangada-rodar', '--', 'py', '-c', 'print("a" * 3000); exit(6)'], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, env=dict(os.environ, JANGADA_ISOLADO='1', JANGADA_RODAR_SOQUETE=str(c.s / 'rodar.sock')))
    yield 'o jangada-rodar repassa o código e avisa o corte', cliente.returncode == 6 and 'saída cortada' in cliente.stderr
    c.fim()


def caso_teto():
    teto = 4 * 1024 * 1024
    c = Caso('teto', antes=lambda c: c.log.write_bytes(b'x' * 100))
    c.pedir(c.py('0'))
    inicio, fim = c.log.read_text().splitlines()[1:]
    yield 'linha interrompida antes não emenda na seguinte', json.loads(inicio)['fase'] == 'inicio' and json.loads(fim)['numero'] == 1
    pedido, argv = c.py('0'), ['python3', '-c', '0']
    c.fim()
    registro = at.Execucoes(c.estado, 't', 'exe-1')
    registro.numero += 1
    par = len(registro.montar('inicio', pedido, argv)) + len(
        registro.montar('fim', pedido, argv, codigo=None, duracao_ms=10 ** 12, cortado=False, timeout=False))
    registro.numero -= 1
    os.ftruncate(registro.fd, teto - par + 1)
    try:
        registro.iniciar(pedido, argv)
        yield 'sem lugar para o pior fim, não executa', False
    except at.Recusa as r:
        yield 'sem lugar para o pior fim, não executa', '4 MiB' in str(r) and c.log.stat().st_size == teto - par + 1
    os.ftruncate(registro.fd, teto - par)
    registro.iniciar(pedido, argv)
    yield 'com lugar exato, executa e o fim cabe', registro.terminar(
        pedido, argv, codigo=255, duracao_ms=600000, cortado=False, timeout=False) and c.log.stat().st_size <= teto
    leitura = os.open(c.log, os.O_RDONLY)
    os.dup2(leitura, registro.fd)
    os.truncate(c.log, 0)
    try:
        registro.iniciar(pedido, argv)
        yield 'sem gravar o início, não executa', False
    except at.Recusa as r:
        yield 'sem gravar o início, não executa', 'nada foi executado' in str(r)


def caso_partida():
    alvo = tmp / 'alheio'
    alvo.write_text('intacto')
    c = Caso('log-link', antes=lambda c: c.log.symlink_to(alvo))
    yield 'registro que é link impede o pronto', c.partida != 'pronto' and c.p.wait(5) == 1 and alvo.read_text() == 'intacto'
    c = Caso('trava-link', antes=lambda c: ((c.revisoes / 'travas-rodar').mkdir(), (c.revisoes / 'travas-rodar/t.lock').symlink_to(alvo)))
    yield 'trava que é link impede o pronto', c.partida != 'pronto' and c.p.wait(5) == 1

    def prender(c):
        (c.revisoes / 'travas-rodar').mkdir()
        c.preso = open(c.revisoes / 'travas-rodar/t.lock', 'w')
        fcntl.flock(c.preso, fcntl.LOCK_EX)
    inicio = time.monotonic()
    c = Caso('trava-presa', antes=prender)
    yield 'trava de outro atendente impede o pronto em 3 s', 'trava' in c.partida and 2.8 < time.monotonic() - inicio < 5 and c.p.wait(5) == 1
    c = Caso('hash', muda=lambda r: r.update(politica_sha256='0' * 64))
    yield 'política que não confere impede o pronto', 'hash' in c.partida and c.p.wait(5) == 1
    for nome, muda, antes in (
            ('vazia', lambda r: r.update((lambda p: {'politica_sessao': p, 'politica_sha256': politica.resumo(p)})(
                dict(r['politica_sessao'], executar=[]))), None),
            ('sem', lambda r: (r.pop('politica_sessao'), r.pop('politica_sha256')), None),
            ('ilegivel', None, lambda c: (c.revisoes / 't.json').write_text('{')),
            ('grande', None, lambda c: (c.revisoes / 't.json').write_text(json.dumps(c.registro) + ' ' * 1048576)),
            ('link', None, lambda c: ((c.revisoes / 't.json').rename(c.t / 'r.json'), (c.revisoes / 't.json').symlink_to(c.t / 'r.json')))):
        c = Caso('p-' + nome, muda=muda, antes=antes)
        yield f'registro {nome}: só a revisão, como antes', c.partida == 'pronto' and sorted(
            p.name for p in c.s.iterdir()) == ['soquete'] and not (c.revisoes / 'travas-rodar').exists()
        c.fim()
    c = Caso('worktree', muda=lambda r: r.update(worktree=str(r['raiz']) + '/sub'))
    yield 'a pasta da tarefa é o worktree do registro', c.pedir(c.py('import os; print(os.getcwd())'))['saida'] == f'{c.wt}/sub\n'
    c.fim()


def caso_encerramento():
    revisor = f"exec python3 -c '{TEIMOSO}' {tmp}/encerra/wt/revisor"
    c = Caso('encerra', validar=revisor)
    con = c.conectar(c.py(TEIMOSO, 'pid'))
    rev = c.conectar(SHA.encode() + b'\n', 'soquete')
    rev.shutdown(socket.SHUT_WR)
    pids = [c.esperar('pid'), c.esperar('revisor')]
    trava = open(c.revisoes / 'travas-rodar/t.lock')
    inicio = time.monotonic()
    # Dois sinais seguidos: o segundo chega com o encerramento em curso.
    c.p.send_signal(signal.SIGTERM)
    time.sleep(0.3)
    c.p.send_signal(signal.SIGHUP)
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        presa = False
    except BlockingIOError:
        presa = True
    fcntl.flock(trava, fcntl.LOCK_EX)
    gasto = time.monotonic() - inicio
    linhas = c.linhas()
    yield 'revisão e execução que ignoram SIGTERM morrem juntas em 3 s', all(map(morto, pids)) and 2.8 < gasto < 5
    yield 'a trava só solta depois da linha final', presa and [l['fase'] for l in linhas] == ['inicio', 'fim'] and linhas[1]['codigo'] == 137
    yield 'dois sinais seguidos encerram uma vez só', c.p.wait(5) == 0 and not c.s.exists()
    con.close()
    rev.close()


def caso_pedido_continuo():
    # Módulo próprio, com o prazo de 5 s reduzido. A conexão falsa sempre tem
    # bytes a entregar: o resultado não depende do ritmo da máquina.
    outro = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(outro)
    outro.PRAZO_PEDIDO = 0.3
    linha = b'{"acao":"listar"}\n'

    class Conexao:
        def __init__(self, fim, pausa):
            self.fim, self.pausa = time.monotonic() + fim, pausa

        def settimeout(self, _):
            pass

        def recv(self, _):
            time.sleep(self.pausa)
            return linha if time.monotonic() >= self.fim else b' '

    def ler(*args):
        try:
            return outro.ler_linha(Conexao(*args)).strip() == linha.strip()
        except outro.Recusa as r:
            return str(r)
    yield 'envio contínuo que termina no prazo é aceito', ler(0.05, 0.0005) is True
    yield 'envio contínuo não estende o prazo do pedido', ler(0.6, 0.0005) == 'pedido incompleto em 5 s'
    yield 'linha completa entregue depois do prazo é recusada', ler(0, 0.4) == 'pedido incompleto em 5 s'


def caso_resto_da_revisao():
    # O líder morre no SIGTERM. Dos filhos, um ignora o sinal e o outro limpa
    # antes de sair; nenhum segura a saída da revisão.
    limpa = ('import os,signal,sys,time; signal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.5), '
             'open(sys.argv[2],"w").write("1"), os._exit(0))); open(sys.argv[1],"w").write(str(os.getpid())); time.sleep(60)')
    wt = tmp / 'resto/wt'
    c = Caso('resto', validar=f"python3 -c '{TEIMOSO}' {wt}/teimoso >/dev/null 2>&1 &\n"
             f"python3 -c '{limpa}' {wt}/limpa {wt}/limpou >/dev/null 2>&1 &\nwait")
    rev = c.conectar(SHA.encode() + b'\n', 'soquete')
    rev.shutdown(socket.SHUT_WR)
    pids = [c.esperar('teimoso'), c.esperar('limpa')]
    inicio = time.monotonic()
    c.fim()
    gasto = time.monotonic() - inicio
    yield 'o que resta do grupo da revisão recebe SIGKILL 3 s depois', all(
        ate(lambda p=p: morto(p), 1) for p in pids) and 2.8 < gasto < 5
    yield 'antes dele, o resto do grupo pode limpar', (c.wt / 'limpou').exists()
    rev.close()


def caso_fim_lento():
    # Relógio encurtado: toda espera de trava com prazo vence 20 vezes antes,
    # e o 1 s de atraso na linha final equivale a 20 s de disco parado.
    motorista = '''
import os, runpy, sys, threading, time
original, gravar = threading.Lock, os.write
class Trava:
    def __init__(self):
        self.t = original()
        self.release, self.locked = self.t.release, self.t.locked
    def acquire(self, blocking=True, timeout=-1):
        return self.t.acquire(blocking, timeout / 20 if timeout > 0 else timeout)
    def __enter__(self):
        return self.t.__enter__()
    def __exit__(self, *a):
        return self.t.__exit__(*a)
def lento(fd, dados):
    if b'"fase": "fim"' in dados:
        open(sys.argv[1] + "/../gravando", "w").close()
        time.sleep(1)
    return gravar(fd, dados)
threading.Lock, os.write = Trava, lento
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''
    c = Caso('fim-lento', motorista=motorista)
    con = c.conectar(c.py(OBEDIENTE, 'pid'))
    c.esperar('pid')
    trava = open(c.revisoes / 'travas-rodar/t.lock')
    c.p.send_signal(signal.SIGTERM)
    gravando = ate(lambda: (c.t / 'gravando').exists())
    fcntl.flock(trava, fcntl.LOCK_EX)
    yield 'a trava espera a linha final, por mais que ela demore', gravando and [
        l['fase'] for l in c.linhas()] == ['inicio', 'fim']
    yield 'depois dela o atendente sai', c.p.wait(5) == 0 and not c.s.exists()
    con.close()


def caso_sinal_na_criacao():
    # O sinal chega com o filho já criado e ainda não devolvido pelo Popen.
    motorista = '''
import os, signal, subprocess, sys, time, runpy
original = subprocess.Popen
class Popen(original):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.5)
subprocess.Popen = Popen
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''
    c = Caso('criacao', motorista=motorista)
    con = c.conectar(c.py(OBEDIENTE, 'pid'))
    yield 'sinal na criação do filho: o atendente sai', c.p.wait(10) == 0
    pid = c.wt / 'pid'
    yield 'sinal na criação do filho: ele não sobra', not pid.exists() or not pid.read_text() or morto(int(pid.read_text()))
    yield 'sinal na criação do filho: o fim é registrado', [l['fase'] for l in c.linhas()] == ['inicio', 'fim']
    con.close()


def caso_pai_morto():
    # O pai é o jangada-isolar; morto por SIGKILL, ele não avisa o atendente.
    c = Caso('pai')
    c.fim()
    c.s.mkdir()
    pai = subprocess.Popen(['python3', '-I', '-c', 'import os,subprocess,sys,time\n'
                            'subprocess.Popen([*sys.argv[1:8], str(os.getpid()), sys.argv[8]])\ntime.sleep(60)',
                            'python3', '-I', '-B', str(modulo), str(c.s), 't', str(c.t / 'bin/jangada-validar'), str(c.estado)],
                           stdout=subprocess.PIPE)
    pronto = pai.stdout.readline() == b'pronto\n'
    con = c.conectar(c.py(OBEDIENTE, 'pid'))
    pid = c.esperar('pid')
    pai.kill()
    pai.wait()
    yield 'com o pai morto por SIGKILL, a execução acaba e o fim é registrado', (
        pronto and ate(lambda: morto(pid) and not c.s.exists()) and [l['fase'] for l in c.linhas()] == ['inicio', 'fim'])
    con.close()


def rodar(caso):
    try:
        return [(caso.__name__[5:], d, bool(certo)) for d, certo in caso()]
    except Exception as erro:
        import traceback
        return [(caso.__name__[5:], 'exceção: ' + traceback.format_exc().replace('\n', ' | '), False)]


casos = [v for n, v in list(globals().items()) if n.startswith('caso_')]
with concurrent.futures.ThreadPoolExecutor(len(casos)) as fila:
    for achados in fila.map(rodar, casos):
        for grupo, descricao, certo in achados:
            print(('ok    ' if certo else 'FALHA ') + f'{grupo}: {descricao}')
PY
}

grupos=(uso protocolo)
if bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --unshare-pid --unshare-net true 2>/dev/null; then
  grupos+=(p3 sessao fim)
else
  pular "p3, sessão e fim: bwrap não cria namespace aqui" | tee "$tmp/saida.bwrap"
fi
for g in "${grupos[@]}"; do ( "grupo_$g" >"$tmp/saida.$g" 2>"$tmp/erro.$g"; echo $? >"$tmp/codigo.$g" ) & done
wait
falhas="$(cat "$tmp"/saida.* | grep -c '^FALHA')"
for g in "${grupos[@]}"; do
  cat "$tmp/saida.$g"
  # Grupo que parou no meio não pode passar por falta de linha. Sem o arquivo,
  # o próprio subshell morreu.
  codigo="$(cat "$tmp/codigo.$g" 2>/dev/null || echo ausente)"
  if [[ "$codigo" != 0 ]] || ! grep -q '^ok' "$tmp/saida.$g"; then
    falha "$g: o grupo não chegou ao fim (código $codigo)"
    falhas=$((falhas + 1))
  elif ! grep -q '^FALHA' "$tmp/saida.$g"; then
    continue
  fi
  sed 's/^/      /' "$tmp/erro.$g"
done
if ((falhas)); then
  echo "$falhas falha(s)"
  exit 1
fi
echo "rodar: ok"
