# 13. Protocolos estruturados: MED-05

**Recomendação em 27/12/2026: manter o tmux para a entrega de autor.**
Não liberar a substituição pela MED-06 com as provas atuais.
O ACP do agy é o candidato prioritário para um futuro piloto, inclusive quando o dono usa somente agy.
Ele permite decisões por pedido, acompanha seus desfechos e recupera memória após load na mesma conexão.
Faltam provar a política fechada, a saída e o efeito observado, a retomada em outro processo e o fluxo completo de autor.
As decisões autoReview anteriores à consulta e o in_progress após a recusa exigem prova de controle antes da execução.
Codex e Claude também deixam lacunas; nenhum protocolo recebe autorização para operações fora do isolamento.

Este estudo altera somente a sondagem e a documentação.
Não troca o transporte das sessões existentes, não instala adaptadores e não autoriza novas chamadas reais.
As fronteiras seguem o [02](02-coordenador-contextos.md), os riscos do [04](04-gas-town-riscos.md) e a regra 9 do [AGENTS.md](../../AGENTS.md).

## Método, versões e evidências

Os ensaios reais foram executados pelo coordenador, fora da sessão autora, dentro do `jangada-isolar`.
A autora escreveu e testou o script com clientes falsos, sem rede, e examinou os retratos recebidos.
O script da segunda execução real do agy está no commit `5bf819a`; as primeiras execuções usaram versões anteriores dele.
O comportamento do agy 1.5.31, registrado em 15/12/2026, não foi usado como prova da versão 1.6.4.

São **16 processos reais contados pelo script de sondagem**, incluindo versão, ajuda e catálogo.
Vários turnos no mesmo processo não são novos processos.
O coordenador ampliou o teto inicial de 12 em quatro para corrigir o formato do agy; o dono foi informado depois.
Os dois processos de conversa da primeira execução do agy falharam sem turno de conversa.
Essa falha não demonstra ausência de suporte aos protocolos.

| Evidência local | CLI | Data e hora UTC do retrato | Processos | Uso |
|---|---|---|---:|---|
| E1: `med05-retratos/retrato-codex.json` | codex-cli 0.180.0 | 27/12/2026 03:56:15 | 3 | Versão, ajuda do app-server e turno de autor; interrupção prematura recusada |
| E2: `med05-retratos/retrato-claude.json` | Claude Code 2.1.358 | 27/12/2026 03:56:15 | 4 | Versão, ajuda, dois turnos e retomada em processo novo |
| E3: `med05-retratos/retrato-codex-aprovacao.json` | codex-cli 0.180.0 | 27/12/2026 04:08:11 | 1 | Aprovação por item, interrupção e retomada no mesmo processo |
| E4: `med05-retratos/retrato-agy.json` | agy 1.6.4 | 27/12/2026 04:12:28 | 4 | Versão e catálogo; erros de formato nas duas chamadas de conversa |
| E5: `med05-retratos/retrato-agy-2.json` | agy 1.6.4 | 27/12/2026 04:24:32 | 4 | Dois turnos stream-json; modo, permissões, load e cancel no ACP |
| Total | | | **16** | Nenhuma chamada real adicional autorizada nesta sondagem |

Os horários são os campos `data_utc`, não uma medição de duração.
Os cinco arquivos permanecem locais, fora do commit, conforme o pedido.
Para localizar uma prova: `provedores.PROVEDOR.chamadas[N-1]`; as mensagens ficam em `eventos` e `enviados`.
O campo `ordem` permite conferir a sequência dentro de uma chamada.
IDs de pedidos podem aparecer somente como `id_protocolo_sha256`.

