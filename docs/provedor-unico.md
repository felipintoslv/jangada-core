# Provedor único por projeto

O `jangada-modo` registra que um projeto deve usar uma IA só, por prazo
limitado. **Por enquanto o registro não tem efeito:** nenhum outro comando o
consulta. Abertura, delegação e revisão seguem com os provedores de sempre.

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

`PASTA` pode ser subpasta ou worktree: vale o repositório principal. Worktree
de repositório com a pasta Git separada (`--separate-git-dir`) é recusado:
informe a pasta principal. Worktree de repositório `bare` vale por si. O nome do
projeto é o mesmo da [política de projeto](isolamento.md#política-de-projeto).
Dois projetos com o mesmo nome dividem um registro. Ligar em um é recusado
enquanto o outro estiver ativo; `dois` remove o registro de qualquer um deles e
diz de quem era.

`JANGADA_SIMULAR=1` mostra o que `unico` ou `dois` faria, sem gravar nem
perguntar. As recusas abaixo continuam valendo.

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
