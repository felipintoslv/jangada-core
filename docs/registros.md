# Mapa dos registros

Levantamento feito em 26/09/2026 nesta máquina, para o `jangada-painel`.
Cada seção diz onde o registro fica, quem escreve, o formato, desde quando
existe, se é sobrescrito ou acumulado e quem apaga. Os números de linha são
do repositório em 26/09/2026. Os exemplos são reais, resumidos, com textos
trocados por `...`.

Desde a modularização 3.0, os comandos citados como `bin/jangada-*` são
links de compatibilidade: o arquivo mora em `bin/`, `shell/bin/` ou
`monitor/bin/`, e `default/painel/` mora em `monitor/painel/`. Só o
`jangada-config` e outros seis comandos compartilhados continuam em `bin/`.
O mapa das pastas está na seção Estrutura do [README](../README.md).

Caminhos usados abaixo:

- `$JANGADA_ESTADO` = `~/.local/state/jangada` (`bin/jangada-config:8`).
- `$JANGADA_WORKTREES` = `~/.local/share/jangada-worktrees`
  (`bin/jangada-config:23`, repetido em `~/.config/jangada/jangada.conf`).
  O nome da pasta é `jangada-worktrees`, sem barra entre as palavras.
- `$JANGADA_PROJETOS` = `~/Projetos`.

## Consultas de terminal e Monitor

O terminal consulta por sessão ou árvore de trabalho através de
`jangada-agentes --contexto-json` e `--sessao-worktree-json`, ambos versão 1.
O Monitor recebe filas, consumos, métricas e provedores por
`nucleo.consultas.consultar_filas`, sem descobrir bancos ou receber conexões.
O [contrato M1.2](coordenacao-central/11-consultas-modulos.md) define campos,
limites, seleção e erros. Os registros abaixo permanecem inalterados.
Texto repassado não é autorização; a consulta nunca inclui `revisoes/`.
`jangada-agentes --rodadas-json` lista as rodadas da seção 1 por sessão; em `revisoes/`, abre só o `validar.jsonl`.
`jangada-agentes --coordenadores-json` lista os coordenadores da seção 7 e
as tarefas de cada um, lidas das cópias `revisoes/SESSAO.json`.

### sessoes/SESSAO/ e encerradas/

Desde 25/12/2026, a sessão X nasce em `$JANGADA_ESTADO/sessoes/X/` (0700), e
o agente isolado vê só essa pasta, montada no caminho de `agentes/`. Ao
encerrar, ela vai inteira para `encerradas/X.AAAAMMDD-HHMMSS-PID`. A sessão
aberta antes segue em `agentes/` até ser encerrada, inclusive ao anexar e
restaurar; não há migração. A regra de leitura está em
`nucleo/pasta_sessao.py`, que também cria, desfaz e move a pasta, só fora do
isolamento, e em `jangada_pasta_sessao`, de
`bin/jangada-config`, para os comandos e os hooks. `testes/pasta-sessao.py`
confere que as duas dão a mesma resposta.

- **Conteúdo:** os arquivos que na sessão antiga ficam em `agentes/`, com os
  mesmos nomes: `X.json`, `prompt-X.md`, `protocolo-X.md`,
  `validacao-X-rN.*`, `validacao-X.aprovado`, `fim-X.log`, `implementacoes/` e
  os relatórios de delegação e pesquisa. Desde 27/12/2026, a pasta guarda
  também os três históricos gravados de dentro da sessão: `validar.jsonl`,
  `eventos-agentes.jsonl` e `delegacoes.jsonl`. Continuam só em `agentes/`:
  `projetos/`, `runtime/`, as travas e `foco.historico`.
- **Abertura:** o `jangada-agente` cria a pasta sob a trava de abertura
  (`revisoes/.travas/X.lock`), logo antes de gravar o protocolo. Falha ou sinal
  dali até a sessão existir apaga só a pasta que essa abertura criou,
  reconhecida por dispositivo e inode. Morto por SIGKILL, ou no instante da
  criação, ele pode deixar uma pasta sem registro: o `jangada-agente-fim X` a
  encerra, ou a limpeza de órfãos, depois de 7 dias.
- **Nome ocupado:** com `sessoes/X` ou `agentes/X.json` no disco e sem sessão
  viva, a abertura recusa sem alterar nada. Se outra abertura do mesmo nome
  está em curso, ela espera e anexa.
- **Encerramento:** arquivadas as evidências, a última etapa move a pasta por
  troca de nome, sem seguir link nem ler o conteúdo além do registro que
  confere. Exige a trava de abertura, a sessão do tmux terminada e nenhum
  processo com a pasta montada; espera 15 s. Se algo falha, avisa, sai com
  código 1 e nada é apagado: as marcas de `revisoes/` só saem depois do
  movimento, e o comando pode ser repetido. Sem o registro, que o agente pode
  apagar, o clone a remover sai da cópia protegida `revisoes/X.json`.
- **Qual abertura é encerrada:** o `jangada-agente-fim` guarda, antes da
  primeira leitura, a identidade da pasta (dispositivo e inode) e o conteúdo da
  cópia protegida. Confere os dois de novo com a trava de abertura na mão, antes
  de fechar o tmux, e segura a trava até o fim: ninguém reabre nem restaura o
  nome no meio. Se mudaram, sai com código 1 sem alterar nada. Em `agentes/`, que
  é comum, vale a cópia protegida; ali, `sessoes/X` criada no meio também recusa.
- **Pasta fechada pelo agente:** ele é dono da pasta e pode tirar a permissão
  dela. O encerramento e a limpeza de órfãos a devolvem (0700), pelo descritor e
  só na pasta do mesmo dono, antes de ler. A limpeza não mexe na da sessão viva.
  Os outros comandos recusam a pasta fechada.
- **`encerradas/`:** criada com 0700 e oculta em todo isolamento. Nenhuma
  consulta lista as sessões que estão ali; os leitores de históricos somam o
  arquivo comum, `sessoes/` e `encerradas/`, e só a limpeza da seção 13 apaga.
- **Históricos por sessão:** um leitor único em `nucleo/pasta_sessao.py`
  (`ler_historico` e `--historico`) soma o arquivo comum na raiz, `sessoes/` e
  `encerradas/` para `validar.jsonl`, `eventos-agentes.jsonl` e
  `delegacoes.jsonl`. Cada fonte protegida é lida uma vez por comando:
  - sessão aberta (`sessoes/X/`): o projeto vem do último componente de `raiz`
    em `revisoes/X.json`, junto com `execucao`; sem cópia protegida válida, as
    linhas são ignoradas;
  - sessão encerrada (`encerradas/X.AAAAMMDD-HHMMSS-PID/`): o projeto vem de
    `consumo-tarefas.jsonl`, casado por `(sessao, execucao)`; com `execucao`
    ausente ou nula (por exemplo, delegação em sessão restaurada), usa o projeto
    da sessão quando todos os consumos dela apontam para um só projeto; sem
    linha correspondente, ou se houver divergência de projeto, trata como sem
    origem e ignora as linhas;
  - linha vinda de pasta de sessão vale só para a sessão da pasta e o projeto
    da origem protegida; divergência em `sessao` (ou `rotulo`), `projeto` ou
    `execucao`, ou arquivo que seja link, FIFO, pasta ou tenha outra ligação
    física, é ignorada sem derrubar a leitura;
  - limites: arquivo comum tem teto de 64 MiB (acima disso lê a cauda com
    aviso no stderr); cada arquivo de sessão tem teto de 2 MiB (lê a cauda com
    aviso no stderr trazendo o nome da sessão) e o comando tem teto somado de
    16 MiB entre pastas de sessão, com prioridade para as abertas e depois para
    as encerradas da mais nova à mais antiga pela data no nome da pasta.
- **Nos dois lugares:** vale `sessoes/X`, uma vez na lista. Se ela existe sem
  `X.json`, a sessão não tem registro aberto; o arquivo antigo não é usado.
- **Só X.json vale em `sessoes/X/`**, e o campo `sessao` dele precisa ser X.
  O agente X grava nessa pasta, então `Y.json` posto ali é ignorado.
- **Link, FIFO ou outro tipo** em `sessoes/X` ou `X.json` é erro da sessão X,
  sem volta a `agentes/`. Em `sessoes`, é erro da consulta inteira.
- **`--sessao-worktree-json`** recusa quando algum registro é ilegível, nos
  dois lugares: a resposta não tem campo de erro.
- **`jangada-projeto consultar`** traz o erro de cada sessão em `erros`; com
  filtro de projeto, registro ilegível que não se sabe de quem é não entra,
  como em `agentes/`. Registro com `NaN` ou texto fora do UTF-8, que não
  cabe na resposta, também é erro só daquela sessão, nos dois lugares.
- **`jangada-projeto reassociar`** olha os dois lugares em separado e recusa
  também com `sessoes/X` ilegível, sem registro ou sem `raiz` absoluta.
- **`--observacao-json`** inclui `sessoes/` e cada `sessoes/X`, sem listar o
  conteúdo delas. Sem `sessoes/`, a lista não muda e a criação da pasta não
  é observada.
- **Evidências** (`revisoes/inicios/`, `revisoes/arquivo/`): as chaves dos
  documentos continuam `agentes/NOME`, venham de onde vierem.

- **Lista de sessões:** o JSON recusa quando algum registro é ilegível, nos
  dois lugares. O TSV avisa e mostra as outras; com `sessoes` inválida,
  mostra só as sessões vivas, sem dados, porque `agentes/` não é lida.
- **Comandos** recusam com mensagem quando a pasta é inválida; os hooks saem
  sem gravar, com o código de sempre. `jangada-agente` recusa abrir sessão
  com `sessoes/X` ou `agentes/X.json` no disco.
- **Gravação:** sob o `flock` da pasta onde está o arquivo, por temporário e
  troca atômica. Fora do isolamento, o temporário fica fora de `sessoes/X`.
- **Limpeza de órfãos:** no prazo em que apagaria `agentes/X.json`, move
  `sessoes/X` para `encerradas/`, sem apagar nada. Sem registro que se leia,
  conta 7 dias da data da pasta. Pula sessão viva, montada, em abertura ou em
  encerramento. Para inteira com `sessoes` inválida e pula `agentes/X.json`
  quando há qualquer entrada `sessoes/X`. A pasta movida assim não tem prova de
  encerramento e só sai pela lista aprovada pelo dono.
- **Conferência:** a limpeza e o encerramento conferem o registro de novo sob
  a trava. Se ela não vem em 5 s, a limpeza pula a sessão com aviso, e o
  encerramento mantém os registros e sai com código 1.