| Evidência | SHA-256 do retrato recebido |
|---|---|
| E1 | `0e1fe30c1a153133b6ad68b985ba8fe24264afed4acf466cc94cf06b20323cbc` |
| E2 | `911bc4885bd78c9f1c5b83dfb38001329a10e96fa5933e3d3a0901b443c1e432` |
| E3 | `4ad84e093dc71fd8fd7550241674ea7a1a63601982c49d5843f6ca987e8ec2d8` |
| E4 | `39eb8bd87a05d47fe4c62d0c95692d0b8af60b2c299b6ac8e76987e4f7a4dd5b` |
| E5 | `155f503e31f00b2355c651c39f8c1cfef0e6f80fecd6ddae3416afd58e439d6b` |

As formas de comando abaixo identificam o método; não são pedido de reexecução:

```sh
testes/sondagem-protocolos.sh --provedor codex --saida med05-retratos/retrato-codex.json
testes/sondagem-protocolos.sh --provedor claude --saida med05-retratos/retrato-claude.json
testes/sondagem-protocolos.sh --provedor codex --etapa aprovacao --saida med05-retratos/retrato-codex-aprovacao.json
testes/sondagem-protocolos.sh --provedor agy --saida med05-retratos/retrato-agy.json
testes/sondagem-protocolos.sh --provedor agy --saida med05-retratos/retrato-agy-2.json
```

O campo `comando` dos retratos substitui o caminho da saída por `ARQ.json`.
A forma completa dos argumentos de cada CLI está em `chamadas[].argumentos`.
M1 designa as medições complementares que o coordenador informou nesta tarefa sobre o formato aceito pelo agy.
Elas foram feitas dentro do isolador, sem consumir cota, e não têm retrato bruto anexado.
Seu alcance é indicado separadamente das provas E1 a E5.

## Como ler as capacidades

**Fato** é uma ocorrência no retrato, no código citado ou em M1, com origem explícita.
**Limitação** é uma restrição do protocolo, do ensaio ou da evidência conservada.
**Lacuna** é algo que não ficou demonstrado; ausência de evento não prova ausência da capacidade.
Anúncio em `initialize`, catálogo ou ajuda não comprova execução.
Aceitar uma resposta de permissão não comprova que o comando rodou.

### agy 1.6.4: stream-json

| Tema | Fato e prova | Limitação | Lacuna |
|---|---|---|---|
| Abertura e turnos | E5, chamada 3: `event: init`, dois `event: result`, marcas `MED05_INICIO` e `MED05_SEGUNDO`; arquivo sintético exato criado | A conversa ocorreu em um processo | Retomada em outro processo não ensaiada |
| Memória | O coordenador confirmou dois turnos com memória; E5 conserva as duas marcas | Teste sintético de continuidade, sem prova de isolamento entre conversas | Recuperação após interrupção do processo |
| Formato | M1 e E5: abre sem `-p`; entrada usa `event: user`, com `message.role` e `message.content` | O formato do Claude, com `type`, falha com código 1 | Evolução do esquema em outras versões |
| Ferramentas | E5 conserva o efeito no arquivo sintético e notificações entre init e result | Nomes de várias notificações ficaram omitidos pela projeção | Cobertura integral dos eventos de ferramenta e de pergunta |
| Permissão | M1: `control_request` responde que ainda não é suportado, com código 2 | `interrupt`, `cancel`, `permission_response` e `approval` foram ignorados com aviso em M1 | Nenhum caminho observado para aprovar ou negar uma permissão específica neste canal |
| Modelo e política | E5 aceita argumentos de modelo, `accept-edits` e lista fechada em `--settings`; o init informa modelo | Aceite dos argumentos e arquivo criado não demonstram toda a política | Prova negativa de substituição das permissões acumuladas na conta |
| Consumo e erro | E5: `result.usage` com entrada, saída e total; M1: resultado contém status, response, error e finished_reason | Parte desses textos foi omitida; consumo não é cota da conta | Não somar resultados sem esclarecer se o acumulado inclui turnos anteriores |
| Fim e retomada | E5: código 0, fim natural e grupo encerrado; M1 identifica `--conversation ID` | O script não abriu outro processo com essa opção | Retomada persistente e interrupção pelo mesmo canal |

