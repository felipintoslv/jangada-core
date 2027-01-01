# Camada de agentes

Os comandos de agentes moram em `bin/`, os perfis e o protocolo em
`agentes/perfis/`, e os hooks e subagentes em `agentes/claude/` e
`agentes/agy/`. O mapa está em [SKILL.md](SKILL.md).

## Consulta da fila

O delegado do executor roda numa sessão de processos própria. SIGTERM e SIGHUP
precisam passar pela mesma limpeza de Ctrl+C também na execução sequencial;
encerrar somente o controlador deixa o delegado vivo. Confira os descendentes
e o estado persistido, além do código de saída do controlador.

O prazo de acompanhamento usa relógio monotônico e chega às esperas do autor,
supervisor e sondagens. Não reinicie a janela a cada etapa. A limpeza e a
gravação do estado podem terminar depois do prazo, sem iniciar outra tarefa.
Uma consulta do agy também precisa de grupo próprio: interromper apenas o
programa timeout pode deixar o cliente e seus filhos vivos.

GNU timeout e clientes podem criar outro grupo ou sessão: matar apenas o grupo
do lançador não garante a coleta. O vigia Linux em `orquestracao/processos.py`
usa subreaper para receber descendentes órfãos e um pipe privado que fecha com
a morte do controlador. A coleta usa filhos reais do kernel, nunca PIDs de
metadados. Preserve a tentativa de SIGTERM antes da coleta forçada, pois o
executor Codex precisa limpar credenciais temporárias. O vigia roda com Python
`-I`: sem isso, um `PYTHONPATH` recebido pode carregar módulos do projeto fora
do isolamento. Teste também morte por SIGKILL, cliente em outra sessão e
preservação de processos vizinhos.

A existência de um arquivo de reserva não prova que há controlador vivo.
Confira flock; não use PID gravado nem idade do arquivo. Reservas interativas
de `assumir` não pertencem à vida do comando curto. Recuperação da fila tem
transação própria: uma recusa ao reservar outra tarefa não pode desfazê-la.

SQLite em `mode=ro` ainda pode criar arquivos WAL/SHM na origem.
O núcleo consulta uma cópia temporária estável do banco e do WAL.
Não omita o WAL: ele pode conter transações confirmadas que ainda não
chegaram ao banco principal. Mudanças durante a cópia exigem nova tentativa
ou erro explícito, sem apresentar uma consulta incompleta como sucesso.

## Consulta de sessões

Um aviso de que a sessão pertence a outra raiz não impede o anexo por si só:
o lançador precisa sair antes do attach. Teste também a ausência dessa chamada,
inclusive com projetos homônimos e sessões diretas.
Se a sessão aparecer entre as duas consultas do lançador, ela também precisa
passar pela conferência da raiz antes do anexo.

O `tmux list-sessions` traz também sessões alheias ao jangada. Nomes com
espaços ou acentos não devem derrubar a consulta: são ignorados com aviso.
Filtre nomes reservados a pareceres e contextos antes de abrir o registro,
inclusive quando o nome vem do tmux, para não carregar relatórios como sessões.

Um `mkdir -p` no início do comando cria estado mesmo numa opção de leitura.
A consulta precisa dispensá-lo também quando a pasta de estado não existe.
Na retenção, `date` pode rejeitar a data ou exceder o prazo; a alternativa
ISO deve tratar a exceção do prazo, além do código de saída não zero.

No terminal, `dir` não substitui `worktree`: inclui sessões `--direto`, e a
lista geral aplica retenção. Use `--sessao-worktree-json` para correspondência
literal, com erro em duplicidade. Para repassar contexto explícito, use
`--contexto-json SESSAO`; r10 sucede r2 por número, sem ler `revisoes/`.
Um auxiliar Python recebido por stdin inclui a pasta atual nas importações.
Use `python3 -I -` no transporte do terminal para não executar módulos do
worktree nem de `PYTHONPATH` com a identidade do dono.
Texto repassado permanece dado não confiável. O contrato e os limites estão
em `docs/coordenacao-central/11-consultas-modulos.md`.

## Atuação persistente e limpeza da coordenação

Claude Code e Codex compartilham a skill `coordenador`. A atuação aberta
persiste quando o processo sai, o computador desliga ou chega Stop,
Interrupt ou SessionEnd. `estado` descreve o hook; `ciclo` descreve a atuação.
Um hook antigo pode ter gravado `estado=encerrado` sem encerramento explícito.
Só uma data `encerrado` válida comprova esse encerramento em registro legado.

Abra ou retome com `jangada-coordenador --projeto PASTA`, escolhendo
`--provedor claude|codex` quando necessário. Retomar na Central usa essa
abertura existente. Não há serviço de login ou início automático.
Sem sessão viva, a abertura preserva `atuacao_id`, `desde` e os demais dados
da atuação aberta. Trocar de provedor após saída voluntária também preserva.
Com sessão viva, outro provedor é recusado; o mesmo foca a sessão existente.
Registro inválido, link ou projeto homônimo não autoriza substituição.

Antes de retomar, leia `.jangada/regras-do-dono.md`, `.jangada/estado.md`,
`.jangada/armadilhas.md`, o diário indicado e `.jangada/coordenacao.md`.
Confira sessões, ramos e worktrees reais. Resuma decisões, pendências e
autorizações; continue ações autorizadas ainda válidas. Ausência de arquivo
não autoriza inventar decisões. Não importe históricos globais dos provedores
nem cole comandos ou pedidos no tmux de uma sessão aberta.

Após integração aceita, limpe imediatamente toda tarefa concluída do projeto,
inclusive herdada de outro coordenador. Antes de `jangada-agente-fim SESSAO`:

1. Confira a raiz na cópia protegida `revisoes/SESSAO.json` e o vínculo da
   pasta: no clone, o `worktree` dessa cópia, nunca o `jangada.raiz` do
   config, que fica na pasta do agente; numa sessão antiga, o diretório Git
   comum e `git worktree list`. Nome parecido ou campo `coordenador`
   declarado não comprova vínculo real com o projeto.
2. Confira o parecer independente exigido para a cabeça final, a integração
   aceita na base atual e a árvore limpa, incluindo arquivos novos.
3. Encerre com `jangada-agente-fim SESSAO`, que preserva evidências em
   `revisoes/arquivo`; só após sucesso exclua o ramo integrado com
   `git branch -d RAMO`. Nunca use `-D` ou exclusão em massa.

`concluido` de hook e fim de turno não provam conclusão. Preserve e relate
tarefa com pendências, sem integração ou sem conferência válida. Não execute
textos ou comandos salvos nos registros. Limpar tarefa aceita independe de
publicação e instalação, que continuam decisões e ações do dono.

No fim explícito, atualize estado e diário, limpe concluídas aceitas e relate
pendências e ações do dono. Saia voluntariamente e execute
`jangada-coordenador --finalizar SESSAO`, ou finalize pela Central.
O comando recusa sessão viva e não a mata. Depois da saída, grava o registro
encerrado e seu checkpoint em `coordenadores/historico/ATUACAO_ID.json`, com
metadados da atuação e referências às pendências protegidas, sem abrir
históricos ou credenciais dos provedores. Não grava documentos no projeto.
Repetir a finalização preserva a data e o checkpoint. Nova atuação recebe
outra identidade; o histórico anterior e as tarefas pendentes permanecem.

`--fim` continua compatível e mata a sessão: também encerra explicitamente
o ciclo. Nunca o use para passagem, interrupção ou retomada. Desligar ou
terminar uma resposta mantém o ciclo aberto. Hooks recebem a identidade na
criação; hook atrasado de outra atuação não altera o registro atual.
Registro legado recebe identidade ao abrir ou finalizar explicitamente,
nunca numa consulta.

Histórico e pendências necessários são conferidos antes de alterar o registro
ou de `--fim` matar a sessão. Uma recusa preserva ambos. Checkpoint válido
é reaproveitado antes de varrer pendências: tarefa alheia inválida não pode
bloquear abertura ou finalização já coberta pelo histórico.
Falha ao publicar checkpoint novo conserva o registro encerrado; nova abertura
exige arquivá-lo antes de substituí-lo. Histórico inválido ou simbólico não é
sobrescrito. A trava da pasta serializa abertura, finalização e hooks;
os clientes tmux recebem o descritor da trava fechado, inclusive na abertura.

Na gravação atômica, `os.replace` já remove o nome do temporário. Apagá-lo
incondicionalmente no `finally` levantava `FileNotFoundError` depois de o
registro ser salvo, impedindo iniciar o cliente. A limpeza aceita somente
essa ausência esperada; erros de escrita, exclusividade e sincronização
continuam falhando. O teste de arquivos sintéticos roda também isolado,
sem alterar os sinalizadores; o fluxo com tmux exige a verificação externa.

## Codex

O `account/rateLimits/read` separa limites por grupo de consumo. Para a cota
Codex, use `rateLimitsByLimitId.codex` quando o mapa estiver presente;
`rateLimits` é a forma antiga. Considere a janela com menor saldo, não
presuma renovação quando `resetsAt` passar nem cota separada por modelo.
`jangada-router status --atualizar-codex --permitir-remoto` consulta esses
metadados sem iniciar conversa; exige autenticação existente e não habilita
delegação ao Codex.

O Codex CLI 0.159.3 dispara `SessionStart` no primeiro turno, não apenas em
`thread/start`. Os testes com o CLI real usam um provedor restrito a
localhost para iniciar o turno sem consumir tokens externos. A confiança
dos hooks preserva `enabled=false`: aprovar um hook não deve reativá-lo.

A aprovação dos hooks no `/hooks` tenta gravar `config.toml`, que está
somente leitura. O adaptador consulta os hashes das definições em
`hooks/list`, pede autorização dos oito hooks da Jangada no início e
guarda a escolha em `jangada-hooks-confianca.json`. A tabela `hooks.state`
vai na chamada; outros hooks mantêm a própria verificação de confiança.
O sinal à Waybar precisa vir de fora do namespace de PID: o
`jangada-isolar` observa o arquivo da sessão com `inotifywait` e sinaliza
a barra no host. O `pkill` executado dentro do isolamento não a enxerga.

A confiança da pasta precisa ser resolvida antes de abrir o CLI: ele tenta
salvá-la em `config.toml`, que o isolamento monta somente leitura.
O adaptador pergunta no início e salva a escolha em
`jangada-confianca.json` nos dados da sessão. A entrada de confiança vai
como argumento TOML, sem alterar a configuração global. Retomar a mesma
pasta reaproveita a escolha; trocar de pasta exige nova confirmação.
O parser de `-c` do Codex separa a chave por pontos sem interpretar aspas:
`projects."CAMINHO".trust_level` não funciona. Passe a tabela inteira no
valor de `projects`, com o caminho como chave TOML entre aspas. Confira
o resultado por `config/read` no CLI real; tomllib sozinho não detecta isso.

O perfil `codex-claude` usa o mesmo ciclo de sessões. O adaptador
`jangada-codex` exige `--no-daemon`, injeta o protocolo por
`developer_instructions` e passa hooks sem alterar a configuração global.
Os hooks precisam de conferência pelo `/hooks` do CLI; não dispense a
confiança dos hooks para fazer a barra funcionar.

O Codex sempre exige isolamento, inclusive com `--sem-isolar` e
`JANGADA_AGENTE_ISOLAR=0`. A chamada direta ao adaptador é recusada.

Na sondagem MED-05 com Codex 0.180.0, `turn/start` devolveu o ID antes de
`turn/started`; a interrupção imediata recebeu erro `-32600`. Espere o evento
de início do mesmo turno antes de interromper. Conserve notificações que
chegam antes da resposta RPC e confira os IDs da conversa e do turno ao
esperar a conclusão. Com `on-request` e `workspace-write`, `printf` passou
sem pedir aprovação: isso não demonstra ausência do canal de aprovação.
As marcas podem vir partidas entre deltas; junte somente fragmentos do mesmo
item e turno. A saída do comando pode aparecer só em `item/completed`.
A projeção inicial descartava esses conteúdos. No retrato complementar,
aprovação, recusa, interrupção e retomada foram confirmadas no protocolo;
execução do comando aceito e recuperação da memória continuam como lacunas.

Quatro pegadinhas do Codex econômico (`delegacao/codex.py`):

- Quem chama o Codex de fora do isolamento (executor econômico,
  coordenador) passa pelo `jangada-isolar`, como o `jangada-validar`; a
  chamada direta ao `jangada-codex` sai com recusa antes do modelo.
- Trava (`flock`) pega fora do isolamento não é vista dentro do bwrap, e a
  recolha não via o Codex vivo e podia apagar a cópia do login. A pasta da
  delegação fica ao lado da cópia, com ligação física da trava nela e na
  pasta montada como `CODEX_HOME`; dentro do bwrap, `SEGURAR_TRAVA` pega a
  trava compartilhada antes do `jangada-codex`.
- Morto o executor, o Codex seguia vivo. O filho usa `PR_SET_PDEATHSIG`
  (TERM): o `jangada-isolar` repassa ao bwrap e o `--die-with-parent`
  encerra o Codex.
