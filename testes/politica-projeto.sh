#!/usr/bin/env bash
# Confere a leitura restrita e a vinculação da política congelada ao projeto.
set -euo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.."
python3 -I -B - "$PWD" <<'PY'
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("politica", base / "nucleo/politica.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
n = 0

def recusa(funcao, *args):
    global n
    try:
        funcao(*args)
    except (ValueError, OSError, TypeError):
        n += 1
        return
    raise AssertionError(f"recusa esperada: {args!r}")

# Algumas versões do Python decodificam listas profundas sem recursão.
loads_original = p.json.loads
def recursao(*args, **kwargs):
    raise RecursionError()
try:
    p.json.loads = recursao
    try:
        p.decodificar(b"{}")
    except ValueError as erro:
        assert "aninhamento" in str(erro)
    else:
        raise AssertionError("RecursionError deveria virar erro de política")
finally:
    p.json.loads = loads_original

with tempfile.TemporaryDirectory() as t:
    config = Path(t) / "config"
    projeto = Path(t) / "app"
    projeto.mkdir()
    politica = {"versao": 1, "raiz": str(projeto)}
    assert p.ler(config, "app", projeto) == {}
    config.mkdir()
    pasta = config / "projetos"
    pasta.mkdir()
    arquivo = pasta / "app.json"
    def gravar(obj):
        arquivo.write_text(json.dumps(obj), encoding="utf-8")
        arquivo.chmod(0o600)
    gravar(politica)
    completa = p.ler(config, "app", projeto)
    assert completa["politica_sessao"] == dict(politica, mediacao=False, timeout_max_s=180,
                                               saida_max_bytes=262144, executar=[])
    for slug in ("", ".", "..", "../app", "a/b", "a\n"):
        recusa(p.ler, config, slug, projeto)
    for obj in ([], {}, dict(politica, versao=True), dict(politica, versao=2),
                dict(politica, extra=0), dict(politica, raiz="."), dict(politica, mediacao=1),
                dict(politica, raiz=str(Path(t)/"outro"))):
        gravar(obj)
        recusa(p.ler, config, "app", projeto)
    for campo, valores in {"timeout_max_s": [True, 0, 601, 1.5, "180"],
                           "saida_max_bytes": [True, 1023, 1048577],
                           "executar": [False, {}, [dict(id="a", binario="ls")]*65]}.items():
        for valor in valores:
            gravar(dict(politica, **{campo: valor}))
            recusa(p.ler, config, "app", projeto)
    for nome in sorted(p.RECUSADOS | {"jangada", "jangada-qualquer", "hyprctl", "systemctl", "loginctl", ".", "..", "/bin/ls"}):
        recusa(p.conferir, dict(politica, executar=[dict(id="a", binario=nome)]), projeto)
    regras_ruins = [{}, dict(id=""), dict(id="x"*65, binario="ls"),
                    dict(id="a", binario="ls", script_relativo="a"),
                    dict(id="a", binario="ls", extra=0),
                    dict(id="a", binario="ls", argumentos_obrigatorios=["x"])]
    for campo in ("prefixo_obrigatorio", "proibir_flags", "argumentos_obrigatorios"):
        for valor in ("a", [1], ["a\n"], ["\x7f"], ["\u0085"]):
            regras_ruins.append(dict(id="a", binario="ls", **{campo: valor}))
    for script in ("", "/a", "a/", "a//b", "./a", "a/../b", "a/./b", "a\n"):
        regras_ruins.append(dict(id="a", script_relativo=script))
    for regra in regras_ruins:
        recusa(p.conferir, dict(politica, executar=[regra]), projeto)
    recusa(p.conferir, dict(politica, executar=[dict(id="a", binario="ls")]*2), projeto)
    for dados in (b'{"versao":1,"versao":1}', b'{"executar":[{"id":"a","id":"b"}]}', b'\xff', b'NaN', b'{' , b' '*65537):
        arquivo.write_bytes(dados)
        recusa(p.ler, config, "app", projeto, True, True)
    gravar(politica)
    arquivo.chmod(0o620)
    recusa(p.ler, config, "app", projeto)
    arquivo.chmod(0o600)
    pasta.chmod(0o722)
    recusa(p.ler, config, "app", projeto)
    pasta.chmod(0o700)
    os.link(arquivo, pasta / "ligacao")
    recusa(p.ler, config, "app", projeto)
    (pasta / "ligacao").unlink()
    arquivo.unlink()
    arquivo.symlink_to(projeto / "ausente")
    recusa(p.ler, config, "app", projeto)
    arquivo.unlink()
    os.mkfifo(arquivo)
    resultado = subprocess.run(["python3", "-I", "-B", str(base/"nucleo/politica.py"),
                               "ler", str(config), "app", str(projeto)], timeout=3, capture_output=True)
    assert resultado.returncode != 0
    arquivo.unlink()
    pasta.rmdir()
    pasta.symlink_to(projeto, target_is_directory=True)
    recusa(p.ler, config, "app", projeto)
    pasta.unlink()
    pasta.mkdir()
    link = Path(t)/"config-link"
    link.symlink_to(config, target_is_directory=True)
    assert p.ler(link, "app", projeto) == {}
    pasta.rmdir()
    assert p.ler(link, "app", projeto) == {}
    pasta.mkdir()
    gravar(politica)
    assert p.ler(link, "app", projeto) == p.ler(config, "app", projeto)
    config.chmod(0o722)
    recusa(p.ler, link, "app", projeto)
    config.chmod(0o700)
    nao_pasta = Path(t)/"config-arquivo"
    nao_pasta.touch()
    assert p.ler(nao_pasta, "app", projeto) == {}
    gravar(politica)
    uid_original = os.getuid
    try:
        p.os.getuid = lambda: uid_original() + 1
        recusa(p.ler, config, "app", projeto)
        with arquivo.open("rb") as f:
            recusa(p.seguro, f.fileno())
    finally:
        p.os.getuid = uid_original
    gravar(dict(politica, mediacao=True, executar=[dict(id="a", binario="python3"),
                                                 dict(id="b", script_relativo="testes/verificar.sh")]))
    congelada = p.ler(config, "app", projeto)
    for sm, sp in ((True, False), (False, True), (True, True)):
        nova = p.ler(config, "app", projeto, sm, sp)["politica_sessao"]
        assert nova["mediacao"] == (not sm)
        assert bool(nova["executar"]) == (not sp)
    registro = dict(congelada, raiz=str(projeto), worktree="", agente="claude")
    assert p.conferir_congelada(registro)
    gravar(politica)
    assert p.conferir_congelada(registro)
    for chave in ("politica_sessao", "politica_sha256"):
        ruim = dict(registro)
        del ruim[chave]
        recusa(p.conferir_congelada, ruim)
    recusa(p.conferir_congelada, dict(registro, politica_sha256="0"*64))
    recusa(p.conferir_congelada, dict(registro, raiz=str(Path(t)/"outro")))
    ruim = copy.deepcopy(registro)
    ruim["politica_sessao"]["timeout_max_s"] = True
    ruim["politica_sha256"] = p.resumo(ruim["politica_sessao"])
    recusa(p.conferir_congelada, ruim)
    protegido = Path(t)/"sessao.json"
    protegido.write_text(json.dumps(registro))
    recusa(p.conferir_registro, protegido, projeto, "codex", "")
    recusa(p.conferir_registro, protegido, projeto, "claude", "outro")
    p.conferir_registro(protegido, projeto, "claude", "")
    recusa(p.conferir_registro, protegido, Path(t)/"outro", "claude", "")
    protegido.write_text("{")
    p.conferir_registro(protegido, projeto, "claude", "")
    protegido.unlink()
    protegido.symlink_to(arquivo)
    p.conferir_registro(protegido, projeto, "claude", "")
    protegido.unlink()
    protegido.mkdir()
    p.conferir_registro(protegido, projeto, "claude", "")
    protegido.rmdir()
    aninhado = b'['*2000 + b'0' + b']'*2000
    for comando, destino, argumentos in (
        ("ler", arquivo, [str(config), "app", str(projeto)]),
        ("conferir", protegido, [str(protegido), str(projeto), "claude", ""]),
    ):
        destino.write_bytes(aninhado)
        resultado = subprocess.run(["python3", "-I", "-B", str(base/"nucleo/politica.py"),
                                   comando, *argumentos], capture_output=True, timeout=3)
        if comando == "ler":
            assert resultado.returncode == 1
            assert "política de projeto".encode() in resultado.stderr
        assert b"Traceback" not in resultado.stderr, resultado.stderr
    protegido.unlink()
    p.conferir_registro(protegido, projeto, "claude", "")
print(f"ok: política, {n} recusas e conferências de padrões, redução e congelamento")
PY

repo_jangada="$PWD"
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; fi; }
jqok() { jq -e "$@" >/dev/null 2>&1; }