Neste formato, o resultado é um objeto dentro de `result`, não o resultado textual do Claude.
O script usa um cliente próprio para o agy, porque o formato difere do Claude.

### agy 1.6.4: ACP

| Tema | Fato e prova | Limitação | Lacuna |
|---|---|---|---|
| Abertura | E5, chamada 4: `initialize` e `session/new` respondidos; `agy acp` sem opções adicionais | M1 constatou recusa de `--model`, `--mode` e `--settings`; E4 terminou com código 1 por esse formato | Parametrização equivalente à abertura atual do autor |
| Capacidades anunciadas | E5: loadSession, sessionCapabilities com resume, fork e close; _meta.antigravity anuncia systemPrompt.append, autoReview e turnUsage | Anúncio não comprova funcionamento; fork, close e append não foram ensaiados como controles | Semântica e limites dessas extensões |
| Revisão automática | E5, ordens 16 e 23: tool_call_update já traz _meta.antigravity.autoReview com decision e mode accept-edits antes dos pedidos 17 e 24, que repetem esses metadados | A atuação de autoReview está registrada, mas o valor de decision foi omitido | Valor da decisão automática e se autoReview pode aprovar sem emitir session/request_permission |
| Modelo e esforço | E5 lista modelos e opções model, thought_level e mode; thought_level informa high. M1 observou currentModelId `gemini-4-neon-high` | A projeção omitiu currentModelId em E5; não houve troca controlada de modelo ou esforço | Respeito à seleção fechada por tarefa quando o padrão da conta diverge |
| Modo | E5: `session/set_mode` para accept-edits foi respondido e houve `current_mode_update` com accept-edits | O modo permite edições; não é a lista fechada de comandos | Correspondência completa com a política atual do autor |
| Permissões | E5: pedidos nas ordens 17 e 24; decisões allow_once e reject_once nas ordens 18 e 25. O aceito passa a in_progress e completed nas ordens 19 e 20; o negado passa a in_progress na 26 e failed na 27 | Desfechos registrados pelo cliente; in_progress após a recusa não prova início nem bloqueio reais | Se o item negado chegou a iniciar; saída, código de saída e efeito observado dos comandos |
| Ferramentas e pergunta | E5: pedidos de run_command e atualizações de ferramenta | O ensaio priorizou permissões | Pergunta nativa com resposta estruturada distinta da permissão |
| Retomada | E5: memória recuperada em resposta nova depois do load, na mesma conexão; marca MED05_INICIO e trechos nas ordens 39, 40 e 44, posteriores ao pedido 35 | MED05_RETOMADA não foi reconhecida pelo coletor que examinava cada trecho isoladamente; o texto omitido impede recomposição | Retomada em outro processo e separação entre conversas |
| Cancelamento | E5: `session/cancel` enviado na mesma conexão; prompt terminou com stopReason cancelled | Não demonstra reversão do que já executou | Recuperação de tarefa após queda abrupta |
| Consumo e fim | E5: usage nos resultados e _meta.antigravity.turnUsage nos usage_update das ordens 14, 21, 41 e 46; código 0 e fim natural | Os campos conservados não explicam todas as parcelas do total | Cota restante e comparação de custo entre provedores |

**Por onde entra a lista fechada de permissões sem `--settings`? Não há entrada comprovada nesta MED-05.**
As opções model, thought_level e mode não demonstram esse controle.
A atuação de autoReview nas ordens 16, 17, 23 e 24 não demonstra substituição da lista de permissões da conta.
Seu campo decision está omitido; não se sabe se uma decisão automática pode dispensar a consulta ao controlador.
Essa lacuna bloqueia a equivalência com o autor atual; não pode ser preenchida por instrução ao modelo.