- Nos testes, o isolador falso repassa ao real as chamadas que não são do
  Codex: fora do isolamento, o autor e o supervisor agy também passam por
  ele, e sem o repasse saem com `AssertionError`.

Dentro do bubblewrap, dados próprios em `$JANGADA_ESTADO/codex/SESSAO`
ocupam a pasta do Codex. O login e as configurações do host ficam somente
leitura. A pasta original não pode ficar gravável: seus hooks, regras e
plugins seriam executados fora do isolamento. `CODEX_SQLITE_HOME` aponta
para a pasta montada, sem mudar `CODEX_HOME`.

A proteção interna do Codex (bwrap aninhado) cria `.git`, `.codex`,
`.agents` e `.aws` como pontos de montagem dentro de cada raiz gravável e
os remove ao sair. Raiz somente leitura no `jangada-isolar` faz todo
comando falhar com `bwrap: Can't create file ...: Read-only file system`;
arquivo como raiz derruba o CLI. Por isso `--add-dir` recebe só
`$JANGADA_ESTADO/agentes`. `codex sandbox -c 'sandbox_mode="workspace-write"'
-c 'sandbox_workspace_write.writable_roots=[...]' -- COMANDO` reproduz a
montagem sem pedido ao modelo.

Na restauração, UUID vai por `resume UUID`. Sem UUID, `resume --last` só
vale no worktree próprio; direto no projeto abre conversa nova.
O revisor Codex recebe só o pedido completo numa pasta vazia, sem terminal,
hooks ou ferramentas externas. Mais detalhes em `docs/codex.md`.

## Peças

Os perfis `claude-codex` e `codex-claude` seguem a mesma regra: `leitor` e
`redator` com `--destino local --arquivos FONTES`; `pesquisador` com
`--destino agy --permitir-remoto --modelo gemini-4-neon-high --url URL_OFICIAL`,
sem `--arquivos`. Os demais papéis usam `--destino agy --permitir-remoto
--arquivos FONTES`. O protocolo da abertura e o da retomada
trazem essa regra. O `jangada-delegar --capacidade` seleciona destinos para
leitura documental. O envio ao agy exige autorização da tarefa
(`--permitir-remoto`) e do perfil. Uma falha do Ollama não autoriza esse
envio. Veja os limites e capacidades em `docs/subagentes-e-delegacao.md`.

A leitura remota prepara o texto autorizado antes do isolamento genérico.
O /tmp privado pode ocultar fontes temporárias fora da pasta do projeto;
relê-las depois de isolar recusa uma entrada que já foi conferida.
O executor recebe o pedido preparado, sem reabrir essas fontes.
Ao conferir prazos com cliente falso, observe os marcadores do registro
privado. Uma interrupção pode impedir a gravação de registro_ferramentas.
Casos pulados por falta do controlador exigem conferência em terminal
externo ao isolamento; não contam como prova do percurso real.