tmp="$(realpath "$(mktemp -d)")"
sock="$(mktemp -d /tmp/jangada-agy-tmux-XXXXXX)"
tmp_outro_fs=""
tmux_real="$(command -v tmux)"
trap 'env -u TMUX TMUX_TMPDIR="$sock" "$tmux_real" -L jangada kill-server >/dev/null 2>&1 || true; rm -rf "$tmp" "$sock"; [[ -z "$tmp_outro_fs" ]] || rm -rf "$tmp_outro_fs"' EXIT
core="$tmp/core"; estado="$tmp/state/jangada"; raiz="$tmp/projetos/app"
wts="$tmp/home/.local/share/jangada-worktrees/app"
perfis="$tmp/config/jangada/agentes"
mkdir -p "$core/bin" "$tmp/bin" "$tmp/home" "$perfis" "$estado/contas/conta1" "$estado/contas/conta2" "$raiz"

for f in "$repo_jangada"/*; do
  case "${f##*/}" in bin | orquestracao) ;; *) ln -s "$f" "$core/${f##*/}" ;; esac
done
for f in "$repo_jangada"/bin/*; do ln -s "$f" "$core/bin/${f##*/}"; done
cp -R "$repo_jangada/orquestracao" "$core/orquestracao"
printf 'import os, sys\nsys.exit(1 if os.environ.get("FALSO_CONFIANCA_FALHAR") == "1" else 0)\n' >"$core/orquestracao/confianca.py"
rm "$core/bin/jangada-isolar" "$core/bin/jangada-projeto"
cat >"$core/bin/jangada-projeto" <<'EOF'
#!/usr/bin/env bash
if [[ " $* " == *" sessao-abortar "* ]]; then
  printf '%s\n' "$*" >>"$FALSO_DIR/projeto.abortado"
  exit 0
