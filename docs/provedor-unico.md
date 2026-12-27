# Provedor único por projeto

O `jangada-modo` registra que um projeto deve usar uma IA só, por prazo
limitado. O `jangada-agente` e o `jangada-agentes --restaurar` obedecem: a sessão
abre só com esse provedor e só recebe o login dele. O `jangada-validar` também:
quem revisa é o modelo forte do mesmo provedor, e a aprovação dele tem nome,
marca e código próprios. A integração aceita essa marca somente depois das
conferências da entrega, da suíte isolada e da confirmação do dono no terminal.

Em 27/12/2026, o teste real num projeto descartável comprovou o ciclo só com
agy: Neon escreveu, Hydrogen revisou e coordenou. A revisão aprovou a tarefa
correta e reprovou o defeito plantado. O coordenador pediu autorização para
integrar, mas não explicou que o comando cabe ao dono nesse modo. O teste não
comprovou os ciclos só com Claude ou só com Codex, nem a resposta do coordenador
pelo `jangada-perguntar`.

## Uso

```sh
jangada-modo unico claude --projeto ~/Projetos/app --ate 3d
jangada-modo --lista
jangada-modo dois --projeto ~/Projetos/app
```

- **Ligar** (`unico`): aceita `claude`, `codex` ou `agy`. O prazo vai de `1h` a
  `7d`, em horas ou dias inteiros, e o padrão é `24h`. O comando mostra o
  projeto, o provedor, o fim do prazo e o aviso de que a revisão deixará de ser
  independente. Só grava depois que o nome do projeto é digitado.
- **Renovar:** ligue de novo. O prazo conta a partir do novo pedido.
- **Desligar** (`dois`): remove o registro sem perguntar, mesmo vencido,
  inválido ou trocado por link. Do link, sai só o link.
- **Listar** (`--lista`): mostra projeto, provedor, fim do prazo e situação
  (`ativo`, `vencido` ou `inválido`, com o motivo). Não altera nada.