No teste real, o qwen3:4b consumiu milhares de tokens de raciocínio para
devolver apenas localizadores. Com capacidade, o delegador usa `think: false` e
`num_predict: 1024`; recusa saída cortada pelo limite. O template local
antigo abre `<think>` mesmo com a opção desligada. Para Qwen3, a mensagem
termina também em `/no_think`, conforme o [controle do Qwen3](https://qwen.readthedocs.io/en/stable/getting_started/quickstart.html).
O modelo de 4 bilhões disponível continuou raciocinando mesmo com ambos
os controles. Não presuma suporte: saída limitada deve ser recusada.
Nos testes sintéticos, uma estrutura JSON obrigatória eliminou o estouro;
`format: "json"` sozinho deixou campos e citações incorretos.
Para extração, use `--destino local --capacidade leitura_documental` e
`--extrair campo:tipo`, com `texto`, `inteiro` ou `booleano`.
Campos ausentes no trecho usam valor e referência nulos. A conferência
valida os tipos e a presença da posição citada naquele trecho, sem avaliar o sentido.
Quando uma referência é recusada, o diagnóstico limitado aparece no `stderr`;
a referência bruta não fica guardada no registro da delegação.
Na prova instalada de 15/10/2026, o leitor tipado removeu a barra inicial
de um caminho absoluto e a referência foi recusada. O pedido fornece
um exemplo real por fonte da fatia, sem valores: nome curto quando único
entre as fontes autorizadas, caminho exato para homônimos e página para PDF.
Os rótulos originais e a conferência permanecem iguais; caminho malformado
continua recusado, sem correção automática da resposta.
A consolidação por modelo chegou a apagar a responsável encontrada na última
parte. A extração une partes de forma determinística: valores presentes
substituem ausências, `false` e zero são preservados, conflitos recusam.
Essa união não consome chamada; textos livres ainda usam consolidação pelo modelo.
Use requisitos explícitos (`--requisito`) para exigir explicações em cada seção, além
das referências. Essa conferência estrutural não aprova o sentido.
Documentos divididos exigem orçamento para todas as partes e consolidação
antes da primeira chamada.

Limites internos do agy usam `--foreground` nas seleções por capacidade
para manter os filhos no grupo do limite global.

Uma consulta de cota que falha não pode reutilizar o valor expirado.
Uma resposta parcial de `/usage` não torna todos os grupos inválidos.
Validar o cache somente pelo primeiro modelo bloqueava outro grupo com cota válida.
O delegador aceita cache atual com algum grupo configurado válido; cada modelo
continua exigindo a cota do próprio grupo. O indicador de disponibilidade segue essa regra.
Cota desconhecida impede a chamada ao modelo daquele grupo.
Consumo de tokens do Claude não comprova cota restante.
`jangada-router cotas` junta a cota do agy (por conta), do Codex e do Claude em
`$JANGADA_ESTADO/cotas.json`: sem medição o `percentual` é `null` com `motivo`,
nunca 0 nem 50. Sem
`--atualizar --permitir-remoto` só relê caches; o arquivo é derivado e não escolhe
conta nem modelo. Dentro do isolamento o estado é somente leitura: o comando
imprime o JSON, avisa que não gravou e sai com 1.
A cota do Claude vem só da barra de status: o `jangada-statusline-claude` lê
`rate_limits` do JSON que o Claude Code manda à `statusLine` e grava
`cota-claude.json`. O campo só existe para assinantes e só depois da primeira
resposta da API na sessão; cada janela some quando o `resets_at` passa. Sessão
recém-aberta, conta sem assinatura ou outra `statusLine` no `settings.json`
(o instalador não a troca) deixam o Claude com `nao_medido_por_este_provedor`,
sem erro. Ausência de número aí não é falha do leitor.

Se testes de sinais passam isolados, mas falham na suíte, compare com
`env --default-signal=INT,QUIT testes/verificar.sh`. Essa chamada reinicializa
os sinais herdados e mantém todas as verificações. Investigue qualquer
falha que persistir.

Ao conferir `/proc/PID/stat` depois de cancelar um processo, a leitura pode
levantar `FileNotFoundError` ou `ProcessLookupError`. Ambos indicam que o
processo desapareceu. O teste deve aceitar esses dois erros, mantendo a
conferência de processo zumbi e o prazo; outros erros continuam sendo falhas.

| Peça | Papel |
|---|---|
| `jangada-agente` | escolhe projeto, cria worktree `agente/<nome>` e abre o agente numa sessão `tmux -L jangada`; `--prompt`/`--prompt-arquivo` já entregam a tarefa, `--perfil` escolhe o agente, `--sem-isolar` abre fora do bubblewrap |
| `jangada-isolar` | roda o agente no bubblewrap: sistema somente leitura, pasta da tarefa gravável; `--mostrar` imprime a chamada ao `bwrap` |
| `jangada-worktree-preparar` | copia para o worktree novo os ignorados do `.worktreeinclude`, liga o que está em `.jangada/links` e roda `.jangada/preparar.sh`; com `--so-confianca`, só sincroniza a confiança do agy |
| `jangada-hook-claude` | chamado pelos hooks do Claude Code; grava o estado e notifica |
| `jangada-hook-agy` | o mesmo para o agy, pelo `~/.gemini/config/hooks.json` (PreInvocation, Stop, PreToolUse e PostToolUse); o `pre-tool` recusa o comando só do dono antes da janela (`nucleo/hook_agy.py`) |
| `jangada-statusline-claude` | barra de status do Claude Code: mostra o restante das janelas de 5 horas e semanal e grava `cota-claude.json` para o `jangada-router cotas` |
| `jangada-hook-leitor` | PreToolUse do leitor: só comandos de leitura no terminal; no Claude pelo frontmatter do agente, no agy (`--agy`) pelo `PreToolUse` do `run_command` no `~/.gemini/config/hooks.json` |
| `jangada-filtrar` | condensa saídas longas de comandos no terminal para poupar tokens; atalho `resumir` no jangada shell |
| `jangada-mapa` | extrai a estrutura de arquivos e assinaturas em Markdown; atalho `mapa` no jangada shell |
| `jangada-validar` | revisão do diff por outro modelo ou pelo mesmo modelo isolado (claude ou agy), só leitura, chamada pelo agente antes de entregar; executa portão determinístico local antes (conflitos, script com byte nulo, sintaxe, lintr, gitleaks nas linhas acrescentadas; sem gitleaks reprova, inclusive com `JANGADA_VALIDAR_SEM_GITLEAKS=1`; `.gitleaks.toml`, `.gitleaksignore`, `AGENTS.md` e `CLAUDE.md` valem da base, e `.lintr` também quando a base tem um); só a primeira linha não vazia do parecer decide o status; pareceres, `.aprovado` (JSON) e linhas de rodada vão sempre para `revisoes/` (`validacao-<sessao>-rN.md`, `validacao-<sessao>.aprovado` e `revisoes/validar.jsonl`, ocultos do autor, também quando o agente pede de dentro pelo atendente); a primeira linha tem de ser exatamente `STATUS: APROVADO` ou `STATUS: REVISAR`, e aprovação pelo autor, com autoria não comprovada fora do isolamento ou com validação local incompleta vira `REVISAR`; a revisão lê uma foto congelada da entrega, não o worktree vivo; depois de um APROVADO, `revisoes/validacao-<sessao>.aprovado` guarda commit, árvore, base e revisor, e a próxima entrega parte dele com as rodadas zeradas; arquivos equivalentes em `sessoes/<sessao>/`, `agentes/` ou na raiz são registros antigos ou graváveis pelo agente e não provam revisão; `--metricas` resume o `validar.jsonl` |
| `jangada-agentes` | seletor, painel, módulo da barra, `--focar`, `--proximo`, `--anterior`, `--restaurar`; `--ultimo-turno SESSAO [--json]` mostra ao dono, fora do isolamento, a última resposta do autor agy; `--limpar-antigos [--dias N]` só lista os dados de sessões encerradas há mais de N dias; o `--aplicar` é do dono, num terminal fora do isolamento: o agente não o roda; `--aprovadas` só lê `$JANGADA_CONFIG/limpeza-aprovada.txt`, escrito pelo dono fora do isolamento, para nomes exatos sem prova; sessão viva, estado presente, dono em dúvida, modificação recente e impedimentos continuam retendo os dados |
| `jangada-agente-fim` | encerra e remove a worktree após conferência, mantendo o ramo; `--integrar` avança a base por `merge --ff-only` até o commit com parecer APROVADO independente em `revisoes/`, depois de confirmação humana (resposta `s` ou `--confirmacao` da Central) e de `testes/verificar.sh` sair com 0 fora do isolamento; se a base andou, refaz o ramo na worktree da tarefa e exige parecer do commit novo; recusa com cópia principal alterada e com `--sem-revisao`; não envia ao remoto, não assina, não atualiza a cópia instalada e mantém sessão, ramo e worktree |
| `jangada-consumo` | consumo do Claude Code no bloco de 5 horas em andamento (`--curto`, `--json`); a barra de `jangada-agentes --waybar` o mostra |
| `jangada-painel` | comando opcional, fora do Core por ora |
| `jangada-gancho` | roda os ganchos do usuário em `~/.config/jangada/ganchos/` |

## Provedor único

O dono liga o modo num terminal comum, fora do tmux do jangada:

```sh
jangada-modo unico PROVEDOR --projeto PASTA --ate 3d
jangada-modo --lista
jangada-modo dois --projeto PASTA
```

Use a pasta principal do projeto. Para ligar, o dono digita o nome do projeto.
Os pares autor/revisor são: agy `gemini-4-neon-high`/`gemini-4-hydrogen-high`;
Claude `sonnet`/`opus`; Codex `gpt-6-luna`/`gpt-6.1-sol`.
A revisão usa processo novo do mesmo provedor, sem troca em caso de falha.
A aprovação é `APROVADO_PROVEDOR_UNICO` (código 6), sem revisão independente.
O coordenador confere parecer do commit final, escopo e base atual;
não integra nem usa `git merge`. Entrega ao dono
`jangada-agente-fim --integrar SESSAO` e os 12 primeiros caracteres do commit.
O comando confere os arquivos e a suíte isolada; o dono digita esses caracteres no terminal.
Ao vencer ou desligar, a sessão aberta segue rodando e o trabalho é preservado;
não pode ser reaberta, revisada ou integrada. Religar não recupera a validade dessa sessão.
O canal `jangada-perguntar` só existe com `mediacao: true` na política congelada;
sem ela, o autor pergunta na janela. O modo não liga a mediação.
Regras e limites do teste real: [provedor único](../../../../docs/provedor-unico.md).

## Revisão incremental e integração

Uma aprovação anterior protegida, com autoria, árvore, base e execução local
conferidas, pode mover o início do diff para o commit aprovado,
mesmo com `--base main`. Confira a quantidade de arquivos anunciada:
aprovar as correções não comprova que o revisor leu toda a entrega acumulada.

Na revisão manual fora do isolamento, use `JANGADA_SESSAO` com o nome
completo registrado da sessão. Sem ele, o rótulo vem do nome da pasta;
a marca recebe outro nome, e a conferência manual deve identificar a entrega
correta. O `--integrar` não chama o revisor: lê a marca dessa sessão e
confere commit, árvore, base, verificação local e independência.

## Isolamento (`jangada-isolar`)

O agente aberto pelo `jangada-agente` roda no bubblewrap, com
`JANGADA_ISOLADO=1` no ambiente. De dentro:

- Grava só na pasta da tarefa (worktree, ou o repositório com `--direto`), em
  `~/.claude`, na pasta do agy (cópia da sessão), em `~/.local/state/jangada/agentes`
  (montagem interna de `sessoes/SESSAO/`; `agentes/` no host guarda sessões
  antigas e estruturas comuns), nos três históricos da própria sessão
  (`validar.jsonl`, `eventos-agentes.jsonl` e `delegacoes.jsonl`,
  montados sobre os nomes da raiz; sem sessão, arquivos vazios efêmeros) e no
  que estiver em `JANGADA_ISOLAR_ESCRITA`. `.agy-execucao.lock` e
  `codex-economico.lock` (de `agentes/`) são montadas entre sessões;
  `local.lock` entra somente leitura por `--ro-bind-fd`; `revisoes/` fica
  oculta do autor, e `sessoes/` e `encerradas/` vazias lá dentro. O resto é somente leitura,
  inclusive `~/.claude.json`, `~/.local/share/claude`, `~/.gemini/config` e o
  resto de `~/.local/state/jangada`: escrever em `~/.config`, instalar pacote
  do R na biblioteca do usuário ou rodar `pip install --user` falha com
  "Read-only file system".
- O `~/.cache`, `~/.claude/shell-snapshots`, `~/.claude/session-env` e
  `~/.claude/ide` aceitam escrita, mas ela fica numa camada em memória que
  some no fim (sobreposição do bwrap). Cache grande de compilação ocupa RAM
  enquanto a sessão dura. `~/.cache/yay` e `~/.cache/paru` são somente
  leitura, e `~/.cache/cliphist` (histórico da área de transferência) fica
  oculto.
- Em `~/.claude` são somente leitura `settings.json`, `settings.local.json`,
  `CLAUDE.md`, `commands`, `agents`, `skills`, `hooks`, `plugins`,
  `output-styles`, `backups` e os scripts soltos. `/model` ou `/config` de
  dentro não persistem.
- Git da sessão: a pasta é um clone com `.git` próprio. Commit, ramo,
  tag, `stash`, `reset` e `gc` mexem só nele; os objetos da raiz vêm pelo
  `objects/info/alternates`, somente leitura. A raiz e as outras sessões não
  aparecem (com `JANGADA_ISOLAR_CASA=inteira`, aparecem somente leitura):
  `git -C RAIZ` não funciona de dentro, e o que chega à raiz é só o ramo
  `agente/NOME`, levado pelo `jangada-agente-fim` com conferência de cada
  objeto. Ramo extra com commit fora do ramo da sessão some com o clone; o
  fim pergunta antes. Não rode `git repack -a -d` sem `-l` nem `gc
  --prune=now` esperando liberar espaço: o clone depende dos objetos da raiz.
- Montagem somente leitura num arquivo não prende as pastas acima dele: o
  agente renomeia `objects/info` e põe outra no lugar. Só o próprio ponto de
  montagem não sai. Por isso nada que se lê do clone decide montagem; a raiz vem
  da cópia protegida (`jangada_pasta_conferir`).
- Todo comando do git abre o `alternates` do repositório da pasta atual, até
  `git rev-parse` e `git config -f OUTRO`, e segue a cadeia por sete níveis. Um
  FIFO em qualquer elo prende o comando: chame `jangada_pasta_conferir` antes do
  primeiro git numa pasta de agente, e use `git -C /` no que não depende dela.
  `testes/git-alternates.sh` falha se um dos seis comandos ganha git sem `-C`.
- `refs/replace`, `info/grafts`, `shallow` e `objects/info/commit-graph` mudam a
  história que o git mostra sem mudar hash, e o agente grava os quatro. Calcule
  no espelho. No fetch de um repositório local, o git limpa do outro lado o
  ambiente e os `-c`: passe `--upload-pack "$JANGADA_GIT_ENVIO"`. O fetch que
  recusa uma ref por causa do `shallow` sai com 0: confira a ref.
- O `git add` e o `git status` confiam nos tempos do índice, não só nas marcas:
  um índice gravado à mão esconde arquivo alterado.
- Um soquete numa pasta montada com `--ro-bind` continua aceitando conexão.
- Sessão antiga em worktree (aberta antes do clone, `.git` como arquivo):
  segue assim até o fim, com aviso ao reabrir. O `.git` comum é somente leitura, menos `objects`,
  `refs`, `logs`, `rr-cache`, `reftable` e a pasta do próprio worktree (sem
  o `commondir`, o `gitdir` e o `config.worktree`). Commit, ramo, `checkout -b`, `reset` e `stash` funcionam; apagar
  ramo ou tag e `git gc` falham (regravam o `packed-refs` da raiz). Com
  `--direto`, a raiz do `.git` segue gravável, menos `config`, `hooks`,
  `worktrees`, `modules` e `commondir`; o `jangada-isolar` cria um
  `commondir` com `.` quando falta, porque um bind sobre arquivo ausente
  deixaria no disco um arquivo vazio, e commondir vazio quebra o git.
  `git config` e mudança em `.git/hooks` falham nos dois modos.
- `.git` que é link, que tem link dentro (fora das pastas `hooks`) ou que leva a
  outro repositório é recusado na abertura e na restauração (`jangada_git_da_pasta`; "Dono do .git" em
  `docs/isolamento.md`). `git init --separate-git-dir` cai na recusa, porque
  não grava `core.worktree` no destino. O `--show-toplevel` não prova o dono:
  ele segue o `core.worktree` do repositório apontado. O sparse-checkout num
  submódulo muda o `core.worktree` do `config` para o `config.worktree`.
- O `/tmp` é próprio da sessão e some quando ela acaba. Não deixe nele nada
  que o usuário ou outra sessão precise ler; use a pasta da tarefa.
- Sem tmux: o socket fica no `/tmp` de fora, e `TMUX` e `TMUX_PANE` saem do
  ambiente. Não há como comandar outra sessão, e a notificação sai sem o botão
  Abrir.
- O `/run/user` inteiro e o `XDG_RUNTIME_DIR` são próprios: sem Hyprland (`hyprctl` falha), Wayland, X,
  gpg-agent e systemd do usuário. Cobrir só o `XDG_RUNTIME_DIR` não bastava:
  sem a variável, ou com ela fora de `/run/user`, a pasta `/run/user/UID` de
  fora ficava à vista, com o bus sem filtro e o gpg-agent. O D-Bus da sessão vem pelo
  `xdg-dbus-proxy`, que só fala com `org.freedesktop.Notifications` e, com
  o agy instalado, `org.freedesktop.secrets` (inteiro, ou só os itens de
  `JANGADA_ISOLAR_KEYRING_ITEM`); o proxy vive enquanto o bwrap guarda o
  cano de sincronização (`--sync-fd`). Esse cano é aberto com
  `exec {fd}< <(...)`, e não com `coproc`: o bash fecha os descritores do
  coproc no `exec bwrap`, e o proxy morreria antes de o agente abrir. O D-Bus do sistema e o Docker ficam
  ocultos, e o namespace de PID é próprio: `kill` e `ps` só alcançam os
  processos da sessão, e um pid gravado de dentro não vale fora.
- `~/.ssh`, `~/.gnupg`, `~/.git-credentials`, `~/.config/gh`, os chaveiros e
  os perfis de navegador aparecem vazios, e `SSH_AUTH_SOCK` sai do ambiente.
  `git push` por ssh ou com credencial guardada não funciona: o push é do
  usuário, fora da sessão.
- `jangada-isolar` chamado de dentro no perfil `agente` roda direto, desde
  que `JANGADA_ISOLADO` venha com a marca `/tmp/.jangada-isolado` montada
  pelo bwrap, conferida em `/proc/self/mountinfo`. Só a variável não basta.
  Os perfis `verificacao` e `verificacao-rede` sempre criam outro isolamento,
  mesmo com `JANGADA_AGENTE_ISOLAR=0`: a sessão do agente ainda tem logins
  e rede que o `lintr` e o `.jangada/validar.sh` não devem herdar.
  `revisar` no jangada shell e o `.jangada/preparar.sh` também passam pelo
  `jangada-isolar`. Para rodar os testes dentro da sessão, use
  `env -u JANGADA_ISOLADO testes/verificar.sh`. Se uma rodada anterior deixou
  `/tmp/isolar-teste`, remova esse arquivo antes: ele falseia o teste do
  `/tmp` próprio.
- No `bwrap`, `--bind PASTA /tmp` depois de `--ro-bind / /` esconde tudo
  que estava no `/tmp` do sistema, inclusive o repositório quando o clone
  fica sob `/tmp`: o comando chamado pelo caminho some e o bwrap sai com 1.
  Remonte o repositório depois do `/tmp` (`--ro-bind REPO REPO`); a ordem
  das opções decide o que fica por cima. Teste de recusa que só confere
  código diferente de 0 passa pelo motivo errado nesse caso
  (`testes/update-codigo.py`).
- O `bwrap` cria o ponto de montagem que falta, e sob `--ro-bind / /` não
  consegue: `--tmpfs ~/.gemini/antigravity-cli` numa casa sem a pasta sai
  com `Can't mkdir parents ...: Read-only file system`. Não montar quando
  falta deixa legível a pasta criada no disco depois da abertura. O
  `jangada-isolar` põe em memória a pasta de cima que existe e devolve item
  a item, menos o que falta; link volta com `--symlink`, porque `--ro-bind`
  de um link monta o alvo. Teste que troca só `HOME` herda `XDG_STATE_HOME`
  e lê o catálogo de contas real: fixe também o estado.
- Montagem sobre um arquivo do disco (`--ro-bind /dev/null ARQ`) some quando
  alguém troca o arquivo por `rename` fora do isolamento, como fazem editores: o
  kernel desfaz a montagem, e a sessão aberta lê o conteúdo novo. Caminho que
  não existia na abertura também aparece quando é criado. Só a pasta em memória,
  sem o item, fecha os dois casos; o `jangada-isolar` faz isso para ocultos
  dentro de `~/.config/jangada` (`config_py`). Com eles em uso, mudança na raiz
  dessa pasta só aparece na próxima abertura.
- O `bwrap` 0.13.1 recusa destino que é link (`Can't mount on symlink
  destination`), mas segue link no meio do caminho. Por isso, com a casa
  inteira e sem oculto na configuração, `~/.config/jangada` que é link não abre.
- Se a tarefa precisa gravar fora dessas pastas, pare e peça ao usuário:
  acrescentar a pasta em `JANGADA_ISOLAR_ESCRITA` no `jangada.conf`. Não há
  abertura sem isolamento. Não contorne o isolamento.
- Desde 30/10/2026 a sessão só recebe o login do próprio provedor e do
  destino da delegação (`--delegar` do `jangada-agente`), a pasta pessoal
  começa vazia e o ambiente é mínimo. Chamar de dentro o comando de outro
  provedor (`codex` numa sessão do Claude que delega ao agy) é recusado com
  "esta sessão não recebeu o login do provedor": não procure o login em
  outro lugar, peça ao usuário `JANGADA_ISOLAR_PROVEDORES`. Variável que
  some do ambiente entra por nome em `JANGADA_ISOLAR_AMBIENTE_MANTER`;
  arquivo da pasta pessoal, em `JANGADA_ISOLAR_CASA_LER`. Nome que parece
  credencial (`TOKEN`, `SECRET`, `SENHA`, `_PAT`...) sai mesmo listado.
- Quem chama o `jangada-isolar` com um comando que não tem nome de provedor
  (um `bash`, um script) e precisa de login passa `--provedor NOME`; sem
  isso, o comando não recebe login nenhum. O `jangada-delegar` usa
  `--provedor agy`.
- Conversas, histórico e memória do Claude e do agy são por sessão, em
  `$JANGADA_ESTADO/provedores/<provedor>/<sessão>`, oculta de dentro. Não
  procure a conversa de outra tarefa em `~/.claude/projects`: ela não está
  lá. Sem `JANGADA_SESSAO`, a execução é efêmera e os dados somem na saída;
  o `jangada-delegar` usa `JANGADA_ISOLAR_DADOS=delegacao-*` para ler o log e
  a conversa do agy depois da chamada (agy falso de teste precisa criar a
  pasta `log`, que começa vazia).
  `CLAUDE_CONFIG_DIR` precisa ser absoluto; variável de caminho do agy
  (`ANTIGRAVITY_*_DIR`, `GEMINI_DIR`) faz o isolamento recusar o agy. A
  exceção é `ANTIGRAVITY_APP_DATA_DIR` na pasta padrão, que o próprio agy
  exporta nos comandos que roda: sem ela, delegar de dentro de um
  coordenador agy sempre falhava (achado da homologação de 30/10/2026).
  Ao conferir esse ambiente, não imprima `env` inteiro: o agy também exporta
  um token local da sessão (`ANTIGRAVITY_CSRF_TOKEN`). O agy guarda que o
  assistente inicial (tema e termos de uso) acabou em
  `cache/onboarding.json`, na pasta de dados dele, e não no `settings.json`:
  pasta de sessão sem esse arquivo mostra o assistente de novo, às vezes com
  a caixa de coleta de dados já marcada. O isolamento copia só esse arquivo
  da conta (conferido no agy real em 10/11/2026). O login
  do Claude é regravado por rename, por isso a pasta do Claude continua
  gravável e só as pastas de dados vêm da sessão.
- A pasta de dados da sessão é gravável pelo agente que a tem montada.
  Tudo o que o `jangada-isolar` faz nela por fora (criar, copiar, usar como
  origem de montagem) roda sob a trava `provedores/.travas/<provedor>/<sessão>`,
  tomada antes da primeira leitura e segura até o bwrap sair. Conferir link
  e gravar depois não basta: o agente troca o caminho entre os dois passos.
  Processo auxiliar que fica vivo (atendente, monitores) fecha o descritor
  da trava ao nascer (`dados_travas_fechar`); senão a trava sobrevive ao
  isolador e prende a sessão. Arquivo que entra de novo a cada abertura vai
  por `dados_copiar` (temporário em `.travas` e rename), nunca `rm` e `cp`.
  A trava não basta sozinha: um bwrap sem isolador (morto por SIGKILL ou de
  versão sem trava) segue com a pasta montada, e só o mountinfo mostra. No
  btrfs o `st_dev` do `stat` não bate com o dispositivo do mountinfo:
  compare os dois lados pelo mountinfo. Zumbi dá EINVAL ao abrir o mountinfo.
  No teste, a troca só fica determinística com a primeira abertura viva e
  `cp`/`mkdir` substituídos no PATH da segunda.
- Nos testes, rode o `jangada-isolar` real com a entrada em `/dev/null`
  (`</dev/null`): stdin em cano ou soquete é recusado pela fronteira de
  confiança. Isolador falso de teste precisa aceitar `--conta`, `--delegar`
  e `--provedor` antes do `--`; variável de controle de um falso
  (`FALSO_*`) só chega ao comando isolado por
  `JANGADA_ISOLAR_AMBIENTE_MANTER`.
- No `bwrap`, `--bind-data FD DEST` cria um arquivo temporário e já o remove
  com `unlink`: um segundo `bwrap` aninhado (como os perfis `verificacao` e
  `verificacao-rede` rodando dentro de uma sessão) falha ao remontar sobre esse
  destino com `Can't bind mount tmpfile ...: No such file or directory`. Para
  arquivos vazios efêmeros que sobrevivam a isolamento aninhado, crie arquivos
  reais em `$JANGADA_ESTADO/provedores/historicos/efemera-PID` (0700, apagada
  na saída) e monte com `--bind-fd`.
- Em bash, `exec {fd}<"$arq" 2>/dev/null` redireciona o `stderr` do script
  inteiro dali em diante. Para silenciar só o erro de abertura do descritor,
  agrupe: `{ exec {fd}<"$arq"; } 2>/dev/null`.

O isolamento fecha os caminhos conhecidos para rodar código fora do bwrap
(estado executado na restauração, configuração do git, hooks do Claude,
sockets do Hyprland e do sistema), mas não é uma barreira completa: o
login dos provedores concedidos é legível e pode sair pela rede, o disco fora
da pasta pessoal segue legível, os metadados de projetos do `~/.claude.json`
seguem legíveis, e repositórios aninhados no índice
só ficam protegidos quando o git de fora passa por `jangada_git_seguro`.
`JANGADA_AGENTE_ISOLAR=0` e `--sem-isolar` não desligam mais: geram aviso e
a sessão abre isolada. `JANGADA_ISOLAR_OCULTAR` substitui a lista de ocultos, e
`JANGADA_ISOLAR_OCULTAR_EXTRA` acrescenta a ela. `JANGADA_ISOLAR_PERFIL=verificacao`
(usado pelo `jangada-validar` no `lintr` e no `.jangada/validar.sh`) corta a
rede e oculta os logins e as chaves dos provedores. Repositório em reftable
é recusado. O `/sys` é o do host mesmo sem rede: para conferir a rede de
dentro, leia `/proc/net/dev`. O estado guarda
`comando` e `isolar` só para consulta: o `--restaurar` recompõe o comando e
volta isolado. Sem o `bwrap`, o `jangada-isolar` sai com erro e o agente não
abre: instale o pacote `bubblewrap`.

## Contrato de estado

Um JSON gravável por sessão em `~/.local/state/jangada/sessoes/<sessao>/<sessao>.json`
(montado como `agentes/<sessao>.json` no isolamento), com
`sessao`, `dir`, `raiz`, `worktree`, `ramo`, `base`, `agente`, `revisor`, `estado`,
`mensagem`, `desde`, `atualizado`, `comando`, `isolar`, `perfil`, `tarefa`, `conversa`
(id da conversa, gravado pelo hook), `inicio` (HEAD na criação),
`delegar` (destino dos subagentes) e `validacao` (última rodada do
`jangada-validar`, com o revisor). `comando` e `isolar` são só para consulta:
o estado é gravável de dentro do isolamento, e nada dele é executado como
texto.
Estados: `iniciado`, `trabalhando`, `aguardando`, `concluido`, `interrompido`.

Sessões anteriores a 25/12/2026 seguem em `agentes/<sessao>.json`, que também
retém estruturas comuns (`projetos/`, `runtime/`, travas e `foco.historico`).
Cópia protegida (`revisoes/<sessao>.json`) e pareceres (`revisoes/validacao-<sessao>-rN.md`)
ficam ocultos do autor; ao encerrar, evidências vão para `revisoes/arquivo/` e
a pasta pública para `encerradas/<sessao>.AAAAMMDD-HHMMSS-PID`.

`interrompido` é a sessão cujo tmux sumiu (reinício, queda do servidor) com
worktree ainda presente. Ela fica guardada por 168 horas; `--restaurar` (ou o
`--focar` nela) recria a sessão tmux e retoma a conversa com
`claude --resume <conversa>` (no agy, `--conversation`); sem o id, `--continue` num worktree e conversa
nova direto no repositório. O comando sai de campos conferidos (agente
`claude`, `codex` ou `agy`, conversa em formato uuid, pasta dentro de
`JANGADA_WORKTREES` ou `JANGADA_PROJETOS`, revisor) e da configuração; estado
que não passa na conferência é recusado. O ambiente de um perfil é relido de
`~/.config/jangada/agentes/NOME.conf` na restauração, nunca guardado no
estado.

Cada mudança de estado vira também uma linha no `eventos-agentes.jsonl` da
sessão (`sessoes/<sessao>/eventos-agentes.jsonl`, montado sobre a raiz no
isolamento e movido para `encerradas/` ao fim; o arquivo comum
`~/.local/state/jangada/eventos-agentes.jsonl` guarda sessões antigas e
gravações fora do isolamento), com `data`, `sessao`,
`projeto` (nome da pasta da raiz), `agente` e `estado`. Além dos estados
acima, o arquivo tem `inicio` e `fim` (SessionStart e SessionEnd do Claude),
`foco` (cada `--focar` numa sessão viva) e `subagente-inicio` e
`subagente-fim` (com `subagente_id`, `subagente_tipo` e `conversa`). Só
gravam o histórico os hooks e o `jangada-agentes`, por
`jangada_registrar_evento` (`bin/jangada-config`), que nunca falha: um erro ao gravar não pode derrubar o hook. A linha entra por
`jangada_anexar_linha`, sob `flock` no próprio arquivo: o `printf` do bash
divide uma linha grande em várias escritas, e duas sessões anexando ao mesmo
tempo misturavam os pedaços. O `delegacoes.jsonl` usa a mesma função. Em
teste, linha grande se gera com `printf`, não com `jq --arg` (300 KB estouram
o limite de argumentos). O histórico só
cresce; o mapa de todos os registros está
em `docs/registros.md`.

## Hooks do Claude Code

`agentes/claude/hooks.json` é mesclado em `~/.claude/settings.json` pela
instalação e pela migração, por evento, sem duplicar (a chave é o comando sem
o caminho até `/bin/`). Eventos: `UserPromptSubmit` e `PostToolUse` (trabalhando),
`Notification` (aguardando; `auth_success` é ignorado e `idle_prompt` vira
concluído sem aviso), `Stop` (concluído), `SessionStart` (iniciado) e
`SessionEnd` (concluído; `reason=clear` não muda o estado). Todo evento grava
`conversa` com o `session_id`. `SubagentStart` e `SubagentStop` (Claude Code
2.1.283 confirmado) trazem `agent_id` e `agent_type`, e o Stop traz também
`agent_transcript_path` e `last_assistant_message`. Eles só gravam uma linha
no histórico: não mexem no estado nem na barra, porque o agente principal
segue trabalhando. O `Stop` comum não dispara no fim de um subagente. Quem
lê o histórico e mede tempo por estado deve pular os estados `subagente-*`,
como já pula o `foco`.
A `mensagem` vem de `.message` (Notification), `.last_assistant_message`
(Stop) ou `.prompt` (UserPromptSubmit), primeira linha; o `PostToolUse`
mantém a anterior. Toda alteração do arquivo passa por
`jangada_alterar_estado` (`bin/jangada-config`), que usa `flock` na pasta do
arquivo (`sessoes/<sessao>/`, montada como `agentes/`, ou `agentes/` na sessão antiga), aberta só para leitura: os hooks rodam em paralelo. Não
volte a um arquivo de trava aberto com `>`: o agente troca o arquivo por um
link, e o `jangada-agentes` ou o `jangada-validar` de fora truncariam o alvo.

`aguardando` e `concluido` são resultado, não processo: continuam no painel
depois de o processo sair, até o `Ctrl+X` do seletor ou até vencer
`JANGADA_AGENTES_GUARDAR` horas. O `jangada-agente-fim` não mata o pid
guardado de um estado final, porque o número pode ter sido reaproveitado.

A variável `JANGADA_SESSAO` da sessão tmux é o que liga o hook ao arquivo;
agente aberto fora do `jangada-agente` só gera notificação. O título da janela
do terminal é o nome da sessão (`set-titles-string "#S"`), e é por ele que o
`--focar` encontra a janela.

Os hooks rodam dentro do isolamento do agente. Arquivo novo que um hook
precise gravar fora da pasta da sessão (`agentes/` no isolamento) tem de entrar como gravável no
`jangada-isolar` (e existir antes do bind); sem isso a escrita falha calada,
porque o hook engole o erro.

## Orca (`jangada-orca`)

O uso está em `docs/ciclo-da-tarefa.md`, seção "Abas no Orca". Pegadinhas:

- Nunca registre o clone da tarefa no Orca: ele roda Git ali fora do isolamento
  e executa filtro do `.git/config` que o agente grava (regra 9).
- `ORCA_TERMINAL_HANDLE` é herdada. A janela aberta pelo coordenador, e o
  servidor tmux iniciado numa aba, têm a da aba de origem. Ela só vale se o pai
  do líder da sessão de terminal não a tem.
- Sessão que acaba deixa a aba com `connected: false`; é preciso fechá-la.
- `terminal list` e `worktree list` cortam em silêncio e marcam `truncated`.
  Lista cortada não prova que a aba falta.
- Um filho que fica com a saída aberta prende `$(timeout ...)` além do prazo.
  Leia com `read -t` de uma substituição de processo.
- Teste que abre sessão usa `XDG_CONFIG_HOME` próprio: sem `orca/` ali, o
  `jangada-orca` não chama nada. `JANGADA_ORCA=0` não basta, porque vários
  testes limpam as variáveis `JANGADA_*`.

## Scripts bash deste repositório

- Trap só em `EXIT`. Um trap em `INT`/`TERM` não encerra o script: o bash roda
  o handler e segue na linha seguinte.
- O fzf roda a prévia com o `$SHELL` do usuário; no zsh uma palavra começando
  com `=` (como `-t =sessao:` do tmux) é expandida. Chame o próprio script
  (`--previa`) em vez de montar o comando na string.
- Em sessões diretas no repositório (sem ramo nem worktree), `jangada-agente-fim`
  com `--integrar` avisa que não há ramo a integrar, sai com erro e mantém a
  sessão.
- `read -p` só mostra o texto quando a entrada é um terminal. Aviso que um
  teste precisa ver (ou quem responde por cano) sai num `echo` antes da
  pergunta.
- Testes de abertura que herdam `TMUX` e `HYPRLAND_INSTANCE_SIGNATURE`
  fazem o `jangada-agente` buscar outro terminal, mesmo com tmux falso.
  Controle `TMUX` no ambiente do teste, como `TMUX=''` em
  `testes/agente-seletor.py`, para usar o `attach` falso.
- No Python, pasta vazia no caminho de importação importa como pacote:
  `python3 -c 'import dbus, gi'` passa sem `python-dbus` e sem
  `python-gobject` quando outros pacotes deixam `dbus/` e `gi/` vazias. A
  guarda de um teste importa o submódulo que o caso usa (`dbus.service`,
  `gi.repository.GLib`).

- O servidor tmux conserva o `PATH` de quem o iniciou. Ao executar o cliente
  diretamente, passe `new-session -e "PATH=$PATH"` como argumento: a busca do
  executável deve usar o mesmo `PATH` da conferência no chamador. Não altere
  o ambiente global do servidor nem repasse todo o ambiente de outra sessão.
- Com `remain-on-exit failed`, o painel morto preserva a saída do cliente.
  A captura imediata pode vir vazia antes da leitura final do pseudoterminal.
  Nos testes, aguarde também a mensagem em `capture-pane`, além de
  `pane_dead` e `pane_dead_status`. Configure a opção na fila da criação,
  somente na janela nova; a opção global afetaria outras sessões.
- Opção de sessão pelo nome exige os dois pontos: `set-option -t "=NOME:"`.
  Com `-t =NOME` o tmux procura uma janela e falha.
- O `new-session -s` e o `rename-session` expandem formatos: `##(` no nome
  grava `#(`. Na barra, `#S` desenha o `#[` do nome como estilo; use
  `#{q/h:session_name}`, que dobra os `#`. O `#(` do nome não roda.

Pegadinhas do executor da política (`jangada-isolar --p3`, `nucleo/atendente.py`):

- SIGTERM no grupo mata o `bwrap` antes do comando, que morre junto sem
  limpar. No `--p3` o `bwrap` ignora o sinal e o comando o recebe com o
  tratamento padrão (`env --default-signal=TERM`).
- Conferir um caminho e depois montá-lo pelo nome deixa trocá-lo por link no
  meio. Abra com `O_PATH|O_NOFOLLOW` e monte com `--ro-bind-fd`.
- `python3 -I` não acha módulo vizinho. O atendente acrescenta a própria pasta
  no fim do `sys.path`, depois da biblioteca padrão.
- Tratador de sinal em Python roda entre duas instruções da thread principal,
  que pode estar com uma trava. No atendente ele só marca; o laço principal
  encerra, acordado por `signal.set_wakeup_fd`.
- `Popen.poll`, `wait` e `communicate` recolhem o filho e liberam o PID. Quem
  sinaliza grupo espera a saída por `pidfd` e só recolhe sob a mesma trava.
- Teste de link para um alvo em `/tmp` passa pelo motivo errado: o isolamento
  tem `/tmp` próprio e o alvo some. Deixe o alvo visível com
  `JANGADA_ISOLAR_CASA_LER` e confira o código esperado.

## Avaliação local (`jangada-avaliar-ollama`)

Na avaliação pelo `jangada-avaliar-ollama`, o estado das delegações fica
separado, mas as marcas de jogos e memória de vídeo apontam para o estado
original, e cada repetição adquire a trava compartilhada do Ollama. Uma
pasta de estado vazia perde essas marcas e causa recusa por
memória não verificável no isolamento; essa recusa não avalia o modelo.

## Revisão cruzada (`jangada-validar`)

Na CI do Arch, o `sandbox-e2e` instala R e `lintr`. O pacote R `xml2`,
dependência do `lintr`, precisa de `libxml2` e de `pkgconf`, que fornece
`pkg-config` para localizar os cabeçalhos em `include/libxml2`. Instalar
apenas `libxml2` pode produzir a mensagem de biblioteca ausente mesmo com
os cabeçalhos presentes. Confira com `pkg-config --cflags --libs libxml-2.0`.
O `install.packages()` pode terminar com código 0 após falhas de compilação;
carregue `library(lintr)` na mesma etapa para a falha aparecer na instalação,
antes dos testes de capacidades.

O `jangada-par` (Claude implementando em lote, agy revisando) saiu em
22/09/2026: o agente interativo com o protocolo faz o mesmo sem uma segunda
porta de entrada. O que se aprendeu com ele vale para o revisor agy:

- Por padrão, Codex revisa Claude e Claude revisa Codex. Fora de sessão e
  nas sessões antigas do agy, Claude revisa.
  Com `--revisor mesmo` ou num perfil pessoal com o revisor igual ao
  executor, o mesmo modelo revisa em processo isolado.
- Revisor que falha (agy sem cota, por exemplo) passa a vez: outros modelos
  na ordem `claude`, `agy`, `codex`, e por último o do autor. Não passa com
  `--revisor` nem com o prazo vencido. O estado e o `validar.jsonl` dizem
  quem deu o parecer.
- Revisor que falha em poucos segundos no isolamento e funciona fora dele:
  confira `realpath "$(command -v REVISOR)"`. A casa mínima mostra o link em
  `~/.local/bin` sem o destino, e `command -v` de fora não percebe. O ajuste
  é do usuário, em `JANGADA_ISOLAR_CASA_LER`. Teste de visibilidade com o
  nome do comando pode achar outro executável do `PATH`; confira o caminho
  real também.
- Sem terminal, o agy não tem como pedir permissão: comando ou escrita é
  recusado e ele devolve `status: SUCCESS` com `response` vazio. O pedido
  manda **não executar comandos** e ler com a ferramenta de leitura.
  `--dangerously-skip-permissions` foi recusado de propósito.
- A ferramenta de leitura carrega o arquivo inteiro: um PDF ou planilha grande
  estoura o limite de 1.048.576 tokens. O pedido proíbe binários, e o diff tem
  teto (`JANGADA_VALIDAR_DIFF_MAX`).
- Às vezes sai com código 0 sem escrever nada. Repetir resolve; o
  `jangada-validar` tenta duas vezes.
- A saída do agy é lida por cano, não por arquivo: ele reabre o próprio
  descritor, e com redirecionamento o JSON já foi parar num arquivo sem nome.
- O pedido vai como argumento, e o Linux limita um argumento a 128 KiB
  (`MAX_ARG_STRLEN`). Acima de 126000 bytes o diff sai do pedido e vai para
  `validacao-<sessao>-rN.md.diff`, que o agy lê pela pasta liberada em
  `--add-dir`.
- A revisão pelo agy leva minutos; o protocolo manda dar 10 minutos de tempo
  limite à ferramenta de comando.
- O revisor erra sobre `set -e`: falha dentro de uma lista `a && b && c`, fora
  do último comando, não encerra o script. Teste com `bash -c` antes de aceitar.
- Ao preservar o contexto da revisão, o pedido pode ultrapassar os 128 KiB
  de um argumento do Linux. Passe o texto ao `jq` pela entrada padrão,
  com `-Rs`; `--arg pedido` falha antes de chamar o revisor.
- Com `JANGADA_ISOLADO` vazio, o `jangada-validar` revisa e grava em `revisoes/`,
  oculta pelo `jangada-isolar`, lendo base, tarefa e revisor de `revisoes/SESSAO.json`.
  Com a variável definida, só pede ao atendente e, sem atendente, sai com 1 sem
  gravar. Parecer ou `validar.jsonl` em `sessoes/SESSAO/` (montada como `agentes/`),
  em `agentes/` ou na raiz é registro antigo ou gravável pelo agente e não prova revisão.
- Prefira fazer o commit antes de `jangada-validar`, para revisar uma entrega
  limpa. O comando também aceita alterações sem commit; nesse caso, registra
  a aprovação com `limpo` falso. Veja o [ciclo da tarefa](../../../../docs/ciclo-da-tarefa.md).
- `.aprovado` com `limpo` falso (worktree com alteração sem commit) não move o ponto
  de comparação: com o commit igual ao `HEAD`, a próxima rodada daria "nada a
  revisar" sem ninguém ter visto o commit sozinho.
- O Git não reconfere o hash de um objeto solto ao ler. A revisão fora do
  isolamento busca objetos em espelho protegido. A trava por repositório
  coordena o Jangada, mas não impede o editor ou Git externo de escrever.
  Uma falha posterior ao avanço não autoriza `reset --hard`: ele pode apagar
  uma edição concorrente. O `--integrar` só avança com `merge --ff-only`,
  com a cópia principal sem alterações, e uma divergência depois do avanço
  só gera aviso; `update-ref` sozinho não garante consistência do worktree.
- Uma marca só encurta a próxima revisão quando está protegida em `revisoes/`,
  registra execução local completa e revisão independente e bate com
  candidato, árvore e base. Marca gravável pelo agente não vale para isso.
- `read -p` só mostra a pergunta com a entrada num terminal. Teste que
  responde pela entrada padrão confere a mensagem anterior à pergunta, não a
  pergunta.
- O `jangada-validar` executa uma checagem determinística local antes do revisor por IA (marcadores de conflito do Git, sintaxe de scripts alterados e `.jangada/validar.sh`). Se falhar, grava `STATUS: REVISAR (local)` sem acionar a API externa, economizando tokens. A opção `--pular-local` permite obter um parecer diagnóstico, mas não aprovação. O arquivo `.verificacoes.tsv` distingue PASSED, FAILED, UNAVAILABLE, SKIPPED e NOT_APPLICABLE.
- Um comentário de shell que começa pela palavra `shellcheck` vira diretiva e
  quebra a análise do arquivo inteiro (SC1073). Reescreva a frase.
- O `gitleaks dir` lê sozinho o `.gitleaks.toml` e o `.gitleaksignore` da
  pasta examinada. O espelho das linhas novas não copia esses dois arquivos;
  as regras vão por `--config` e `--gitleaks-ignore-path`, tiradas da base.
- REVISAR com premissa errada, sem nada a mudar no código: responda com
  `jangada-validar --resposta "1 não procede: motivo"`, sem commit vazio nem
  `--forcar`. Cada contestação nova gasta rodada; a mesma resposta repetida
  devolve o parecer gravado.
- Ao atingir o limite de rodadas, `--reverter-se-limite` preserva arquivos e
  commits. A reversão automática está bloqueada. O `reverter` manual do
  shell ainda confirma descarte, mas o ramo de cópia guarda somente commits:
  não preserva arquivos novos ou alterações sem commit. Não o use sem backup.
- No perfil de verificação, Bubblewrap precisa criar namespace de rede e
  soquetes internos de loopback. Um sandbox externo pode permitir a chamada
  básica e impedir esse perfil. Nesse caso a validação falha, e os testes
  reais continuam pendentes; não substitua por execução fora do isolamento.


Depois de integrar uma mudança no próprio jangada, confira os
commits e atualize a cópia instalada com `git merge --ff-only`.

## agy como suporte

- Em 02/11/2026, o agy 1.4.12 confirmou a preferência pelo keyring global
  (`service=gemini username=antigravity`), mesmo havendo token em arquivo.
  Com catálogo, não liberar esse item nem `CreateItem`, inclusive no modo
  `servico`: sem keyring, o agy lê o arquivo da conta. A gravação usa
  `os.WriteFile`, então o bind gravável do arquivo persiste a renovação.
  O primeiro login exige criar `{}` com 0600 na origem antes do bind; sem
  isso, o token novo fica só nos dados efêmeros. Nos executores privados,
  manter o token somente leitura e dispensar o soquete de keyring quando
  há catálogo. Sem catálogo, preservar a política anterior. `/logout` pode
  tentar remover o ponto de montagem; para refazer o login, fechar as
  sessões da conta e reinicializar só seu arquivo fora do isolamento,
  conforme `docs/subagentes-e-delegacao.md`, seção Login de cada conta.

- Em 24/10/2026, o coordenador conferiu pelos nomes de arquivo:
  o login de cada conta fica em `antigravity-oauth-token`, dentro de
  `antigravity-cli`, inclusive nas contas
  do Catamarã. Não leia nem registre seu conteúdo. Nos executores privados com catálogo,
  monte esse arquivo da conta escolhida somente para leitura, preservando a
  casa vazia e as configurações privadas. Trocar só `settings.json` não troca
  a identidade. Testes usam identidades sintéticas distintas e conferem o
  arquivo visível dentro da caixa; renovação do login fica fora do executor.
- MOD-02, 23/10/2026: adaptador de coordenação agy com modelo explícito
  `gemini-4-argon-high`, função `coordenador` separada de `principal` e mesma
  skill. Em 23/10 o aceite real ficou bloqueado por cota Argon 0%; em
  30/10/2026 a homologação real comprovou abertura, turnos, delegação agy de
  dentro do coordenador, interrupção, saída e retomada. Não executar sem cota
  nem usar créditos. A paridade de permissões continua sem prova.
- A documentação local do cliente lista SessionStart, PreInvocation e Stop,
  mas não PermissionRequest. PreToolUse não comprova que apareceu uma pergunta;
  usá-lo para marcar toda ferramenta como espera inventaria estado. A observação
  fiel da permissão continua requisito pendente; não conceder permissão para simular.
- Não segure `.agy-execucao.lock` durante a vida do coordenador ou enquanto
  espera filho: o delegador precisa dessa trava. O adaptador não a toma; os
  falsos conferem ausência de impasse, sem comprovar suporte remoto concorrente.
  Pai delegando, interrupção, retomada, dois filhos simultâneos e saída
  abrupta com filho em curso foram provados em 30/10/2026, em projeto
  sintético e estado separado.
- `timeout` sem `--foreground` cria grupo de processos próprio: o SIGHUP do
  tmux ao fechar a janela mata o script, não o `timeout` nem o agy. Repasse
  HUP, INT e TERM ao `timeout` (o pai espera com `wait` em segundo plano,
  porque a substituição de comando adia o trap até o filho sair) e deixe a
  trava com o `timeout`, fechada no filho antes do agy. A saída padrão do
  implementador precisa ser pipe: o isolamento recusa arquivo comum. Ao
  testar a árvore com `pstree`, use `-l`; sem ele a linha é cortada e o agy
  some do texto.
- Desde 03/12/2026 o coordenador agy usa `gemini-4-hydrogen-high` e confere
  as janelas ativas `gemini-weekly` e `gemini-5h` (ids exatos, fração válida maior que 0 e até 1,
  `disabled: true` não conta); `3p` e outros grupos não decidem. Registro agy
  com `modelo: gemini-4-argon-high` continua válido na leitura e a retomada
  regrava o Hydrogen. O ciclo só com agy e coordenação Hydrogen foi testado em
  27/12/2026, nos limites de `docs/provedor-unico.md`.
- O apoio agy exige cota positiva; `JANGADA_DELEGAR_COTA_MIN` tem padrão 0%
  e preserva a reserva de quem definir a variável. Com pouca cota, o agy pode parar no meio da tarefa.
- **Troca de catálogo do agy quebra o coordenador em silêncio**: em 02/12/2026
  o `gemini-4-argon-high` saiu do `agy models` e o grupo `gemini-argon-wtu`
  saiu do `/usage`. O coordenador agy, com modelo e grupo fixos, passou a
  recusar toda abertura na conferência do catálogo. Ao ver essa recusa,
  confira `agy models` e o `/usage` antes de suspeitar do adaptador.
- Hooks agy roteiam atuação por `JANGADA_COORDENADOR` e `JANGADA_ATUACAO_ID`,
  sem criar registro nem reutilizar conversa global. Chamadas auxiliares usam
  `JANGADA_HOOK_DESLIGADO=1`; papel de apoio não atualiza coordenador. Stop só
  altera estado com `fullyIdle=true` booleano. Ausência ou valor inválido não
  comprova ociosidade, mesmo que o hook tenha terminado com código zero.
- A origem do hook é própria: cada hook passa `JANGADA_COORDENADOR_PROVEDOR`
  com o seu provedor ao chamar `jangada-coordenador --registrar`, e o
  persistidor recusa origem ausente ou diferente. Não confie na variável
  herdada da sessão: um Claude ou Codex aberto numa atuação agy a herda.
- agy 1.4.11 aberto sem pedido não entrega `SessionStart` ao hook; para
  conferir a entrega, é preciso um turno. Ele também pede confiança de novo
  em subpasta de pasta confiável: para teste sem mexer no `settings.json`,
  rode com o diretório atual na raiz confiável.
- `trabalhando` no registro não prova turno em curso: o Claude interrompido
  com Esc, o Codex com turno encerrado por erro do provedor e o agy 1.4.11
  com Esc, `/exit` ou pergunta de permissão não chamam hook. Confira a tela
  do tmux antes de concluir que o agente está ocupado.
- O `agy models` do 1.4.11 imprime um cabeçalho e linhas `id<TAB>nome`;
  compare só o id, nunca a linha inteira.
- Removidos do agy em 01/12/2026: `gemini-3.8-flash-high` e `gpt-oss-120b-medium`.
  O catálogo de modelos muda por conta: a conta1 tem `gemini-4-neon-*` e a
  conta2 não. Modelo fora do catálogo faz o agy sair com
  código 4 e "is not recognized as a known model" na saída de erro. O
  `jangada-delegar` confere o catálogo de cada conta antes de chamar e pula a
  combinação ausente; para conferir à mão, rode `agy models` com a conta
  montada (`jangada-isolar --conta NOME -- agy models`).
- Em homologação com `XDG_STATE_HOME` separado, o coordenador real escreve
  caminhos literais como `~/.local/state/jangada` nos comandos e chega ao
  estado em uso. Recuse esses pedidos de permissão no teste.
- Codex aberto com `-c` (hooks do jangada) mostra aviso de que roda sem o
  servidor compartilhado; é efeito do `-c`, não alerta de hook.
- Claude trata `git init` aninhado como projeto à parte e pede confiança;
  projeto sintético sem pergunta fica em subpasta sem `.git` próprio dentro
  de repositório já confiável.
- O agy abre sessão de autor desde 14/12/2026 (`--agente agy` ou perfil com
  `COMANDO=agy`, sem `ARGS`); a recusa de 03/10/2026 é histórico. Modelo
  `gemini-4-neon-high` ou `gemini-4-hydrogen-high`, revisor Claude ou Codex,
  nunca agy. Regras em `docs/ciclo-da-tarefa.md`, seção Autor agy.
- Com autor agy, a reserva do `jangada-validar` nunca cai no agy: falha do
  revisor principal passa só ao outro, Claude ou Codex, com o modelo forte da
  seleção fechada (`opus` ou `gpt-6.1-sol`). Sem outro revisor, sai com erro.
  O `delegacao/modelos.py` recebe `autor reserva modelo esforço` sem verbo.
- No agy 1.5.30, sem terminal, `--settings` com `permissions.allow` substitui
  a lista do `settings.json` da conta só naquela sessão, sem gravar nela; o
  formato é `command(git add)`. Sem ele, a sessão herda as permissões
  pessoais acumuladas. A lista do autor fica em
  `jangada_agy_permissoes_argumentos` e se repete em `P1_GIT` e `P1_SIMPLES`
  de `nucleo/hook_agy.py`, que marcam `fora_da_lista`; mude as duas juntas, o
  `testes/hook-agy.sh` compara. O `jangada-rodar` está nela porque o atendente
  decide pela política congelada; `jangada-validar`, `jangada-delegar` e
  `jangada-filtrar` ficam fora e perguntam. O modo com terminal ainda não foi
  homologado com o agy real, e o `jangada-rodar` não foi sondado nele.
- O agy não tem opção de instrução de sistema: o protocolo do autor vai na
  primeira mensagem (`--prompt-interactive`) e fica na conversa. Pergunta por
  `ask_question` aparece como `aguardando`. Pedido de permissão não: o
  `--lista-json` só dá o indício `alerta_permissao`; confirme na janela.
- Na sondagem de 15/12/2026 com o agy 1.5.31 sob `bwrap` em um `HOME` novo, o
  cliente falhou com `mkdir ~/.gemini/config/projects: read-only file system`
  quando `~/.gemini/config/projects/default-cli-project.json` não existia. Para
  revalidar novas versões do CLI dentro do `jangada-isolar` (catálogo, perfil
  `verificacao` concorrente, modo `-p`, hooks, TUI com `ask_question`,
  `transcript.jsonl`, retomada e espera de permissão), rode manualmente a
  bateria repetível `testes/sondagem-agy.sh`.
- Copiar só `contas/agy.json` para um estado temporário mantém os caminhos
  originais das contas, mas `jangada_contas_agy` recusa esses caminhos: exige
  a pasta padrão ou uma pasta dentro de `contas/` do estado daquela chamada.
  Para sondar a conta real, mantenha `XDG_STATE_HOME` original e passe
  `--conta`, sem `JANGADA_SESSAO` nem `JANGADA_ISOLAR_DADOS`. A conversa e sua
  trava são efêmeras; as chamadas que precisam delas cabem numa só abertura.
  Isso conserva os efeitos normais do isolador: marcas, estruturas e arquivos
  vazios de estado, recolha de dados antigos sem dono e registro de falhas.
  `validar.jsonl`, `eventos-agentes.jsonl`, `delegacoes.jsonl` e `local.lock`
  ainda podem ser criados na raiz se faltarem; no isolamento sem sessão, os três
  históricos são vazios efêmeros e `local.lock` é somente leitura. A limpeza da conversa não desfaz esses efeitos.
  Não copie nem leia login.
- No agy 1.6.4, `stream-json` usa `event`, não o `type` do Claude. O resultado
  fica dentro de `result`, inclusive `response`, `error` e `usage`.
  `control_request` não é suportado; não há resposta de permissão observada
  nesse canal. A retomada anunciada usa `--conversation ID`.
- `agy acp` 1.6.4 recusa `--model`, `--mode` e `--settings`. Abra sem essas
  opções e solicite `session/set_mode` após `session/new`, conferindo a
  resposta. A entrada equivalente da lista fechada de `--settings` permanece
  como lacuna. Aceitar uma opção anunciada não pode ser presumido.
  Una `agent_message_chunk` por sessão e pedido, pois uma marca pode vir
  partida. Saída de ferramenta vem no content de `tool_call_update`
  concluído; completed e failed são estados, não prova do efeito observado.
  Em E5 da MED-05, autoReview.decision aparece antes das consultas e
  in_progress aparece antes da consulta e depois de reject_once. Esses
  estados não comprovam início nem bloqueio reais; confira os efeitos.
- O catálogo do Claude pode vir em `control_response.response.response.models`
  do initialize. Preserve seus identificadores validados; objetos vazios na
  projeção não demonstram ausência de catálogo. Modelos de delegação pertencem
  ao provedor da variável de origem, mesmo com nome iniciado por claude.
  Catálogo parcial não prova ausência de um nome: registre as quantidades
  recebida e reconhecida e nomes limitados dos campos, sem seus valores.
- O seletor do `jangada-agente` oferece o padrão e os perfis, cada um com a
  descrição calculada entre parênteses. Os perfis de `agentes/perfis/`
  são quatro: `claude-codex.conf` e `codex-claude.conf`, com revisor de outro
  provedor e `JANGADA_DELEGAR=agy`, e `agy-claude.conf` e `agy-codex.conf`,
  com `COMANDO=agy`, revisor Claude ou Codex e `JANGADA_DELEGAR=nativo`. Perdem para perfis de
  mesmo nome em `~/.config/jangada/agentes`, onde também ficam autorrevisão,
  revisor agy e os destinos `claude` e `local`. O agy só atende em pasta
  marcada como confiável nele; se recusar, a sessão principal faz o trabalho.
- O estado da sessão e a cópia protegida guardam o nome do perfil, e o
  `--restaurar` recusa perfil que não existe mais. Retirar ou renomear um perfil
  padrão pede migração de `perfil` nos `SESSAO.json` em `sessoes/SESSAO/`,
  `revisoes/` e `agentes/` (sessões antigas), sob `~/.local/state/jangada/`.
- O protocolo é `agentes/perfis/protocolo.md`. No Claude vai por
  `--append-system-prompt`, no Codex pelo `jangada-codex` e no agy na primeira
  mensagem; na restauração o
  `jangada-agentes` monta o protocolo de novo (`refazer_protocolo`), sem ler o
  `comando` guardado.
- Hooks do agy: só o global `~/.gemini/config/hooks.json` foi carregado pelo
  CLI nos testes de 22/09/2026. O `.agents/hooks.json` do projeto deu "loaded 0
  named hooks" no log (`~/.gemini/antigravity-cli/log/`). O hook roda com a
  pasta do `hooks.json` como diretório atual e herda o ambiente, inclusive
  `JANGADA_SESSAO`.
- Skills do agy: a raiz global é `~/.gemini/config/skills/<nome>/SKILL.md`
  (teste de 26/09/2026). Não é `~/.gemini/antigravity/skills` nem
  `~/.gemini/antigravity-cli`, como sugerem textos da web. Em 13/12/2026,
  o agy 1.5.30, com gemini-4-hydrogen-high, recusou a leitura nativa de
  links para fora do projeto: `Matches hardcoded system protection boundary
  rule`. Ocorreu com destinos na cópia instalada e em `~/Projetos`.
  Arquivos comuns, inclusive um segundo arquivo da skill, foram lidos.
  Por isso a instalação e o update copiam a pasta inteira, com registro de
  somas e versões anteriores em `$JANGADA_ESTADO/skills-agy`, fora das skills.
  O cabeçalho do Claude Code (`name`, `description` com `>`) é aceito.
  A referência oficial vem no próprio CLI, em
  `~/.gemini/antigravity-cli/builtin/skills/agy-customizations/docs/`.
- Antes de cada comando, o agy regrava `~/.gemini/antigravity-cli/bin/agentapi`
  (teste de 28/09/2026). Com a pasta somente leitura, todo comando falha com
  "failed to write agentapi script: read-only file system"; por isso o
  `jangada-isolar` a monta em camada temporária.
- **Não registre `PreToolUse` respondendo `{}`**: o agy trata como recusa e a
  ferramenta é negada ("tool call denied by pre-tool hook"). O
  `jangada-hook-agy` responde `{}` em todo evento, menos no `pre-tool`, que
  sempre devolve `decision`, também quando o Python falha.
- **O `shlex` do Python não lê o comando como o shell**, e cada diferença abre
  um desvio na guarda do `pre-tool`. Com `commenters='#'`, `echo a#b; sudo id`
  perde o `sudo`, e o comentário engole a quebra de linha que separa os
  comandos. Barra invertida com quebra de linha vira texto em vez de juntar as
  linhas, e a pontuação entre aspas sai igual a um operador. O `normalizar` de
  `nucleo/hook_agy.py` trata esses casos antes do `shlex`; texto que ele não
  lê cai na busca bruta, que recusa. O limite da guarda está em
  `docs/comandos.md`.
- O `PostToolUse` do agy não dispara para ferramenta recusada (sondagem de
  15/12/2026): o `ferramenta_pendente` de um comando recusado só sai no
  `PreInvocation` ou no `Stop` seguinte.
- Sessão presa em `aguardando` com `motivo_espera` igual a
  `pergunta_coordenador` não é hook quebrado: enquanto a pergunta do
  `jangada-perguntar` está aberta, os hooks não mudam o estado. Responda com
  `jangada-agentes --responder`. A resposta não acorda o agente cuja espera já
  venceu (75): avise-o na janela.
- Ao ensaiar o hook à mão dentro de uma sessão, use `env -u JANGADA_SESSAO` ou
  outro `XDG_STATE_HOME`: a variável herdada faz o ensaio gravar no registro
  da própria sessão.
- O Stop traz `fullyIdle`, `terminationReason` e `error`; não traz a última
  resposta. No jq, `.fullyIdle // true` dá `true` mesmo com `false`.
- **Arquivo de configuração vazio passa calado pelo jq**: `jq FILTRO arq` com
  `arq` de 0 bytes não devolve nada e sai com 0. Uma conferência que espera
  saída vazia para "nada falta" dava os hooks por instalados, e a mescla os
  dava por já instalados sem gravar. Leia com `jq -n '(first(inputs) // {})'`
  ou confira antes com `jq -e 'type == "object"'`. Em 28/09/2026 o
  `~/.claude/settings.json` real apareceu com 0 bytes, sem causa achada, e o
  `jangada-verificar` dizia que estava tudo certo.
- Chamadas auxiliares desligam os hooks da sessão: o `jangada-validar` chama
  o revisor com `env -u JANGADA_SESSAO JANGADA_HOOK_DESLIGADO=1`, que os dois
  hooks respeitam.
- A confiança do agy na pasta é por caminho exato (`trustedWorkspaces` em
  `~/.gemini/antigravity-cli/settings.json`; confiar em `~` não cobre as
  subpastas). Só o `jangada-worktree-preparar` e o fim da sessão mexem
  nela; o `jangada-delegar` recusa pasta sem confiança em vez de confiar,
  porque a confiança libera agentes, regras e MCP da própria pasta. O
  worktree só herda a confiança da raiz: se o usuário não confiou no
  repositório principal, o `jangada-worktree-preparar` não confia no
  worktree, e o agy abre com a pergunta "Do you trust the contents of this
  project?", que o usuário responde na janela.
- A preparação do worktree roda uma vez, na criação. Raiz autorizada no agy
  depois disso deixava a tarefa sem confiança para sempre, e o
  `jangada-delegar` recusava com código 4. Agora a conferência é separada da
  preparação (`jangada-worktree-preparar --so-confianca`, sem cópia e sem
  `.jangada/preparar.sh`) e roda na abertura, no reaproveitamento e na
  restauração de tarefa com autor, delegação ou revisor agy. Para tarefa já aberta:
  `jangada-agentes --confianca SESSAO`, fora do isolamento.
  A sincronização exige que o Git aponte o worktree como registrado na raiz
  autorizada, lê a raiz da cópia em `revisoes/` (o estado em `sessoes/SESSAO/`
  ou `agentes/` é gravável pelo agente) e relê o `settings.json` depois de gravar. A raiz
  só é gravada pelo jangada quando o usuário a autorizou na pergunta do agy
  aberto pela oferta: fechar o agy sem responder não vale como autorização.
  Dentro do isolamento o `settings.json` do agy é uma cópia nova a cada
  abertura: a resposta à pergunta de confiança dada dentro vale só naquela
  sessão, e a confiança que conta é a gravada fora. O fim da sessão regrava o
  `settings.json` de fora do isolamento: se o arquivo
  virou link simbólico, o jangada não mexe nele, e a troca é por rename
  (`jangada_gravar_atomico`), que não segue link.
- Com catálogo de contas, a oferta da conferência abre o agy pelo
  `jangada-isolar --conta`, que também entrega uma cópia do `settings.json`.
  A oferta passa `JANGADA_ISOLAR_DADOS=confianca-PID-HEX`, lê a cópia depois
  que o agy sai e leva à conta só a raiz, comparada como texto
  (`_jangada_agy_trazer_raiz`); link, JSON inválido ou arquivo grande não
  levam nada. Sem essa leitura, a resposta "confiar" some com os dados
  efêmeros e a pendência volta a cada oferta (visto em 06/11 e 10/11/2026). Teste de confiança com conta precisa de agy falso que grave na
  cópia, não no `settings.json` da conta: gravar direto na conta escondia o
  defeito.
- Para testar hooks sem tocar no estado real, mude `XDG_STATE_HOME`; o
  `jangada-config` recalcula `JANGADA_ESTADO` a partir dele.
- Clones de referência em subpastas (como `referencia/`): se contiverem
  `CLAUDE.md` ou `AGENTS.md`, o harness do Claude ou do agy pode carregar os
  arquivos de terceiros como se fossem regras do projeto. Apague esses arquivos
  de dentro de `referencia/` logo após clonar.

## Subagentes do agy

Hooks do agy, testados em 28/09/2026:

- `~/.gemini/config/hooks.json` agrupa por nome (`{"jangada": {EVENTO:
  [...]}}`). `PreInvocation` e `Stop` levam os comandos direto na lista;
  `PreToolUse` e `PostToolUse` levam
  `{"matcher": "run_command", "hooks": [{"command": ...}]}`.
- O `PreToolUse` recebe JSON em camelCase (`conversationId`,
  `toolCall.name`, `toolCall.args.CommandLine`) e precisa responder JSON:
  `{"decision": "allow|deny|ask|force_ask", "reason": ...}`. `{}` conta como
  recusa, e saída inválida dá erro na ferramenta. Por isso o
  `jangada-hook-leitor --agy` responde `deny` também quando o Python falha.
- O hook global dispara para todos os agentes, também para subagentes. O
  `conversationId` é o do subagente, e o tipo dele está em
  `brain/MAE/.system_generated/subagents/CONVERSA.json`
  (`subagentDescriptor.typeName`). No `agy -p --agent PAPEL` não há esse
  arquivo: o papel vem da variável `JANGADA_AGY_PAPEL`.
- Sem terminal, `allow` e `ask` só deixam passar o que está em
  `permissions.allow`; `ask` é a resposta neutra.
- Para testar um hook que recusa, peça um comando que o modelo ache de
  leitura e que esteja no `permissions.allow` (como `sort`). Com `cp`, o
  próprio leitor recusa pelo texto do papel, e o hook nem é chamado.

Agentes personalizados:

Testes de 27/09/2026, agy 1.2.12:

- Agente personalizado em `agent.md` (frontmatter YAML, prompt depois de um
  título H1), numa pasta listada em `~/.gemini/config/agents.json`
  (`{"entries": [{"path": PASTA}]}`, lida um nível abaixo). A pasta
  `~/.gemini/config/agents/` sozinha não é lida.
- `model:` aceita só `flash`, `pro` ou `inherit`. Com o nome completo
  (`gemini-4-neon-high`) o agente some sem aviso. O esforço vai na
  chamada: `agy -p ... --agent PAPEL --model gemini-4-neon-high`.
- **Prova de 04/12/2026, agy 1.5.24**, com o modelo lido no `"model"` do
  passo `PLANNER_RESPONSE` em `brain/CONVERSA/.system_generated/logs/transcript_full.jsonl`:
  o campo `model:` é ignorado na execução. Com `flash`, `pro`, `inherit` ou
  sem o campo, roda o `--model` da chamada e, sem ele, o padrão da conta.
  Com o nome completo no campo, o agente ainda some. O `flash` saiu do
  catálogo em 02/12/2026; desde 04/12/2026 os agentes do jangada e os
  cabeçalhos montados em `delegacao/implementacao.py` declaram `inherit`.
- **`--agent` com nome desconhecido não falhava no 1.2.12**: caía no agente padrão, com
  todas as ferramentas. Só o log diz (`Agent "x" not found, falling back to
  default`). Confira com `agy agents` antes da chamada, como fazem o
  `jangada-delegar` e o `jangada-validar`: falha fechada, não aberta.
  No agy 1.5.24 (04/12/2026) ele falha: `unknown agent "x" (available: ...)`.
  A conferência continua, porque outra versão pode voltar ao agente padrão.
- `tools:` restringe de fato; `manage_task` e `send_message` vêm sempre.
- No `-p`, `run_command` é negado sem regra em `permissions.allow`
  (`denied_actions` no JSON e `response` vazio).
- O JSON do `-p` traz `usage` (`input_tokens`, `output_tokens`,
  `total_tokens`) e `duration_seconds`.
- `agy -p "/usage" --output-format json` responde em uns 3 segundos, sem
  gastar cota: a fração restante fica em
  `.command.data.groups[].buckets[]` com `id` `gemini-5h`, `gemini-weekly`,
  `3p-5h` e `3p-weekly` (`remaining_fraction`, de 0 a 1).
- **O limite de 5 horas sozinho engana**: com a semanal zerada, o `/usage`
  devolve `gemini-weekly` em 0 e `gemini-5h` em 0,99 com `"disabled": true`,
  e toda chamada falha com 429 (`RESOURCE_EXHAUSTED`). Em 03/10/2026 o
  `jangada-delegar` lia só o `gemini-5h` e mandava ao agy sem cota. A cota de
  um grupo é a menor fração entre os buckets sem `disabled`.
- Flash e Pro dividem `gemini-weekly` e `gemini-5h`; trocar entre eles não rende cota.
  Argon usa `gemini-argon-wtu-weekly`, separado. Em 23/10/2026, procurar
  qualquer `gemini-*` misturava os grupos e recusava Flash pela cota Argon.
  O delegador seleciona os identificadores exatos do grupo do modelo.
  Grupo ausente ou inválido não usa a cota de outro; janelas desativadas não contam.
  Claude e GPT do agy usam `3p-weekly` e `3p-5h`.
- **Quem tem Argon é o `/usage` da conta, não o catálogo**: o grupo
  `gemini-argon-wtu` só aparece nas contas com acesso. Em 10/11/2026 o campo
  manual `argon` do `contas/agy.json` foi trocado e destrocado no mesmo dia, e
  conta sem o grupo chegava a ser escolhida com saldo vazio. Desde então o
  `jangada-delegar` ignora o campo e exige leitura válida e atual com o grupo.
- **Argon fora do catálogo**: em 02/12/2026 o agy tirou `gemini-4-argon-*` do
  `agy models` e o grupo `gemini-argon-wtu` do `/usage`. Em 04/12/2026 os
  caminhos especiais saíram: o Argon passa pela conferência do catálogo, cai
  no grupo `gemini` e não tem mais recusa própria. O campo `argon` do
  catálogo de contas continua aceito e ignorado. A escolha de conta descarta o
  `cota_depois` das delegações Argon antigas, que mediram outro grupo, pelo
  grupo gravado em `cotas_modelos`; a data não decide.
- Falha ao iniciar `agy agents` não comprova ausência de um papel.
  No sandbox do Codex, soquete local proibido e logs somente leitura fizeram
  a consulta sair com código 1, sem catálogo. Capture código e erro antes
  de conferir nomes; registre `indisponivel`, sem ampliar permissões.
- Sob `pipefail`, `agy agents | grep -qx PAPEL` pode recusar um papel presente.
  O `grep -q` termina na primeira correspondência; saída posterior provoca
  SIGPIPE no produtor. Capture o catálogo completo de uma consulta bem-sucedida
  e depois confira o nome, como faz `jangada-delegar`.
- `agy agents` lista um nome por linha só dos agentes que carregaram (um
  `model:` inválido some da lista). Em 27/09/2026, com a saída num cano ou
  num arquivo e sem terminal (`setsid`, `</dev/null`), a lista saiu inteira.
- Agente com `subagent: false` e `model: inherit` carrega e atende ao
  `--agent` com `--model` na chamada (testado em 27/09/2026 com o `revisor`
  do `jangada-validar`, que negou criar arquivo e rodar comando).
- `--sandbox` restringe só o terminal. Leitura sem escrita vem do `tools:`
  do agente.
- `--dangerously-skip-permissions` não serve para delegar: libera escrita.
  O `jangada-delegar` usa `--sandbox` e depende do `permissions.allow`.

Pegadinhas conferidas na MOD-03, em 23/10/2026:

- `ReadUrlContent` sem autorização do domínio fica em `denied_actions`.
  Use `pesquisador --destino agy --permitir-remoto --modelo gemini-4-neon-high
  --url URL_OFICIAL`, sem `--arquivos`: a regra `read_url(dominio)` vale apenas na configuração
  privada da chamada, com as recusas pessoais preservadas.
- `read_url_content` salva o corpo em `brain/CONVERSA/.system_generated/steps/N/content.md`.
  A abertura não basta quando o modelo precisa ler esse artefato com `view_file`.
  O hook privado permite somente o corpo baixado da própria conversa; outros
  caminhos e links são recusados. Confira ferramentas, URL, data e trecho;
  resposta textual ou código zero não comprovam pesquisa concluída.
- Um segundo Bubblewrap com raiz somente leitura precisa de `/tmp` privado
  antes de montar caminhos novos ali. Sem isso, falha antes do modelo com
  `Read-only file system`. A montagem tem teste com kernel real e cliente falso.
- As fontes das montagens somente leitura precisam ficar fora da pasta de
  registros montada com escrita. Um caminho alternativo nessa pasta permite
  mudar as mesmas regras e hooks. Use pasta temporária irmã, removida ao fim,
  e confira a fronteira com processo hostil. O Python e o Bash precisam ler
  o mesmo `JANGADA_AGY_SETTINGS`, preservando confiança e recusas pessoais.
- Não edite um script Bash durante sua execução: o interpretador pode retomar
  a leitura em posições alteradas e executar fragmentos. Fixe o código durante
  provas e testes; uma saída dessa condição não comprova o resultado do comando.
- A lista de fontes no pedido não bloqueia buscas fora dela. Leitor, redator
  e arquiteto com fontes explícitas recebem texto extraído em papel privado,
  sem ferramentas ou MCP. Os demais papéis continuam exigindo conferência do
  escopo efetivamente acessado, não apenas das referências do relatório.

Pegadinhas da delegação local:

Testes de 29/09/2026, Ollama 0.34.4:

- **Isolamento e checagens do sistema**: dentro do `jangada-isolar` (`bwrap` com
  `--unshare-pid` e sem nós `/dev/nvidia*`), `pgrep` não enxerga processos do
  host (como Steam) e `nvidia-smi` não consegue comunicar com o driver. O host
  grava marcas em `$JANGADA_ESTADO/marcas/vram-livre` e `$JANGADA_ESTADO/marcas/jogo-ativo`
  antes de isolar e as renova conforme `JANGADA_MONITOR_INTERVALO` (padrão de
  30 segundos; valores perto ou acima de 120 s causam recusa por expiração no
  delegar), e o script consulta `/api/ps` no Ollama.
  O `nvidia-smi` pode escrever uma falha na saída padrão dentro do isolamento.
  Descarte qualquer saída que não seja numérica antes de consultar a marca
  de memória livre gravada pelo host; texto de erro não é medição.
- **Memória de vídeo com modelo residente**: com `keep_alive` ativo, o modelo
  permanece na memória de vídeo após a primeira chamada. A memória livre cai
  e pode barrar chamadas seguintes; é preciso consultar `/api/ps` e somar a
  memória do modelo já residente à memória livre.
- **Opção num_ctx obrigatória**: sem definir explicitamente `options.num_ctx`
  no `/api/chat`, o Ollama assume o padrão de 2048 tokens mesmo para modelos que
  suportam janelas muito maiores.
- **Truncamento de contexto**: se a entrada ultrapassar `num_ctx`, o Ollama
  trunca o texto sem emitir erro na resposta. Como `prompt_eval_count` pode
  reportar apenas o valor truncado (`tent >= ctx` não é garantia se o servidor
  já truncou a entrada), a proteção efetiva depende da checagem prévia do
  tamanho estimado do texto antes do envio.

Testes de 07/10/2026, `qwen2.5-coder:7b`, 10 tarefas de localização:

- **Regra de citação depois do documento**: o modelo respondia certo sem
  citar a linha, mesmo com o pedido de citação antes do texto. A regra ao fim
  do pedido, depois do documento, levou os acertos exatos de 17 para 21 em 30.
- **Exemplo com prefixo real**: com um modelo de formato genérico
  (`caminho:linha: trecho`), o modelo escreveu a palavra `caminho` no lugar
  do arquivo. O exemplo precisa ser um prefixo real do documento enviado.
- **Alternativa de "não encontrado"**: oferecer uma resposta pronta como
  `NAO_ENCONTRADO` fez o modelo desistir de respostas presentes no trecho
  (4 de 10 tarefas). A regra pede a busca no documento inteiro e não dá
  marcador de desistência.
- **Temperatura zero**: torna a resposta repetível (9 de 10 textos idênticos
  entre chamadas), mas não mudou a precisão medida.
- **Fatiamento e consolidação**: perguntas de localização sobre arquivo
  fatiado acertaram 2 a 3 em 10. Envie uma faixa que caiba em uma fatia
  (`--arquivos ARQUIVO:INI-FIM`).

Conversa aberta (`jangada-conversa`), Ollama 0.35.1, medida em 07/10/2026:

- **`think: false` no `qwen3:4b`**: o modelo raciocina do mesmo jeito e
  escreve o raciocínio em inglês dentro de `message.content`, fechado por
  `</think>`. O `/no_think` na mensagem não muda isso. Com `think: true` o
  raciocínio vai para `message.thinking` e a resposta sai limpa, em 18 s para
  duas frases. A janela já pede `think: true` a esse modelo; em outro que
  vaze, corta o que vem antes de `</think>` e muda o pedido seguinte.
- **Modelos que respondem rápido**: `qwen3:8b` obedece a `think: false`
  (5 s na mesma pergunta) e `qwen2.5-coder:7b` não raciocina (4 s).

## Perfis e ganchos

- Perfil: `~/.config/jangada/agentes/NOME.conf` com `COMANDO=`, `ARGS=`,
  `DESCRICAO=` e
  outras chaves em maiúsculas, que viram ambiente só daquela sessão (exemplo
  em `agentes/perfis/exemplo.conf`). O arquivo é lido, não executado.
  Na correção P0, `JANGADA_AGENTE_ISOLAR=0` não desliga o isolamento.
- Ganchos: executável `~/.config/jangada/ganchos/EVENTO` ou arquivos em
  `EVENTO.d/`. Eventos: `pos-tema`, `pos-agente-fim` (sessão, raiz, integrado),
  `pos-validar`, `pos-update`. Falha de gancho gera só aviso.

## Agente sem ferramentas e resposta progressiva

O agy aceita nomes desconhecidos em `--agent` e pode usar o agente padrão, com ferramentas. Confira `agy agents` antes de chamar um agente que deve rodar sem ferramentas. Claude fornece eventos parciais com `--output-format stream-json --verbose --include-partial-messages`; eventos `assistant` e `result` repetem o texto e não devem ser concatenados aos trechos recebidos.

- Função Bash definida dentro de outra não captura suas variáveis locais.
  A conferência da marca declara o caminho na própria função, pois também
  roda sob a trava depois de terminar a chamada de revisão.

## Fronteira de confiança da fila e encerramento

Bubblewrap preserva descritores adicionais herdados. Uma montagem somente
leitura não impede escrita por um descritor aberto antes do isolamento.
O lançador fecha esses descritores, exceto o cano do proxy criado por ele,
e recusa descritores padrão apontando para estado protegido ou sockets.
Arquivos protegidos com ligações físicas adicionais também são recusados.
O isolamento é obrigatório também na abertura e retomada de sessões.

A fila em `agentes/projetos` fica oculta em sessões com `sessoes/SESSAO/` e
somente leitura nas antigas em `agentes/`, mesmo com extras de escrita. O controlador fora do isolamento é quem reserva,
registra e autoriza conclusões. Um rótulo de revisor recebido por comando
não comprova que um modelo revisou: use supervisão efetivamente executada
ou decisão manual identificada, respeitando a política da atividade.

O encerramento arquiva pareceres, contextos das rodadas, prompts e marcas
em `revisoes/arquivo` antes de limpar documentos operacionais. Falha de
arquivamento mantém os originais. A aprovação antiga sem contexto deve ser
reconferida; a documentação da correção P0 descreve recuperação e limites.

Revisores chamados fora de uma sessão também precisam do Bubblewrap. A saída
protegida deve ser coletada por cano e escrita pelo controlador: herdar um
descritor do próprio parecer exporia o arquivo antes da montagem. A foto
congelada fica em `fotos/` do estado, e a cópia da suíte do `--integrar`, em
`integracoes/`: as duas levam os links versionados da entrega, e link dentro
de `revisoes/` faz o `jangada-isolar` recusar qualquer lançamento. As duas
pastas ficam ocultas; só a foto escolhida volta, somente leitura.
Prompts e protocolos são registrados antes de iniciar ou retomar a sessão.

## Implementador agy (opcional)

- O autor padrão escreve. Só chame `jangada-delegar implementador` quando o
  pedido do coordenador ligar a opção, em tarefa pequena e bem especificada:
  arquivos exatos, critério testável, sem casos extremos de formato (parsing
  de CSV com aspas). Sem a opção no pedido, não chame.
- Teto de 3 chamadas por tarefa; a chamada com `saida_invalida` conta no teto.
  Acabado o teto, termine à mão e registre no corpo do commit quais linhas
  são suas.
- Piloto MOD-06 (relatório de 25/10/2026): delegar não reduziu o gasto do
  autor (28.306 tokens de saída contra 18.372). Voltar atrás é parar de ligar
  a opção nos pedidos; nenhum padrão foi trocado.
- Selecione modelo e esforço do autor na abertura; `modelos_tarefa` protegido
  conserva a escolha na restauração, sem executar `.comando`.
- `jangada-delegar implementador` exige base SHA exata, fontes, arquivos
  permitidos e critérios. Modelo fixo: `gemini-4-neon-high`, sem alternativa.
- A cópia é somente leitura, com montagens graváveis de arquivos individuais.
  Um bind de arquivo impede rename; se a ferramenta depender disso, registre
  falha sem liberar o diretório. Novos arquivos vêm criados vazios na cópia.
- O modo cria Bubblewrap mesmo dentro da sessão. O CLI só grava em memória,
  sem Git, hooks pessoais, estado protegido ou terminal do implementador.
- A prova de kernel mostrou que `/tmp` vazio ainda permite criar arquivos
  irmãos transitórios. O modo monta a pasta acima da tarefa vazia e somente
  leitura; um diretório temporário separado atende o CLI, sem virar entrega.
- Em Bash, `$!` pode ficar ausente após substituição de processo num comando
  externo. Abra o cano com `exec {fd}> >(...)`, capture o PID, feche o descritor
  após a chamada e aguarde a captura antes de conferir o erro.
- O papel global `implementador` só lê. O controlador deriva um papel privado
  com edição, visível exclusivamente dentro da montagem restrita.
- D-Bus exige item de keyring já selecionado; o modo não permite CreateItem,
  SetSecret ou Delete. Renovação de login pode falhar; não amplie acesso.
  Sem `JANGADA_ISOLAR_KEYRING_ITEM` no `jangada.conf` o modo não abre. Grave
  `JANGADA_ISOLAR_KEYRING_ITEM=service=gemini username=antigravity` sem
  aspas: o arquivo é lido literalmente, e com aspas o agy espera 60 s e sai
  com "authentication failed or timed out".
- O agy 1.3.5 cria `~/.gemini/config/projects` ao abrir conversa; com
  `config` inteira somente leitura ele sai com código 1. O modo monta `config`
  em memória, devolve `agents.json` e `hooks.json` somente leitura e deixa
  gravável só `projects`.
- Sem terminal, o agy nega escrita que não tenha a regra
  `write_file(<caminho absoluto>)` em `permissions.allow`. O modo gera uma
  regra por arquivo permitido; não use curinga.
- Inspecione fontes, contrato, arquivos e relatório; aceite com ID, base e
  hash recebido. Teste depois de aceitar. Falha parcial pede inspeção manual.
- `aceita_pelo_autor` não significa testes passados nem revisão aprovada.
  Chame revisão forte com provedor explícito, sem alternativas automáticas.

Contrato: [implementador](../../../../docs/coordenacao-central/10-executor-agy.md).

- Em Arch com systemd-resolved, `/etc/resolv.conf` pode apontar para `/run`.
  Ocultar `/run` também oculta o DNS. A implementação devolve somente leitura
  o arquivo resolvido, preservando o ocultamento dos soquetes.

- O seletor de `subprocess.Popen.communicate()` consome `InterruptedError`.
  Um tratador de sinal que levanta essa exceção pode deixar o Git esperando.
  Use uma exceção própria durante a espera, encerre o grupo e só então
  converta para o erro público de interrupção.

- No fontconfig 2.19.0, sem Noto Sans SemiBold, o peso 600 passou a cair em Bold
  em vez de Medium (2.18.4), alterando medidas de texto e quebrando teste de
  geometria exata. A saída foi rejeitar `Noto Sans Medium` só no ambiente do
  teste, esperar Bold nas duas versões e atualizar as medidas, sem mudar a interface.
