# Provedor único por projeto

O `jangada-modo` registra que um projeto deve usar uma IA só, por prazo
limitado. O `jangada-agente` e o `jangada-agentes --restaurar` obedecem: a sessão
abre só com esse provedor e só recebe o login dele. O `jangada-validar` também:
quem revisa é o modelo forte do mesmo provedor, e a aprovação dele tem nome,
marca e código próprios. **A integração ainda não conhece o modo:** o
`--integrar` recusa a sessão que só tem essa marca.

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
