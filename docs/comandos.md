# Comandos do jangada-core

Os comandos da área de trabalho (jangada-shell) e do painel e dos indicadores
(comandos opcionais, fora do Core por ora) estão na documentação desses repositórios.

## Comandos

| Comando | Função |
|---|---|
| `jangada doctor` ou `jangada-doctor` | diagnóstico do Core, com resumo por resultado; `--json` imprime o contrato versão 1 e `--ajuda` descreve o uso; não atualiza cotas, credenciais, hooks nem migrações; a conferência Git usa uma cópia temporária na pasta de estado existente |
| `jangada-versao` | mostra a versão da cópia (`0.1.0`, ou `0.1.0-3-gabc1234` com commits depois da tag); `--novidades [DE [ATE]]` lista as mudanças, `--registro` imprime o registro completo e `--lancar X.Y.Z` grava o `CHANGELOG.md`, faz o commit e cria a tag `vX.Y.Z` (sem push); `-C DIR` opera em outro repositório |
| `jangada-assinar` | assina com a chave SSH (`JANGADA_ASSINATURA_CHAVE`) os commits da cópia de trabalho ainda não enviados e sem assinatura válida, depois da confirmação; roda num terminal comum, porque o isolamento oculta o `~/.ssh` |
| `jangada-agente` | escolhe o agente (Claude, Codex ou agy, pelos perfis padrão `claude-codex`, `codex-claude`, `agy-claude` e `agy-codex`), o projeto e cria um worktree, e abre o agente numa sessão tmux, isolado pelo `jangada-isolar` (`--prompt`, `--prompt-arquivo`, `--perfil`, `--janela`; com `--janela`, erro antes de a sessão existir mostra o motivo e espera Enter num terminal) |
| `jangada-isolar` | roda um comando no bubblewrap, com o sistema somente leitura e a pasta atual gravável; `--mostrar` imprime a chamada ao `bwrap` |
| `jangada-delegar PAPEL "pedido"` | executa o apoio com destino e fontes explícitos; veja [subagentes e delegação](subagentes-e-delegacao.md) |
| `jangada-avaliar-ollama` | repete três casos de leitura com fontes sintéticas, compara fatos e referências com um gabarito e registra recusas, tempo e variação; não promove o modelo nem chama provedores remotos |
| `jangada-fila` | mostra a fila persistente do projeto; `--importar PLANO.json` acrescenta tarefas, `--json` detalha o estado, `--revisao` lista o que aguarda revisão e `--metricas` resume consumo, revisões e custo estimado pelos preços de `precos.json` (ver [fila](subagentes-e-delegacao.md#fila-persistente-de-projetos)) |
| `jangada-projeto` | cadastra projeto e política, cria atividade, reassocia caminho e consulta sessões, fila, execuções e revisões; `consultar --todos` reúne todos os projetos sem alterar o estado |
| `jangada-executar` | executa tarefas elegíveis da fila pelo `jangada-delegar`, sem aprovar o conteúdo (`--limite`, `--perfil balanced\|quality\|offline`, `--permitir-remoto`, `--permitir-codex`, `--supervisionar`, `--amostrar`, `--paralelo`); `--acompanhar` mantém a fila em primeiro plano até o prazo |
| `jangada-retomar` | recoloca na fila tarefas que esperavam cota ou provedor, quando há executor, orçamento e tentativas (`--atualizar`, `--executar`) |
| `jangada-task ID AÇÃO` | controla uma tarefa: `pausar`, `retomar`, `cancelar`, `repetir`, `revisar --aprovar\|--reprovar --parecer` (aceita `ID1,ID2` no mesmo parecer), e `assumir`, `entregar` e `executar-principal` para os agentes principais |
| `jangada-rodar` | de dentro da sessão isolada, roda uma ferramenta listada na política do projeto (`--listar`, `--cwd SUBPASTA`, `--timeout SEG`, `-- ID [ARGUMENTOS]`) |
| `jangada-perguntar` | de dentro da sessão isolada, pergunta ao coordenador ou ao dono e espera a resposta (`--tipo duvida\|aval\|bloqueio`, `--esperar SEG`, `--mensagem TEXTO`, `--consultar ID`); só com `mediacao` na política do projeto |
| `jangada-router status` | estado, cota e espera dos provedores (`--atualizar`, `--atualizar-codex`) |
| `jangada-modo unico PROVEDOR --projeto PASTA [--ate PRAZO]` | registra que o projeto usa só `claude`, `codex` ou `agy` até o prazo (1h a 7d; padrão 24h), depois de o dono digitar o nome do projeto no terminal; `dois --projeto PASTA` desfaz e `--lista` mostra os registros; `jangada-agente`, `jangada-agentes --restaurar`, `jangada-validar` e `jangada-agente-fim --integrar` obedecem. Veja [provedor único](provedor-unico.md) |
| `jangada-provedor pausar\|ativar ID` | tira um provedor da execução da fila ou o devolve |
| `jangada-filtrar` | roda um comando e condensa a saída para o agente (`-m`, `-e`, `-p`); prefira `jangada-filtrar -- COMANDO` ao modo cano, que não vê o código de saída |
| `jangada-mapa [PASTA]` | mapa compacto do repositório (arquivos e assinaturas de funções) para dar contexto a um agente |
| `jangada-worktree-preparar` | leva para um worktree novo os arquivos ignorados que o projeto precisa (chamado pelo `jangada-agente`) |
| `jangada-validar` | confere a entrega localmente e manda o diff ao revisor configurado (Claude, agy ou Codex) e devolve `STATUS: APROVADO` ou `REVISAR`; ferramenta aplicável ausente, validação pulada e autorrevisão não aprovam; na sessão de [provedor único](provedor-unico.md#revisão), devolve `APROVADO_PROVEDOR_UNICO` com código 6; o agente chama antes de entregar |
| `jangada-agentes` | lista as sessões de agentes, com estado, e permite abrir, integrar ou encerrar (`--proximo`, `--anterior`, `--restaurar`), com o aviso de [provedor único](provedor-unico.md#avisos) nas sessões do modo; `--ultimo-turno SESSAO [--json]` mostra, fora do isolamento, a última resposta do autor agy, marcada como dado não confiável; `--mensagens SESSAO [--pendentes] [--json]` mostra as perguntas do autor e `--responder SESSAO --pergunta ID` com `--mensagem TEXTO` ou `--arquivo ARQUIVO` responde, os dois fora do isolamento; `--limpar-antigos [--dias N]` lista os dados de sessões encerradas há mais de N dias (padrão 30) e, entrada por entrada, os sem prova de encerramento; com `--aplicar`, fora do isolamento e num terminal, apaga depois de o usuário digitar `apagar`, com registro em `limpezas.jsonl`; `--aprovadas` lê `$JANGADA_CONFIG/limpeza-aprovada.txt`, com nomes exatos aprovados pelo dono para dados sem prova, mantendo as demais travas; `JANGADA_SIMULAR=1` faz o `--aplicar` só listar |
| `jangada-coordenador` | abre ou retoma a atuação do projeto (`--projeto PASTA [--provedor claude\|codex\|agy] [--modelo MODELO] [--janela]`), preservando identidade e data original; um por projeto, sem worktree nem isolamento, com modelo forte explícito (`opus`, `gpt-6-astra` ou, no agy, `gemini-4-hydrogen-high` com conferência de catálogo e cota do grupo `gemini`); falhas mantêm o painel; outro provedor exige saída voluntária, conforme a [passagem manual](ciclo-da-tarefa.md#coordenador); `--finalizar SESSAO` encerra explicitamente após a saída, salva checkpoint e informa pendências; `--fim SESSAO` permanece compatível e também mata a sessão; `--onde-parou [--json]` lista, só lendo os registros, as atuações abertas da mais recente para a mais antiga, com projeto, provedor, sessão viva, data, comando de retomada e a seção "O que falta" da última resposta. Consulta: `jangada-agentes --coordenadores-json` |
| `jangada-orca` | organiza o [Orca](ciclo-da-tarefa.md#abas-no-orca): `--projeto PASTA` deixa o espaço do projeto com a aba do coordenador, uma por tarefa viva e as tarefas vivas em outros repositórios daquele coordenador, aninhadas como `PROJETO · Tarefas` quando sem coordenador próprio vivo; `SESSAO...` trata só as dadas; repetir não duplica nem troca nome ou pai; os comandos de abrir, restaurar e encerrar já o chamam; sem o Orca ou com `JANGADA_ORCA=0`, não faz nada; sai com 1 se o Orca não respondeu como esperado e 2 em uso inválido |
| `jangada-agente-fim` | encerra uma sessão e remove o worktree após conferência; `--integrar` exige aprovação protegida, confirmação humana e testes; no [provedor único](provedor-unico.md#integração), exige arquivos permitidos, suíte isolada e o commit digitado pelo dono no terminal; mantém sessão, ramo e worktree. Veja [ciclo da tarefa](ciclo-da-tarefa.md#fim-da-sessão) |
| `jangada-barra-tmux` | traduz o estado do registro de autor ou coordenador para a situação exibida na barra do tmux (`trabalhando`, `esperando você`, `terminou` ou `interrompido`), atualizada a cada 5 segundos; `--tmux` inclui as cores da barra; `terminou` é o fim da vez do agente, não o aceite da tarefa, e `esperando você` aparece também em pergunta ao coordenador (`pergunta_coordenador`, cuja resposta pode vir do coordenador) e com permissão pendente (no agy, pode ocorrer durante um comando longo já aprovado); erro ou estado ausente, velho ou desconhecido não imprime nada. A situação exige a configuração atual no servidor `tmux -L jangada` e as marcas de papel e provedor na sessão. O servidor carrega a configuração ao recomeçar, depois de fechar todas as sessões, ou com `source-file` de `agentes/tmux/agentes.conf`. As marcas são gravadas ao criar a sessão; sessões abertas sem elas precisam ser reabertas. Abrir outra sessão no servidor existente não recarrega a configuração. |
| `jangada-gancho` | roda os ganchos do usuário de um evento (chamado pelos outros comandos) |

## Guarda dos comandos do autor agy

O `jangada-hook-agy pre-tool` roda antes da permissão do agy na janela. Dentro
do isolamento ele recusa:

- `BypassSandbox` verdadeiro, que só o dono usa, fora do isolamento;
- `jangada-agente-fim`, `jangada-update`, `jangada-assinar`, `jangada-migrar`,
  `jangada-versao` (também como `jangada agente-fim`), `install.sh`, `tmux`,
  `sudo`, `pacman`, `git push` e qualquer comando com `--forcar`;
- evento ilegível ou falha do próprio hook.

`JANGADA_HOOK_DESLIGADO` e a falta de `JANGADA_SESSAO` não desligam a recusa.
Fora do isolamento a resposta é sempre a pergunta normal do agy, salvo
evento ilegível ou falha do hook.

É uma guarda de primeiro nível, sobre o comando escrito direto, inclusive
depois de `;`, `&&`, `|`, quebra de linha, parêntese, atribuição ou
redirecionamento. Ela não abre invólucros (`sh -c`, `eval`, `xargs`,
`python3 -c`, `env`, texto entre aspas com `$(...)`) nem texto ofuscado: esses
seguem para a pergunta do agy, marcados com `fora_da_lista`. Heredoc também
não é interpretado, e uma linha do corpo que comece por comando proibido é
recusada. Quem contém o resto é o `bwrap` do `jangada-isolar` e a permissão na
janela para tudo fora dos nove comandos liberados (`git status`, `git diff`,
`git log`, `git show`, `git add`, `git commit`, `ls`, `cat` e `jangada-rodar`).

O `jangada-rodar` não pergunta porque quem decide o que roda é o atendente,
pela [política da sessão](#execução-pela-política); sem política, ele recusa.
Com `mediacao` na política, o `jangada-perguntar` entra na lista pelo mesmo
motivo. Só vale o nome sem caminho nem atribuição antes. `jangada-validar`,
`jangada-delegar` e `jangada-filtrar` seguem perguntando. A lista foi sondada
no agy 1.5.30 sem terminal, antes de incluir o `jangada-rodar`; o modo com
terminal ainda não foi homologado com o agy real.

## Diagnóstico do ambiente

`jangada doctor` lista programas obrigatórios e opcionais, teste mínimo real
de namespaces, registros dos provedores, credenciais locais, cotas observadas,
requisitos de isolamento, hooks, modelo local, versão, migrações e pastas de estado.
Cada item informa `ok`, `aviso`, `falha` ou `nao_verificavel`. Uma consulta
indisponível não interrompe as seguintes. Saída 1 indica alguma falha; 0 permite
avisos e itens não verificáveis. Argumento inválido devolve 2.

O JSON tem `versao: 1`, `gerado_em`, `verificacoes` (objetos com `id`,
`categoria`, `estado` e `detalhe`), `resumo` (contagem dos quatro estados) e
`codigo_saida`. O texto segue a apresentação por item e resumo do `cata doctor`.

As consultas não iniciam clientes de agentes, login, geração, migrações ou
regravação de hooks. O teste de bubblewrap executa apenas `/usr/bin/true`, com
raiz somente leitura e prazo de 3 segundos. Ele não comprova as montagens de
cada provedor. O comando não chama `jangada-isolar --mostrar`.

O saldo do agy vem apenas de `agy-usage.json`, dentro do prazo do cache;
o do Codex vem da observação ainda válida em `agentes/runtime/tarefas.sqlite`.
O banco é lido para memória, sem abrir a origem com SQLite; com WAL presente,
o saldo fica não verificável. Claude não tem contrato de saldo local vigente.
Cache ausente, vencido, ilegível ou sem estrutura observável fica não verificável,
sem atualização pela rede. No cache observável do agy, todo grupo configurado
ausente, inválido ou abaixo da reserva recebe aviso e é identificado no detalhe,
mesmo quando há outro grupo saudável. Os saldos utilizáveis continuam relatados.
Credencial presente comprova só o formato local; login no servidor e keyring
do agy não são consultados. Nenhum segredo ou configuração completa é impresso.

O Ollama recebe apenas `GET /api/tags`, em HTTP de `localhost`, `127.0.0.1`
ou `::1`, sem proxy nem redirecionamento. O relatório informa se o modelo
configurado está presente, sem carregá-lo ou testar geração e memória.
Outros endereços ficam não verificáveis. Provedores adicionais do registro
recebem resultados próprios, sem presumir contratos de autenticação ou isolamento.

A versão compara a cabeça da cópia indicada por `JANGADA_CORE_PATH` com
`refs/remotes/origin/main` ou `estavel`, já disponível localmente. Confere a
assinatura SSH da referência e dos commits pendentes por `allowed_signers`,
até 512 commits. Não busca referências na rede nem garante atualidade remota.
Sem assinantes ou referências locais, a comparação fica não verificável.

A conferência criptográfica continua sendo feita pelo Git. O doctor consulta
`git log --format=%G?`, como o contrato de atualização, sem assuntos de commits.
Somente resultados `G` em todos os commits confirmam as assinaturas. `N`, `B`,
`U`, `X`, `Y` e `R` geram aviso com a contagem de commits que o `jangada-update`
recusaria aplicar. `E`, erro do processo, resultado desconhecido ou quantidade
incompatível de resultados ficam não verificáveis, inclusive em saídas mistas.
O Git copia a assinatura para `.git_vtag_tmp*` e remove a cópia ao terminar,
inclusive na recusa da assinatura. Se o prazo vencer, recebe TERM para executar
sua limpeza antes do encerramento forçado.
Somente esse subprocesso recebe `TMPDIR` apontando para a pasta de estado
existente do Jangada. Ela deve ser absoluta, sem links simbólicos no caminho,
pertencer ao usuário, não permitir escrita de grupo ou outros e oferecer
escrita e travessia ao dono. Os ancestrais devem pertencer ao usuário ou ao root,
ou estar em sistema de arquivos somente leitura,
e impedir escrita alheia, salvo pastas protegidas pelo bit de diretório restrito,
como `/tmp`. Nenhuma pasta é criada nem suas permissões são
alteradas. A criação e remoção do temporário podem atualizar as datas da pasta;
não mudam o conteúdo dos registros, configurações ou arquivos instalados.
Pasta ausente, insegura ou sem acesso, erro no temporário, verificador ausente
e falha operacional da conferência deixam a assinatura não verificável, com motivo.
Uma falha operacional não é apresentada como assinatura inválida. Os erros
brutos do Git não são impressos.

Os hooks de Claude e agy são comparados com os padrões registrados em arquivo;
isso não comprova execução. Os do Codex são fornecidos pelo adaptador em cada
sessão. O diagnóstico conta registros locais de confiança do contexto e avisa
se há entradas desabilitadas; não comprova o fornecimento efetivo dos hooks.
As pastas ausentes não
são criadas. Dono e modos são observados, sem criar arquivos de teste ou analisar ACL.
Dentro de isolamento, os resultados descrevem apenas o ambiente visível ali.

## Política de projeto na abertura

`jangada-agente --sem-mediacao` desliga a mediação na cópia da sessão.
`--sem-politica-projeto` remove suas regras de execução. As duas opções
apenas reduzem a política e não permitem ignorar um arquivo inválido.
São repassadas por `--janela` e recusadas ao anexar uma sessão existente.
Sem arquivo de política, preservam comandos e registros anteriores.
A abertura com política ou essas opções exige o controlador fora do
isolamento. Veja o [formato e os limites](isolamento.md#política-de-projeto).

## Execução pela política

De dentro da sessão, o agente roda as ferramentas que o dono listou:

```sh
jangada-rodar --listar
jangada-rodar --cwd pacote --timeout 60 -- testes -k caso
```

O `--` é obrigatório; depois dele vêm o `id` da regra e os argumentos. O
comando roda em outro isolamento, sem rede nem login, e grava no clone, como
o autor. A saída, os erros e o código são os do comando, e o corte da saída é
avisado no stderr. A saída só chega no fim da execução. Interromper o
`jangada-rodar` encerra o comando.

| Código | Quando |
|---|---|
| 1 | fora do isolamento, sessão sem regras, atendente sem resposta ou pedido recusado |
| 2 | uso errado |
| 75 | outra execução da sessão em curso |
| 124 | prazo vencido: o menor entre `--timeout` e `timeout_max_s` |

Um comando também pode sair com esses códigos; a mensagem que começa por
`jangada-rodar:` no stderr indica que o código é do próprio `jangada-rodar`.
Veja [o que o comando alcança](isolamento.md#execução-pela-política).

## Perguntas ao coordenador

Com `mediacao: true` na política do projeto, o autor pergunta de dentro da
sessão e espera a resposta:

```sh
jangada-perguntar --tipo aval --mensagem "Posso trocar o formato do arquivo?"
jangada-perguntar --consultar msg-0001 --esperar 60
```

De fora, o coordenador do projeto ou o dono lê e responde:

```sh
jangada-agentes --mensagens SESSAO --pendentes
jangada-agentes --responder SESSAO --pergunta msg-0001 --mensagem "Pode."
```

A espera padrão é de 300 s e vai até 600. Vencida, o `jangada-perguntar` sai
com 75, a pergunta continua aberta e a sessão segue `aguardando`. A resposta
devolve a sessão a `trabalhando`, mas não acorda o agente que já parou: se a
espera venceu, avise-o na janela. Uma pergunta por vez.

| Código do `jangada-perguntar` | Quando |
|---|---|
| 0 | respondida |
| 1 | fora do isolamento, canal desligado, atendente sem resposta ou pedido recusado |
| 2 | uso errado |
| 75 | sem resposta no prazo; a pergunta continua aberta |

Veja [quem pode responder e os limites](isolamento.md#perguntas-ao-coordenador).
