#!/usr/bin/env bash
# A leitura nativa do agy recusa links para fora do projeto. Troca os links
# do jangada por cópias, sem seguir o destino antigo nem alterar skills alheias.
# O update ainda em execução é antigo; esta primeira troca precisa de migração.
# A função preserva edições no estado e não grava durante a simulação.
set -euo pipefail
JANGADA_CORE_PATH="${JANGADA_CORE_PATH:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
# shellcheck source=install/lib.sh
source "$JANGADA_CORE_PATH/install/lib.sh"

if tem_comando agy || [[ -d "$HOME/.gemini" ]]; then
  ligar_skill_agy
fi