Os dois itens também aparecem como `tool_call` com status `in_progress` nas ordens 15 e 22, antes dos pedidos de permissão.
Depois do `reject_once` da ordem 25, o item negado volta a `in_progress` na ordem 26 e termina `failed` na ordem 27.
Esses estados podem descrever o fluxo do cliente; o retrato não permite determinar se houve início real de execução.
Uma política segura precisa comprovar a ausência de efeito antes da aprovação e após a recusa, independentemente desses rótulos.

Em E5, o load foi enviado na ordem 29; os eventos de histórico nas ordens 30 a 33 não são `agent_message_chunk`.
O filtro conserva esse nome: dois eventos têm outro tipo omitido e os outros dois são `tool_call`.
Os trechos `agent_message_chunk` das ordens 39, 40 e 44 são posteriores ao novo pedido da ordem 35.
Esse pedido usa `RETOMADA`, que não contém `MED05_INICIO`.
Como o coletor só extrai marcas desse tipo de trecho no ACP, a marca INICIO prova memória em resposta nova após load.
Isso não prova persistência entre processos nem separação entre conversas.

### codex-cli 0.180.0: app-server

| Tema | Fato e prova | Limitação | Lacuna |
|---|---|---|---|
| Turno de autor | E1, chamada 3: `thread/start`, turno concluído e arquivo sintético exato criado | A chamada depois marcou lacuna na interrupção | Entrega inteira com Git, testes e revisão pelo mesmo transporte |
| Aprovação | E1 usou on-request com workspace-write, sem pedidos para printf. E3 usou untrusted e confirmou um accept e um decline por item | Decisão do pedido não comprova execução do comando aceito | Saída e efeito do item aceito; ausência de efeito do negado |
| Interrupção | E1: interrupção antes de `turn/started` recebeu erro -32600. E3: espera corrigida terminou com status interrupted | Respostas podem chegar depois de notificações; IDs de conversa e turno precisam ser conferidos | Repetição segura após queda entre despacho e resultado |
| Retomada | E3: `thread/resume` respondido no mesmo processo e novo turno concluído | Marcas recebidas ficaram vazias | Que a memória voltou; retomada em outro processo |
| Consumo e erro | E1 e E3: `thread/tokenUsage/updated`, com total e last; E1 conserva o código do erro | O texto do erro antigo foi omitido | Cota da assinatura e classificação completa de erros |
| Fim | E1 e E3: código 0, fim natural e zero processos novos remanescentes | Não substitui ensaio de morte abrupta | Recuperação depois de perda do cliente |

E3 contém 31 `item/agentMessage/delta`, nenhum `item/commandExecution/outputDelta` e nove `item/completed`.
A projeção antiga descartou os deltas e os conteúdos dos itens.
Assim, ela não permite decidir se a marca estava partida ou se a saída veio somente no item completo.
O leitor reconhece os dois formatos, verificados com clientes falsos, sem nova chamada real do Codex.
Esses testes não acrescentam prova aos retratos antigos: execução do comando aceito e recuperação da memória permanecem como lacunas.

### Claude Code 2.1.358: stream-json