fi
echo '{"execucao":"exe-0123456789abcdef"}'
EOF
cat >"$core/bin/jangada-isolar" <<'EOF'
#!/usr/bin/env bash
conta=""; delegar=""
while [[ "$1" != -- ]]; do
  case "$1" in --conta) conta="$2" ;; --delegar) delegar="$2" ;; *) exit 9 ;; esac
  shift 2
done
shift
if [[ "${2:-}" == models ]]; then
  FALSO_CONTA="$conta" exec "$@"
fi
printf '%s|%s' "$conta" "$delegar" >"$FALSO_DIR/isolar"
if [[ -e "$FALSO_DIR/real.exit" ]]; then
  [[ ! -e "$FALSO_DIR/real.msg" ]] || cat "$FALSO_DIR/real.msg"
  exit "$(cat "$FALSO_DIR/real.exit")"
fi
FALSO_CONTA="$conta" exec "$@"
EOF
cat >"$tmp/bin/agy" <<'EOF'
#!/usr/bin/env bash
if [[ "$*" == models ]]; then
  [[ ! -e "$FALSO_DIR/sem-catalogo" ]] || exit 1
  printf 'Fetching available models...\n'
  [[ "$FALSO_CONTA" == conta2 ]] || printf 'gemini-4-neon-high\tGemini 4 Neon (High)\n'
  printf 'gemini-4-hydrogen-high\tGemini 4 Hydrogen (High)\n'
  exit 0
