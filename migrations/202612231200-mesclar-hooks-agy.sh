#!/usr/bin/env bash
# Leva os hooks novos do agy a quem já tinha instalado: a guarda do
# run_command, o aviso do ask_question e o PostToolUse que encerra a espera.
#
# O jangada-update não roda install/50-agentes.sh. mesclar_hooks_agy troca só
# a entrada "jangada" de ~/.gemini/config/hooks.json, com cópia de segurança, e
# preserva hooks alheios. Pode rodar de novo, e com JANGADA_SIMULAR=1 só mostra
# o que faria.
set -euo pipefail
JANGADA_CORE_PATH="${JANGADA_CORE_PATH:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
# shellcheck source=install/lib.sh
source "$JANGADA_CORE_PATH/install/lib.sh"

if tem_comando agy || [[ -d "$HOME/.gemini" ]]; then
  mesclar_hooks_agy
else
  info "agy não encontrado; hooks não mesclados"
fi
