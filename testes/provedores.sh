#!/usr/bin/env bash
# Testa o registro de provedores do jangada-config: os quatro do repositório,
# a precedência do arquivo do usuário e as recusas de arquivo inválido.
#
# Uso: testes/provedores.sh
set -uo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.." || exit 1
repo_jangada="$PWD"
falhas=0
ok()    { printf 'ok    %s\n' "$*"; }
falha() { printf 'FALHA %s\n' "$*"; falhas=$((falhas + 1)); }
conferir() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; fi; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export XDG_CONFIG_HOME="$tmp/config" JANGADA_CORE_PATH="$repo_jangada"
usuario="$tmp/config/jangada/provedores"
mkdir -p "$usuario"
# shellcheck source=bin/jangada-config
source "$repo_jangada/bin/jangada-config"

config_diario() {
  env -i PATH="$PATH" HOME="$tmp/casa" XDG_CONFIG_HOME="$tmp/config" \
    XDG_STATE_HOME="$tmp/estado" JANGADA_CORE_PATH="$tmp/core" \
    bash "$repo_jangada/bin/jangada-config"
}
mkdir -p "$tmp/casa" "$tmp/core"
config_diario >"$tmp/config-padrao"
conferir "diário: sem chave, o valor sai vazio" grep -qx 'JANGADA_DIARIO=' "$tmp/config-padrao"
cat >"$tmp/config-esperada" <<CONF
JANGADA_CORE_PATH=$tmp/core
JANGADA_CONFIG=$tmp/config/jangada
JANGADA_ESTADO=$tmp/estado/jangada
JANGADA_AGENTE=claude
JANGADA_AGENTE_ARGS=
JANGADA_VALIDAR_REVISOR=
JANGADA_PROJETOS=$tmp/casa/Projetos
JANGADA_WORKTREES=$tmp/casa/.local/share/jangada-worktrees
JANGADA_REPO=
JANGADA_CANAL=main
JANGADA_AGENTE_ISOLAR=1
JANGADA_ISOLAR_ESCRITA=
JANGADA_DELEGAR=agy
JANGADA_ASSINATURA_CHAVE=$tmp/casa/.ssh/id_ed25519
JANGADA_DIARIO=
JANGADA_ORCA=1
CONF
conferir "diário: saída padrão preserva os valores e só acrescenta as linhas do diário e do Orca" \
  cmp "$tmp/config-esperada" "$tmp/config-padrao"
printf 'JANGADA_DIARIO=~/pasta\n' >"$tmp/config/jangada/jangada.conf"
config_diario >"$tmp/config-diario"
conferir "diário: til no jangada.conf sai com o caminho completo" \
  grep -Fxq "JANGADA_DIARIO=$tmp/casa/pasta" "$tmp/config-diario"
conferir "diário: consultar a configuração não cria a pasta" test ! -e "$tmp/casa/pasta"
rm "$tmp/config/jangada/jangada.conf"

lista() { jangada_provedores "$@" | paste -sd' '; }
campos() {
  jangada_provedor "$1" || return 1
  printf '%s|%s|%s|%s|%s|%s|%s' "$PROVEDOR_NOME" "$PROVEDOR_TIPO" "$PROVEDOR_COMANDO" \
    "$PROVEDOR_FUNCOES" "$PROVEDOR_PROTOCOLO_ARG" "$PROVEDOR_MODELO_REVISOR" "$PROVEDOR_RESERVA"
}

conferir "os quatro provedores do repositório" test "$(lista)" = "agy claude codex ollama"
conferir "sessão principal: agy, claude e codex" test "$(lista principal)" = "agy claude codex"
conferir "revisão: agy, claude e codex" test "$(lista revisor)" = "agy claude codex"
conferir "coordenação separada da autoria: agy" test "$(lista coordenador)" = "agy"
conferir "delegação: agy e ollama" test "$(lista delegacao)" = "agy ollama"
conferir "claude reproduz o protocolo, o modelo e a reserva" \
  test "$(campos claude)" = "Claude|cli|claude|principal revisor|--append-system-prompt|sonnet|1"
conferir "agy" test "$(campos agy)" = "Antigravity|cli|agy|principal coordenador revisor delegacao|||2"
conferir "codex" test "$(campos codex)" = "Codex|cli|codex|principal revisor|||3"
conferir "ollama só é descrito, sem comando" test "$(campos ollama)" = "Ollama|ollama||delegacao|||"

if jangada_provedor nenhum; then falha "provedor ausente foi aceito"; else ok "provedor ausente é recusado"; fi
if jangada_provedor ../claude; then falha "nome com barra foi aceito"; else ok "nome com barra é recusado"; fi

printf 'TIPO=cli\nCOMANDO=outro\nFUNCOES=principal\nPROTOCOLO_ARG=--system\nSEGREDO=x\n' >"$usuario/novo.conf"
conferir "provedor do usuário entra na lista" test "$(lista principal)" = "agy claude codex novo"
conferir "sem NOME, vale o nome do arquivo, que também é o executável" test "$(campos novo)" = "novo|cli|novo|principal|--system||"
conferir "chave desconhecida não vira variável" test -z "${SEGREDO:-}"
conferir "nada do registro é exportado" \
  bash -c 'source "$1/bin/jangada-config"; jangada_provedor novo; ! env | grep -q "^PROVEDOR_\|^SEGREDO="' _ "$repo_jangada"