| Tema | Fato e prova | Limitação | Lacuna |
|---|---|---|---|
| Turnos | E2, chamada 3: dois resultados success na mesma sessão; marcas INICIO e SEGUNDO | O arquivo sintético ficou ausente ou com conteúdo diferente do exato | Turno completo de autor com efeito de escrita conferido |
| Retomada | E2, chamada 4: `--resume` com o ID anterior, processo novo, marcas RETOMADA e INICIO | Continuidade demonstrada somente nesse caso sintético | Isolamento entre conversas e recuperação após queda no meio de ferramenta |
| Pergunta | E2: `control_request` can_use_tool para AskUserQuestion; resposta estruturada allow e conclusão | Foi o único pedido de controle observado | Aprovar e negar uma permissão de Bash por item |
| Ferramentas e permissão | E2 contém mensagens de ferramenta; o init informa permissionMode auto | `--permission-prompt-tool stdio` não forçou pedidos para os comandos do ensaio | Modo explícito que preserve a política e prova negativa de recusa |
| Modelo e esforço | Argumentos sonnet e high aceitos; init informa claude-sonnet-5-6. O initialize devolve 15 entradas de catálogo em E2, chamadas 3 e 4, ordem 7 | A projeção descartou os identificadores dessas entradas; esforço efetivo não foi medido | Conferência nominal dos modelos disponíveis, inclusive opus, e aplicação efetiva de high |
| Instrução de sistema | E2: `--append-system-prompt` e marca SISTEMA na resposta da chamada 3 | Isso não prova cumprimento de todas as instruções | Robustez sob retomada longa, compactação e conteúdo adversarial |
| Consumo, erro e fim | E2: usage, duração, stop_reason e is_error nos resultados; código 0 e fim natural | Houve notificações system com outcome error, sem detalhe conservado, antes de turnos bem-sucedidos | Causa dessas notificações e cobertura dos erros recuperáveis |

As 15 entradas estão em `control_response.response.response.models`, na ordem 7 das duas chamadas.
Os objetos ficaram vazios na projeção recebida. A perda dos identificadores é uma lacuna do ensaio, não ausência de catálogo do CLI.
O script extrai identificadores validados por `modelo()` dessa resposta.
Catálogos vazios, parcialmente reconhecidos ou com formato desconhecido não demonstram ausência de um nome fixo.
Na chamada 3, a ordem 11 contém uma entrada de ferramenta com content e a ordem 13 contém seu resultado sem marca de erro.
O booleano `arquivo_sintetico: false` não distingue ausência de conteúdo diferente; uma quebra de linha final já impede a igualdade exata.
O script registra os estados ausente, diferente e exato, conservando o booleano de igualdade para compatibilidade.

## Catálogos e nomes fixos do projeto

A conferência abaixo compara os catálogos recebidos com os nomes em [modelos.py](../../delegacao/modelos.py),
[jangada-coordenador](../../bin/jangada-coordenador) e [jangada-config](../../bin/jangada-config).
O catálogo é uma fotografia da conta naquela data; presença não garante cota ou autorização de uso.
Presença e ausência se referem ao nome literal no catálogo, não ao aceite de aliases pelo CLI.

| Fonte do nome fixo | Destino do nome | Conferência em 27/12/2026 |
|---|---|---|
| modelos.py, autores e par único | agy: gemini-4-neon-high e gemini-4-hydrogen-high | Ambos presentes em E4 e E5 |
| modelos.py, autores e revisores | Codex: gpt-6-luna e gpt-6.1-sol | Ambos presentes em E1 e E3 |
| modelos.py, autores e revisores | Claude: sonnet e opus | Catálogo de 15 entradas recebido, mas identificadores perdidos; conferência nominal inconclusiva. Sonnet foi usado e resolveu para claude-sonnet-5-6 |
| jangada-coordenador | agy: gemini-4-hydrogen-high; Codex: gpt-6-astra; Claude: opus | Os dois primeiros presentes; opus inconclusivo pela perda dos identificadores em E2 |
| jangada-config, autor e delegação | agy: gemini-4-neon-high, gemini-4-hydrogen-high e claude-sonnet-5-5-high | Os três presentes no catálogo agy de E4 e E5 |

`claude-sonnet-5-5-high` no agy não é o alias sonnet do CLI Claude.
Os retratos originais agruparam `conferencia_fixos` por prefixo; a tabela inclui o modelo Claude servido pelo agy, conservado no catálogo bruto.
A conferência do script associa os nomes de `jangada-config` à variável de origem: `JANGADA_DELEGAR_MODELOS` pertence ao agy.
E1 e E3 conservam nove entradas em result.data na ordem 7 e nove IDs reconhecidos, com paginação informada como completa.
O agy conserva 23 IDs reconhecidos por `agy models`; os retratos originais não contam eventuais linhas descartadas.
Claude devolveu um catálogo de 15 entradas; a projeção perdeu os identificadores e não houve tentativa e erro para descobrir nomes.
Os modelos econômicos opcionais do Codex não têm nome fixo preenchido no padrão de `jangada-config`.