`PASTA` é a pasta principal do projeto ou uma subpasta dela. Worktree é recusado:
informe a pasta principal. Só o de repositório `bare` vale, por si. O nome do
projeto é o mesmo da [política de projeto](isolamento.md#política-de-projeto).
Dois projetos com o mesmo nome dividem um registro. Ligar em um é recusado
enquanto o outro estiver ativo; `dois` remove o registro de qualquer um deles e
diz de quem era.

`JANGADA_SIMULAR=1` mostra o que `unico` ou `dois` faria, sem gravar nem
perguntar. As recusas abaixo continuam valendo.

## Sessões do modo

Ligar alcança as sessões abertas depois. A que já estava aberta, ou que abriu
sem o modo, segue como era. Com o modo ativo:

| Provedor | Autor | Revisor | Delegação |
|---|---|---|---|
| `agy` | `gemini-4-neon-high` | `gemini-4-hydrogen-high` | `nativo` ou `local` |
| `claude` | `sonnet` | `opus` | `claude` ou `local` |
| `codex` | `gpt-6-luna` | `gpt-6.1-sol` | `local` |

| Escolha | De onde vem | O que acontece |
|---|---|---|
| autor de outro provedor | qualquer origem | recusa |
| argumentos do autor | perfil, `JANGADA_AGENTE`, `JANGADA_AGENTE_ARGS` ou depois de `--` | recusa, porque poderiam trocar o modelo |
| revisor, delegação, modelo ou esforço de outro | linha de comando | recusa |
| revisor, delegação, modelo ou esforço de outro | perfil, `jangada.conf`, ambiente ou padrão | troca pelos do modo, com aviso |
| `--conta-agy` | linha de comando | recusa fora do modo `agy` |

Salvo a última abaixo, as recusas vêm antes de criar ramo, clone ou registro.
Também são recusados:

- o modo inválido;
- `--projeto` num worktree ou clone de um projeto com o modo ligado: informe a
  pasta principal;
- o modo que muda durante a abertura, no projeto ou na pasta principal dele. O
  `jangada-agente` confere de novo depois das perguntas e logo antes de gravar os
  registros; nesse segundo ponto, desfaz o clone e o ramo que criou.

Dentro do isolamento o modo não é consultado: ali só existe o login que a sessão
de fora recebeu.

O modo fica congelado em `revisoes/SESSAO.json`, que o agente não alcança. A
sessão aberta continua rodando se o modo vence ou é desligado, mas não reabre
depois. Também não reabre se o modo foi ligado de novo, ainda que com o mesmo
provedor. Nada é apagado, e a mensagem diz como encerrar: `jangada-agente-fim
SESSAO` mantém os commits no ramo da sessão e pergunta antes de descartar o que
não está em commit.

## Revisão

Na sessão do modo, o `jangada-validar` confere `valer` antes de qualquer saída e
de novo logo antes de publicar o resultado. O par vem da cópia protegida:

- **Revisor:** o da tabela acima, com esforço `high`, em processo novo, isolado e
  só com o login do provedor. O agy usa a conta gravada na cópia, se houver.
- **Opções:** `--revisor`, `--modelo` e `--esforco` diferentes do par são
  recusados; `--revisor mesmo` e o nome do provedor valem. As variáveis
  `JANGADA_VALIDAR_REVISOR`, `_MODELO` e `_ESFORCO` não mudam nada.
- **Pasta:** só a da sessão.
- **Falha, falta de cota ou prazo vencido:** a revisão para com código 1, sem
  outro provedor nem outro modelo.
- **Pedido:** o revisor lê que o autor é do mesmo provedor, que não haverá outra
  revisão e que, na dúvida, deve responder REVISAR.

A aprovação exige verificação local completa e sai como
`STATUS: APROVADO_PROVEDOR_UNICO`, com código 6. Ela não é revisão independente:
o autor para ali e avisa o usuário. A marca é
`revisoes/validacao-SESSAO.unico` ([registros](registros.md)); o `.aprovado` não
é criado. Nenhuma das duas encurta o diff nem recomeça as rodadas nessa sessão.

Com o modo valendo, cada `jangada-validar` confere a marca assim que identifica o
que vai revisar, antes de responder. A malformada sai. A do mesmo commit só fica
quando o comando devolve o parecer guardado dela; sai nos outros casos, mesmo sem
revisão, como no limite de rodadas. A de outro commit fica até uma nova aprovação
a substituir.

| Situação | O que acontece |
|---|---|
| modo vencido, desligado, religado ou inválido, ou cópia malformada | nada roda e o parecer guardado não é mostrado: código 1 e o motivo |
| modo que deixa de valer durante a revisão | o parecer fica guardado como REVISAR, sem marca: código 1 |

## Conferência dos arquivos e suíte isolada

As conferências da entrega ficam em `nucleo/entrega_unica.py`. Elas recebem
o espelho protegido e os SHA completos da base e da cabeça. Não consultam
o ramo nem a árvore de trabalho da sessão. O `--integrar` chama as duas,
nessa ordem, somente nas sessões abertas com o modo.

```sh
python3 -I -B nucleo/entrega_unica.py arquivos ESPELHO BASE CABECA
python3 -I -B nucleo/entrega_unica.py suite ESPELHO BASE CABECA --estado ESTADO --prazo 300
```

`arquivos` devolve JSON com `projeto`, `arquivos`, `recusados`, `recusado`
e `destaques`. Os campos são os mesmos no sucesso e no erro; se não for
possível reconhecer o projeto, `projeto` é `null`.
A lista inteira inclui origem, destino, situação e os dois modos, inclusive
nas renomeações. A lista do diff é comparada com as duas árvores completas.
Erro de leitura é recusa. Texto de controle ou que troca a direção aparece
escapado, inclusive separadores de linha e parágrafo. Caracteres acima de
U+FFFF usam oito dígitos no escape; barras literais são duplicadas para
evitar ambiguidade. O código é 0 quando aceita tudo e 1 quando há recusa.

O projeto é reconhecido somente pela base, mesmo que a cabeça apague o sinal:

| Projeto | Sinal na base | Arquivos aceitos com um provedor |
|---|---|---|
| Core | `bin/jangada-isolar` | somente `README.md` e `docs/**/*.md`; sem link, submódulo ou executável |
| Shell | `menus/tarefas/`, `jangada-shell.sh` ou `bin/jangada-shell-config` | regra comum, excluindo também `menus/tarefas/`, `waybar/`, `bin/`, `testes/`, `install/`, `migrations/`, `install.sh`, `jangada.sh` e `jangada-shell.sh` |
| comum | nenhum desses sinais | tudo, exceto `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.claude/`, `.codex/`, `.gemini/`, `.agents/` e `.jangada/`, em qualquer pasta e sem distinguir maiúsculas |

Nome com quebra de linha é recusado em todos. Os nomes de origem e destino
passam pela regra. Fora do Core, links e submódulos com nome ou destino
proibido, ou destino fora do repositório, são recusados. Links encadeados
também são conferidos. O destino de submódulo vem do `.gitmodules` da mesma
árvore; destino ausente, ambíguo, absoluto ou remoto é recusado. Os demais
links e submódulos, e executáveis novos, aparecem em `destaques`.
Cada árvore tem seu conjunto fechado de caminhos protegidos. Ele começa
pelos nomes proibidos. Para cada link no conjunto ou abaixo dele, acrescenta
os links intermediários e o destino final. Repete até o conjunto não crescer,
inclusive quando o destino é uma pasta com outros links. Ciclos terminam.
Toda mudança no conjunto ou abaixo dele, na base ou na cabeça, é recusada,
mesmo quando o link protegido fica intacto ou é removido na cabeça.

`suite` roda o `testes/verificar.sh` da cabeça pelo perfil `verificacao`,
sem rede, login ou entrada padrão. Usa ambiente criado do zero, PATH fixo
e configuração e estado temporários. Os arquivos necessários do isolador
do Core em execução são copiados para essa área, sem remontar a sessão.
Não chama `verificar_fora` nem roda código do projeto fora do isolamento.

Antes de montar a cópia, usa uma tabela única de nomes, caminhos e regras.
O estado, a configuração, `JANGADA_WORKTREES` (padrão
`~/.local/share/jangada-worktrees`), `JANGADA_SESSOES`,
`JANGADA_ASSINATURA_CHAVE`, `JANGADA_AGY_SETTINGS`, `CODEX_HOME`,
`CLAUDE_CONFIG_DIR` e os lugares padrão de login são resolvidos.
Qualquer um fora da pasta pessoal real recusa a suíte com o nome e o caminho,
inclusive por link. Se a casa mínima mostrar um deles, ele fica oculto,
incluindo os caminhos de acesso por link. Se isso ocultaria a própria
cópia, a suíte é recusada. Os caminhos resolvidos de Codex e Claude são
repassados ao isolador.
Antes da suíte, uma prova no mesmo isolamento confere os caminhos ocultos e o acesso só à execução atual no estado, dentro do prazo.

A segunda regra da tabela atende aos ocultos escolhidos pelo dono.
Todos os itens de `JANGADA_ISOLAR_OCULTAR` e
`JANGADA_ISOLAR_OCULTAR_EXTRA` são somados no `OCULTAR_EXTRA` do isolador,
com os do executor, mantendo a lista padrão de proteção. Relativo é a
partir da pasta pessoal, e `~/` usa essa mesma pasta. Esses itens podem
estar fora dela. O caminho original e o resolvido ficam ocultos.

A cópia vem dos blobs do espelho, sem filtros nem `export-ignore`.
Uma pasta privada por execução fica em `ESTADO/integracoes`, obtida por
`confianca.py pasta-entrega`. A pasta contém `copia`, `estado` e `config`;
é apagada ao terminar, receber sinal ou vencer o prazo. Escritas da suíte
não voltam ao projeto. O prazo inclui a montagem e a execução; o padrão
é 300 segundos, com máximo de 3600.

O JSON tem o mesmo formato no sucesso e no erro: `codigo`, `prazo_vencido`,
`pulados`, `pulados_omitidos`, `pulados_cortados`, `sem_suite`, `recusado`,
`recusados`, `saida` e `saida_cortada`. Código indisponível é `null`.
Em `saida`, guarda até 64 KiB, divididos entre o começo e o fim quando
houver corte. O arquivo inteiro é percorrido em blocos para achar pulados,
inclusive no meio descartado. Guarda até 200 linhas de 2048 bytes cada,
informa quantas linhas ficaram de fora e quantas foram cortadas.
Projeto sem o arquivo na base e na cabeça é aceito com `sem_suite`;
se ele existia na base e foi apagado, renomeado ou encoberto por link,
a suíte é recusada com o motivo.
Também são recusados `testes/verificar.sh` que não é arquivo regular,
falha ao abrir o isolamento, prazo vencido e suíte com código diferente de 0.

## Integração

```sh
jangada-agente-fim --integrar SESSAO
```

A sessão precisa ter `modo_unico` na cópia protegida. A marca `.aprovado`
não substitui a `.unico` nessa sessão. Se o commit já está na base, o comando
responde `nada a integrar` com código 0, sem exigir marca nem rodar a suíte.
Base que andou pede rebase na sessão antes de outra revisão, sem mudar o ramo.
Quando há avanço a fazer, o comando exige, nesta ordem:

1. `modos.py valer` aceita a sessão. A marca tem o provedor, a ativação e o
   prazo que ela fixou. Cabeça, árvore, base, `limpo` e `local_verified`
   conferem pela mesma função da aprovação independente.
2. `entrega_unica.py arquivos` aceita todos os arquivos do espelho.
3. `entrega_unica.py suite` termina com 0, sem vencer os 300 segundos.
   Não chama `verificar_fora` nem executa a suíte fora do isolamento.
4. O dono vê sessão, provedor, prazo, base, commit, arquivos, destaques,
   resultado, pulados e o aviso: **não houve revisão de outro provedor**.
   Projeto sem suíte aparece nesse resultado. Para integrar, digita os
   12 primeiros caracteres do commit em `/dev/tty`. Entrada padrão não vale.
5. Sob a trava do repositório, os commits, a abertura, o modo, a marca e os
   arquivos são conferidos de novo, antes do avanço rápido.

As recusas de origem são as de [ligar](#quando-ligar-é-recusado), com mensagem
de integração. `--confirmacao` é recusado com o comando para o terminal.
O botão **Integrar pelo terminal** da Central pode abrir um terminal próprio
com `flock` e `--integrar SESSAO`, sem `--confirmacao`. O dono digita ali.
Esse caminho recusa se a Central foi aberta por um agente ou no tmux do jangada.

Configuração local com `filter.*` na cópia principal ou na cópia da sessão
recusa antes de ler o estado da árvore e de novo sob a trava. Erro de leitura
é recusa. O modo comum conserva suas conferências anteriores.

Base que andou ou cabeça que mudou recusa sem reescrever o ramo. Faça o rebase
na sessão e peça nova revisão. Dentro dela, rode `jangada-validar` sem opções.
Fora do isolamento, use `JANGADA_SESSAO=SESSAO jangada-validar --base BASE PASTA`,
sem `--forcar`.
Uma recusa anterior ao avanço mantém base, árvore, ramo e marca. A trava
não impede Git externo; a janela entre a última conferência e o avanço tem
os mesmos limites da [integração comum](ciclo-da-tarefa.md#fim-da-sessão).

O resultado e o reflog da base dizem **provedor único**. O resultado da suíte
fica em `revisoes/verificar-SESSAO.log`, com essa identificação. Integrar
mantém sessão, ramo, clone e marca; encerrar continua sendo outro comando.
A saída filtrada termina antes de o comando devolver o terminal. Se outro
processo mantiver o cano aberto, a espera tem prazo de 2 segundos, seguido
de até 0,5 segundo para encerrar o filtro. O código de saída é preservado.

## Avisos

O que as consultas do `jangada-agentes` mostram sai da cópia protegida e do
registro em `modos/`. O que o agente grava em `sessoes/` ou `agentes/` não liga nem
desliga o aviso. Elas só leem: a marca que não vale mais continua no disco.

| Situação | Lista, dica da barra, monitor, seletor e `--previa` |
|---|---|
| o modo vale | `provedor único (agy) até 26/12/2026 18:00` |
| vencido, desligado, religado ou inválido | `provedor único: não vale mais (MOTIVO)` |
| cópia protegida ilegível ou incoerente | `provedor único: situação desconhecida (MOTIVO)`, só nessa sessão |

O `--previa` acrescenta uma linha quando há `.unico`: `aprovada só pelo próprio
provedor (commit ...)`, se ela é do commit do ramo, da base e do modo de agora, ou o
aviso de que não é. A malformada conta como ausente.

`--lista-json` e `--integracao-json` trazem o mesmo no objeto `provedor_unico`
([sessões](coordenacao-central/08-consulta-sessoes.md#provedor-único),
[prévia](coordenacao-central/11-consultas-modulos.md#provedor-único-na-prévia-da-integração)).
Dentro do isolamento não há aviso: ali `revisoes/` não é a pasta protegida.

Os [indicadores](indicadores.md) põem as rodadas dessas sessões em conta à parte.

## Quando ligar é recusado

- dentro do isolamento;
- com `JANGADA_SESSAO` ou `JANGADA_COORDENADOR` definidas;
- dentro do tmux do jangada (`tmux -L jangada`);
- em processo que descende de Claude, Codex ou agy, ou que herdou `CLAUDECODE`;
- sem terminal. A resposta é lida de `/dev/tty`, nunca da entrada padrão.

`dois` só é recusado dentro do isolamento, e `--lista` funciona em qualquer
lugar.

Essas recusas evitam ligar por engano ou porque um texto mandou o agente
ligar. **Não são barreira contra um processo hostil com o usuário do dono:**
fora do isolamento, ele pode gravar o arquivo direto, criar um terminal
próprio ou esconder de quem descende. Contra o agente isolado, a proteção é o
`jangada-isolar`, que monta `$JANGADA_CONFIG` somente para leitura.

O agente é reconhecido pelo executável, pelo nome do processo e pelo nome com
que foi chamado, em cada processo acima do comando. Os outros argumentos não
contam. Por isso, um script que só tem o nome de um agente e roda por um
interpretador (`bash claude`, `node codex.js`), sem abrir o executável nativo,
não é reconhecido.

## Registro

`$JANGADA_CONFIG/modos/<projeto>.json`, em pasta 0700 e arquivo 0600, trocado
por rename:

| Campo | Conteúdo |
|---|---|
| `versao` | `1` |
| `raiz` | caminho real do repositório principal |
| `provedor` | `claude`, `codex` ou `agy` |
| `desde`, `ate` | início e fim, em segundos desde 1970, inteiros |
| `ativacao` | 32 dígitos hexadecimais aleatórios, novos a cada vez que se liga |

`python3 -I -B nucleo/modos.py ler CONFIG PROJETO RAIZ` imprime o registro
ativo em JSON:

| Situação | Saída | Código |
|---|---|---|
| ativo | o registro | 0 |
| ausente ou vencido | `{}` | 0 |
| inválido | motivo no stderr | 1 |

Quatro outros usos leem a cópia protegida da sessão e só valem fora do
isolamento:

- `congelado ESTADO SESSAO` imprime o provedor congelado, ou uma linha vazia;
- `valer CONFIG ESTADO SESSAO` decide se a sessão ainda pode seguir. Imprime o
  que a cópia fixou, ou `{}` para a sessão sem o modo. Sai com 1 e o motivo se o
  modo dela não é mais o do projeto ou se a cópia não serve;
- `situacao CONFIG ESTADO SESSAO COMMIT BASE` imprime o objeto `provedor_unico` da
  prévia, ou `{}` para a sessão sem o modo. Não recusa a cópia ilegível;
- `aviso`, com os mesmos argumentos, imprime o texto dos [avisos](#avisos).

É inválido o registro que:

- é link, tem ligação extra, não é arquivo regular ou passa de 64 KiB;
- pertence a outro usuário, ou tem arquivo ou pasta que grupo ou outros gravam;
- tem chave repetida, campo desconhecido ou campo ausente;
- traz `raiz` diferente do caminho real do projeto;
- começa mais de 60 s no futuro ou dura mais de 7 dias.

`$JANGADA_CONFIG` pode ser link, como na política de projeto; `modos` e o
arquivo, não.

Ao renovar ou desligar, o registro regular anterior fica em
`<projeto>.json.anterior` (uma cópia só, 0600), que nunca vale como modo.

Um registro inválido não é apagado sozinho: use `dois`. Se a própria pasta
`modos` for link, todos os usos falham e o link precisa ser apagado à mão.