fi
pwd >"$FALSO_DIR/agy.pasta"
printf '%s\0' "$@" >"$FALSO_DIR/agy.args"
EOF
cat >"$tmp/bin/tmux" <<'EOF'
#!/usr/bin/env bash
case " $* " in
  *" has-session "*)
    if [[ "${FALSO_TMUX_SESSAO_PERSISTE:-0}" == 1 && -f "$FALSO_DIR/tmux.sessao-viva" ]]; then
      exit 0
    fi
    if [[ "${FALSO_TMUX_JA_EXISTE_NA_TRAVA:-0}" != 0 ]]; then
      n=0
      [[ -f "$FALSO_DIR/tmux.has" ]] && n="$(cat "$FALSO_DIR/tmux.has")"
      n=$((n + 1))
      printf '%s\n' "$n" >"$FALSO_DIR/tmux.has"
      ((n >= FALSO_TMUX_JA_EXISTE_NA_TRAVA)) && exit 0
    fi
    exit 1 ;;
  *" send-keys "*)
    printf '%s\n' "$*" >>"$FALSO_DIR/tmux.sendkeys"
    exit 99 ;;
  *" kill-session "*)
    printf '%s\n' "$*" >>"$FALSO_DIR/tmux.killed"
    rm -f "$FALSO_DIR/tmux.sessao-viva"
    exit 0 ;;
  *" new-session "*)
    if [[ -n "${FALSO_ATRASO_NEW:-}" ]]; then
      : >"$FALSO_DIR/tmux.em-andamento"
      sleep "$FALSO_ATRASO_NEW"
    fi
    [[ "${FALSO_TMUX_FALHAR:-0}" == 1 ]] && exit 1
    imprimir_id=0
    pasta=""; cmd=(); opcoes=(); modo=opts
    while (($#)); do
      if [[ "$modo" == opts ]]; then
        case "$1" in
          -P) imprimir_id=1; shift ;;
          -F) printf '%s\n' "$2" >"$FALSO_DIR/tmux.formato"; shift 2 ;;
          -c) pasta="$2"; printf '%s\n' "$2" >"$FALSO_DIR/tmux.pasta"; shift 2 ;;
          -e) printf '%s\n' "$2" >>"$FALSO_DIR/tmux.ambiente"; shift 2 ;;
          --) modo=cmd; shift ;;
          *) shift ;;
        esac
      elif [[ "$modo" == cmd ]]; then
        if [[ "$1" == ';' ]]; then
          modo=pos; shift
        else
          a="$1"
          [[ "$a" == *'\;' ]] && a="${a%\\;};"
          cmd+=("$a"); shift
        fi
      else
        opcoes+=("$1"); shift
      fi
    done
    if [[ "${FALSO_TMUX_FALHAR_POS:-0}" == 1 ]]; then
      : >"$FALSO_DIR/tmux.sessao-viva"
      ((imprimir_id)) && printf '$99\n'
      exit 1
    fi
    if [[ "${FALSO_TMUX_SESSAO_PERSISTE:-0}" == 1 ]]; then
      : >"$FALSO_DIR/tmux.sessao-viva"
    fi
    ((imprimir_id)) && printf '$99\n'
    printf '%s\0' "${cmd[@]}" >"$FALSO_DIR/tmux.cmd"
    printf '%s\n' "${opcoes[*]}" >"$FALSO_DIR/tmux.opcoes"
    (cd "$pasta" && "${cmd[@]}") ;;