O script registra `modelos_entradas_recebidas`, `modelos_entradas_reconhecidas`, `modelos_campos` e `catalogo_completo` nos três provedores.
Os campos de entradas JSON são limitados a 24 nomes, com até 32 caracteres ASCII de letras, números e sublinhado, iniciados por letra ou sublinhado.
Esses metadados conservam somente nomes de campos, sem valores; a lista `modelos` contém somente identificadores validados.
Por chamada, as contagens descrevem o catálogo conservado; no provedor, somam as contagens dessas chamadas e unem seus identificadores.
Só um catálogo não vazio, integralmente reconhecido e com término confirmado permite marcar um nome não encontrado como ausente.
No Codex isso inclui o fim explícito da paginação; no agy inclui o código de saída 0 do comando de catálogo.
Nos demais casos, nomes reconhecidos ficam como presente e nomes não encontrados como não informa.

## Isolamento, login e regra 9

Todos os retratos reais marcam `bwrap: true` e zero processos novos remanescentes ao fim.
O coordenador também conferiu, nas duas execuções agy, login igual e ausência de sobras em `provedores/`.
Isso é prova funcional datada, não auditoria completa de isolamento ou resistência a CLI hostil.

| Provedor | Caminho usado para login e dados | Limite preservado |
|---|---|---|
| agy | Estado original, catálogo real, `--conta`, sem JANGADA_SESSAO nem JANGADA_ISOLAR_DADOS; quatro processos dentro de uma abertura do isolador | Token original montado pelo isolador; o script só confere existência e arquivo regular. Conversa e trava efêmeras são removidas na saída normal |
| Codex | CODEX_HOME original para login; estado temporário e sessão própria | auth.json original somente leitura; nenhum login copiado ou renovado por cópia |
| Claude | Pasta original de login; estado temporário para conversas | A pasta de login continua gravável, pois a renovação troca o arquivo por nome; nenhum login copiado |

A regra 9 continua dependendo do `bwrap` e do controlador confiável fora da escrita do autor.
JSON, títulos, textos de pergunta, resultados e logs são dados, sem autoridade para executar código na máquina.
Um aceite de ferramenta libera somente aquele pedido dentro do isolamento; não autoriza integração, instalação ou outro comando externo.
Uma interface futura precisa vincular pedido, conteúdo exato, decisão e versão da política por um canal humano protegido.
Eventos duplicados ou alterados não podem reutilizar a aprovação de outro item.

A sondagem agy com estado original conserva efeitos normais do isolador além da conversa efêmera.
O código pode atualizar marcas, criar estruturas e arquivos vazios, recolher dados antigos sem dono e registrar falhas.
`validar.jsonl`, `eventos-agentes.jsonl`, `delegacoes.jsonl` e `local.lock` continuam montados com escrita.
Esses dados não substituem pareceres nem recibos protegidos em `revisoes/`.
Referências: [preparação e marcas](../../bin/jangada-isolar), [conferências protegidas](../../orquestracao/confianca.py) e [guia de isolamento](../isolamento.md).
SIGKILL pode deixar dados efêmeros até a próxima recolha; fim natural não cobre essa falha.
Após a limpeza, outra abertura agy não recupera essa conversa efêmera.
O critério C4 exige uma sessão persistente autorizada pelo mecanismo atual, em tarefa separada.

## Relação com os controles existentes