- **No isolamento:** a sessão com `sessoes/X` grava em `agentes/` e nos três
  históricos da raiz (`validar.jsonl`, `eventos-agentes.jsonl`,
  `delegacoes.jsonl`), e tudo fica em `sessoes/X`, inclusive relatórios de
  delegação e `implementacoes/`. Das outras sessões, de `projetos/` e de
  `runtime/`, nada aparece. `sessoes/` e `encerradas/` ficam vazias lá dentro,
  em toda sessão; o `jangada-isolar` as cria com 0700. O resto está em
  [isolamento](isolamento.md#registros-da-sessão).
- **Travas comuns:** `.agy-execucao.lock` e `codex-economico.lock` (em
  `agentes/`) e `local.lock` (na raiz do estado) valem entre sessões. Em
  `sessoes/X` ficam dois arquivos vazios para as duas primeiras, que são só o
  ponto de montagem; `local.lock` entra somente leitura na raiz do estado.

## 1. validar.jsonl

Desde a Fase 4 da evolução 2.0, `execucao` é opcional nos eventos de sessão,
delegações e validações. Identifica a reserva da fila ou a execução da
sessão; registros antigos permanecem sem vínculo. `projeto.json`,
`atividades` e `execucoes` ficam no estado do projeto. As revisões da fila
registram hash do artefato, identidades e critérios no evento `revisada`.
Campos não medidos são nulos. Esses registros são observações; não
substituem a marca protegida que autoriza integração.

Reservas automáticas da fila registram `reserva_monitorada: true` no evento
`reservada`. Uma trava privada em `reservas/DONO`, ao lado de `tarefas.sqlite`,
fica aberta no controlador e não é repassada ao cliente. O arquivo não contém
PID nem comando. Travas de execuções finalizadas são removidas; uma trava
abandonada pode permanecer após falha e não comprova atividade por existir.
O Core verifica a trava do sistema operacional. Não segue links simbólicos
nem usa nomes de dono fora do formato admitido.

A recuperação reaproveita o evento `reserva_expirada`; acrescenta `motivo`
e `controlador_encerrado`, indicando se a perda da trava foi detectada antes
do prazo. A tarefa e a execução ficam em `REVISION_REQUIRED`, com `chamadas`
nulas. Consumo desconhecido continua bloqueando orçamento automático.
Não há conclusão, repetição ou aprovação automática. Registros sem marca de
monitoramento, incluindo reservas interativas, seguem o prazo anterior.

- **Caminho:** `$JANGADA_ESTADO/validar.jsonl` (comum, sessões antigas e
  execuções fora do isolamento), `$JANGADA_ESTADO/sessoes/SESSAO/validar.jsonl`
  (sessão aberta) e `$JANGADA_ESTADO/encerradas/SESSAO.AAAAMMDD-HHMMSS-PID/validar.jsonl`
  (sessão encerrada). Dentro do isolamento o caminho segue sendo o da raiz,
  montado sobre o da própria sessão.
- **Quem escreve:** `bin/jangada-validar`, função `registrar` (linhas 80 a
  103). Chamada em quatro pontos: limite de rodadas (linha 346), reprovação
  na verificação local (linha 709), falha do revisor (linha 770) e parecer
  do revisor (linha 791). Registro criado no commit ed62434, de 26/09/2026.
- **Formato:** JSON Lines, uma linha por rodada, gravada com `>>`.
- **Exemplo:**

  ```json
  {"data":"2026-09-26T22:56:45-03:00","projeto":"jangada","rotulo":"jangada","rodada":1,"resultado":"revisar","etapa":"revisor","revisor":"agy","modelo":"","autor":"claude","arquivos":3,"mais":120,"menos":10,"itens":3,"segundos":180}
  ```

- **Campos:**
  - `data`: `date -Iseconds`, com fuso.
  - `projeto`: nome da pasta do repositório principal, tirado do
    `jangada.raiz` gravado no clone da sessão ou, fora dele, do
    `--git-common-dir`. Na sessão dá o nome real do repositório (por
    exemplo `Demanda CEBRAP`), não o nome da tarefa nem o slug.
  - `rotulo`: nome da sessão (`JANGADA_SESSAO`); fora de sessão, nome da
    pasta. Caracteres fora de `[A-Za-z0-9_.-]` viram `-`. Não é único no
    tempo: uma sessão nova com o mesmo nome repete o rótulo.
  - `rodada`: rodada da entrega atual. Recomeça em 1 depois de um APROVADO, mas
    não depois de um `aprovado_provedor_unico`.
    Não é o N do arquivo `validacao-*-rN.md`, que só cresce.
  - `resultado`: `aprovado`, `revisar`, `erro`, `limite` ou
    `aprovado_provedor_unico`, a aprovação dada só pelo próprio provedor
    ([provedor único](provedor-unico.md#revisão)). Este conta como rodada e tem
    tokens, `resposta` e `responde_a` como os outros pareceres, mas nunca como
    aprovação independente.
  - `etapa`: `revisor`, `local` (barrado pela verificação determinística)
    ou vazio (no `limite`).
  - `revisor`: `claude`, `agy` ou `codex`.
  - `modelo`: modelo pedido ao revisor. Fica vazio quando o revisor é o agy
    sem `--modelo`: o agy usa o padrão dele e o nome não é gravado. Com o
    Claude, o padrão é `sonnet`. Com Codex sem `--modelo`, o campo fica
    vazio e vale o padrão do CLI, sem a configuração do usuário.
  - `autor`: primeira palavra de `.agente` do `SESSAO.json`. Vazio fora de
    sessão.
  - `independente`: falso na autorrevisão (revisor igual ao autor ou
    `mesmo`), em toda linha da sessão de provedor único e quando a autoria
    não é confiável (autor vazio, ou revisão de
    fora do isolamento sem a cópia da sessão em `revisoes/`).
  - `provedor_unico` (opcional): `true` em toda linha da sessão de
    [provedor único](provedor-unico.md), qualquer que seja o resultado, pela
    decisão que o `jangada-validar` tomou da cópia protegida. Ausente nas outras.
    Separa essas rodadas das contas de revisão independente; na linha gravável
    pelo agente, só fala por ela mesma.
  - `execucao`: o `.execucao` do `SESSAO.json`; `null` sem vínculo.
  - `arquivos`, `mais`, `menos`: tamanho do diff (arquivo novo conta as
    linhas inteiras).
  - `itens`: linhas do parecer que começam por `N.`. É 0 no `limite` e no
    `erro`, que não têm parecer.
  - `segundos`: `$SECONDS` do script, do início ao registro.
  - `resposta` (opcional): classificação de `--resposta`, gravada apenas com
    parecer `aprovado` ou `revisar` na etapa `revisor`. Contém os inteiros
    `corrigidos`, `rejeitados` e `sem_classificar`. Registros antigos sem esse
    campo não têm classificação conhecida.
  - `responde_a` (opcional): `rodada`, `revisor` e `modelo` do último parecer
    registrado na rodada imediatamente anterior, com o mesmo `rotulo` e
    `execucao`. Ignora erros e outras etapas; vale `null` quando não encontrado.
  - `tokens_revisor` (opcional, desde 17/10/2026): tokens que o revisor
    informou na resposta, gravados só com parecer `aprovado` ou `revisar` na
    etapa `revisor`. Tem `entrada`, `saida`, `cache_lido` e `total`, inteiros
    ou `null` quando o provedor não informa. Codex: só `total`, o número da
    linha depois de "tokens used" no `validacao-SESSAO-rN.md.log`, sem o
    separador de milhar; vale o rodapé seguido da resposta final, e um
    "tokens used" citado no pedido ou na resposta é ignorado. agy: só
    `total`, de `usage.total_tokens` da saída JSON. Claude: `usage` da saída
    JSON (`input_tokens`, `output_tokens`, `cache_read_input_tokens`, com
    `total` somando também `cache_creation_input_tokens`); a chamada atual do
    `claude -p` responde em texto, e os campos ficam `null`. Com reserva, vale
    o revisor que deu o parecer; o que falhou antes não é medido.
  - `motivo_tokens_revisor` (opcional, desde 17/10/2026): por que nenhum
    campo de `tokens_revisor` foi medido (resposta sem contagem, registro
    ausente, falha da leitura). A leitura não muda o parecer nem a rodada.
  - `subagentes` (opcional, a partir de 27/09/2026): resumo dos subagentes
    e delegações da entrega, dado por `jangada-subagentes --entrega`, comando opcional, fora do Core por ora. Conta
    o que rodou na pasta desde a última aprovação (mtime do
    `validacao-*.aprovado`), desde a criação da sessão (`.desde` do
    arquivo da sessão) ou desde a data do commit base. Campos: `n`
    (subagentes mais delegações atendidas), `claude` (`n`, `tokens`;
    `principal` e `principal_cache_lido`, tokens da conversa principal na
    pasta, sem e com o cache lido), `agy` (`n`, `passos`), `delegadas_agy`
    (delegações atendidas), `codex_economico` (`n`), `local` (`n`,
    `atendidas`, `recusas`, `tokens_entrada`, `tokens_saida`,
    `medidas_entrada`, `medidas_saida`, `ferramentas_disponiveis`),
    `papeis` (contagem por papel),
    `retorno_tokens`, `edicoes`, `autorrevisao` e `recusas`. Falta nas
    linhas antigas, sem python3 e quando a leitura falha.
  - `subagentes_erro` (opcional, a partir de 27/09/2026): motivo de o
    resumo não ter sido gravado (código de saída do `jangada-subagentes`, comando opcional fora do Core por ora,
    tempo esgotado ou saída que não é um objeto JSON). O `jangada-validar`
    também o mostra no stderr, salvo com o comando ausente do `PATH`.
- **Desde:** 26/09/2026 21:29 (primeira linha). Em 26/09/2026 havia 11
  linhas, todas do projeto jangada, revisor agy, autor claude, modelo vazio:
  7 aprovado e 4 revisar.
- **Acumulado.** O arquivo comum nunca é apagado nem reescrito. A pasta da
  sessão encerrada em `encerradas/`, com o `validar.jsonl` dela, pode ser
  apagada pela retenção da seção 13. O `bin/jangada-isolar` libera a escrita só
  no arquivo da própria sessão (ou num arquivo vazio efêmero sem sessão).

## 2. Pareceres em agentes/

Pasta `$JANGADA_ESTADO/agentes/`; na sessão aberta desde 25/12/2026,
`sessoes/SESSAO/`, que vai inteira para `encerradas/` em vez de ter os
arquivos apagados. Em 26/09/2026 havia 41 arquivos.

| Arquivo | Qtd. | Período (mtime) | Quem escreve | Quem apaga |
|---|---|---|---|---|
| `validacao-SESSAO-rN.md` | 16 | 26/09 20:54 a 23:37 | `bin/jangada-validar:773` (e a reprovação local, linhas 690 a 709) | `bin/jangada-agente-fim:261` a `:264`, ao encerrar a sessão |
| `validacao-SESSAO.aprovado` | 1 | 26/09 | `bin/jangada-validar:794` | `bin/jangada-agente-fim:264` |
| `validacao-SESSAO-rN.contexto.json`, `validacao-SESSAO-rN.verificacoes.tsv`, `validacao-SESSAO-rN.md.log` | não medido | não medido | `bin/jangada-validar`, a cada rodada: identidade e pedido da revisão (`:618` a `:627`) e, quando a rodada traz `--resposta`, `resposta_sha256` (SHA-256 da resposta com os espaços colapsados, que reconhece a contestação repetida), estado de cada verificação local (`:667`) e registro do revisor (`:1053`) | ninguém: `bin/jangada-agente-fim:268` a `:272` só apaga `-rN.md` e `.aprovado` |
| `parecer-SESSAO-rN.md` | 12 | 20/09 a 21/09 | antigo `bin/jangada-par` (removido no commit 411d273, 22/09) | ninguém |
| `avaliacao-SESSAO-rN.md` | 2 | 21/09 | antigo `bin/jangada-par` (avaliação do Claude sobre o parecer, não é revisão) | ninguém |
| `revisao-SESSAO-rN.log` | 5 | 20/09 a 21/09 | antigo `bin/jangada-par` (erro do agy, vários vazios) | ninguém |
| `revisao-claude-*.md` | 1 | 22/09 | revisão feita à mão | ninguém |
| `fim-SESSAO.log` | 2 | 22/09 e 25/09 | `em_separado` em `bin/jangada-agente-fim` (saída do encerramento pela própria sessão); desde 25/12/2026, arquivo novo com modo 0600, sem seguir link nem reaproveitar o que estava ali, na pasta dos registros da sessão | em `agentes/`, substituído no próximo fim da mesma sessão; em `sessoes/SESSAO`, vai com a pasta para `encerradas/` |

- **Primeira linha:** `STATUS: APROVADO` ou `STATUS: REVISAR`; na sessão de
  provedor único, a aprovação é gravada como `STATUS: APROVADO_PROVEDOR_UNICO`. O
  `jangada-validar` lê só a primeira linha não vazia, para um apontamento
  que cita o diff não aprovar a entrega, e aceita marcação de Markdown
  (`## STATUS:`, `**STATUS:**`) com a expressão da linha 756:
  `^[#[:space:]*]*STATUS:[[:space:]*]*APROVADO`. Exceções encontradas:
  `parecer-demanda-cebrap-r1.md` traz o STATUS na linha 3, depois de um
  título; os dois `avaliacao-*` começam com a mensagem de limite de sessão
  do Claude. Procure o STATUS nas primeiras linhas, não só na primeira, e
  deixe `avaliacao-*` e `revisao-*` fora da contagem de pareceres.
- **Conteúdo do `.aprovado`:** um objeto JSON (desde 05/10/2026) com
  `cabeca` (commit do ramo), `num` (último parecer), `limpo` (falso quando o
  worktree tinha alteração sem commit), `base`, `base_sha`, `ponto`,
  `candidate_sha`, `candidate_tree` (o que o revisor leu), `reviewer`,
  `model`, `author`, `local_verified` (verdadeiro quando a verificação local
  rodou inteira) e `independent` (falso na autorrevisão). Antes era uma
  linha `COMMIT N limpo|sujo`, que ainda é lida para o ponto de comparação e
  que o `--integrar` não aceita. Marca com `limpo` falso não move o ponto de
  comparação da próxima entrega. Esta pasta é gravável pelo
  agente isolado; a marca que o `--integrar` aceita fica na seção 2b.
- **Conteúdo do `.contexto.json`:** um objeto JSON gravado antes da
  chamada ao revisor, com `sessao`, `execucao`, `tarefa`, `rodada`,
  `candidate_sha`, `candidate_tree`, `base_sha`, `autor`,
  `revisor_solicitado`, `modelo_solicitado`, `pedido` (o texto integral
  mandado ao revisor), `protegido` (verdadeiro na rodada feita fora do
  isolamento) e `execucao_revisao`; `resposta_sha256` só quando a rodada
  traz `--resposta`. Quando o revisor responde, ganha `revisor_executado`,
  `modelo_executado`, `resultado` (`APROVADO`, `REVISAR` ou
  `APROVADO_PROVEDOR_UNICO`), `autoria_confiavel` e `local_verified`, e, só na
  sessão de provedor único, `independente`, sempre falso; na reprovação local
  e na falha do
  revisor esses campos faltam.
- **O que dá para recuperar:**
  - sessão, do nome: `validacao-<rotulo>-rN.md` e `parecer-<sessao>-rN.md`;
  - projeto e tarefa: a sessão é `slug-do-repo` ou `slug-do-repo--tarefa`
    (`bin/jangada-agente:261`). O projeto sai como slug, não como nome real;
  - N do arquivo: número sequencial na sessão, não a rodada da entrega. A
    rodada se reconstrói pela sequência: recomeça depois de cada APROVADO
    (conferido: r6 a r16 batem com as rodadas do validar.jsonl);
  - resultado: pela linha do STATUS;
  - itens: linhas `N.` do parecer, como faz o `registrar`;
  - data: só pelo mtime. Não é confiável nos antigos:
    `parecer-cadeia_produtiva--fatores-r1.md` tem mtime depois do r2;
  - revisor e autor: não estão no arquivo. No `parecer-*` (jangada-par) o
    autor era o Claude e o revisor o agy. No `validacao-*`, só pelo
    `SESSAO.json`, enquanto a sessão existir.
  - Não há tamanho de diff nem duração.
- **Como não contar duas vezes:** a data do validar.jsonl e o mtime do
  parecer caem no mesmo segundo (conferido em r6 a r16). Um parecer entra
  na conta só se não houver linha do validar.jsonl com o mesmo `rotulo` e
  diferença de até 60 segundos entre `data` e mtime. Em 26/09/2026 isso
  deixa de fora r6 a r16 e recupera r1 a r5 da sessão jangada e os 12
  `parecer-*` do jangada-par. O `limite` e o `erro` não geram arquivo; esses
  só existem no validar.jsonl.
- **Perda:** os `validacao-*` de 22/09 a 26/09 de sessões já encerradas
  foram apagados pelo `jangada-agente-fim`. Não há como recuperá-los.

## 2b. Revisões feitas fora do isolamento (revisoes/)

Pasta `$JANGADA_ESTADO/revisoes/`, modo 700, criada a partir de 28/09/2026.
O `jangada-isolar` a oculta, então o agente isolado não lê nem grava ali.

| Arquivo | Quem escreve | Quem apaga |
|---|---|---|
| `SESSAO.json` | `bin/jangada-agente`, fora do isolamento, ao abrir a sessão: `sessao`, `raiz`, `worktree`, `ramo`, `base`, `agente`, `perfil`, `desde`, `tarefa`, `inicio`, `revisor`, `delegar`, `execucao`, `atividade`, `tarefa_id`, `modelos_tarefa`, `coordenador_sessao`, `conta_agy`, os ausentes omitidos; a partir de 14/12/2026 o `perfil` vale na restauração do autor agy | `bin/jangada-agente-fim`, ao encerrar |
| `validacao-SESSAO-rN.md` | `bin/jangada-validar` rodado fora do isolamento: pelo atendente da sessão, a pedido do agente isolado (`--atendido`), ou pelo `--integrar` | `bin/jangada-agente-fim`, ao encerrar |
| `validacao-SESSAO.aprovado` | idem, no APROVADO: `COMMIT N limpo` ou `COMMIT N sujo` | `bin/jangada-agente-fim`, ao encerrar |
| `validacao-SESSAO.unico` | idem, na aprovação da sessão de provedor único, no lugar do `.aprovado` | `bin/jangada-validar`, com o modo valendo, quando está malformada ou é do mesmo commit e o parecer guardado dela não é o devolvido ([provedor único](provedor-unico.md#revisão)); `bin/jangada-agente-fim`, ao encerrar, depois de arquivar |
| `validar.jsonl` | idem, uma linha por rodada, no formato da seção 1 | ninguém |
| `verificar-SESSAO.log` | `bin/jangada-agente-fim`: na sessão comum, saída da suíte; no modo único, identificação `provedor único` e JSON da suíte isolada, antes da confirmação | ninguém |
| `validacao-SESSAO.erros` | `bin/jangada-validar --atendido`, quando o revisor falha ou vence o prazo: um inteiro, os erros seguidos; no 3, recusa novos pedidos ([isolamento](isolamento.md#o-atendente-da-revisão)) | `bin/jangada-validar` fora, na rodada com parecer; `bin/jangada-agente-fim`, ao encerrar |
| `execucoes-SESSAO.jsonl` | `nucleo/atendente.py`, a cada execução pedida pelo `jangada-rodar` (seção 14) | `bin/jangada-agente-fim`, ao encerrar, depois de arquivar |
| `mensagens/SESSAO.jsonl` | `nucleo/atendente.py`, a cada pergunta do `jangada-perguntar`, e `jangada-agentes --responder`, a cada resposta (seção 15) | `bin/jangada-agente-fim`, ao encerrar, depois de arquivar; `jangada-agentes --limpar-antigos`, se sobrou |
| `travas-rodar/SESSAO.lock` | `nucleo/atendente.py`, vazio, em sessão com regras de execução | ninguém |

- **Conteúdo do `.unico`:** um objeto JSON com os campos do `.aprovado` (seção
  2): `cabeca`, `num`, `limpo`, `base`, `base_sha`, `ponto`, `candidate_sha`,
  `candidate_tree`, `reviewer`, `model`, `author`, `local_verified` e
  `independent`, sempre falso. Tem mais três, do modo congelado na cópia:
  `provedor`, `ativacao` e `ate`. O `--integrar` a aceita somente nas sessões
  abertas com o modo, após as [conferências e confirmação](provedor-unico.md#integração). O
  `jangada-agentes` a mostra à parte ([avisos](provedor-unico.md#avisos)).
- **Registro da integração:** no modo único, o reflog da base traz a ação
  `integração: provedor único`. A marca `.unico` fica como estava.
- O `jangada-validar --metricas` lê os dois `validar.jsonl` e diz quantas
  aprovações vieram de fora. As rodadas com `provedor_unico` têm linha própria
  por revisor.
- O painel marca a origem `revisoes` e forma entregas próprias
  (`ROTULO#fora-N`), sem somá-las às taxas das rodadas da sessão.
- Sessão aberta antes de 28/09/2026 não tem a cópia `SESSAO.json`; o
  `jangada-validar` avisa que base, tarefa e revisor vêm do estado gravável.
- Desde 25/12/2026, todo `jangada-agente-fim` compara o registro com a cópia
  (seção 4). Cópia que é link, FIFO, ilegível ou de outra sessão, e
  `revisoes/` que não é pasta, fazem o encerramento recusar.
- Nenhuma sessão de tarefa alcança esta pasta: o isolamento é obrigatório, e
  `--sem-isolar` é ignorado com aviso.
- **De onde vêm as rodadas:** desde 17/10/2026, o agente isolado pede a
  revisão ao atendente ([isolamento](isolamento.md#o-atendente-da-revisão)),
  e o parecer, a marca e a linha da rodada vão para esta pasta. O limite de
  rodadas conta os `validacao-SESSAO-rN.md` daqui. O `validar.jsonl` do
  estado continua gravável pelo agente; `jangada-agente-fim`,
  `consumo_tarefa.py soma-revisor` e `nucleo/rodadas.py` contam só o
  `revisoes/validar.jsonl`. O `--rodadas-json` ainda lista as linhas do
  estado, com `protegida: false`.

## 3. Conversas do Claude Code

- **Caminho:** `~/.claude/projects/PASTA/SESSAO.jsonl` e, para subagentes,
  `~/.claude/projects/PASTA/SESSAO/subagents/agent-ID.jsonl` com
  `agent-ID.meta.json` ao lado. Na mesma pasta ficam `tool-results/`
  (saídas grandes de ferramenta, em `.txt`) e `memory/` (`.md`).
- **Quem escreve:** o Claude Code, a cada mensagem.
- **Tamanho em 26/09/2026:** 115 arquivos `.jsonl` (104 conversas e 11
  subagentes), 275,6 MB, o maior com 33,5 MB, em 30 pastas.
- **Datas:** linha mais antiga em 28/08/2026 10:29 UTC; mais recente em
  27/09/2026 02:42 UTC (26/09 23:42 no fuso local).
- **Acumulado dentro do arquivo, mas apagado por idade.** O
  `~/.claude/settings.json` não define `cleanupPeriodDays`, então vale o
  padrão de 30 dias. Evidência: o `stats-cache.json` registra a primeira
  sessão em 24/08/2026, e nenhuma linha anterior a 28/08 sobrou. A última
  limpeza está em `~/.claude/.last-cleanup` (26/09/2026 22:56 UTC).
- **Nome da pasta e cwd:** a pasta é o cwd do início da conversa com todo
  caractere fora de `[A-Za-z0-9]` trocado por `-`
  (`/home/u/.local/share/jangada-worktrees/cadeia_produtiva/mapa` vira
  `-home-u--local-share-jangada-worktrees-cadeia-produtiva-mapa`;
  `Construção` vira `Constru--o`). A troca perde informação: use o `cwd`
  das linhas, não a pasta. O `cwd` muda dentro da conversa quando o agente
  entra em subpastas (até 5 valores numa conversa, 96 na pasta `~`).
- **Projeto a partir do cwd:**
  1. Se começa por `$JANGADA_WORKTREES/`, o componente seguinte é o slug do
     repositório e o outro é a tarefa
     (`~/.local/share/jangada-worktrees/cadeia_produtiva/mapa/fontes` dá
     `cadeia_produtiva`, tarefa `mapa`).
  2. Se começa por `$JANGADA_PROJETOS/`, o componente seguinte é o nome
     real (`Demanda CEBRAP`).
  3. `/tmp/claude-1000/...` são testes aninhados em pastas temporárias;
     `~` e o resto ficam como "outros".
  O validar.jsonl e o eventos-agentes.jsonl gravam o nome real; o worktree e
  o nome da sessão usam o slug (`bin/jangada-agente:133`: minúsculas,
  transliteração ASCII, `[^a-z0-9_-]` vira `-`). Para cruzar, passe todos
  pelo mesmo slug.

### Tipos de linha

Contagem em 26/09/2026 (conversas principais; subagentes entre parênteses):
`assistant` 13.817 (775), `attachment` 10.654 (685), `user` 7.763 (455),
`atis-latch` 2.671, `last-prompt` 2.646, `ai-title` 2.190, `mode` 2.175,
`permission-mode` 2.172, `system` 1.087 (3), `bridge-session` 847,
`file-history-snapshot` 560, `queue-operation` 495, `agent-name` 130,
`cost-state` 109, `file-history-delta` 95, `frame-link` 94,
`agent-setting` 13, `artifact-autoreact-ledger` 6,
`artifact-comment-monitor` 4, `continued-in` 2.

### Linhas `assistant`

Campos de topo usados: `timestamp` (UTC, com `Z`), `cwd`, `sessionId`,
`requestId`, `uuid`, `parentUuid`, `isSidechain`, `agentId` (subagente),
`entrypoint`, `gitBranch`, `version`, `sessionKind` (`bg` em tarefa de
fundo), `quotaLimits` (raro, ver abaixo).

`entrypoint` separa a origem: `cli` (terminal), `sdk-cli` (`claude -p`,
como a revisão do `jangada-validar` com o Claude e o antigo jangada-par) e
`claude-vscode`.

`message`: `id`, `model`, `content`, `stop_reason`, `usage` e outros.

Modelos vistos: `claude-opus-5` (12.312 linhas), `claude-opus-5-5` (1.968),
`claude-sonnet-5` (275), `claude-haiku-4-5-20251001` (16),
`claude-opus-4-8` (5) e `<synthetic>` (16, mensagem gerada pelo próprio
Claude Code, sem consumo; descarte).

`message.usage`, com exemplo:

```json
{"input_tokens": 2, "cache_creation_input_tokens": 31930, "cache_read_input_tokens": 0,
 "output_tokens": 590, "output_tokens_details": {"thinking_tokens": 330},
 "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0},
 "service_tier": "standard",
 "cache_creation": {"ephemeral_1h_input_tokens": 31930, "ephemeral_5m_input_tokens": 0},
 "inference_geo": "not_available", "iterations": [{"input_tokens": 2, "output_tokens": 590, "...": "..."}],
 "speed": "standard"}
```

- `input_tokens`, `output_tokens`, `cache_creation_input_tokens` e
  `cache_read_input_tokens` estão em todas as 14.592 linhas.
- `output_tokens_details.thinking_tokens` existe em 13.830 linhas (95%);
  é maior que zero em 11.588. Faz parte de `output_tokens` (no exemplo,
  330 de 590): não some os dois. Em 7 linhas passa de `output_tokens`,
  provavelmente linhas parciais. As linhas antigas não têm o campo.
- O texto do raciocínio não fica guardado: 5.346 dos 5.585 blocos
  `thinking` estão vazios.
- `iterations` repete o consumo por iteração. Use os campos de cima, não
  some `iterations`.

**Repetição:** a mesma resposta aparece em várias linhas, uma por bloco de
conteúdo (texto, raciocínio, cada `tool_use`). Foram 14.592 linhas para
7.183 respostas distintas por `(message.id, requestId)`. Além disso, 99
respostas aparecem em mais de um arquivo (conversa retomada ou continuada),
então a chave vale para o conjunto todo, não por arquivo. Em 10 respostas o
`usage` difere entre as linhas: a primeira traz `output_tokens` parcial
(por exemplo 16) e a última o valor final (250). O `jangada-consumo`, do Core,
guarda a primeira linha vista e conta a menos nesses casos. O coletor deve
ficar com a linha de maior `output_tokens` de cada chave.

**Limite de uso:** `quotaLimits` aparece em 15 linhas, só quando o limite
foi atingido: `{"status": "rejected", "rateLimitType": "five_hour",
"resetsAt": 1789875600, ...}`. Mostra os blocos que bateram no limite, não
os que chegaram perto.

### Blocos `tool_use` (em `message.content` das linhas `assistant`)

`{"type": "tool_use", "id": "toolu_...", "name": "Bash", "input": {"command": "...", "description": "..."}}`

- Contagem: Bash 6.135, Read 539, Edit 149, Write 98, Grep 96, WebSearch
  59, Glob 48, AskUserQuestion 33, ToolSearch 28, WebFetch 27, Agent 11,
  Skill 10 e outros.
- Alvo: `input.file_path` em Read, Edit e Write; `input.notebook_path` no
  NotebookEdit (nenhum visto); `input.command` no Bash;
  `input.run_in_background` no Bash em segundo plano.
- Capacidades para o espaço de ferramentas: `input.skill` no `Skill`
  (jangada, dataviz, artifact-design, run), `input.subagent_type` no
  `Agent` (só `general-purpose`), nome `mcp__SERVIDOR__FERRAMENTA` nas
  ferramentas MCP (nenhuma chamada registrada até 26/09/2026).

### Resultado de ferramenta (linhas `user`)

Em `message.content` vem
`{"type": "tool_result", "tool_use_id": "toolu_...", "content": "...", "is_error": true}`.
O nome da ferramenta não vem no resultado: ligue pelo `tool_use_id` ao
`tool_use.id` da linha `assistant` anterior. `content` é texto ou lista de
blocos `{"type": "text", "text": ...}`. `is_error` falta em 1.156 dos 7.299
resultados; trate ausência como falso.

A linha `user` traz também `toolUseResult`. No Bash que terminou com código
zero é um objeto com `stdout`, `stderr`, `interrupted`, `isImage`,
`noOutputExpected` e, às vezes, `returnCodeInterpretation`. No Bash com
erro vira texto: `"Error: Exit code 1\n..."`.

**Falha de Bash:** `is_error` verdadeiro e `content` começando por
`Exit code N` (210 casos). Não existe campo numérico com o código de saída.
Outros `is_error` do Bash não são falha de teste e devem ficar de fora:
`Permission for this action was denied` (10), `The user doesn't want to
proceed` (9), `<tool_use_error>Blocked: ...` (6), `This Bash command contains
multiple operations` (2), `Interrupted` (1). O `returnCodeInterpretation`
(`No matches found` em 81, `Files differ` em 4) marca código 1 que o Claude
Code não trata como erro (grep sem resultado, diff com diferença); esses
vêm com `is_error` falso. `interrupted` nunca foi verdadeiro. Bash em
segundo plano devolve só o id da tarefa; a falha dele não aparece no
resultado.

### Subagentes

- `agent-ID.jsonl`: mesmo formato; `sessionId` é o da conversa mãe,
  `agentId` o do subagente, `isSidechain` verdadeiro. O `cwd` pode ser outro
  (dois subagentes rodaram na pasta de memória).
- `agent-ID.meta.json`: `{"agentType": "general-purpose", "description":
  "...", "toolUseId": "toolu_...", "spawnDepth": 1, "requestShape":
  "background", "requestNonInteractive": true}`. O `toolUseId` liga ao
  `tool_use` do `Agent` na conversa mãe.
- 11 subagentes em 26/09/2026. O `find -name '*.jsonl'` do
  `jangada-consumo` (Core) já entra nessas pastas.
- **Totais na conversa mãe.** No primeiro plano, o `tool_result` do `Agent`
  traz `toolUseResult.totalTokens`, `totalDurationMs`, `totalToolUseCount`
  e o texto devolvido. No segundo plano, o `tool_result` só diz
  `status: async_launched`; os totais vêm depois numa linha `attachment`
  de tipo `queued_command`, com `attachment.usage` (`totalTokens`,
  `toolUses`, `durationMs`) e um `prompt` com `<task-notification>`,
  `<task-id>ID</task-id>` e `<status>completed</status>` (ou `killed`). O
  relatório chega à parte, numa mensagem que começa por "Another Claude
  session sent a message:" com `<agent-message from="ID">`.
- **`totalTokens` é o contexto do último turno** (entrada, cache criado,
  cache lido e saída), não a soma dos turnos. Sem linha na mãe (conversa
  antiga ou subagente morto), o `jangada-subagentes` (comando opcional, fora do Core por ora) usa a mesma conta no
  último turno do `agent-ID.jsonl`.

### Outras linhas úteis

- `cost-state` (109 linhas): totais da conversa calculados pelo Claude Code:
  `totalCostUSD`, `totalAPIDuration`, `totalToolDuration`,
  `totalDuration`, `totalLinesAdded`, `totalLinesRemoved`, `startTime` (ms)
  e `modelUsage` por modelo. É cumulativo; use só a última linha de cada
  sessão, se usar.
- `ai-title`: título da conversa.
- `continued-in`: `continuedInSessionId`, a conversa que continuou esta.

## 4. SESSAO.json

Com política de projeto, `politica_projeto` e `mediacao` são booleanos
opcionais informativos em `agentes/SESSAO.json`. O primeiro indica regras em
`executar`. A política completa `politica_sessao` e seu `politica_sha256`
ficam apenas em `revisoes/SESSAO.json`, gravados pelo controlador na abertura.
O hash usa JSON canônico, chaves ordenadas, separadores sem espaços e UTF-8.
A restauração confere os dois campos juntos, o esquema, o hash e a raiz.
Com política, também confere a pasta da sessão contra `worktree` ou `raiz`
do registro protegido, nos três provedores. O provedor e o perfil também
precisam coincidir; perfil ausente equivale a vazio. Não relê a configuração de
projeto nem aceita política da cópia gravável em `agentes/`.
Registro protegido ausente segue a restauração anterior, sem aplicar política.
Ilegível, simbólico, não regular, maior que 1 MiB ou com JSON inválido, ele
recusa a restauração e a abertura do isolamento. O nome de outra sessão no campo
`sessao` só recusa quando a cópia traz `modo_unico`.

Com o projeto num [provedor só](provedor-unico.md), `revisoes/SESSAO.json` ganha
`modo_unico`, um objeto com `provedor`, `ate` (segundos desde 1970) e `ativacao`
(32 dígitos hexadecimais), copiados do modo na abertura. Na mesma cópia ficam o
autor, o revisor, a delegação e `modelos_tarefa`, todos do provedor do modo. Com
esse campo, a restauração tira tudo da cópia e só lê `conversa` do registro que
o agente grava. Esse registro ganha `provedor_unico`, com `provedor` e `ate`, que
nenhuma consulta usa: o [aviso](provedor-unico.md#avisos) sai da cópia protegida.
Na abertura do isolamento, o atendente lê esse registro uma vez e só executa
as regras dele (seção 14); com política que não confere, a sessão não abre.


- **Caminho:** `$JANGADA_ESTADO/sessoes/SESSAO/SESSAO.json`; na sessão aberta
  antes de 25/12/2026, `$JANGADA_ESTADO/agentes/SESSAO.json`.
- **Quem escreve:** `bin/jangada-agente:499` a `:516` cria;
  `bin/jangada-hook-claude` (linha 82), `bin/jangada-hook-agy` e
  `bin/jangada-hook-codex` atualizam `estado`, `mensagem`, `atualizado` e
  `conversa`;
  `bin/jangada-hook-agy` grava ainda `motivo_espera` e `ferramenta_pendente`,
  por `nucleo/hook_agy.py`;
  `bin/jangada-validar:704` e `:786` gravam `validacao`; `bin/jangada-agentes` marca
  `interrompido` (função `marcar`).
- **Exemplo:**

  ```json
  {"sessao": "jangada", "dir": "~/Projetos/jangada", "raiz": "~/Projetos/jangada",
   "worktree": "", "ramo": "", "base": "", "agente": "claude", "comando": "claude",
   "isolar": true, "estado": "trabalhando", "mensagem": "...",
   "desde": "2026-09-26T18:01:48-03:00", "atualizado": "2026-09-26T23:41:38-03:00",
   "inicio": "fbaec5e...", "revisor": "agy",
   "conversa": "bf9108eb-a715-46b6-8a8f-0b090376baa5", "validacao": "r1: APROVADO (agy)",
   "delegar": "agy", "coordenador": "dono"}
  ```

- **Campos:** `sessao`, `dir`, `raiz`, `worktree`, `ramo`, `base`,
  `agente`, `comando`, `isolar`, `estado` (`iniciado`, `trabalhando`,
  `aguardando`, `concluido`, `interrompido`), `mensagem`, `desde`,
  `atualizado`, `execucao` (sempre gravado: o identificador devolvido por
  `jangada-projeto sessao-iniciar`), e quando houver `tarefa`, `perfil`,
  `atividade` e `tarefa_id` (vínculos dados por `--atividade` e
  `--tarefa-id`), `inicio` (commit),
  `revisor`, `conversa`, `validacao`, `delegar` (sempre gravado),
  `coordenador` (sempre gravado), `coordenador_sessao`, `conta_agy` e
  `pid` (só o antigo par; nenhum script grava hoje, e o
  `jangada-agente-fim` não o lê nem mata processo por ele).
- `jangada-agente-fim` (função `conferir_estado`) recusa, sem alterar nada,
  o estado cujo `ramo` não seja `agente/NOME`, cujo `worktree` não seja
  `$JANGADA_WORKTREES/REPO/NOME` (sem link simbólico e registrado como
  worktree da `raiz`, com o mesmo diretório git comum), cuja `raiz` não seja
  a raiz de um repositório ou cuja `base` não seja nome de ramo. Desde
  25/12/2026, recusa também:
  - o `worktree` de outra sessão: `REPO--NOME`, tirado do caminho, tem de ser
    o nome da sessão pedida;
  - `worktree`, `ramo`, `raiz` ou `base` diferentes dos de
    `revisoes/SESSAO.json`, com ou sem worktree. Campo ausente, nulo e vazio
    são o mesmo valor. A mensagem diz o campo e os dois arquivos.

  A `execucao` que encerra o vínculo no cadastro do projeto sai da cópia. Sem
  cópia, o encerramento avisa; se a sessão também não tem worktree, a `raiz`
  não é passada ao `jangada-projeto`, e a execução fica aberta no cadastro. O
  `--limpar-concluidos` de `bin/jangada-agentes` mostra as sessões marcadas
  como `concluido` e só encerra depois de confirmação.
- `comando` e `isolar` são só para consulta. A pasta `agentes/` é gravável
  de dentro do `jangada-isolar`, então a restauração (`restaurar` em
  `bin/jangada-agentes:244`) não executa o `comando` nem respeita o
  `isolar`: recompõe o comando a partir de `agente`, `dir`, `perfil`,
  `conversa` e `revisor` validados, sempre com o isolamento, inclusive com
  `JANGADA_AGENTE_ISOLAR=0` na configuração.
- `coordenador` é declarado na abertura por `--coordenador` do
  `jangada-agente`. Sem a opção, vale `JANGADA_COORDENADOR`; sem os dois,
  vale `"dono"`. Hooks e `jangada-validar` não o alteram. Serve só para
  exibição na Central e no painel: nenhuma permissão, revisão ou integração
  depende dele.
- `coordenador_sessao` é gravado a partir de 17/10/2026 só quando a tarefa
  é aberta de dentro de uma sessão do `jangada-coordenador`: vale
  `JANGADA_COORDENADOR` quando há registro em `coordenadores/` com esse
  nome. Vai também para a cópia em `revisoes/`.
- `conta_agy` é gravado a partir de 25/10/2026 só quando há catálogo de contas
  do agy: nome da conta que o `jangada-agente` escolheu (ou que `--conta-agy`
  ou `JANGADA_AGY_CONTA` fixou) e passou ao `jangada-isolar --conta`. Vai
  também para a cópia em `revisoes/`, que vale; nulo ou texto. Sessão
  anterior não tem o campo.
- `motivo_espera`, `pergunta_aberta` e `ferramenta_pendente` existem enquanto a
  espera dura. O hook do agy grava `ask_question` e `ferramenta_pendente` a
  partir de 23/12/2026; o Core grava `pergunta_coordenador` e
  `pergunta_aberta`, de fora do isolamento, a partir de 26/12/2026:
  - `motivo_espera`: `ask_question`, com `estado` `aguardando` e a pergunta
    em `mensagem`, até 100 caracteres. Sai quando o dono responde. Ou
    `pergunta_coordenador`, com `pergunta_aberta` igual ao id da pergunta do
    `jangada-perguntar` (seção 15) e o resumo dela em `mensagem`. Enquanto
    este vale, os hooks dos três agentes não mudam `estado`, `mensagem` nem
    `atualizado`. Sai com a resposta, que devolve `estado` a `trabalhando`;
    em sessão `interrompido`, o estado fica.
  - `ferramenta_pendente`: o `run_command` que o agy vai rodar. Objeto com
    `nome`, `resumo` (até 100 caracteres do comando), `desde` (data) e
    `fora_da_lista` (booleano: o comando não está entre os liberados sem
    pergunta na abertura da sessão). Não muda o `estado`. Sai no
    `PostToolUse`, no turno seguinte ou no fim do turno; comando que o dono
    recusou na janela fica ali até um desses dois últimos.
  - Os textos entram sem sequências ANSI, controles e marcas de direção. O
    registro é gravável pelo agente: valem para exibição, não como prova.
- `conversa` é o `sessionId` do Claude (nome do `.jsonl`) ou o
  `conversationId` do agy (nome do `.db`). É o único lugar que liga a sessão
  do jangada à conversa. No agy, vale a primeira conversa válida da sessão:
  o hook dispara também para subagentes, com o id deles. Uma conversa nova
  aberta na mesma janela não troca o campo.
- **Sobrescrito** a cada evento. Não tem histórico.
- **Quem apaga:** `bin/jangada-agente-fim:264`, ao encerrar;
  `limpar_orfaos` em `bin/jangada-agentes:133` a `:159`, quando a sessão
  tmux não existe mais: estado `concluido` ou `aguardando` fica 24 horas
  (`JANGADA_AGENTES_GUARDAR`), `interrompido` fica 168 horas; sessão sem
  pid em andamento vira `interrompido` em vez de sumir.
- **Desde:** um arquivo por sessão viva. Em 26/09/2026 só havia
  `jangada.json`.

## 5. foco.historico

- **Caminho:** `$JANGADA_ESTADO/agentes/foco.historico`.
- **Quem escreve:** `registrar_foco` em `bin/jangada-agentes:350` a `:356`,
  chamada por `focar`.
- **Formato:** uma sessão por linha, a mais recente no fim, sem repetição
  seguida. Sem horário. Exemplo: `jangada`, `tcc1`, `jangada`.
- **Sobrescrito:** reescrito inteiro a cada troca, com as últimas 20
  linhas. Em 26/09/2026 tinha 5 linhas.
- Serve para o `--anterior`, não para medir. O horário da troca passa a ir
  para o eventos-agentes.jsonl (seção 8).

## 6. agy (Antigravity)

### conversations/*.db

- **Caminho:** `~/.gemini/antigravity-cli/conversations/ID.db`, um SQLite
  por conversa, incluídas as conversas de subagente e as revisões feitas
  pelo `jangada-validar` com `agy -p`.
- **Tamanho em 26/09/2026:** 104 arquivos, 294 MB. Mais antigo em
  19/09/2026, dia da instalação do agy (`installation_id`). Nada foi
  apagado até agora; não achei regra de limpeza no `settings.json` do agy.
- **Abrir só para leitura:** `sqlite3.connect("file:ARQ?mode=ro", uri=True)`.
- **Tabelas:**
  - `trajectory_meta(trajectory_id, cascade_id, trajectory_type, source)`:
    uma linha; `cascade_id` é o nome do arquivo.
  - `steps(idx, step_type, status, has_subtrajectory, metadata,
    error_details, permissions, task_details, render_info, step_payload,
    step_format)`: um passo por linha; colunas em protobuf.
  - `gen_metadata(idx, data, size)`: uma linha por chamada ao modelo,
    protobuf.
  - `executor_metadata(idx, data)`, `parent_references(idx, data)`,
    `battle_mode_infos(idx, data)`: protobuf.
  - `trajectory_metadata_blob(id, data)`: uma linha, protobuf.
- **Datas:** `google.protobuf.Timestamp` (`{1: segundos, 2: nanos}`) no
  campo 1 de `steps.metadata` (criação do passo) e no campo 2 de
  `trajectory_metadata_blob.data` (início).
- **Pasta:** `trajectory_metadata_blob.data`, campo 1.1, em URI
  (`file:///home/u/Projetos/jangada`); 1.3 traz o remoto git e 1.4 o ramo.
- **Tokens:** não há esquema publicado. O que se vê decodificando o
  protobuf sem o `.proto`:
  - `gen_metadata.data`, campo 1.19: nome do modelo (em 5.187 das 5.197
    chamadas, `gemini-3.8-flash`, removido do catálogo em 01/12/2026);
  - campo 1.4: inteiros nos campos 1, 2, 3, 5, 6, 9 e 10. Em 5.182 chamadas
    vale 3 = 9 + 10, o que sugere saída total = raciocínio + resposta. O
    campo 1 fica constante na conversa, o 5 cresce como cache lido, o 2
    varia. O mesmo bloco se repete em `steps.metadata`, campo 9;
  - campo 1.9.10: um número que cresce (contexto?) e 256000 (janela?).
  Nenhum desses significados foi conferido com um valor que o agy mostre.
  **Conclusão:** não há contagem de tokens confiável. O agy fica fora do
  consumo, e o painel diz isso.

### conversation_summaries.db

`~/.gemini/antigravity-cli/conversation_summaries.db`, tabela
`conversation_summaries`, em colunas SQL legíveis: `conversation_id`,
`title`, `step_count`, `last_modified_time`, `workspace_uris` (lista JSON,
às vezes vazia), `status`, `parent_conversation_id`, `nesting_depth` (0 ou
1 para subagente), `last_user_input_time`, entre outras. 105 linhas, de
19/09/2026 a 26/09/2026. Serve para contar conversas e passos por pasta sem
decodificar protobuf. É sobrescrita por conversa.

### Subagentes do agy

`~/.gemini/antigravity-cli/brain/CONVERSA/.system_generated/subagents/ID.json`:
`{"conversationId": "...", "subagentDescriptor": {"typeName": "research",
"role": "..."}, "state": "SUBAGENT_STATE_ALIVE", "spawnStepIndex": 48,
"workspaceUris": ["file:///home/u/Projetos/jangada"]}`. 10 arquivos, de
22/09 a 25/09/2026. Sem data no conteúdo (só mtime). A conversa do
subagente tem `.db` próprio.

## 7. Outros registros

- `~/.cache/jangada/consumo.json`: cache do `jangada-consumo` (Core),
  sobrescrito a cada 60 segundos. Campos `ativo`, `inicio`, `fim`,
  `mensagens`, `entrada`, `saida`, `cache_criado`, `cache_lido`, `total`.
  Só o bloco de 5 horas atual; sem histórico.
- `$JANGADA_ESTADO/migracoes/`: marcas de migrações aplicadas, gravadas
  pelo repositório jangada-shell. Fora do Core.
- `$JANGADA_ESTADO/tarefas/*.md`: especificações de tarefa escritas à mão.
- `$JANGADA_ESTADO/coordenadores/SESSAO.json` (pasta modo 700, a partir de
  17/10/2026): um por coordenador aberto pelo `jangada-coordenador`. Campos
  `sessao`, `projeto` (raiz absoluta), `provedor` (`claude`, `codex`, `agy`), `modelo`, `estado` (`iniciado`,
  `trabalhando`, `aguardando`, `concluido`, `encerrado`), `ultima_linha`
  (até 200 caracteres, sem caracteres de controle), `desde`, `atualizado` e,
  depois de `--finalizar` ou `--fim`, `encerrado` (data). Acrescenta
  `atuacao_id` (texto opaco seguro) e `ciclo` (`aberta` ou `encerrada`),
  independentes do estado dos hooks. `modelo` indica a escolha solicitada,
  não atesta execução remota. É opcional no legado; a abertura
  grava `opus`, `gpt-6-astra` ou `gemini-4-argon-high`, conforme o provedor.
  Registro com modelo divergente é recusado. O comando cria; os hooks dos três
  provedores atualizam `estado`, `ultima_linha` e `atualizado` só com
  `JANGADA_COORDENADOR` definido e identidade correspondente em
  `JANGADA_ATUACAO_ID`, por arquivo temporário e troca atômica. Novos processos
  recebem `JANGADA_COORDENADOR_PROVEDOR`; o persistidor recusa origem declarada
  divergente do registro. Cada hook fixa a própria origem (`claude`, `codex`
  ou `agy`) ao registrar, sem usar a herdada, e o persistidor recusa origem
  ausente: um Claude ou Codex chamado dentro do coordenador agy não altera o
  registro do pai, mesmo com a identidade dele. O hook agy também exige
  identidade e ignora chamadas auxiliares ou com papel de apoio. Até
  `c874caa` os hooks Claude e Codex herdavam a origem; a regressão está em
  `testes/coordenador.sh`.
  A partir de 01/12/2026, dois campos opcionais guardam onde a atuação parou:
  `onde_parou` (texto com quebras de linha, até 2000 caracteres) e
  `onde_parou_em` (data). Saem da resposta final do coordenador no fim de
  turno (Stop do Claude, Stop e Interrupt do Codex), pelo
  `last_assistant_message` do hook: a última seção cujo título Markdown
  começa por "O que falta", sem diferenciar maiúsculas, até o próximo título
  de nível igual ou acima, fora de blocos cercados. O texto é limpo (sem ANSI
  nem caracteres de controle, exceto a quebra de linha), recortado e cortado
  em 1997 caracteres mais "...". Resposta sem a seção, ou com a seção só com o
  título, mantém o valor e a data anteriores. SessionEnd, notificação, pedido
  do dono e eventos de ferramenta não mexem nos dois campos. O texto vai do
  hook ao `jangada-coordenador --com-resposta` só pela entrada padrão, com
  teto de 1 MiB em cada ponta. Evento maior registra só o estado no Claude e
  é descartado no Codex, que sem ler o `agent_id` não distingue subagente. As
  cercas de código seguem o Markdown (fechamento com pelo menos o número de
  crases da abertura, só espaços depois), e a limpeza tira as sequências de
  escape inteiras (OSC, CSI) antes dos controles soltos. É dado: o
  Core grava e devolve, não executa. O agy não entrega a resposta final ao
  hook, e para ele os campos ficam ausentes. Registro sem eles continua
  válido; com eles, `onde_parou` precisa ser texto e `onde_parou_em` data.
  SessionStart indica início; PreInvocation indica trabalho; Stop só muda o registro
  com `fullyIdle=true` booleano. Campo ausente, inválido ou falso não comprova
  ociosidade. `terminationReason=USER_CANCELED` informa turno interrompido
  sem fechar a atuação. O agy não fornece a última resposta nesse evento.
  Na homologação real de 30/10/2026 (agy 1.4.11), Esc interrompeu o turno sem
  entregar Stop ao hook: o registro ficou em `trabalhando`. Stop,
  Interrupt, SessionEnd e saída do processo não encerram o ciclo.
  Registro legado ainda sem identidade aceita hooks sem identidade;
  após a migração, hooks antigos são ignorados. Na mesma pasta, `codex-hooks-confianca.json`
  guarda a aprovação dos hooks do coordenador com Codex
  (`bin/jangada-codex-hooks`). A passagem manual só abre outro provedor depois
  da saída voluntária da sessão tmux anterior. Sob a trava, a presença real
  no tmux prevalece sobre registro antigo; sessão viva exige registro regular
  válido com projeto e provedor reconhecidos. Um painel retido após falha do
  cliente ainda mantém a sessão presente no tmux; o dono confere e fecha a
  janela antes da passagem. O nome da sessão é associação
  operacional por projeto. Abertura sem sessão viva retoma a atuação aberta,
  conservando identidade, data original e demais dados, inclusive em outro
  provedor. Legado sem data `encerrado` válida é aberto, mesmo com estado
  `encerrado` de hook antigo; a abertura migra, a consulta só lê e devolve
  identidade nula antes da migração. Legado com data legítima é encerrado.
  Registro inválido ou de projeto homônimo é recusado também sem sessão viva.
  O estado da passagem fica em `.jangada/estado.md` e `.jangada/coordenacao.md`; leituras e
  conferências do sucessor estão no [ciclo da tarefa](ciclo-da-tarefa.md#coordenador).
- `$JANGADA_ESTADO/coordenadores/historico/ATUACAO_ID.json`: checkpoint
  imutável da atuação encerrada, pasta modo 700 e arquivo modo 600.
  Contém `versao: 1`, `registro` (dados da atuação encerrada) e `pendencias`
  (lista de `sessao` e `origem` relativa em `revisoes/`). Não abre documentos
  do projeto, históricos ou credenciais dos provedores, nem executa texto.
  `--finalizar SESSAO` recusa sessão viva sem matar processos; depois da
  saída, marca ciclo e data, arquiva e informa quantas pendências preservou.
  A repetição mantém data e arquivo. `--fim` é a API antiga que também mata
  a sessão e marca encerramento explícito; não serve para interrupção.
  Nova abertura só substitui o registro encerrado depois de arquivá-lo,
  com nova identidade. Pendências protegidas continuam associadas ao projeto.
  Checkpoint existente válido é reutilizado sem nova varredura de pendências.
  Histórico ou pendências necessários inválidos recusam antes de alterar o
  registro ou de `--fim` matar a sessão. Falha ao publicar checkpoint novo
  mantém o registro encerrado para nova tentativa; arquivo inválido ou link
  não é sobrescrito. A mesma trava `flock`, ou a
  alternativa por pasta, serializa abertura, finalização e hooks. Ninguém
  apaga o histórico automaticamente. Arquivos do projeto são salvos pelo
  coordenador antes da saída, conforme a skill compartilhada.
- `~/.claude/history.jsonl`: um pedido digitado por linha, `display`,
  `pastedContents`, `timestamp` (ms), `project` (cwd), `sessionId`. 2.617
  linhas desde 02/05/2026; não é apagado pela limpeza de 30 dias. Serve
  para contar pedidos por projeto e dia fora da janela das conversas.
- `~/.claude/stats-cache.json`: resumo do próprio Claude Code, de
  24/08/2026 a 21/09/2026 (`lastComputedDate`): `dailyActivity` (mensagens,
  sessões e ferramentas por dia), `dailyModelTokens` (total de tokens por
  modelo e dia, sem separar tipo), `modelUsage`, `hourCounts`. Sobrescrito;
  cobre dias que as conversas já perderam.
- `~/.gemini/antigravity-cli/history.jsonl`: pedidos ao agy, `display`,
  `timestamp` (ms), `workspace`, `conversationId`. 187 linhas desde
  19/09/2026.
- `~/.gemini/antigravity-cli/log/cli-DATA.log`: log do agy no formato glog,
  um por execução, 104 arquivos (6,2 MB) desde 19/09/2026. Não traz
  consumo; serve para achar erros do revisor.
- `~/.config/jangada/eventos.json`: agenda do `jangada-calendario`, sem
  relação com os agentes.

## 8. eventos-agentes.jsonl (novo, a partir de 26/09/2026)

- **Caminho:** `$JANGADA_ESTADO/eventos-agentes.jsonl` (comum, sessões antigas
  e gravações de fora do isolamento, como `focar` e `jangada_estado_da_pergunta`),
  `$JANGADA_ESTADO/sessoes/SESSAO/eventos-agentes.jsonl` (sessão aberta) e
  `$JANGADA_ESTADO/encerradas/SESSAO.AAAAMMDD-HHMMSS-PID/eventos-agentes.jsonl`
  (sessão encerrada). Dentro do isolamento o caminho segue sendo o da raiz,
  montado sobre o da própria sessão.
- **Quem escreve:** a função `jangada_registrar_evento` em
  `bin/jangada-config`, chamada por `bin/jangada-hook-claude` (mudança de
  estado, início e fim), `bin/jangada-hook-agy` (mudança de estado) e
  `bin/jangada-agentes`, função `focar` (troca de foco).
- **Formato:** uma linha por mudança de estado:

  ```json
  {"data": "2026-09-26T23:50:00-03:00", "sessao": "jangada--tarefa", "projeto": "jangada", "agente": "claude", "estado": "aguardando"}
  ```

  - `data`: ISO com fuso (`jangada_data_iso`).
  - `projeto`: último componente de `.raiz` (ou `.dir`) do `SESSAO.json`,
    nome real, não slug.
  - `agente`: `claude` ou `agy`.
  - `estado`: `inicio`, `trabalhando`, `aguardando`, `concluido`, `fim` ou
    `foco`. O `SESSAO.json` grava `iniciado`; aqui o valor é `inicio`.
  - `execucao`: o `.execucao` do `SESSAO.json`, quando tem a forma `exe-`
    mais 16 hexadecimais; senão `null`. Presente em toda linha nova.
- **Subagentes do Claude:** com o hook de subagentes do Claude Code
  (SubagentStart e SubagentStop), o `eventos-agentes.jsonl` ganha linhas
  com estado `subagente-inicio` e `subagente-fim`. Elas trazem três campos
  opcionais a mais: `subagente_id` (o `agent_id`, igual ao `agent-ID` de
  `subagents/` da conversa), `subagente_tipo` (o `agent_type`) e `conversa`
  (o `session_id`). Essas linhas não mudam o estado da sessão. Quem mede
  tempo por estado deve ignorá-las, como ignora `foco`.
- **Acumulado.** O arquivo comum nunca é apagado nem reescrito; a pasta da
  sessão encerrada em `encerradas/`, com o `eventos-agentes.jsonl` dela, pode
  ser apagada pela retenção da seção 13.
- **Limites do registro:**
  - só sessões abertas pelo `jangada-agente` (com `JANGADA_SESSAO`);
  - o agy não tem evento de início, fim nem pedido de permissão: só
    `trabalhando` e `concluido`. Um agy parado numa pergunta conta como
    trabalhando;
  - no Claude, o aviso `idle_prompt` vira `concluido`, e o `SessionEnd`
    do `/clear` não gera linha;
  - os hooks rodam da cópia instalada em `~/.local/share/jangada-core/bin`
    (`~/.claude/settings.json`, `~/.gemini/config/hooks.json`). O registro
    só começa depois de instalar a versão nova.

## 9. delegacoes.jsonl (novo, a partir de 27/09/2026)

- **Caminho:** `$JANGADA_ESTADO/delegacoes.jsonl` (comum, sessões antigas e
  chamadas fora do isolamento), `$JANGADA_ESTADO/sessoes/SESSAO/delegacoes.jsonl`
  (sessão aberta) e `$JANGADA_ESTADO/encerradas/SESSAO.AAAAMMDD-HHMMSS-PID/delegacoes.jsonl`
  (sessão encerrada). Dentro do isolamento o caminho segue sendo o da raiz,
  montado sobre o da própria sessão.
- **Quem escreve:** `bin/jangada-delegar`, função `registrar`, uma linha
  por chamada, atendida ou recusada. O `bin/jangada-isolar` libera a escrita só
  no arquivo da própria sessão (ou num arquivo vazio efêmero sem sessão). O
  arquivo comum nunca é apagado; a pasta da sessão encerrada em `encerradas/`,
  com o `delegacoes.jsonl` dela, pode ser apagada pela retenção da seção 13.
- **Exemplo:**

  ```json
  {"data":"2026-09-27T09:10:00-03:00","sessao":"jangada","projeto":"jangada","pasta":"/home/u/Projetos/jangada","papel":"explorador","destino":"agy","modelo":"gemini-4-neon-high","segundos":41,"codigo_saida":0,"palavras":250,"tokens_retorno":420,"passos":18,"tokens_agy":61000,"cota_antes":93.87,"cota_depois":93.87,"recusa":false,"motivo":"","conversa":"..."}
  ```

- **Campos:**
  - `pasta`: raiz git da pasta atual; é por ela que o validar liga a
    delegação à entrega.
  - `destino`: `agy`, `claude` (perfil sem agy; recusa), `local` (Ollama local)
    ou `codex-economico` (modelo explicitamente configurado).
    `nativo` identifica recusa numa sessão antiga do agy restaurada.
    Vazio quando a seleção por capacidade termina sem executor.
  - `conta`: nome da conta do agy usada. Sem catálogo de contas é `principal`;
    com catálogo, `null` até a conta ser escolhida e ativada (uma recusa
    anterior à seleção não nomeia conta) e nos outros destinos. Opcional em
    registros anteriores.
  - `modelo`: modelo do agy (ex.: `gemini-4-neon-high`) ou modelo local (ex.: `qwen3:4b`).
  - `codigo_saida`: 0 atendida, 4 recusada.
  - `versao_registro`: 3 nos registros com seleção por capacidade e recusas
    estruturadas; campos anteriores continuam disponíveis.
  - `delegacao_id`: UUID da chamada. Sem seleção em andamento, o
    `roteamento_id` repete esse valor.
  - `roteamento_id`: identifica as tentativas da mesma seleção.
  - `execucao`: `JANGADA_EXECUCAO` da sessão; `null` fora dela.
  - `capacidade`: capacidade documental solicitada, ou vazio na chamada antiga.
  - `decisao`: ordem por capacidade, destino explícito ou configuração anterior.
  - `fontes_autorizadas`: fontes explícitas desta chamada; lista vazia sem fontes locais.
  - `urls_autorizadas`: páginas HTTPS cujos domínios foram autorizados por `--url`;
    lista vazia nas demais chamadas.
  - `cotas_modelos`: consultas de cota aos candidatos, em ordem. Cada item tem
    `modelo`, `conta`, `grupo` e `percentual`; este é número ou `null` quando desconhecido.
    `conta` identifica a conta consultada e é opcional em registros anteriores.
    A lista fica vazia nos destinos que não consultam o agy.
  - `registro_ferramentas`: pasta privada do cliente para conferir conversas e
    ferramentas, ou texto vazio quando não houve esse executor.
    Esses quatro campos são opcionais em registros anteriores.
  - `motivo_codigo`: motivo estável da recusa; vazio no sucesso. O
    implementador usa `sem_login_agy` só quando o isolador detecta a falta do
    login: sessão sem o soquete do implementador, item ausente no keyring ou
    código 69. Com o item presente e a credencial do agy vencida ou inválida,
    o agy sai com código 1 e o registro diz `erro_execucao`, com o código de
    saída no `motivo`; a renovação do login é feita fora do isolamento.
    Sem o agy real não há sinal confiável da falha de autenticação, e o dono
    decidiu esse escopo em 25/10/2026.
    `modelo_fora_do_catalogo` sai no agy quando nenhuma combinação de conta e
    modelo da lista está no catálogo (`agy models`) ou todas responderam que o
    modelo não é reconhecido; o `motivo` diz, por conta, os modelos que
    faltam. Só é o motivo final quando foi o primeiro registrado.
    No `codex-economico`, `erro_execucao` e `cota_desconhecida` trazem no
    `motivo`, entre parênteses, o resumo da falha (mensagem do evento do
    Codex ou última linha útil do `stderr`, até 300 caracteres, sem
    sequências de controle), a partir de 04/12/2026. É texto de fora,
    só gravado e mostrado.
  - `verificacao`: `nao_exigida`, `reprovada`, `referencias_validas` ou
    `referencias_e_requisitos_validos`, com explicações e referências por requisito.
    Extração tipada usa `estrutura_e_referencias_validas`: campos, tipos,
    pares nulos e posições presentes no trecho, sem conferência semântica.
    Referências válidas não comprovam a interpretação do conteúdo.
  - `requisitos`: lista dos itens exigidos por `--requisito`; vazia sem essa opção.
  - `campos_extracao`: declarações `campo:tipo` de `--extrair`; vazia sem essa opção.
  - `consolidacao`: `deterministica` quando a extração uniu partes sem geração;
    vazio nos demais casos. A união recusa valores conflitantes.
  - `verificacao_escopo`: `relatorio_completo` na seleção documental;
    `nenhum` nas chamadas anteriores. A prévia cortada pode omitir referências.
  - `artefato`: arquivo completo gravado, ou vazio quando não foi gravado.
  - `relatorio_cortado`: indica se o relatório devolvido é uma prévia.
  - `chamadas_executor`: chamadas ao modelo neste executor, incluindo partes
    locais; `null` se a interrupção impedir conhecer o total.
  - `tentativas`: destinos descartados ou executados até esse registro, um
    objeto por destino com `destino`, `motivo_codigo`, `motivo`,
    `codigo_saida` e `chamadas` (`null` quando o executor não informou). O
    registro seguinte pode repetir o histórico; não some novamente essas
    contagens.
  - `chamadas_local`: lista com a medida de cada chamada ao Ollama; `null`
    quando o destino não é `local`. Cada medida tem `id` (`delegacao_id`,
    dois pontos e a ordem da chamada), `modelo`, `fase` (`documento`,
    `fatia` ou `consolidacao`), `indice`, `codigo_transporte` (saída do
    curl), `tokens_entrada`, `tokens_saida`, `cache_lido` e `tempos_ms`
    (`total`, `carregamento`, `entrada`, `geracao`, em milissegundos),
    com `null` no que a API não informou.
  - `documento_chars`, `contexto`: caracteres do documento lido e janela de
    contexto (`JANGADA_LOCAL_CTX`) na delegação local; `null` nas demais.
  - `ferramentas_disponiveis`: `false` nos destinos `local` e
    `codex-economico`; `null` nos demais.
  - `palavras`, `tokens_retorno`: tamanho do que voltou ao Claude
    (caracteres impressos divididos por 4, relatório cortado em 600
    palavras).
  - `retorno_chars`: os mesmos caracteres impressos, sem a divisão.
  - `passos`: linhas da tabela `steps` do `.db` da conversa do agy.
  - `tokens_agy`: `usage.total_tokens` da saída JSON do agy.
  - `tokens_codex_entrada`, `tokens_codex_saida` (opcionais): consumo informado
    pelo evento `turn.completed` do executor Codex. Ausência permanece `null`.
  - `tokens_local_entrada` (opcional): tokens de prompt avaliados pelo Ollama
    (`prompt_eval_count`).
  - `tokens_local_saida` (opcional): tokens de resposta gerados pelo Ollama
    (`eval_count`).
  - `sem_fonte` (opcional): linhas do relatório com 25 caracteres ou mais,
    fora de título, código, tabela e citação, sem caminho:linha, URL,
    página ou célula. Aproxima as afirmações sem fonte.
  - `cota_antes`, `cota_depois`: menor `remaining_fraction` entre as janelas
    ativas do grupo do modelo no `/usage`, em porcentagem com duas casas;
    cota positiva menor que 0,01% aparece como 0,01.
    O antes pode vir do cache de 5 minutos. Uma delegação pequena não move esse número.
  - `recusa`, `motivo`: por que não delegou (cota zerada, desconhecida ou
    abaixo de `JANGADA_DELEGAR_COTA_MIN`, padrão 0%, agy
    falhou, agente não achado, ação negada sem resposta, perfil, Ollama
    fora do ar, modelo ausente, memória insuficiente ou jogo aberto).
  - Campos numéricos sem valor ficam `null`.

## 10. Cache incremental e cobertura do Codex

Arquivos derivados em `$JANGADA_ESTADO/painel/`, criados pelo adaptador
`default/painel/metricas.py`, a partir de 01/10/2026:

| Arquivo | Conteúdo | Atualização |
|---|---|---|
| `codex-jangada.json` | posições e metadados das conversas geridas pela Jangada | troca de nome depois de ler a fonte sem erro |
| `codex-interface_externa.json` | posições e metadados do histórico externo | mesma regra, com origem separada |
| `cobertura.json` | situação e data da coleta de cada fonte | publicado pelo coletor junto às métricas |

Os caches Codex têm `versao`, `raiz`, `limite` de retenção e `arquivos`. Cada arquivo guarda
posição em bytes, inode, dispositivo, tamanho, data de alteração, assinatura
das bordas consumidas, contexto, contadores e registros normalizados dentro
da retenção. Não guarda mensagens, argumentos,
resultados textuais de ferramentas ou credenciais. Cache ausente ou com JSON
inválido é reconstruído; arquivos truncados ou substituídos são relidos.

Na cobertura, `atualizado` é a última coleta válida e `ultima_tentativa` é
a chamada mais recente, mesmo com falha. `ultimo_dado` informa a data do
registro mais recente dentro da retenção. `dados_preservados` identifica
registros conservados após erro; nesse caso, as contagens continuam sendo
as do cache preservado. `erro` registra somente a classe da exceção, sem
conteúdo externo. Nas fontes Codex, `arquivos_lidos`, `bytes_lidos` e
`linhas_lidas` medem a leitura dos registros na chamada, não consumo de tokens.
Os bytes incluem o trecho final incompleto, relido até receber a quebra de
linha. A contagem de linhas inclui apenas registros completos. A leitura das
bordas para conferir assinaturas não entra nessas contagens.

## 11. consumo-tarefas.jsonl

- **Caminho:** `$JANGADA_ESTADO/consumo-tarefas.jsonl`.
- **Quem escreve:** `bin/jangada-agente-fim`, função `registrar_consumo_tarefa`,
  após parar a sessão e preservar as evidências, antes de remover a pasta de trabalho.
- **Formato:** JSON Lines, uma linha por sessão e execução, acrescentada sob trava.
- **Campos:**
  - `sessao`: nome da sessão encerrada.
  - `projeto`: nome da pasta do repositório principal; `null` quando a cópia
    protegida da sessão está ausente ou inválida, ou quando a raiz protegida
    é inválida.
  - `execucao`: identificador da execução; `null` sem vínculo.
  - `autor`: provedor do agente da sessão; vazio quando a cópia protegida
    está ausente ou inválida, ou quando o provedor não é reconhecido.
  - `modelo`: modelo encontrado nos registros do autor; `null` quando ausente.
  - `tokens`: `entrada`, `saida` e `cache_lido`, inteiros ou `null` quando não medidos.
  - `motivo`: motivo da medição ausente; `null` quando medida.
  - `inicio`: data de criação da sessão, com fuso; `null` quando ausente.
  - `fim`: data da medição após parar o agente, com fuso.
  - `contexto_inicial` (desde 17/10/2026): tokens lidos pela primeira resposta
    do autor, somando entrada, cache criado e cache lido. Claude: primeira
    resposta do registro da conversa após o início. Codex: primeiro
    `token_count` com uso no rollout, cujo `input_tokens` já inclui o cache.
    `null` quando não medido.
  - `motivo_contexto` (desde 17/10/2026): motivo de `contexto_inicial` nulo;
    `null` quando medido. Linhas anteriores não têm os dois campos.
  - `tokens_revisor` (desde 17/10/2026): soma, campo a campo, do
    `tokens_revisor` das rodadas da sessão em `revisoes/validar.jsonl`
    (seção 1). Entram as linhas com o mesmo `rotulo`
    e `execucao`, etapa `revisor`, resultado `aprovado`, `revisar` ou
    `aprovado_provedor_unico` e, com
    `inicio` conhecido, `data` a partir dele. Tem `entrada`, `saida`,
    `cache_lido` e `total`, cada um `null` quando nenhuma rodada mediu aquele
    campo, mais `rodadas_medidas` (rodadas com algum campo medido) e
    `rodadas` (rodadas que entraram). Falha da soma deixa tudo `null`.
    As linhas do `validar.jsonl` do estado, graváveis pelo agente, ficam
    fora da soma. Linhas anteriores não têm o campo.
- **Acúmulo e limpeza:** não é sobrescrito nem apagado no encerramento.
  Uma medição ausente não bloqueia a limpeza da sessão. O consumo do revisor
  fica em `tokens_revisor`, separado de `tokens`. Consulte o
  [contrato dos indicadores](indicadores.md).

## 12. cotas.json

- **Caminho:** `$JANGADA_ESTADO/cotas.json`, modo 0600, desde 24/10/2026.
- **Quem escreve:** `orquestracao/cotas.py`, pelo comando
  `jangada-router cotas [--atualizar] [--permitir-remoto]`. O
  `jangada-delegar` não grava nele: o arquivo é derivado e nada nele decide
  a escolha de conta ou modelo.
- **Formato:** um objeto JSON, sobrescrito inteiro a cada execução (arquivo
  temporário na mesma pasta e `os.replace`, sem JSON truncado). O comando
  também o imprime.
- **Campos:**
  - `versao`: sempre `1`.
  - `gerado`: data da geração, em UTC (`+00:00`).
  - `provedores`: lista, nesta ordem: uma entrada do agy por conta do
    catálogo `contas/agy.json` (sem catálogo, só `principal`), o Codex e o Claude.
    - `provedor`: `agy`, `codex` ou `claude`.
    - `conta`: nome da conta do agy; `null` nos outros.
    - `motivo`: preenchido só quando `grupos` está vazia. O Claude sem
      `cota-claude.json` traz `nao_medido_por_este_provedor`, como antes de
      11/11/2026. Catálogo de contas inválido traz `consulta_falhou`, sem conta
      inventada.
    - `grupos`: um objeto por grupo de consumo (`gemini` e `3p` no agy, `codex`
      no Codex, `claude` no Claude quando há observação da barra de status).
      No agy entram os grupos dos modelos de `JANGADA_DELEGAR_MODELOS` e os que
      o `/usage` trouxer. Desde 04/12/2026 `gemini-4-argon-*` conta no grupo
      `gemini`; o `gemini-argon-wtu`, se o `/usage` ainda o trouxer, aparece
      depois dos esperados, como qualquer grupo desconhecido.
      - `grupo`: identificador, só `a-z`, `0-9` e `-`.
      - `percentual`: cota restante de 0 a 100, duas casas, a menor entre as
        janelas ativas do grupo (a mesma conta do `cota_do_grupo` do
        `jangada-delegar`). `null` quando não houve medição, nunca 0 nem 50.
        Por grupo vale uma só medida, a regra única de "Escolha da medida"
        abaixo.
      - `janelas`: as janelas que entraram na conta; vazia quando
        `percentual` é `null` ou vem do estado dos provedores.
        - `id`: `gemini-5h`, `gemini-weekly`, `codex-primary`, `claude-5h`,
          `claude-weekly` e assim por diante.
        - `percentual`: restante da janela.
        - `renova_em`: data de renovação em UTC, só quando o provedor a informa
          (`reset_time` no agy, `resetsAt` no Codex, `resets_at` no Claude);
          senão `null`.
      - `origem`: de onde veio o número (`agy -p /usage`,
        `codex app-server account/rateLimits/read`, `estado dos provedores` ou
        `claude statusline`).
        Todo número tem origem.
      - `medido_em`: data da medição, em UTC. No cache do agy é a data de
        modificação do arquivo. Todo número tem data.
      - `valido_ate`: fim da validade, em UTC. Um número só aparece com `valido_ate`
        futuro; dado vencido não é reaproveitado como `percentual`, só como `ultimo`.
      - `motivo`: por que `percentual` é `null`, ou `null` quando medido:
        `sem_cache` (nada lido), `cache_vencido` (cache ou observação além da
        validade, ou com data futura; `origem`, `medido_em` e `valido_ate`
        guardam a medição antiga, sem número), `consulta_falhou` (consulta,
        leitura ou resposta inválida, ou grupo ausente da resposta),
        `conta_sem_confianca` (conta do agy sem a pasta de trabalho confiável:
        nem lida, nem consultada) e `nao_medido_por_este_provedor`.
      - `ultimo` (opcional): `{"percentual": N, "medido_em": "ISO UTC"}`, a
        última medida conhecida do mesmo provedor, conta e grupo. Só aparece
        quando `percentual` é `null` e existe medida válida de antes; em grupo
        medido e em `conta_sem_confianca` o campo não existe. É sempre a medida
        escolhida pela regra abaixo, nunca uma mais antiga. Serve só para
        exibição: a escolha da conta e o `jangada-delegar` não o leem.
- **Escolha da medida:** para cada provedor, conta e grupo, juntam-se as
  candidatas e fica uma só, a de `medido_em` mais recente. Só depois se aplica
  a validade dela.
  - Candidatas: o cache local (arquivo do agy, banco do Codex ou
    `cota-claude.json`, vencido ou não), o grupo do `cotas.json` anterior com `percentual` ou só com `ultimo`
    e a medida nova de `--atualizar --permitir-remoto`.
  - Empate no mesmo segundo (as datas têm precisão de segundos): vence a
    atualização, depois o `cotas.json` anterior, depois o cache local.
  - Validade: a do cache local é `medido_em` mais `JANGADA_DELEGAR_CACHE`
    minutos (5 por padrão); a do Codex é a do banco; a do Claude é a mesma do
    cache local, encurtada até o primeiro `renova_em` das janelas, porque depois
    da renovação o número medido não vale mais; a do grupo anterior é o
    menor entre o `valido_ate` dele e `medido_em` mais a validade de hoje, de
    modo que só encurta. Dentro da validade a candidata sai como `percentual`,
    com a origem e as datas dela. Vencida, o grupo sai com `percentual` `null`,
    com o motivo que já teria (`cache_vencido` se vinha medido) e `ultimo` com
    ela. Grupo anterior com número mas sem origem ou validade válidas conta só
    como `ultimo`. Medida mais antiga que a
    escolhida nunca sai, nem como `ultimo`.
  - Entradas recusadas: data de `medido_em` no futuro, número fora de 0 a 100,
    data fora do formato, origem desconhecida, `cotas.json` anterior que não
    seja arquivo regular, passe de 1 MiB ou não seja JSON.
  - `conta_sem_confianca` não recebe número nem `ultimo`.
- **Fontes:**
  - Sem `--atualizar`, só leitura local: o cache do agy de cada conta
    (`~/.cache/jangada/agy-usage.json` ou `agy-usage-CONTA.json` com catálogo,
    válido por `JANGADA_DELEGAR_CACHE` minutos, 5 por padrão) e a observação
    do Codex gravada pelo `jangada-router status --atualizar-codex` e o
    `cota-claude.json` da barra de status do Claude Code.
    Nenhuma chamada de rede e nenhum arquivo fora do estado.
  - Com `--atualizar --permitir-remoto`, uma consulta `agy -p /usage` por
    conta (com catálogo, dentro do `jangada-isolar --conta`) e uma ao Codex
    (`cota_codex.consultar`). O resultado entra só no `cotas.json`: o cache do
    agy e o banco dos provedores não são tocados. Sem `--permitir-remoto`,
    `--atualizar` não chama ninguém.
- **Segurança:** só números, identificadores filtrados, nome de conta e datas
  são gravados. Texto livre do `/usage`, e-mail, token e caminho de credencial
  ficam de fora. Dentro do `jangada-isolar` o estado é somente leitura: o
  comando avisa em `stderr`, imprime o JSON e sai com 1, sem alterar o arquivo.

### cota-claude.json

- **Caminho:** `$JANGADA_ESTADO/cota-claude.json`, modo 0600, desde 11/11/2026.
- **Quem escreve:** `bin/jangada-statusline-claude`, posto como `statusLine`
  em `~/.claude/settings.json` pela etapa 50 do instalador só quando não há
  outra barra. O Claude Code chama o comando a cada atualização da barra, com
  um JSON na entrada padrão; o comando imprime o restante de cada janela
  (`5h 62% · sem 81%`) e grava a observação. Erro deixa a linha vazia e sai
  com 0. Dentro do isolamento (`JANGADA_ISOLADO`) só imprime.
- **Quem lê:** `orquestracao/cotas.py`, para o grupo `claude` do `cotas.json`.
  Nada nele escolhe conta ou modelo.
- **Fonte:** `rate_limits.five_hour` e `rate_limits.seven_day` do JSON da barra
  (`used_percentage` de 0 a 100 e `resets_at` em segundos desde a época),
  conferidos no Claude Code 2.1.322. O campo só existe para assinantes, depois
  da primeira resposta da API da sessão, e cada janela só enquanto o
  `resets_at` não passou. Sem `rate_limits` nada é gravado e a observação
  anterior fica.
- **Formato:** um objeto JSON, trocado inteiro (temporário na mesma pasta e
  `os.replace`). Destino que não é arquivo regular, como um link, não é trocado
  nem lido.
  - `versao`: sempre `1`.
  - `medido_em`: segundos desde a época, inteiro, do instante da leitura.
  - `janelas`: `five_hour` e `seven_day`, cada uma só quando ativa.
    - `usado`: percentual usado, de 0 a 100, como veio.
    - `renova_em`: `resets_at`, inteiro, depois de `medido_em` e no máximo
      6 horas (`five_hour`) ou 8 dias (`seven_day`) adiante.
- **No `cotas.json`:** grupo `claude`, janelas `claude-5h` e `claude-weekly`
  com `percentual` igual a 100 menos `usado`, e o `percentual` do grupo é o
  menor entre elas. Janela com `renova_em` já passado na medida não conta.
  Observação ilegível, fora dessas regras ou que não é arquivo regular dá o
  grupo com `consulta_falhou`, sem número nem `ultimo`.
- **Segurança:** a entrada é dado de fora, lida até 1 MiB. Só entram números e
  datas inteiras; modelo, pasta, custo e qualquer texto ficam de fora. Uma
  janela presente e inválida recusa a entrada inteira.

## 13. limpezas.jsonl

- **Caminho:** `$JANGADA_ESTADO/limpezas.jsonl`, modo 0600, desde 11/11/2026.
- **Quem escreve:** `nucleo/retencao.py`, chamado por
  `jangada-agentes --limpar-antigos --aplicar`, depois da confirmação
  digitada e de cada remoção. Só fora do isolamento e com terminal.
- **Formato:** JSON Lines, uma linha por sessão e tipo de dado apagado,
  acrescentada sob trava. O arquivo é aberto sem seguir link e recusado se
  não for regular ou tiver outra ligação.
- **Campos:**
  - `sessao`: sessão dona dos dados.
  - `tipo`: `codex`, `codex do revisor`, `provedor claude`,
    `provedor agy-CONTA`, `inicios`, `rodadas em agentes`,
    `rodadas em revisoes`, `mensagens` ou `registro do fim`.
  - `caminhos`: entradas apagadas, relativas a `$JANGADA_ESTADO`.
  - `bytes`: espaço ocupado medido antes de apagar, sem seguir link.
  - `encerrada`: data `fim` da sessão no `consumo-tarefas.jsonl` (seção 11),
    com fuso; nula na remoção por aprovação sem prova.
  - `base`: `aprovacao_do_dono` na remoção aprovada sem prova; ausente na
    remoção com prova, preservando o formato anterior.
  - `quando`: data da remoção, com fuso.
  - `resultado`: `removido`, ou `parcial` quando alguma entrada ficou pela
    metade; o erro sai no terminal.
- **Remoção:** entrada que já não existe antes da primeira exclusão é
  pulada, sem linha e sem erro. Descendente que some no meio da remoção
  não é falha. Falha antes da primeira exclusão mantém a entrada, sem
  linha, com aviso e código 1; depois dela, a entrada entra na linha do
  grupo com `resultado` `parcial`.
- **Interrupção:** SIGINT, SIGTERM e SIGHUP ficam bloqueados do começo ao
  fim de cada grupo, das travas até a linha gravada e as travas soltas, e
  são entregues entre um grupo e outro. A limpeza para ali, com os grupos
  seguintes intactos, a mensagem `limpeza interrompida` e código 1. Sinal
  que quem chamou ignorava continua ignorado; a máscara e os tratadores
  anteriores voltam no fim. SIGKILL e queda de energia não têm defesa: o
  grupo em curso pode ficar apagado sem linha, ou com a linha incompleta.
- **Falha na gravação:** a linha é gravada até o fim; escrita que falha ou
  não avança encerra a limpeza com código 1, diz no terminal o que foi
  apagado sem registro completo e mantém os grupos seguintes. O arquivo
  pode ficar com a linha incompleta.
- **Registro danificado:** o `limpezas.jsonl` vazio ou ausente vale; não
  vazio, tem de terminar em quebra de linha e cada linha não vazia tem de
  ser objeto JSON. É conferido sem seguir link, até 64 MiB, em dois
  momentos: depois da listagem, e de novo em cada grupo, com a trava do
  registro na mão e antes da primeira remoção do grupo, pelo descritor já
  aberto. Leitura que falha, arquivo acima de 64 MiB ou linha inválida é
  impedimento: o `--aplicar` termina com código 1, nada mais é apagado e a
  mensagem pede ao dono que conserte o arquivo à mão. A limpeza nunca
  conserta o arquivo. A listagem sem `--aplicar` continua e avisa.
- **Prova de encerramento:** arquivo íntegro da sessão em
  `revisoes/arquivo/`, sem pendências; linha com `fim` no
  `consumo-tarefas.jsonl` há mais de N dias (padrão 30); nenhuma cópia
  `revisoes/SESSAO.json` nem `agentes/SESSAO.json`; nenhuma pasta
  `sessoes/SESSAO`, com ou sem registro; nenhuma sessão viva no tmux;
  nenhum dado alterado mais de uma hora depois do `fim`. Registros que
  o agente grava (`agentes/`, `validar.jsonl` do estado, `eventos-agentes.jsonl`)
  não provam nada. Sessão sem as provas fica no grupo "sem prova de
  encerramento" da listagem, só para informar, com uma linha por entrada:
  sessão, tipo, caminho relativo a `$JANGADA_ESTADO` e tamanho.
- **`encerradas/`:** cada pasta `SESSAO.AAAAMMDD-HHMMSS-PID` é um dado da
  sessão, tipo `registros da sessão`, com as mesmas provas e o mesmo prazo, e
  nome fora do padrão fica. Os relatórios de delegação e os três históricos da
  sessão (`validar.jsonl`, `eventos-agentes.jsonl` e `delegacoes.jsonl`) vão
  junto quando a pasta é apagada; os arquivos comuns da raiz, `revisoes/validar.jsonl`
  e `sessoes/` nunca são alterados nem apagados pela retenção. Na sessão antiga,
  os relatórios ficam em `agentes/` sem prazo. Subpasta a que o agente tirou a
  permissão de leitura deixa a medida parcial: a listagem não a abre, marca a
  linha com `(parcial)` e dá os totais como "pelo menos". Antes de apagar
  qualquer dado da sessão, a permissão volta pelo descritor, sem seguir link, e
  tudo é medido de novo. Arquivo alterado depois do `fim`, ou subpasta que não
  abre, mantém a sessão inteira, com aviso; a permissão devolvida fica. O
  `bytes` do `limpezas.jsonl` é sempre o da medida completa.
- **Aprovação do dono:** `--limpar-antigos --aprovadas` lê somente
  `$JANGADA_CONFIG/limpeza-aprovada.txt`, escrito à mão pelo dono. Um nome
  exato por linha, no padrão `^[A-Za-z0-9_.-]+$`, exceto `.` e `..`;
  linhas vazias e começadas por `#` são ignoradas. Não aceita caminho na
  linha de comando. Linha inválida recusa tudo, indicando o número.
  A lista deve ser arquivo regular de até 1 MiB, do usuário, sem links
  simbólicos ou outra ligação física e sem escrita de grupo ou outros.
  O isolamento monta `JANGADA_CONFIG` somente leitura.
  Só alcança unidades sem prova de encerramento, com dono exato e sem
  dúvida. Sessão viva, estado presente (inclusive aguardando ou restaurável),
  dado modificado há menos de N dias, dado que não se mede e impedimento
  geral mantêm os dados. A modificação é trava adicional, nunca prova.
  A listagem separa as aprovadas, com sessão, tipo, caminho, tamanho e total;
  nomes sem dados e entradas retidas recebem aviso com o motivo.
  A aplicação mantém terminal, confirmação digitada, travas e sinais;
  relê a lista antes de cada entrada. Nome retirado não é apagado.
  A lista nunca é alterada; sem `--aplicar`, nada é escrito.
- **Pasta do revisor Codex:** `codex/revisao-codex-X` só conta como dado
  da sessão X quando o arquivo de X em `revisoes/arquivo/` traz um
  `revisoes/validacao-X-rN.contexto.json` com confiança `controlador`,
  SHA-256 conferido, `sessao` X, `protegido` verdadeiro e `codex` em
  `revisor_solicitado` ou `revisor_executado`, e quando o nome inteiro
  `revisao-codex-X` não tem nenhum rastro no estado. Conta como rastro,
  só para decidir o dono dessa pasta: arquivo em `revisoes/arquivo/` com
  esse nome de sessão, com ou sem pendências; qualquer linha do consumo
  com essa sessão, com ou sem `fim`; cópia de estado; sessão viva no tmux;
  `sessoes/NOME`; pasta de NOME em `encerradas/`; `fim-NOME.log` ou `validacao-NOME-rN.*` em `agentes/`;
  rodada em `revisoes/`; `revisoes/inicios/NOME`; `provedores/*/NOME`; e o nome
  inteiro em qualquer linha de registro `.jsonl` da raiz do estado
  (`eventos-agentes.jsonl`, `validar.jsonl`, `delegacoes.jsonl`,
  `consumo-tarefas.jsonl` e outro que surgir), do `revisoes/validar.jsonl` ou
  dos históricos `validar.jsonl`, `eventos-agentes.jsonl` e `delegacoes.jsonl`
  dentro de `sessoes/` e `encerradas/`: em qualquer campo, dentro de um texto
  maior, em linha inválida ou ilegível e com o nome escrito com escapes de JSON.
  No `limpezas.jsonl` só conta o campo `sessao`, porque o caminho de uma
  pasta já atribuída a X não é rastro. Esses registros não valem como
  prova de encerramento, e cada um é lido uma vez por conferência. Pasta ou
  registro que não se lê, link, arquivo com outra ligação ou acima de
  64 MiB conta como rastro. Sem a prova, a pasta segue as provas da
  sessão de nome inteiro e, sem rastro dela, fica em "sem prova de
  encerramento". Com a prova e algum rastro, o dono fica em dúvida e a
  pasta também fica nesse grupo. Sem `--aprovadas`, a elegibilidade de cada
  sessão continua exigindo as provas acima. A aprovação não altera essa
  atribuição: `revisao-codex-X` na lista nomeia a sessão inteira, nunca X.
- **Falhas de leitura:** nenhuma falha autoriza apagar.
  - Linha não vazia do `consumo-tarefas.jsonl` que não seja registro válido,
    ou o arquivo ilegível: nenhuma sessão tem prova e o `--aplicar` recusa.
  - Pasta de área que não abre ou é link, ou componente entre a raiz do
    estado (exclusive) e a área (inclusive) que seja ponto de montagem ou
    esteja em outro dispositivo: o `--aplicar` recusa. A mesma conferência
    vale na reconferência e na remoção.
  - `sessoes/` que é link ou não se lê: toda sessão conta como aberta. A
    limpeza não apaga nada em `sessoes/`.
  - Consulta ao tmux que falha recusa a limpeza; só a falta comprovada de
    servidor vale como nenhuma sessão viva.
  - Entrada que não se mede (link, montagem, permissão) mantém todos os dados
    das sessões donas dela.
  - Toda pasta de `provedores/` entra na conferência de alteração; só as do
    catálogo de contas são apagadas.
- **Reconferência:** com a trava do `limpezas.jsonl` e as da sessão mantidas,
  antes de cada entrada as provas são lidas de novo e todas as áreas da
  sessão são medidas como na listagem. Sem a trava do registro, nada do
  grupo é apagado.
- **Acúmulo e limpeza:** só acumula; nada o apaga. `revisoes/arquivo/`,
  `consumo-tarefas.jsonl` e as travas ficam de fora da limpeza.

## 14. execucoes-SESSAO.jsonl

- **Caminho:** `$JANGADA_ESTADO/revisoes/execucoes-SESSAO.jsonl`, modo 0600.
  Só existe em sessão com regras em `executar`.
- **Quem escreve:** `nucleo/atendente.py`, fora do isolamento, a pedido do
  `jangada-rodar` ([isolamento](isolamento.md#execução-pela-política)).
- **Formato:** JSON Lines, com `fsync` a cada linha. Cada execução tem uma
  linha antes de iniciar e outra no fim. O arquivo é aberto sem seguir link e
  recusado se não for regular ou tiver outra ligação.
- **Campos das duas linhas:**
  - `data`: hora da gravação, com fuso.
  - `sessao`: nome da sessão.
  - `execucao`: a execução da sessão no registro protegido; nula se ausente.
  - `numero`: ordem na sessão, a partir de 1; continua na restauração.
  - `fase`: `inicio` ou `fim`.
  - `id`: regra da política.
  - `argv`: programa, prefixo da regra e argumentos do pedido.
  - `cwd_rel`: subpasta pedida; vazia na raiz da tarefa.
- **Campos só do fim:**
  - `codigo`: código do comando, ou 128 mais o sinal que o encerrou; nulo se
    o isolamento não pôde ser aberto.
  - `duracao_ms`: duração em milissegundos.
  - `cortado`: algum fluxo passou de `saida_max_bytes`.
  - `timeout`: o prazo venceu. Na desistência de quem pediu e no
    encerramento da sessão fica falso.
- **O que não guarda:** a saída do comando.
- **Teto:** 4 MiB. O início só é gravado se o maior fim possível também
  couber; sem espaço ou sem gravar o início, nada é executado.
- **Início sem fim:** o atendente morreu por SIGKILL, a máquina parou ou a
  gravação do fim falhou. Neste último caso, ele não executa mais nada.
- **Trava:** o atendente segura `revisoes/travas-rodar/SESSAO.lock` enquanto
  vive. O `jangada-agente-fim` a espera por 15 s depois de encerrar o tmux e
  a segura até arquivar e apagar o registro. Sem ela, o encerramento para e
  as evidências ficam. O arquivo da trava nunca é apagado.
- **Arquivo:** o histórico em `revisoes/arquivo/` inclui o registro de
  `revisoes/`; um homônimo em `agentes/` fica de fora.

## 15. mensagens/SESSAO.jsonl

- **Caminho:** `$JANGADA_ESTADO/revisoes/mensagens/SESSAO.jsonl`, modo 0600, em
  pasta 0700. Só existe em sessão aberta com `mediacao` ligada na política.
- **Quem escreve:** `nucleo/atendente.py`, a pergunta, e
  `jangada-agentes --responder`, a resposta; os dois fora do isolamento e por
  `nucleo/mensagens.py` ([isolamento](isolamento.md#perguntas-ao-coordenador)).
- **Formato:** JSON Lines, com `fsync` a cada linha. O arquivo é aberto sem
  seguir link e recusado se não for regular ou tiver outra ligação.
- **Campos**, os mesmos nas duas direções:
  - `numero`: ordem da linha no arquivo, a partir de 1.
  - `data`: hora da gravação, com fuso.
  - `sessao`: nome da sessão.
  - `execucao`: a execução da sessão no registro protegido.
  - `direcao`: `autor->coordenador` ou `coordenador->autor`.
  - `id`: `msg-0001` em diante; a resposta repete o da pergunta.
  - `remetente`: `autor`, `coordenador` ou `dono`, apurado pelo Core.
  - `provedor`: do autor ou do coordenador; nulo quando é o dono.
  - `atuacao_id`: a atuação do coordenador; nulo nos outros.
  - `tipo`: `duvida`, `aval` ou `bloqueio`; na resposta, `resposta`.
  - `texto`: até 8 KiB, sem controle além da quebra de linha.
  - `sha256`: resumo do `texto` em UTF-8.
- **Leitura:** linha ilegível, partida, com campo a mais ou cujo `sha256` não
  confere é pulada, e as outras valem. Linha de outra `execucao` não conta:
  uma sessão nova de mesmo nome não herda perguntas.
- **Teto:** uma pergunta aberta por vez e 100 por execução.
- **Trava:** `flock` no próprio arquivo, a cada gravação. O
  `jangada-agente-fim` a segura do arquivamento até apagar, com espera de 15 s;
  sem ela, o encerramento para e as evidências ficam.

## Indicadores e registros

| Grupo | Indicador | Registros | Observação |
|---|---|---|---|
| A | Aprovação na 1ª rodada | 1; 2 para o histórico anterior | rodada dos pareceres reconstruída pela sequência |
| A | Rodadas até a aprovação | 1; 2 | par autor e revisor só no 1 (e no `parecer-*`, sempre claude e agy) |
| A | Entregas no limite de rodadas | 1 | o limite não gera arquivo; só existe desde 26/09 |
| A | Itens por REVISAR, tempo de revisão | 1 (`itens`, `segundos`); 2 só para itens | |
| A | Diff das aprovadas de primeira e das reprovadas | 1 (`arquivos`, `mais`, `menos`) | sem equivalente nos pareceres |
| B | Tokens por dia e projeto, por tipo | 3 (`usage`, `cwd`) | raciocínio dentro da saída; dias antes de 28/08 só no `stats-cache.json`, sem tipo |
| B | Blocos de 5 horas por semana | 3 | regra do `jangada-consumo` (Core); `quotaLimits` marca os que bateram no limite |
| B | Tokens por entrega aprovada | 3 com 1, ligados por 4 (`conversa`) ou por pasta e horário | o 4 some no fim da sessão |
| B | Uso por modelo | 3 (`message.model`) | agy fora |
| C | Tempo em "aguardando" por dia | 8 | só a partir da instalação do registro novo |
| C | Sessões simultâneas por hora | 8; 3 como aproximação (timestamps por sessionId) | |
| C | Trocas de foco por dia | 8 (`foco`) | 5 não tem horário |
| C | Sessões abertas sem entrega aprovada há mais de 3 dias | 4 com 1 e 8 | |
| D | Ciclos de retrabalho | 3 (`tool_use`, `tool_result`) | falha = `is_error` com `Exit code N` |
| D | Pontos quentes sessão × arquivo | 3 (Edit, Write, NotebookEdit); 1 e 2 para REVISAR | 1 não lista arquivos, só a contagem |
| D | Espaço de ferramentas | 3 (`name`, `Skill`, `Agent`, `mcp__*`); agy só pelo `steps`, sem decodificar | exploratório |
| E | Tokens do Claude por entrega, com e sem agy | 1 (`subagentes`) | só entregas validadas a partir de 27/09; por tercil do diff |
| E | Fração ao agy e recusas por motivo | 9; 3 e agy para os subagentes | |
| E | Compressão (tokens do subagente por token de retorno) | 3; 9 para o agy (passos por mil tokens) | séries separadas: o agy não dá tokens por passo |
| E | Cota do agy por delegação e por semana | 9 (`cota_antes`, `cota_depois`) | uma delegação pequena fica abaixo da resolução |
| E | Aprovação na 1ª rodada com e sem verificador ou agy | 1 (`subagentes.papeis`, `delegadas_agy`) | |
| E | Afirmações sem fonte | 3 e 9 (`sem_fonte`) | desmentidos pelo revisor não são detectáveis |
| E | Desvios do protocolo | 3, agy, 9 | edição, autorrevisão, `general-purpose`, Claude sem recusa antes |
| E | Árvore pasta, conversa e subagentes | 3, agy, 9 | aba Subagentes do painel |

## Lacunas

- **validar.jsonl só desde 26/09/2026 21:29.** Antes disso só há pareceres,
  e os `validacao-*` das sessões encerradas foram apagados.
- **Pareceres sem autor, revisor, diff nem duração.** A data vem do mtime,
  que não é confiável nos arquivos antigos.
- **Modelo vazio** no validar.jsonl quando o revisor é o agy com o modelo
  padrão.
- **Autor vazio** no validar.jsonl fora de sessão do jangada; `autor` é o
  nome do comando, não o modelo.
- **Projeto com nomes diferentes:** nome real no validar.jsonl e no
  eventos-agentes.jsonl, slug no nome da sessão e no worktree, pasta
  codificada no Claude. Normalizar pelo slug.
- **Conversas do Claude apagadas depois de 30 dias** (`cleanupPeriodDays`
  padrão). O coletor precisa guardar o que já leu no próprio cache, senão o
  histórico encolhe.
- **Contagem a menos no jangada-consumo** em respostas repetidas com
  `usage` diferente (fica a primeira linha, não a final).
- **Raciocínio só como número.** `thinking_tokens` falta nas linhas antigas
  e o texto do raciocínio não é guardado.
- **Código de saída do Bash só no texto** (`Exit code N`); Bash em segundo
  plano não mostra a falha.
- **agy sem tokens confiáveis:** fica fora do consumo.
- **SESSAO.json sem histórico** e apagado no fim da sessão: a ligação
  sessão → conversa (`conversa`) se perde, e o validar.jsonl não grava a
  conversa.
- **foco.historico sem horário** e limitado a 20 linhas; horário só no
  eventos-agentes.jsonl, que começa em 26/09/2026.
- **agy sem estado "aguardando"**: o tempo de espera do agy não é medido.
- **Sessões fora do jangada-agente** (Claude aberto direto no terminal ou
  no VS Code) não geram eventos nem SESSAO.json; só aparecem nas conversas.

## Registros do piloto de implementação

`modelos_tarefa` registra modelo, esforço e provedor de autor e revisor,
com cópia protegida em `revisoes/SESSAO.json`. Artefatos da implementação
ficam em `$JANGADA_ESTADO/agentes/implementacoes/CHAVE/ID`, sem autoridade de aprovação.
O contrato e a entrega são vinculados por hash, tarefa e base exata.
Veja o [contrato do piloto](coordenacao-central/10-executor-agy.md).