esac
exit 0
EOF
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/claude"
cp "$tmp/bin/claude" "$tmp/bin/codex"
chmod +x "$tmp/bin"/* "$core/bin/jangada-isolar" "$core/bin/jangada-projeto"
git -C "$raiz" init -q -b main
git -C "$raiz" -c user.name=t -c user.email=t@t commit -qm inicio --allow-empty

printf '[{"nome":"conta1","pasta":"%s"},{"nome":"conta2","pasta":"%s"}]\n' \
  "$estado/contas/conta1" "$estado/contas/conta2" >"$estado/contas/agy.json"
contas_novas() {
  local c
  for c in conta1 conta2; do
    jq -n --arg w "$raiz" '{model:"modelo-pessoal", permissions:{allow:["command(pkill)","command(rclone)"]},
      trustedWorkspaces:[$w]}' >"$estado/contas/$c/settings.json"
  done
}
contas_novas
cp "$estado/contas/conta1/settings.json" "$tmp/conta-original.json"

# rodar [VAR=valor...] COMANDO...
rodar() {
  rm -f "$tmp"/tmux.* "$tmp"/agy.* "$tmp/isolar" "$tmp/projeto.abortado"
  env -u JANGADA_ISOLADO -u JANGADA_SESSAO -u JANGADA_DELEGAR -u JANGADA_VALIDAR_REVISOR -u JANGADA_VALIDAR_MODELO \
    -u JANGADA_VALIDAR_ESFORCO -u JANGADA_AUTOR_MODELO -u JANGADA_AUTOR_ESFORCO \
    -u JANGADA_AGY_SETTINGS -u JANGADA_AGY_CONTA -u JANGADA_AGY_CONTA_MONTADA -u JANGADA_AGY_PASTA \
    -u TMUX -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE \
    HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" XDG_STATE_HOME="$tmp/state" PATH="$tmp/bin:$PATH" \
    JANGADA_CORE_PATH="$core" FALSO_DIR="$tmp" JANGADA_AGENTE_ESCOLHER=0 "$@" </dev/null >"$tmp/saida" 2>&1
}
abrir() { rodar "${antes[@]}" "$core/bin/jangada-agente" --projeto "$raiz" "$@"; }
antes=()


mkdir -p "$tmp/config/jangada/projetos"
politica_arq="$tmp/config/jangada/projetos/app.json"
# Sem política, opções redutoras preservam comando e campos dos registros.
abrir --agente agy --direto
for pasta in sessoes/app revisoes; do
  for campo in politica_projeto mediacao politica_sessao politica_sha256; do
    jqok --arg campo "$campo" 'has($campo) | not' "$estado/$pasta/app.json"
  done
done
if tr '\0' '\n' <"$tmp/tmux.cmd" | grep -Fx -e --sem-mediacao -e --sem-politica-projeto; then
  falha "sem política: comando contém opção redutora"
  exit 1
fi
cp "$tmp/tmux.cmd" "$tmp/comando-base"
jq 'del(.desde,.atualizado,.execucao)' "$estado/sessoes/app/app.json" >"$tmp/estado-base"
jq 'del(.desde,.execucao)' "$estado/revisoes/app.json" >"$tmp/revisao-base"
# Com a pasta de pé, a segunda abertura do mesmo nome seria recusada.
rm -r "$estado/sessoes/app"
abrir --agente agy --direto --sem-mediacao --sem-politica-projeto
cmp "$tmp/comando-base" "$tmp/tmux.cmd"
jq 'del(.desde,.atualizado,.execucao)' "$estado/sessoes/app/app.json" | cmp - "$tmp/estado-base"
jq 'del(.desde,.execucao)' "$estado/revisoes/app.json" | cmp - "$tmp/revisao-base"
ok "sem política: comando, settings e registros preservados"

jq -n --arg raiz "$raiz" '{versao:1,raiz:$raiz,mediacao:true,executar:[{id:"python",binario:"python3"}]}' >"$politica_arq"
abrir --agente agy --nome congelada
jqok '.politica_sessao.mediacao and (.politica_sessao.executar | length == 1) and (.politica_sha256 | length == 64)' "$estado/revisoes/app--congelada.json"
jqok '.politica_projeto and .mediacao and (has("politica_sessao") | not) and (has("politica_sha256") | not)' "$estado/sessoes/app--congelada/app--congelada.json"
cp "$estado/revisoes/app--congelada.json" "$tmp/congelada"
cat >"$tmp/bin/jangada-terminal" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$FALSO_DIR/terminal.args"
[[ "${FALSO_TERMINAL_SO_REGISTRAR:-0}" != 1 ]] || exit 0
shift 3
exec "$@"
EOF
chmod +x "$tmp/bin/jangada-terminal"
cat >"$tmp/bin/jangada-tarefas" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$FALSO_DIR/central.args"
EOF
chmod +x "$tmp/bin/jangada-tarefas"
for opcao in --sem-mediacao --sem-politica-projeto; do
  rm -f "$tmp/terminal.args" "$tmp/central.args"
  rodar WAYLAND_DISPLAY=falso FALSO_TERMINAL_SO_REGISTRAR=1 \
    "$core/bin/jangada-agente" --janela "$opcao"
  grep -qx -- "$opcao" "$tmp/terminal.args"
  test ! -e "$tmp/central.args"
done
ok "janela: cada opção sozinha chega ao terminal sem abrir a Central"
antes=(WAYLAND_DISPLAY=falso)
abrir --janela --agente agy --nome janela --sem-mediacao --sem-politica-projeto
antes=()
grep -qx -- --sem-mediacao "$tmp/terminal.args"
grep -qx -- --sem-politica-projeto "$tmp/terminal.args"
jqok '.politica_sessao.mediacao == false and .politica_sessao.executar == []' "$estado/revisoes/app--janela.json"

printf '{}' >"$politica_arq"
cmp "$tmp/congelada" "$estado/revisoes/app--congelada.json"
recusou_sem_restos() {
  if abrir --agente agy --nome recusada "$@"; then return 1; fi
  test ! -e "$wts/recusada"
  test ! -e "$estado/agentes/app--recusada.json"
  test ! -e "$estado/sessoes/app--recusada"
  test ! -e "$estado/revisoes/app--recusada.json"
  ! git -C "$raiz" show-ref --quiet refs/heads/agente/recusada
}
recusou_sem_restos --sem-mediacao --sem-politica-projeto
jq -n --arg raiz "$tmp/outro/app" '{versao:1,raiz:$raiz}' >"$politica_arq"
recusou_sem_restos
grep -q "$raiz" "$tmp/saida"
grep -q "$tmp/outro/app" "$tmp/saida"
jq -n --arg raiz "$raiz" '{versao:1,raiz:$raiz,mediacao:true,executar:[{id:"a",binario:"python3"}]}' >"$politica_arq"
antes=(JANGADA_ISOLADO=1)
recusou_sem_restos
antes=()
rm "$politica_arq"
antes=(JANGADA_ISOLADO=1)
recusou_sem_restos --sem-mediacao
antes=()
for ponto in 1 2 3; do
  for opcao in --sem-mediacao --sem-politica-projeto; do
    antes=(FALSO_TMUX_JA_EXISTE_NA_TRAVA="$ponto")
    if abrir --agente agy --nome congelada "$opcao"; then falha "anexo no ponto $ponto aceitou $opcao"; fi
    # No terceiro ponto a pasta da sessão, de pé sem tmux, já recusou o nome.
    if ((ponto < 3)); then grep -q 'opções de política' "$tmp/saida"; else grep -q "$estado/sessoes/app--congelada" "$tmp/saida"; fi
    cmp "$tmp/congelada" "$estado/revisoes/app--congelada.json"
  done
done
for opcao in --sem-mediacao --sem-politica-projeto; do
  antes=(FALSO_TMUX_JA_EXISTE_NA_TRAVA=3)
  recusou_sem_restos "$opcao"
  grep -q 'opções de política' "$tmp/saida"
done
antes=()
ok "anexo tardio: opções recusadas sem worktree, ramo ou registros"
ok "abertura: congelamento, homônimo, isolamento e anexo nos três pontos"

# A configuração editada não participa da restauração; só a cópia protegida.
for provedor in claude codex agy; do
  jq --arg agente "$provedor" '.agente=$agente | del(.modelos_tarefa)' "$tmp/congelada" >"$estado/revisoes/app--congelada.json"
  jq --arg agente "$provedor" --arg dir "$wts/congelada" '.dir=$dir | .agente=$agente | del(.modelos_tarefa) | .politica_sessao="adulterada" | .politica_sha256="falso"' "$estado/sessoes/app--congelada/app--congelada.json" >"$tmp/estado"
  cp "$tmp/estado" "$estado/sessoes/app--congelada/app--congelada.json"
  rodar "$core/bin/jangada-agentes" --restaurar app--congelada || { cat "$tmp/saida"; exit 1; }
  test -e "$tmp/tmux.cmd"
  for campo in agente perfil; do
    if [[ "$campo" == agente ]]; then
      trocado=claude
      [[ "$provedor" != claude ]] || trocado=codex
    else
      trocado=outro-perfil
    fi
    jq --arg campo "$campo" --arg valor "$trocado" '.[$campo]=$valor' "$tmp/estado" >"$estado/sessoes/app--congelada/app--congelada.json"
    if rodar "$core/bin/jangada-agentes" --restaurar app--congelada; then falha "restauração aceitou troca de $campo"; fi
    test ! -e "$tmp/tmux.cmd"
    grep -q 'difere do registro protegido' "$tmp/saida"
  done
  cp "$tmp/estado" "$estado/sessoes/app--congelada/app--congelada.json"
  copia="$estado/revisoes/app--congelada.json"
  if [[ "$provedor" != agy ]]; then
  for tipo in ausente symlink pasta grande json; do
    rm -f "$copia"
    case "$tipo" in
      ausente) ;;
      symlink) ln -s "$tmp/congelada" "$copia" ;;
      pasta) mkdir "$copia" ;;
      grande) truncate -s 1048577 "$copia" ;;
      json) printf '{' >"$copia" ;;
    esac
    if [[ "$tipo" == ausente ]]; then
      rodar "$core/bin/jangada-agentes" --restaurar app--congelada || { cat "$tmp/saida"; exit 1; }
      test -e "$tmp/tmux.cmd"
    else
      if rodar "$core/bin/jangada-agentes" --restaurar app--congelada; then falha "restauração aceitou cópia $tipo"; fi
      test ! -e "$tmp/tmux.cmd"
      grep -q 'cópia protegida da sessão app--congelada não serve' "$tmp/saida"
    fi
    if [[ "$tipo" == pasta ]]; then rmdir "$copia"; fi
  done
  fi
  for campo in politica_sessao politica_sha256; do
    jq --arg campo "$campo" 'del(.[$campo])' "$tmp/congelada" >"$estado/revisoes/app--congelada.json"
    if rodar "$core/bin/jangada-agentes" --restaurar app--congelada; then falha "restauração aceitou par incompleto"; fi
    test ! -e "$tmp/tmux.cmd"
  done
  jq '.politica_sha256="adulterado"' "$tmp/congelada" >"$estado/revisoes/app--congelada.json"
  if rodar "$core/bin/jangada-agentes" --restaurar app--congelada; then falha "restauração aceitou hash"; fi
  test ! -e "$tmp/tmux.cmd"
  jq --arg agente "$provedor" '.agente=$agente | del(.modelos_tarefa)' "$tmp/congelada" >"$estado/revisoes/app--congelada.json"
  mkdir -p "$tmp/outro/app"
  jq --arg dir "$tmp/outro/app" '.dir=$dir' "$tmp/estado" >"$estado/sessoes/app--congelada/app--congelada.json"
  if rodar "$core/bin/jangada-agentes" --restaurar app--congelada; then falha "restauração aceitou outra pasta"; fi
  test ! -e "$tmp/tmux.cmd"
done
ok "restauração: três provedores, cópia protegida e pasta vinculada"
test "$falhas" = 0