| Controle existente | O que permanece | O que o protocolo não substitui |
|---|---|---|
| Política do projeto | Conferida antes da sessão e congelada em revisoes/SESSAO.json | Modo accept-edits e permissão nativa não reescrevem a política |
| Atendente | Processo confiável fora do autor, usando a cópia protegida | Uma mensagem JSON do modelo não ganha autoridade equivalente ao atendente |
| jangada-rodar | Regra identificada, argumentos conferidos, execução em `jangada-isolar --p3` | Aprovar run_command não autoriza executar no ambiente do controlador |
| jangada-perguntar | Canal já mediado pela política; remetente e resposta apurados fora do autor | Pergunta nativa não é resposta autenticada do dono nem nova autorização |
| jangada-validar | Revisão exata, limites de rodadas e recibos fora da escrita do autor | Fim de turno, load ou resultado success não aprovam uma entrega |
| verificacao | Sem rede e sem login de provedor, inclusive em isolamento aninhado | O processo de conversa precisa de agente; testes do clone continuam em verificacao, sem receber suas credenciais |

As regras detalhadas estão em [isolamento](../isolamento.md#execução-pela-política) e
[perguntas ao coordenador](../isolamento.md#perguntas-ao-coordenador).
O script não criou registro protegido de sessão nem abriu o atendente para ensaiar esses controles em conjunto.
Logo, a coexistência do novo transporte com política, rodar, perguntar e validar permanece um critério futuro.
Apoio arquitetural não substitui a revisão independente da entrega.

## O que se perde da tela nativa

Nenhum dos ensaios reproduziu a experiência inteira das telas dos clientes.
Não foi demonstrado equivalente estruturado para `/usage`, `/compact` ou os atalhos de teclado.

| Recurso nativo | Situação ao trocar a tela por eventos |
|---|---|
| `/usage` e janelas de cota | usage do turno não informa as janelas nem substitui a consulta da conta |
| `/compact` e gestão de contexto | Não há prova de compactação comandada e retomada consistente pelos canais ensaiados |
| Atalhos, edição do pedido e interrupção pelo teclado | A interface precisaria oferecer ações próprias, com resultado confirmado; cancelamento não desfaz efeitos |
| Aprovação, pergunta e inspeção do comando na tela | Precisam de apresentação íntegra do item e decisão vinculada; o texto do agente não autentica o dono |
| Histórico, anexos e navegação da conversa | A importação e a separação de históricos não foram ensaiadas |

Manter o tmux preserva o acesso a esses recursos enquanto as equivalências não forem demonstradas.
Não há prova aqui de que qualquer cliente proíba uma implementação futura deles.

## Quando o dono usa somente agy

| Protocolo | Basta nesse cenário hoje? | Motivo |
|---|---|---|
| agy stream-json | Não para substituir o autor no piloto | Conversa funciona, mas não há resposta de permissão observada no canal |
| agy ACP | Não para a entrega MED-06; é o candidato prioritário | Decisões, desfechos e memória após load confirmados na mesma conexão. AutoReview antes da consulta e in_progress após recusa deixam dúvidas de controle. Faltam política fechada, efeito observado, retomada em outro processo e fluxo completo de autor |
| Codex app-server | Não | Precisa de CLI e login Codex; o transporte não é fornecido pelo agy |
| Claude stream-json | Não | Precisa de CLI e login Claude; modelos Claude no catálogo agy não fornecem esse protocolo |

O ACP não exige acrescentar outro provedor para conversar e decidir permissões.
Isso é diferente de estar pronto para uma entrega de autor no lugar do tmux.
Também não torna dois modelos agy revisores independentes entre si.
Se o dono ativar o [modo de provedor único](../provedor-unico.md), permanece o par Neon/Hydrogen e a aprovação especial desse modo.
Ela sai como `STATUS: APROVADO_PROVEDOR_UNICO`, código 6, sem marca de aprovação independente.
O protocolo não ativa esse modo, não amplia logins concedidos e não remove os testes ou o gesto humano da integração.

## Critérios para reconsiderar a MED-06

A decisão atual é **não substituir o tmux**.
Priorizar ACP do agy na próxima tarefa que autorize os ensaios abaixo.
Não trocar silenciosamente para Codex ou Claude para contornar o uso de um único provedor pelo dono.

| Critério | Prova necessária para o aceite futuro |
|---|---|
| C1. Política fechada no ACP | Identificar uma entrada aceita ou um controle confiável equivalente. Com permissões pessoais amplas, demonstrar lista exata e recusa fora dela. Determinar o valor de autoReview.decision e provar que autoReview não dispensa a consulta ao controlador quando exigida pela política nem permite efeitos antes da autorização válida. Um prompt declarando a regra não basta |
| C2. Efeito das decisões | E5 confirma completed e failed, mas também in_progress após reject_once na ordem 26 e antes das consultas nas ordens 15 e 22. Provar que esses estados não correspondem a início real indevido. Conferir saída, código e efeito observado do mesmo item; o negado não deve produzir efeito nem ser reenviado por outra ferramenta |
| C3. Separação de conversas após load | A memória em resposta nova na mesma conexão está demonstrada em E5. Falta separar duas conversas e dois projetos, com marcas distintas e exclusão do histórico repetido na prova |
| C4. Persistência entre processos | Ainda não ensaiada no agy. Encerrar o cliente, reabrir somente os dados da sessão correta e retomar por ID. Conferir memória, política e ausência de acesso a conversa alheia |
| C5. Fluxo completo de autor | Edição, teste por rodar/verificacao, pergunta mediada, commit e revisão exata em tarefa sintética. A falta de atendente ou de política deve recusar o caminho externo |
| C6. Autoridade e falhas | Negar decisão forjada pelo executor, item alterado e aprovação repetida. Ensaiar queda, prazo e cancelamento sem execução duplicada ou processo órfão |
| C7. Configuração efetiva | Confirmar modelo, esforço, modo e instruções realmente aplicados. Distinguir anúncio, opção aceita e efeito observado; recusar seleção incompatível |
| C8. Experiência e observabilidade | Definir o acesso a cota, compactação e ações nativas preservadas; exibir erros filtrados e consumo desconhecido sem inventar zero |

Codex precisaria ainda comprovar efeito do aceite e memória, mesmo com seus controles de turno já confirmados.
Claude precisaria provar a negativa de permissão e a escrita exata do autor, além do esforço efetivo.
Em E2, o arquivo ficou ausente ou com conteúdo diferente do exato; os identificadores do catálogo também exigem preservação.
O levantamento contabiliza 16 processos; essas lacunas não foram ensaiadas além deles.

## Verificação e apoio

O script passou em `bash -n`, `shellcheck -x -S warning`, nos seis testes de `ambiente-fixo.py` e no `--autoteste` sem rede.
Os clientes falsos recusam o formato com `type` no agy e ensaiam permissões, cancelamento, erros filtrados e marcas partidas.
Isso verifica o cliente de sondagem; os fatos reais são os retratos e M1, com os limites descritos acima.
Esses resultados se referem às verificações do script, não são resultado da suíte completa do projeto.

Em 27/12/2026 houve uma única chamada de apoio arquitetural, separada dos 16 processos da sondagem.
Destino: agy; modelo solicitado: `gemini-4-neon-high`.
As fontes autorizadas foram somente `AGENTS.md` e este documento.
O pedido conferia separação entre fatos e hipóteses, regras 4 e 9 e critérios verificáveis para a MED-06.

**Apoio bloqueado, código 4.** O delegador informou que nenhuma combinação de conta e modelo estava no catálogo;
indicou `conta2: gemini-4-neon-high` como ausente.
Esse é o bloqueio informado naquela chamada, não uma conclusão sobre todos os catálogos ou uma alteração da prova E5.
Nenhum relatório arquitetural foi recebido e nenhuma contribuição foi aproveitada.