printf 'TIPO=cli\nFUNCOES=principal\nPROTOCOLO_ARG=--fim' >"$usuario/semfim.conf"
conferir "arquivo sem quebra de linha no fim é lido inteiro" test "$(campos semfim)" = "semfim|cli|semfim|principal|--fim||"
rm "$usuario/semfim.conf"

printf 'NOME=Outro\nTIPO=cli\nFUNCOES=revisor\n' >"$usuario/claude.conf"
conferir "arquivo do usuário tem precedência" test "$(campos claude)" = "Outro|cli|claude|revisor|||"
conferir "e muda a lista de principais" test "$(lista principal)" = "agy codex novo"
rm "$usuario/claude.conf"

recusa() {
  local d="$1"; shift
  printf '%s\n' "$@" >"$usuario/ruim.conf"
  if jangada_provedor ruim; then falha "$d foi aceito"; else ok "$d é recusado"; fi
  [[ " $(lista) " != *" ruim "* ]] || falha "$d aparece na lista"
}
recusa "tipo de API" TIPO=openai-compat FUNCOES=revisor
recusa "tipo ausente" FUNCOES=revisor
recusa "função desconhecida" TIPO=cli FUNCOES=supervisor
recusa "sem função" TIPO=cli
recusa "ollama como coordenador" TIPO=ollama FUNCOES=coordenador
recusa "ollama como principal" TIPO=ollama FUNCOES=principal
recusa "ollama como principal e delegação" TIPO=ollama "FUNCOES=delegacao principal"
recusa "argumento de protocolo com comando embutido" TIPO=cli FUNCOES=principal 'PROTOCOLO_ARG=--a $(id)'
recusa "argumento de protocolo com espaço" TIPO=cli FUNCOES=principal 'PROTOCOLO_ARG=--a b'
recusa "reserva não numérica" TIPO=cli FUNCOES=revisor RESERVA=primeiro
recusa "modelo com espaço" TIPO=cli FUNCOES=revisor 'MODELO_REVISOR=a b'
rm "$usuario/ruim.conf"

printf '#!/bin/sh\n' >"$tmp/novo"; chmod +x "$tmp/novo"
PATH="$tmp:$PATH" "$repo_jangada/bin/jangada-agente" --capacidades-json >"$tmp/cap.json"
conferir "o catálogo de agentes principais vem do registro, com o agy por último" \
  jq -e '[.principais[].nome] == ["claude", "codex", "novo", "agy"]
    and (.principais[] | select(.nome == "novo") | .instalado) == true' "$tmp/cap.json" >/dev/null

mkdir -p "$tmp/config/jangada/agentes"
printf 'COMANDO=%s/codex\nJANGADA_AGENTE_ISOLAR=0\nJANGADA_DELEGAR=local\n' "$tmp" \
  >"$tmp/config/jangada/agentes/codex-isolado.conf"
"$repo_jangada/bin/jangada-agente" --capacidades-json >"$tmp/perfis.json"
conferir "Codex com caminho absoluto continua isolado no catálogo público" \
  jq -e '.perfis[] | select(.nome == "codex-isolado") | .executor == "codex" and .permissoes.isolado == true' \
  "$tmp/perfis.json" >/dev/null

cat >"$tmp/config/jangada/jangada.conf" <<'CONF'
JANGADA_AGENTE=desconhecido
JANGADA_DELEGAR=externo
JANGADA_VALIDAR_REVISOR=desconhecido
JANGADA_AGENTE_ARGS=segredo-sintetico
CONF
"$repo_jangada/bin/jangada-config" --publico-json >"$tmp/publico.json"
conferir "valores públicos inválidos viram null" \
  jq -e '.valores | length == 3 and all(.[]; .valor == null)' "$tmp/publico.json" >/dev/null
conferir "argumentos livres não aparecem na configuração pública" \
  bash -c '! grep -q segredo-sintetico "$1"' _ "$tmp/publico.json"
printf 'JANGADA_AGENTE=codex\nJANGADA_VALIDAR_REVISOR=claude\n' >"$tmp/config/jangada/jangada.conf"
"$repo_jangada/bin/jangada-config" --publico-json >"$tmp/publico.json"
conferir "agente e revisor válidos permanecem públicos" \
  jq -e '(.valores | map({key:.chave, value:.valor}) | from_entries)
    | .JANGADA_AGENTE == "codex" and .JANGADA_VALIDAR_REVISOR == "claude"' "$tmp/publico.json" >/dev/null
rm "$tmp/config/jangada/jangada.conf"

mkdir -p "$tmp/vazio"
if XDG_CONFIG_HOME="$tmp/vazio" JANGADA_CORE_PATH="$tmp/vazio" "$repo_jangada/bin/jangada-agente" --capacidades-json >"$tmp/vazio.out" 2>"$tmp/vazio.err"; then
  falha "registro vazio foi aceito pelo jangada-agente"
else
  ok "registro vazio faz o jangada-agente parar"
fi
conferir "e o erro diz onde o registro foi procurado" grep -q "provedores" "$tmp/vazio.err"
conferir "sem imprimir catálogo" test ! -s "$tmp/vazio.out"

if ((falhas)); then
  printf '\n%d falha(s)\n' "$falhas"
  exit 1
fi
printf '\ntudo certo\n'
