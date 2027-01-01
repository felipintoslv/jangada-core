# Isolamento dos agentes

O agente (Claude, agy ou Codex) roda dentro do bubblewrap pelo `bin/jangada-isolar`.
Ele grava só na pasta da tarefa e no que o jangada libera; o resto da casa
fica somente leitura, e os segredos ficam ocultos. O objetivo é que nada do
que o agente fizer rode depois fora do isolamento: um hook do git, um
`settings.json` do Claude, um clone do AUR compilado com sudo.

O `jangada-isolar` e o `jangada-agentes` moram em `bin/` e a skill em
`agentes/claude/skills/jangada/`.

No Codex, dados de execução próprios da sessão são montados sobre a pasta
global do CLI, com configuração e login somente leitura. O servidor
compartilhado fica desligado. Veja [Codex](codex.md).

## Modelo de ameaça

![Fronteira de isolamento e modelo de ameaça](imagens/isolamento-bwrap.svg)

O agente é tratado como possivelmente hostil. Ele lê páginas, issues, logs e
documentos, e um texto preparado ali (injeção de prompt) faz um agente
comum agir contra o usuário. Por isso a pergunta que decide cada caso é: o
que o agente grava pode rodar depois fora do isolamento? Se pode, o jangada
confere antes (o `restaurar` recompõe o comando, o `jangada-validar` lê as
regras da base, a atualização manual mostra os commits) ou recusa (o
`install.sh` não instala da cópia de trabalho). O isolamento não protege
contra falha do próprio bubblewrap nem do kernel.

A proteção é contra escrita, não contra leitura. O isolamento não garante que
o agente só conheça os dados do projeto:

- **Arquivos.** Desde 30/10/2026 a pasta pessoal começa vazia (veja Casa
  mínima): documentos, outros projetos, o histórico do shell e o
  `~/.Renviron` ficam fora de alcance. O resto do disco (`/etc`, `/mnt`,
  outros discos) segue legível, e o `.env` de outro projeto fora da pasta
  pessoal também.
- **Rede.** Não há namespace de rede próprio: o agente fala com a internet e
  com os serviços locais da máquina. O que ele lê, pode enviar.
- **Ambiente.** Desde 30/10/2026 o ambiente é mínimo (seção "Ambiente
  mínimo"): passa uma lista explícita, e sai todo nome que parece credencial.
  O valor de um segredo exportado com nome comum (`MEU_BANCO=senha`) não é
  inspecionado: ele sai porque não está na lista, e volta se alguém o puser
  em `JANGADA_ISOLAR_AMBIENTE_MANTER`.
- **Keyring.** O agy guarda o login no `org.freedesktop.secrets`. Desde
  30/10/2026 o proxy do D-Bus só libera itens de
  `JANGADA_ISOLAR_KEYRING_ITEM` (seção "Keyring por item"); sem ele, o
  keyring fica fechado e o agy sem login, com aviso.
  `JANGADA_ISOLAR_KEYRING=servico` volta a liberar o serviço inteiro, também
  com aviso. O keyring só é ligado quando o agy é um dos provedores
  concedidos.

## Limites conhecidos

Desde 30/10/2026 conversas, memória e dados de execução do Claude e do agy
ficam numa pasta própria de cada sessão (seção "Dados por sessão dos
provedores"). O que continua compartilhado está listado lá: o login da
conta concedida, os metadados de projetos do `~/.claude.json` (somente
leitura) e os arquivos soltos da raiz do `~/.claude`.

Um repositório aninhado criado no worktree e registrado no índice leva
sua própria configuração. Um `git status` executado fora do isolamento
poderia carregá-la. Por isso os scripts do jangada usam `jangada_git_seguro`
para consultar pastas de agentes.

## O Orca e a pasta da tarefa

O `jangada-orca` registra no Orca só a pasta principal do projeto. O Orca roda
Git fora do isolamento nas pastas que conhece. Com o clone da tarefa registrado
como repositório, o Orca 1.4.329 executou fora do isolamento um filtro posto no
`.git/config` de um repositório embutido, ao listar os arquivos alterados. O
agente grava esse arquivo, então registrar o clone daria a ele execução fora
(regra 9 do `AGENTS.md`). As abas das tarefas nascem na pasta principal e só
anexam à sessão do tmux. Não registre a pasta de uma tarefa no Orca à mão.

A raiz vem de `coordenadores/` ou da cópia protegida em `revisoes/`, que o
agente não alcança, e pasta dentro de `JANGADA_WORKTREES` é recusada.

No modo padrão, a casa mínima e o `XDG_RUNTIME_DIR` próprio deixam os soquetes
do Orca de fora, e o ambiente mínimo tira as variáveis `ORCA_*`. Se o
`~/.config/orca/linux-orca-cli-shim` está no `PATH` de quem abre, a pasta
aparece dentro, somente leitura, com os dois scripts que chamam o programa.
`JANGADA_ISOLAR_CASA=inteira` mostra `~/.config/orca` inteiro, com os
soquetes, e `JANGADA_ISOLAR_AMBIENTE=herdado` passa as `ORCA_*`: com o Orca
aberto, não use esses modos.

## Decisão de isolar

Desde a correção P0 o isolamento é obrigatório para todos os agentes, na
abertura e na restauração. `--sem-isolar` e `JANGADA_AGENTE_ISOLAR=0`, na
configuração ou no perfil, são ignorados com aviso.

```mermaid
flowchart TD
    A[jangada-agente] --> B{--sem-isolar ou<br>JANGADA_AGENTE_ISOLAR = 0?}
    B -- sim --> C[aviso: opção ignorada]
    B -- não --> G[comando = jangada-isolar -- agente]
    C --> G
    G --> I[sessão tmux]
```

O prefixo `jangada-isolar --` entra sempre no comando da sessão. O campo
`.isolar` do estado da sessão é só para consulta.

## O que o jangada-isolar monta

```mermaid
flowchart TD
    A[jangada-isolar -- COMANDO] --> B{ja_isolado?}
    B -- sim --> X[exec COMANDO direto]
    B -- não --> P{JANGADA_AGENTE_ISOLAR = 0?}
    P -- sim --> V[aviso: opção ignorada]
    V --> C{bwrap instalado?}
    P -- não --> C
    C -- não --> F[recusa, código 1]
    C -- sim --> D[base: / somente leitura,<br>/tmp e PID próprios]
    D --> E[sockets de /run ocultos,<br>/run/user e XDG_RUNTIME_DIR vazios,<br>D-Bus pelo proxy filtrado]
    E --> G[graváveis: pasta, ~/.claude,<br>estado dos agentes,<br>JANGADA_ISOLAR_ESCRITA;<br>dados do Claude e do agy por sessão]
    G --> H[somente leitura por cima:<br>config do Claude, bin do agy,<br>config e hooks do git]
    H --> I[ocultos: .ssh, .gnupg,<br>chaves de nuvem, navegador,<br>keyring, cliphist]
    I --> J[remove TMUX, SSH_AUTH_SOCK,<br>HYPRLAND_*, WAYLAND_DISPLAY;<br>define JANGADA_ISOLADO=1]
    J --> K[exec bwrap]
```

A ordem importa: o bubblewrap aplica as montagens na sequência, e cada uma
vale por cima das anteriores. Por isso os graváveis vêm antes e o que precisa
ficar somente leitura dentro deles vem depois.

| Camada | O que entra | Por quê |
|---|---|---|
| Base | `/` somente leitura, `/dev`, `/proc`, `/tmp` próprio, `--unshare-pid`, `--die-with-parent` | um `rm` no `/tmp` não apaga os temporários do sistema; o agente não vê nem mata os processos da sessão, e o que ele deixou rodando morre com ele |
| `/run` | Docker, containerd, podman, tailscale, sshd local e D-Bus do sistema ocultos | esses sockets dão root ou mudam a máquina |
| `/run/user` e `XDG_RUNTIME_DIR` | `/run/user` inteiro coberto por uma pasta vazia em memória, com ou sem `XDG_RUNTIME_DIR`, e a pasta dele também vazia; o D-Bus da sessão volta pelo `xdg-dbus-proxy`, que só deixa falar com `org.freedesktop.Notifications` e, com o agy instalado, `org.freedesktop.secrets` | some o socket do Hyprland (`hyprctl dispatch` rodaria comando fora), do Wayland, do gpg-agent e do systemd do usuário, mesmo com `XDG_RUNTIME_DIR` vazio ou fora de `/run/user`; sem ele, o agente fica sem D-Bus; o agy lê o login do keyring e os hooks avisam pelo `notify-send` |
| Graváveis | pasta da tarefa, `~/.claude` (ou `CLAUDE_CONFIG_DIR`), a pasta da sessão no lugar de `agentes/` e os três históricos dela (`validar.jsonl`, `eventos-agentes.jsonl` e `delegacoes.jsonl`, montados sobre os nomes da raiz; veja [registros da sessão](#registros-da-sessão)), e o que estiver em `JANGADA_ISOLAR_ESCRITA`; por cima, as pastas de dados do Claude e a pasta do agy vêm de `provedores/` do estado, uma por sessão | o resto do estado (barra, marcas das migrações, históricos comuns) alimenta código que roda fora; uma sessão não lê nem altera o histórico ou a conversa de outra |
| Camada temporária | `~/.cache`; do Claude, `shell-snapshots`, `session-env` e `ide`; do agy, `bin`, `agents`, `builtin` e `updater` | o agente lê o conteúdo de fora, e o que grava some no fim (sobreposição do bwrap; sem suporte, o agente recebe uma pasta vazia em memória, e o `bin` do agy, somente leitura). O agy regrava o `agentapi` antes de cada comando, e o que ele regrava dentro não roda fora |
| Somente leitura | do Claude: `settings*.json`, `CLAUDE.md`, `commands`, `agents`, `skills`, `hooks`, `plugins`, scripts soltos; clones do AUR | tudo isso define comando ou instrução que valeria numa sessão aberta fora |
| Git | a sessão é um clone próprio, com refs, índice e objetos novos dentro da pasta dela; os objetos da raiz entram somente leitura, numa pasta calculada pela raiz da cópia protegida e nunca lida do clone ([objetos emprestados](#objetos-emprestados)), e a raiz e as outras sessões não aparecem (na casa inteira, aparecem somente leitura); no clone e direto no repositório, `config`, `hooks`, `commondir`, `config.worktree`, `worktrees`, `modules` e o `alternates` ficam somente leitura; numa sessão antiga em worktree, o `.git` comum inteiro somente leitura, liberados `objects`, o gitdir do worktree e, das refs e dos `logs`, só a pasta do ramo da sessão (`refs/heads/agente`) e a das cópias do `reverter` (`refs/heads/backup`) | um agente não move o ramo de outro nem grava objeto na raiz ou noutra sessão; `core.fsmonitor`, hooks, `commondir` e um `alternates` trocado rodariam fora ou trariam objetos de fora no próximo `git status` |
| Ocultos | `.ssh`, `.gnupg`, `.password-store`, `.aws`, `.azure`, `.kube`, `.docker`, `.netrc`, `.git-credentials`, `gh`, `rclone`, `gcloud`, `op`, `sops`, Bitwarden, `.vault-token`, `.pgpass`, `.my.cnf`, `.pypirc`, perfis de navegador e do Thunderbird, keyrings, kwallet e o banco do `cliphist`; `JANGADA_ISOLAR_OCULTAR` troca a lista. A pasta `painel-chave` do estado, com o token do `jangada-painel`, a `sessoes` e a `encerradas`, com os registros de cada sessão, a `revisoes`, com as revisões feitas fora do isolamento, e as `fotos` e `integracoes`, com as árvores da entrega que o `jangada-validar` e o `--integrar` extraem fora dele, ficam ocultas sempre; das fotos, só a escolhida em `JANGADA_ISOLAR_FOTO` volta ao revisor, somente leitura | segredos e o histórico da área de transferência; o painel responde a quem alcança a porta, e o agente isolado alcança; a aprovação que o `--integrar` aceita não pode ser escrita pelo agente revisado; as árvores da entrega trazem os links versionados dela e por isso ficam fora de `revisoes`, onde o `jangada-isolar` recusa link |
| Atendente da revisão | numa sessão de agente com cópia em `revisoes/SESSAO.json`, a pasta do soquete do atendente, somente leitura, em `/tmp/.jangada-atendente` (`JANGADA_VALIDAR_SOQUETE`) | o agente pede a revisão a um processo de fora, mas não troca nem apaga o soquete |

Para ver os argumentos sem abrir nada: `jangada-isolar --mostrar -- true`.
O `--mostrar` não abre o atendente.

## Registros da sessão

Com `JANGADA_SESSAO=X` e `sessoes/X` no estado, o `jangada-isolar` monta essa
pasta, gravável, no caminho de `agentes/`, e monta os três históricos da sessão
(`sessoes/X/validar.jsonl`, `sessoes/X/eventos-agentes.jsonl` e
`sessoes/X/delegacoes.jsonl`) por descritor (`--bind-fd`) sobre os caminhos
homônimos da raiz do estado. Nenhum caminho muda para os comandos nem para os
hooks de dentro, e nada das outras sessões, dos históricos comuns, de
`projetos/` nem de `runtime/` aparece.

- **Sessão antiga:** sem `sessoes/X` e com `agentes/X.json`, a sessão vê
  `agentes/` e os três históricos comuns graváveis até ser encerrada.
- **Sem sessão:** sem `JANGADA_SESSAO`, ou com um nome sem registro (o revisor
  Codex usa `revisao-codex-SESSAO`), `agentes/` é uma pasta vazia, gravável só
  em memória, e os três históricos vêm de arquivos vazios em
  `$JANGADA_ESTADO/provedores/historicos/efemera-PID` (0700, oculta a todo
  isolamento, apagada na saída e recolhida na próxima abertura após `SIGKILL`).
  Vale para revisores, cota, catálogo e confiança do agy. As duas travas comuns
  de `agentes/` não entram: quem as toma é o `jangada-delegar`, fora desse
  isolamento, antes de chamar o agy.
- **Pastas da chamada:** a pesquisa e a leitura pelo agy gravam
  `pesquisa-*` e `apoio-runtime-*`. O `jangada-delegar` cria as duas antes, na
  pasta da sessão que chamou ou em `agentes/`, e passa os caminhos em
  `JANGADA_ISOLAR_REGISTROS`. Só elas aparecem. A variável é recusada com
  `JANGADA_SESSAO`, sem a chave `delegacao-*` da chamada, com link ou com outro
  nome. A `apoio-runtime-*` é apagada no fim da chamada.
- **`sessoes/` e `encerradas/` ocultas:** em todo isolamento são pastas vazias,
  somente leitura. São criadas antes, com 0700, para não aparecerem se nascerem
  com a sessão aberta. Uma sessão aberta por versão anterior à que as oculta as
  vê até ser reaberta.
- **Travas:** `.agy-execucao.lock` (somente leitura) e `codex-economico.lock`
  vêm de `agentes/`, uma a uma, e `local.lock` (somente leitura) vem da raiz do
  estado, todas para valerem entre sessões. São criadas fora, com 0600, abertas
  sem seguir link e montadas por descritor (`--ro-bind-fd` nas somente leitura).
  Precisam ser arquivo regular, do mesmo dono e com uma ligação, também nos
  pontos de montagem em `sessoes/X`. Com `local.lock` somente leitura, o agente
  não grava nem trunca o arquivo; o `jangada-delegar` abre a trava só para
  leitura e recusa o modelo local se o arquivo faltar ou for inválido.
- **Recusa, sem volta a `agentes/`:** `sessoes/X` que seja link, arquivo, de
  outro dono ou sem permissão; `sessoes/` ou `agentes/` como link;
  `JANGADA_SESSAO` vazia ou inválida; trava inválida; histórico em `sessoes/X/`
  que seja link, FIFO, diretório, de outro dono ou com mais de uma ligação (a
  recusa nomeia o arquivo e a pasta, sem apagar nem consertar); entrada ou saída
  padrão aberta num registro ou histórico comum de outra sessão.
- **Limite:** uma sessão antiga grava em `agentes/` e pode apagar e
  recriar uma trava. Quem já está aberto fica com o arquivo antigo, e a trava
  deixa de valer entre os dois.

## O atendente da revisão

Dentro do isolamento, `revisoes/` é uma pasta vazia, e o que o
`jangada-validar` gravasse ali sumiria no fim. O que ele grava no estado
(`agentes/`, `validar.jsonl`) o agente também edita. Por isso a revisão de
uma sessão de agente roda fora, pedida pelo soquete.

- **Quando abre:** no perfil `agente`, fora de outro isolamento, sem
  `JANGADA_ISOLAR_FOTO`, com `JANGADA_SESSAO` válida e
  `revisoes/SESSAO.json` presente e sem ser link. O revisor que o validar
  chama não abre outro atendente.
- **Onde fica:** um processo python fora do bwrap, com o soquete numa pasta
  0700 em `$XDG_RUNTIME_DIR/jangada-isolar/atendente-*`; sem
  `XDG_RUNTIME_DIR`, o atendente não abre. A pasta entra no bwrap somente
  leitura em `/tmp/.jangada-atendente`.
- **O que o agente pode pedir:** só a revisão do sha da cabeça, com a
  resposta ao parecer anterior. O `jangada-validar` de dentro lê o `HEAD` e
  manda o sha e, se houver, o texto de `--resposta`. Com `--forcar`,
  `--pular-local`, `--revisor`, `--modelo`, `--esforco`, `--base`,
  `--reverter-se-limite` ou `--atendido`, sai com 1 sem falar com o
  atendente. `--metricas` roda dentro, como antes.
- **O que o atendente aceita:** uma linha com o sha de 40 caracteres
  hexadecimais e, depois dela, a resposta: até 8 KiB de UTF-8 válido, sem
  caracteres de controle além da quebra de linha (tabulação também é
  recusada). O resto recebe `RECUSADO`. Um pedido por vez na sessão; outro,
  enquanto o primeiro roda, recebe `OCUPADO`. O sha e a resposta seguem como
  argumentos separados, sem shell, para
  `jangada-validar --atendido SHA --resposta TEXTO`; a resposta entra no
  pedido ao revisor como texto. Nenhum comando ou caminho do pedido é
  executado.
- **O que roda fora:** o `--atendido` lê a sessão, a base, o revisor, o
  modelo e o esforço de `revisoes/SESSAO.json` e o limite de rodadas do
  ambiente do atendente (`JANGADA_VALIDAR_RODADAS`). Ele recusa o sha que não
  for a cabeça do ramo da sessão, lida com o git blindado, a pasta que não
  estiver nessa cabeça e a pasta com alteração sem commit. Essas recusas vêm
  depois do `ACEITO`: o atendente só confere o formato, e quem conhece o ramo
  e a pasta é o `--atendido`, que sai com 1 e diz o motivo. A pasta com
  alteração sem commit é recusada porque a revisão vale para exatamente
  aquele sha: faça commit e peça de novo. Depois tira a foto
  em `fotos/`, roda a verificação local e o revisor sob a trava de
  `revisoes/travas/`, e grava parecer, contexto, marca e linha de
  `validar.jsonl` em `revisoes/`. O sha já revisado contra a mesma base
  devolve o parecer gravado, sem chamar o revisor e sem gastar rodada, salvo
  a contestação: REVISAR do revisor com `--resposta` que esse sha ainda não
  recebeu vai ao revisor e gasta rodada
  ([validação](ciclo-da-tarefa.md#validação-da-entrega)).
- **Erros do revisor:** a rodada em que o revisor falha ou vence o prazo
  (`JANGADA_VALIDAR_PRAZO`) não grava parecer e não conta no limite. O
  `--atendido` conta os erros seguidos em `revisoes/validacao-SESSAO.erros`;
  no terceiro, e nos pedidos seguintes, sai com 1 e "o revisor falhou 3
  vezes seguidas; peça ao coordenador". A rodada com parecer, inclusive a
  reprovada na verificação local, apaga a contagem. O coordenador libera
  apagando o arquivo ou rodando o validar fora, e o `jangada-agente-fim`
  o apaga no encerramento.
- **A resposta:** o texto do parecer e o código de saída voltam pelo soquete
  como dado; o validar de dentro só os imprime.
- **Sem atendente** (isolar antigo, sessão sem cópia protegida, sem
  `XDG_RUNTIME_DIR`, soquete ausente ou sem resposta em 10 s): o validar de
  dentro sai com 1 e a mensagem "revisão fora do isolamento indisponível;
  peça ao coordenador", sem gravar nada. Não há variável que leve a revisão
  para dentro: o agente define as variáveis de dentro.
- **Fim:** o atendente sai quando o `jangada-isolar` acaba, mesmo morto por
  KILL (confere o pai a cada segundo), e encerra a revisão e a execução em
  curso: SIGTERM nas duas, até 3 s, e SIGKILL. Também apaga os soquetes que
  criou e a pasta quando a abertura falha ou é interrompida antes de servir.
- **Com política de projeto:** o atendente lê `revisoes/SESSAO.json` uma vez,
  na partida. Se o registro traz política e o atendente não abre, inclusive
  por política que não confere, o `jangada-isolar` sai com 1 e a sessão não
  abre. Com regras em `executar`, ele cria também o `rodar.sock`
  ([execução pela política](#execução-pela-política)); com `mediacao`, o
  `perguntar.sock` ([perguntas](#perguntas-ao-coordenador)).

## A marca de isolamento

`ja_isolado` em `bin/jangada-isolar` só aceita a marca quando as duas coisas
valem: `JANGADA_ISOLADO` no ambiente e o ponto de montagem
`/tmp/.jangada-isolado` em `/proc/self/mountinfo`. Qualquer processo cria um
arquivo no `/tmp`, mas só quem monta cria um ponto de montagem; por isso a
variável herdada não basta para pular o isolamento.

## Perfis, rede e credenciais dos provedores

O `jangada-isolar` tem três perfis, escolhidos por `JANGADA_ISOLAR_PERFIL`:

| Perfil | Rede | Login e chaves dos provedores | Quem usa |
|---|---|---|---|
| `agente` (padrão) | a da máquina | só os dos provedores concedidos | `jangada-agente`, `jangada-delegar`, revisores |
| `verificacao` | nenhuma (`--unshare-net`) | ocultos | `lintr` e `.jangada/validar.sh` no `jangada-validar` |
| `verificacao-rede` | a da máquina | ocultos | `.jangada/validar.sh` com `JANGADA_VALIDAR_REDE=1` |

Fora do perfil `agente` somem `~/.claude`, `~/.claude.json`, `~/.codex`,
`~/.gemini` e as variáveis `ANTHROPIC_*`, `OPENAI_*`, `GEMINI_*`, `GOOGLE_*`,
`CLAUDE_*`, `CODEX_*`, `AGY_*` e `ANTIGRAVITY_*`, e o D-Bus não é ligado.
Perfil desconhecido é recusado. Dentro de uma sessão já isolada, o perfil
`agente` roda direto. Os perfis de verificação criam outro isolamento para
retirar as credenciais e aplicar sua política de rede.
`JANGADA_AGENTE_ISOLAR=0` não desliga o isolamento em nenhum perfil.

### Provedores concedidos

No perfil `agente`, desde 30/10/2026, o agente só recebe o login dos
provedores concedidos à sessão. Os outros somem como no perfil de
verificação: pastas (`~/.claude`, `~/.claude.json`, `~/.config/claude`,
`~/.codex`, `~/.gemini`) e variáveis da família. Concedidos são:

- o provedor principal: o de `--provedor` (`claude`, `codex`, `agy` ou
  `nenhum`) ou, sem a opção, o nome do comando (`claude`, `agy`, `codex` ou
  `jangada-codex`). Outro comando (um `bash`, o `Rscript`) não recebe login;
- o destino da delegação, com `--delegar DESTINO`, resolvido pela mesma
  regra do `jangada_delegacao` (o Claude delega ao agy ou ao próprio Claude;
  o Codex, ao agy). O `jangada-agente` e o `jangada-agentes` passam o
  `--delegar` da sessão;
- o Codex, quando `JANGADA_CODEX_ECONOMICO_MODELO` ou
  `JANGADA_CODEX_PRINCIPAL_MODELO` estão definidos;
- os de `JANGADA_ISOLAR_PROVEDORES`, separados por `:`.

Nome desconhecido em qualquer dessas fontes é recusado. A lista vai ao
agente em `JANGADA_ISOLAR_CONCEDIDOS`; dentro da sessão, o `jangada-isolar`
recusa abrir o comando de um provedor que não está nela, em vez de abri-lo
sem login. O `jangada-delegar` abre o agy com `--provedor agy`.

Numa sessão aberta com o projeto num [provedor só](provedor-unico.md), só o
provedor congelado em `revisoes/SESSAO.json` é concedido:

- `--delegar`, `JANGADA_ISOLAR_PROVEDORES` e os modelos do Codex econômico não
  acrescentam nenhum;
- comando ou `--provedor` de outro é recusado, e `--provedor nenhum` continua sem
  login;
- `JANGADA_ISOLAR_KEYRING=servico` vale como `itens`, com aviso, porque abriria o
  login dos outros;
- somem também `~/.codex`, quando `CODEX_HOME` aponta para outra pasta, e as
  cópias `~/.claude.json*`.

A cópia só é lida fora do isolamento, pela marca montada: dentro, `revisoes/` é
uma pasta vazia que o agente grava. Cópia ilegível recusa a abertura, e também a
que traz `modo_unico` malformado ou de outra sessão. Só a sessão do modo usa
`nucleo/modos.py` e `delegacao/modelos.py`: sem eles, as outras abrem. Antes de a cópia existir, o
`jangada-agente` passa o provedor em `JANGADA_ISOLAR_UNICO` às consultas da
abertura; a variável só restringe.

Com o agy concedido e o catálogo de contas, só a pasta da conta escolhida é
montada; as outras contas do catálogo ficam vazias.

Não há política de rede nem intermediário de credenciais: o agente fala com
qualquer destino. Um agente desviado por injeção de prompt consegue enviar
para fora o login que recebeu. Um intermediário (processo fora do
isolamento que guarda as chaves e assina as chamadas) fecharia isso, mas
depende de cada cliente aceitar um endereço de API próprio e fica fora do
que o jangada faz hoje. Reduz o dano: usar login de assinatura em vez de
chave de API com cobrança por uso.

## Dados por sessão dos provedores

Desde 30/10/2026 cada sessão de agente tem conversas, histórico, memória e
dados de execução próprios. A pasta fica em
`$JANGADA_ESTADO/provedores/<provedor>/<sessão>`, com permissão 0700, e
`<provedor>` é `claude` ou `agy-<conta>` (`agy-principal` sem catálogo). A
chave é o `JANGADA_SESSAO`; sem ele, a execução é efêmera
(`efemera-<pid>`) e a pasta é apagada na saída. Se o processo morrer por
SIGKILL, a pasta efêmera fica e é apagada na próxima abertura de agente,
não antes. O `jangada-delegar` chama o agy sem sessão e lê o log e a
conversa depois que ele sai; por isso passa `JANGADA_ISOLAR_DADOS` com uma
chave `delegacao-<pid>-<uuid>-<n>` própria de cada chamada, com o PID do
`jangada-delegar`, e apaga a pasta no fim. O
`jangada-isolar` só aceita essa variável sem `JANGADA_SESSAO` e com esse
prefixo, e uma sessão com nome `delegacao-*`, `confianca-*` ou `efemera-*` vira efêmera,
para não cair na pasta de outra. Depois de SIGKILL no `jangada-delegar`, a
pasta da chamada é apagada na próxima abertura de agente, desde que esse PID
não exista mais e nenhum processo vivo a tenha recebido em
`JANGADA_ISOLAR_DADOS` (um `jangada-isolar` órfão, que o `timeout` da chamada
ainda encerra no prazo). Esse agy órfão continua com a trava de execução e
impede outra delegação agy até sair. Fechar a janela do `jangada-delegar`
(SIGHUP) não deixa órfão: o sinal é repassado ao `timeout` e a pasta é
apagada na saída. Se o PID for reaproveitado por outro processo, a pasta
espera até ele sair. A oferta de confiança do agy com catálogo faz o mesmo com a
chave `confianca-<pid>-<hex>`, aceita só com `--conta` e recusada com
`JANGADA_ISOLADO`: lê a cópia do `settings.json` depois que o agy sai e apaga
a pasta (veja [ciclo da tarefa](ciclo-da-tarefa.md)). Uma pasta do formato anterior (`delegacao-<uuid>-<n>`, sem
PID) não é tocada e continua sendo apagada à mão. A pasta `provedores/` inteira fica oculta dentro de qualquer
isolamento, assim como `codex/`, com as pastas do Codex por sessão.

**Trava da pasta.** A preparação da pasta de dados fora do bwrap (cópias,
pastas criadas e origens das montagens) roda sob uma trava exclusiva por
provedor e sessão, em `provedores/.travas/<provedor>/<sessão>`, que nenhum
isolamento monta. O `jangada-isolar` toma a trava antes de ler ou gravar a
pasta e a segura até o bwrap sair. Sem ela, o agente de uma abertura viva,
que grava na mesma pasta, poderia trocar um arquivo ou uma subpasta por link
no meio da preparação de outra abertura da mesma sessão e desviar a gravação
ou a montagem. A segunda abertura espera até 5 s e, com a primeira ainda
viva, recusa dizendo a sessão e o provedor em uso; feche a outra abertura e
abra de novo. Abertura sem Claude nem agy concedido (por exemplo,
`jangada-isolar -- jangada-validar`) não prepara pasta de dados e não espera.
Trava que é link, que não abre ou que muda durante a espera impede a
abertura. O `settings.json` e o `cache/onboarding.json` do agy entram por
troca de nome a partir de um temporário em `.travas/<provedor>/`, sem seguir
link no destino. Cada sessão persistente deixa um arquivo vazio por
provedor em `.travas`. Nas chaves `efemera-*`, `delegacao-*` e
`confianca-*` a trava é apagada na saída; a que sobra de um SIGKILL sai na
próxima abertura de agente, com o PID morto, sem pasta de dados e com a
trava livre. Com a trava obtida, e no mesmo prazo de 5 s, a abertura ainda
confere em `/proc/*/mountinfo` que nenhum processo vivo tem a pasta, ou parte
dela, montada: cobre o bwrap que sobra por alguns instantes quando o
`jangada-isolar` morre por SIGKILL e a sessão aberta por versão sem trava.
A comparação usa o dispositivo e o caminho dentro do sistema de arquivos do
mountinfo, não o ponto de montagem, e vale com `/home` em outro sistema de
arquivos ou subvolume. Montagem que continua recusa a abertura dizendo o PID;
falha ao ler o `/proc` também recusa.

**Claude.** A pasta do Claude (`~/.claude` ou `CLAUDE_CONFIG_DIR`) continua
gravável, porque o login (`.credentials.json`) é regravado por troca de
arquivo na própria pasta. Por cima, cada pasta de primeiro nível que não é
configuração, login ou temporária (`projects`, `file-history`, `sessions`,
`todos`, `plans`, `paste-cache`, `jobs`, `logs`, `agent-memory` e qualquer
outra que já exista) e o `history.jsonl` vêm da pasta da sessão. Se uma
delas for link, o isolamento recusa abrir.

**agy.** A pasta do CLI (`~/.gemini/antigravity-cli` ou a da conta) vem
inteira da pasta da sessão. Voltam por cima: o token da conta, gravável
para a renovação; o `installation_id`, somente leitura; uma cópia nova do
`settings.json` e do `cache/onboarding.json` a cada abertura; `agents`,
`builtin`, `updater` e `bin` em camada temporária. Uma mudança do agy no
`settings.json` (por exemplo, confiar numa pasta) vale só dentro da sessão.
O `cache/onboarding.json` é a marca de que o assistente inicial do agy (tema
e termos de uso) foi concluído na conta; o resto de `cache/` não vem. Se ele
for link, estiver numa `cache/` que é link, não for arquivo regular ou passar
de 4 KiB, ele não é copiado e um aviso sai: uma sessão nova abre sem ele, e
o agy mostra o assistente; uma sessão que já existia mantém a própria cópia,
que não é apagada. Link em `cache/` nos dados da sessão faz o isolamento
recusar abrir quando há cópia a fazer. Os itens soltos do
`~/.gemini` que guardam conversa ou login de outro cliente (`antigravity`,
`tmp`, `history`, `projects.json`, `oauth_creds.json`,
`google_accounts.json`) ficam ocultos.

**Codex.** Já tinha pasta por sessão em `$JANGADA_ESTADO/codex`, com o
`auth.json` somente leitura. A pasta da sessão é montada no lugar do
`CODEX_HOME` (ou `~/.codex`), sem mudar a variável.

**Caminhos alternativos.** `CLAUDE_CONFIG_DIR` é respeitado e precisa ser
absoluto; relativo, com o Claude concedido, o isolamento recusa. As
variáveis de caminho do agy (`ANTIGRAVITY_GEMINI_DIR`,
`ANTIGRAVITY_APP_DATA_DIR`, `ANTIGRAVITY_CONFIG_REL_DIR`,
`ANTIGRAVITY_EXECUTABLE_DATA_DIR`, `GEMINI_DIR`) são recusadas com o agy
concedido, porque a separação por sessão só foi conferida na pasta padrão.
A exceção é `ANTIGRAVITY_APP_DATA_DIR` apontando para a própria pasta padrão:
o agy a define assim nos comandos que roda, e a delegação feita de dentro de
um coordenador agy a herda. Nesse caso a variável sai do ambiente e a
execução segue; qualquer outro valor continua recusado.

**Restauração.** Abrir de novo a mesma sessão monta a mesma pasta, e o
cliente retoma a própria conversa. Sessões registradas antes de 30/10/2026
recebem, na primeira abertura, uma cópia da própria conversa: do Claude, a
pasta de `projects` com o nome codificado da pasta da sessão; do agy, os
arquivos do id gravado em `.conversa` no registro. O histórico global não é
copiado, e as conversas antigas ficam onde estão.

**O que continua compartilhado dentro da conta concedida:**

- login do Claude (`.credentials.json`, `.device-keys.json`) e o token do agy
  da conta; quem recebe o provedor recebe esse login, como antes;
- o `auth.json` do Codex, somente leitura;
- `~/.claude.json`, somente leitura, com metadados de todos os projetos
  (última sessão, primeiro pedido, ferramentas liberadas, servidores MCP);
- arquivos soltos da raiz do `~/.claude` (`stats-cache.json`, `daemon.*`,
  `.last-*`);
- uma pasta de primeiro nível criada pelo Claude durante a sessão fica
  compartilhada até a próxima abertura, quando passa a vir da sessão.

Caminho de projeto com mais de 200 caracteres não tem transição: o Claude
encurta o nome com um hash que o jangada não reproduz. A conversa antiga
fica onde está. A homologação com os clientes reais fica para depois; o
`testes/dados-provedores.sh` usa um cliente fictício que grava e lê nos
mesmos caminhos.

## Refs do git

Num worktree, o agente grava só na pasta de refs do próprio ramo. Como todas
as sessões usam `refs/heads/agente/`, uma sessão consegue mover o ramo de
outra. O git cria o `.lock` ao lado da ref, então liberar um arquivo só não
funciona. A defesa fica na integração: o `--integrar` só aceita o commit e a
árvore que a revisão de fora aprovou, e um ramo movido volta a ser revisado.
Repositório com refs em reftable guarda tudo numa pasta só; ali o
`jangada-isolar` recusa abrir o worktree e mostra o comando de conversão.

## Dono do .git

Numa pasta sem git, o agente pode gravar um arquivo `.git` que aponta para
outro repositório. Antes de criar ou montar qualquer coisa, a
`jangada_git_da_pasta` (`bin/jangada-config`) confere se o git achado
pertence à pasta. Usam a função o `jangada-isolar`, o `jangada-agente` (antes
de clonar, criar ramo ou abrir direto) e a restauração.

A raiz é a primeira pasta, da aberta para cima, que tem `.git`. O `.git` dela
tem de ser pasta ou arquivo regular; link é recusado. O git é aceito em três
casos:

| Caso | Prova |
|---|---|
| repositório comum, clone ou repositório nu (`proj/.bare`) | o gitdir e o `.git` comum são o `.git` da raiz, ou os dois ficam dentro da pasta aberta |
| worktree | o gitdir está em `worktrees/` do `.git` comum, e o arquivo `gitdir` dele aponta para o `.git` da raiz |
| submódulo | o `core.worktree` do destino é a raiz; com sparse-checkout, o git guarda essa chave no `config.worktree` |

Nos dois últimos, a prova está no destino, que o agente não grava.

- Nenhum link é aceito dentro do `.git` comum nem do gitdir, em nível algum. O
  git que roda fora do isolamento segue o link: o `git worktree prune` do
  `jangada-agente` chega a apagar o conteúdo da pasta apontada. Se a busca não
  consegue ler uma pasta do `.git`, a abertura também é recusada.
- A exceção são as pastas `hooks`, que o git não grava. Dentro da `hooks` da
  raiz, link é livre; ela mesma pode ser link para uma pasta do próprio
  repositório (a sessão em clone abre, mas direto no repositório o `bwrap`
  recusa montar sobre o link). Nas `hooks` de `modules/` e `worktrees/`, vale
  link para arquivo.
- Pasta sem git abre como antes. Um `.git` regular que o git não lê é
  ignorado, e nada de fora é montado.
- O `--p3` e o perfil do implementador não montam o git de fora e não passam
  por esta conferência.

A recusa sai com código 1 e diz para onde o `.git` leva. Se você não criou
esse `.git` ou esse link, apague-o. Os comandos abaixo registram a pasta no
destino, e com um `.git` forjado entregariam ao agente o repositório de outro
projeto. Rode-os só se o destino mostrado for mesmo o desta pasta:

| Situação | Comando |
|---|---|
| `git init --separate-git-dir`, que não deixa prova no destino | `git config --file DESTINO/config core.worktree RAIZ` |
| worktree movido à mão | `git -C RAIZ worktree repair` |

Usos legítimos de link que passam a ser recusados, e a saída:

| Link | Saída |
|---|---|
| `HEAD` como link simbólico, a forma antiga do git | `git symbolic-ref HEAD "$(git symbolic-ref HEAD)"`, que troca o link por arquivo |
| `objects`, ou parte dele, em outro disco | pasta de objetos citada em `objects/info/alternates`, declarada em `JANGADA_ISOLAR_CASA_LER` se ficar na pasta pessoal ou no `/tmp` ([objetos emprestados](#objetos-emprestados)), ou o outro disco montado no lugar (`mount --bind`) |
| `info/exclude` apontando para um arquivo pessoal | `core.excludesFile` na configuração global do git |

Limites:

- Um registro velho vale como prova. Se um worktree foi apagado à mão, sem
  `git worktree prune`, ou se um submódulo removido deixou a pasta em
  `.git/modules`, um `.git` forjado no mesmo caminho é aceito e abre aquele
  repositório.
- A conferência vale para o momento da abertura. Outra sessão já aberta na
  mesma pasta pode trocar um caminho entre a conferência e a montagem.
- Num repositório nu, o arquivo `.git` da pasta segue gravável na sessão. Um
  `.git` trocado ali é recusado na abertura seguinte, mas o git que você roda
  fora do isolamento o segue.
- A busca de links cobre o `.git` comum inteiro. Um link deixado no gitdir de
  um worktree bloqueia também o repositório e os outros worktrees dele, até ser
  apagado; a mensagem diz qual é.
- O `objects/info/alternates` tem regras próprias, na seção seguinte.

## Objetos emprestados

O `objects/info/alternates` diz ao git em que outras pastas procurar objetos. O
arquivo entra somente leitura, mas `objects` e `objects/info` são graváveis: o
agente renomeia uma delas e põe outra no lugar. O `.git` e o que há direto nele
(`config`, `hooks`, `commondir`, `worktrees`, `modules`) são pontos de montagem
e não saem do lugar. Até 26/12/2026 a reabertura montava as pastas citadas no
arquivo; com um link chamado `objects`, qualquer pasta, inclusive uma com
soquete de fora.

| Pasta aberta | O que é montado | O que é conferido |
|---|---|---|
| clone de sessão (`JANGADA_WORKTREES/REPO/NOME`) | `objects` do `.git` comum da raiz, resolvida e conferida como na criação do clone | o arquivo é regular, tem uma ligação e está vazio ou só com essa linha |
| repositório direto, ou qualquer outro | nada | cada alvo, resolvido, já aparece no isolamento |
| sessão antiga em worktree | nada, como antes | nada, como antes |

A raiz vem da cópia protegida `revisoes/SESSAO.json`, achada pela sessão ou, sem
`JANGADA_SESSAO`, pelo caminho do clone. Antes de a cópia existir, na consulta
do catálogo do agy, o `jangada-agente` a informa em `JANGADA_ISOLAR_RAIZ`. O `jangada.raiz`
do clone só confirma, nunca decide. Cópia ilegível, com link ou de outra pasta
recusa a abertura.

No repositório direto, o alvo em outro disco fora da pasta pessoal já aparece,
somente leitura, e abre sem nada a fazer. O alvo na pasta pessoal ou no `/tmp`
precisa ser declarado no `jangada.conf`, que o agente não grava:

```
JANGADA_ISOLAR_CASA_LER=/home/u/guarda/objects
```

Sem isso a abertura é recusada e a mensagem traz a linha a declarar. Declare só
o caminho que você mesmo gravou: o agente também cria esse arquivo. Só o
primeiro nível é conferido; se o alvo tem `alternates` próprio, declare também a
pasta citada ali.

A mesma conferência do clone vem antes da restauração, do reaproveitamento pelo
`jangada-agente`, do `jangada-validar` e do `jangada-agente-fim`, cujo git roda
fora do isolamento. O encerramento confere de novo depois de parar a sessão. Se
o clone for recusado, a integração para. No encerramento, com a cópia protegida
válida, o dono pode confirmar que a sessão pare e os registros sejam arquivados,
mantendo a pasta inteira, com commits e alterações. Nada dessa pasta é levado
para a raiz. A mensagem diz o que não foi possível ler e qual pasta foi mantida.

### Prazo do Git de fora

O Git dos comandos do Core que lê a pasta do agente passa por
`jangada_git_seguro` no Shell ou por `nucleo/git_seguro.py` no Python,
inclusive quando grava num espelho protegido. Só `rev-parse`, `symbolic-ref`, `show-ref`, `config`,
`check-ref-format`, `version` e `var` têm 60 segundos. Todo outro comando,
inclusive desconhecido, usa 600 segundos. Isso inclui leitura de histórico e
árvore, atualização do índice e gravação dos arquivos do clone. O campo
`JANGADA_GIT_PRAZO`, apenas no `jangada.conf` do dono, substitui o prazo das
operações pesadas por um inteiro positivo em segundos. Valor inválido volta
a 600; valor herdado do ambiente não conta.

O limite de dados por processo é até 4 GiB (`RLIMIT_DATA`), herdado pelos filhos.
Um limite menor já aplicado ao processo é mantido.
Não há limite de espaço de endereçamento: o Git pode mapear pacotes maiores
sem que esses mapeamentos consumam o teto de dados. Ao vencer o prazo, o
grupo recebe TERM e, após dois segundos, KILL. Filhos que restarem também
são encerrados quando o Git sai. Ctrl+C encerra esse grupo antes da saída.
A recusa identifica a pasta; prazo vencido não conta como ref ausente ou
árvore limpa.

O `jangada_git_seguro` mantém os erros e os avisos do Git. Só as consultas que
antes descartavam esses erros usam `jangada_git_consulta`: ela chama o mesmo
executor e publica o erro guardado quando há prazo vencido ou interrupção.
No Python, `consulta=True` preserva esse comportamento. Os executores têm
um teste de paridade das opções, da lista de consultas e dos prazos.

A conferência da pasta acontece uma vez por comando e por pasta, antes do
primeiro Git. O Python chama `conferir_pasta`; o Shell usa
`jangada_git_conferir`. Dentro do isolamento, a raiz e a cópia protegida
ficam ocultas, e a conferência usa a cadeia local de objetos. O espelho
protegido dispensa essa conferência. O executor Python não abre Shell por
chamada: aplica os limites ao filho e encerra seu grupo de processos.
Na abertura, `--clone-novo` dispensa somente a cópia protegida do clone recém-criado pela própria abertura e mantém a conferência da cadeia local.

Em `jangada-agente-fim`, `jangada-agentes` e `jangada-validar`, toda leitura
da raiz usa `jangada_raiz_ler`, com prazo, memória limitada, mensagem que cita
o worktree e `--no-optional-locks`, nos dois modos; `jangada_git_do_dono` fica
para escritas na raiz ou no espelho e leituras do espelho protegido.

`jangada_git_do_dono` aplica as mesmas restrições de configuração, sem prazo
nem limite de memória, nas gravações do dono. `jangada-versao` usa esse
executor para `add`, `commit` e a criação da tag anotada; as leituras têm prazo.
Em `nucleo/entrega_unica.py`, o prazo restante da conferência também limita
o executor Python. A conferência da pasta de objetos da raiz usa
`jangada_git_consulta` e identifica a raiz se a leitura for interrompida.
O fetch de
encerramento leva primeiro o commit do clone ao espelho, com prazo e
conferência do hash, e depois do espelho à raiz, sem prazo. O avanço rápido
na raiz também não tem prazo. Um rebase no clone tem prazo; se interrompido,
o encerramento tenta `rebase --abort`, também com prazo, e recusa a integração
dizendo o resultado e a pasta. A raiz não muda.

Registros antigos e planos usam o leitor por descritor já existente em
`nucleo/`: abre sem bloqueio e sem seguir o último link, confere que o
descritor é regular e limita a leitura a 64 MiB. Os registros em
`sessoes/SESSAO` mantêm o limite de 1 MiB. O hook compila os bytes já
conferidos e usa a mesma leitura para reconhecer o interpretador.
Na medição local da ISO-06b, o hook passou de 31 para 59 ms por gravação e de 12 para 79 ms no início da sessão.

Em raiz rasa ou parcial, o encerramento mantém o fetch direto com prazo, `transfer.fsckObjects=true`,
`JANGADA_GIT_ENVIO`, conferência da ref e confirmação antes de preservar a pasta.

A ISO-06b estende a cobertura aos demais comandos, aos leitores diretos de
arquivos e à busca estática de Git em toda a árvore.

Todo comando do git abre a cadeia inteira de `alternates`, até o `rev-parse`, e
um FIFO em qualquer elo o prende. Por isso a conferência não usa git e vem antes
do primeiro: no clone, contra a cópia protegida; em qualquer pasta, elo a elo,
nos sete níveis que o git 2.98 abre. Elo que não é arquivo regular, ou passa de
64 KiB, recusa. A busca para no primeiro repositório que o git usaria: o FIFO de
um repositório de cima não atrapalha o de baixo, mas um `.git` que o git pula
não o esconde.

As variáveis que levariam o git a outro repositório, índice, refs ou objetos,
como `GIT_DIR` e `GIT_OBJECT_DIRECTORY`, saem do ambiente quando um comando do
Core carrega o `jangada-config`: vale o repositório da pasta, e o agente que o
comando abre também não as recebe. `GIT_CEILING_DIRECTORIES` e
`GIT_DISCOVERY_ACROSS_FILESYSTEM` continuam valendo, na conferência e no git.

Limites:

- Com o agente vivo, o arquivo pode ser trocado entre a conferência e a leitura.
  O git de fora ficaria preso num FIFO, ou traria um objeto de outro repositório
  cujo hash o agente já soubesse. O isolamento não tem esse limite, porque não
  monta nada do clone.
- O git que você roda à mão num repositório direto, ou no clone, segue o
  `alternates` que estiver lá. O `jangada-validar` num repositório direto também;
  dele só se confere que a cadeia é de arquivos regulares.
- Só a cadeia de `alternates` é conferida contra FIFO. Outro arquivo que o git
  abre e o agente grava, como `HEAD`, `index`, um objeto ou um `.gitignore`,
  ainda pode prender o git de fora. Um submódulo ou repositório embutido com
  FIFO no `alternates` também: o `status`, o `diff` e o `add` entram nele.
- Numa sessão antiga em worktree, o agente grava em `objects` da raiz e pode
  criar ali um `alternates`. O isolamento não o monta, mas o git de fora o lê.

## História do clone

O agente grava no `.git` da pasta dele dados que mudam o que o git mostra sem
mudar o hash de nenhum commit. Até 26/12/2026 o ponto de partida da revisão saía
do clone, e um commit podia ficar fora do diff que o revisor lia.

| Dado gravado pelo agente | O que mudava | Tratamento |
|---|---|---|
| `refs/replace`, `info/grafts` | pais e árvore de um commit | ignorados por todo git de fora, no clone, no espelho e na raiz; o `jangada-validar` avisa e segue |
| `objects/info/commit-graph` | pais e árvore de um commit | não é lido (`core.commitGraph=false`) |
| `shallow` | corta a história | no clone, recusa, salvo se a raiz também é rasa; no repositório direto, aviso, e o corte não vale |
| objeto solto trocado | conteúdo de um commit ou arquivo | o fetch para o espelho recalcula o hash; a base vem da raiz, não do clone |
| marcas `assume-unchanged` e `skip-worktree`, tempos e árvores prontas do índice | alteração sem commit fora da revisão e da lista de pendências | os dois comandos refazem o índice num temporário só com modo, blob e caminho e releem os arquivos (`jangada_indice_refazer`); o `jangada-validar` avisa das marcas |
| árvore ou commit de `HEAD` trocado, índice ilegível | alteração sem commit fora da lista de pendências | o `jangada-agente-fim` recalcula o hash do commit e das árvores numa pasta temporária; falha do `git status` conta como alteração |
| `info/attributes`, `info/exclude` | nada do que entra no commit | valem para o que está sem commit, como o `.gitattributes` e o `.gitignore`: arquivo novo citado no `info/exclude` não vai ao revisor, e só entra na base por um commit, que é revisado |

O que cada comando lê, e de onde:

| Leitura | De onde | Por quê |
|---|---|---|
| ponto de partida, aprovação anterior, diff, arquivos, commits, regras da base | espelho, direto ou pela foto, que só tem os objetos dele | o agente não grava ali |
| ponta da base | raiz | no clone, o ramo base é do agente |
| sha do `HEAD` e do ramo, lista do índice, arquivos sem commit | pasta do agente | só existem nela; o conteúdo dos arquivos é gravado direto no espelho |
| base andou, lista do que entra e árvore aprovada, no `--integrar` | espelho | o mesmo dado que o revisor leu |
| `rebase` | clone ou worktree | reescreve o ramo da sessão; o resultado exige revisão nova |
| refs e commits que o encerramento descartaria, alterações sem commit | clone ou worktree | só existem ali; a resposta só decide se há pergunta ao usuário |

A entrega também versiona arquivos que mudariam o pedido ou as gravações do
`jangada-validar`, que rodam fora do isolamento:

| Arquivo da entrega | O que mudava | Tratamento |
|---|---|---|
| `.gitattributes` com `-diff`, `binary` ou `diff=` | o texto saía do pedido e as linhas novas, das verificações | todo diff usa os atributos do ponto de partida (`--attr-source`); se a entrega muda algum, há aviso no terminal e no pedido |
| `.jangada-revisao.diff` como link ou arquivo | o diff grande para o agy sobrescrevia o destino do link ou o arquivo | nome sorteado pelo `mktemp` dentro da foto, que falha se já existe |
| link simbólico | shellcheck e outras verificações liam o destino e o citavam no parecer | fora das verificações locais; o destino do link vai no diff |
| pasta com nome iniciado por `-` | o arquivo não era copiado para o gitleaks e passava | `--` antes do caminho; cópia que falha reprova |

Atributo que já está na base continua valendo: arquivo com `-diff` nela vai ao
revisor como "Binary files differ", e as linhas novas dele não são conferidas.

O manual do git documenta `GIT_NO_REPLACE_OBJECTS` e `core.commitGraph`. Para os
`grafts` não há opção: vale `GIT_GRAFT_FILE`, que o git 2.98 aceita sem
documentar, num caminho que não pode existir. O `testes/diff-revisado.sh` falha se
uma versão nova deixar de aceitá-la.

O diff do pedido compara duas árvores no espelho, a do ponto de partida e a dos
arquivos rastreados, sem ler arquivo do disco. Arquivo com CRLF anterior ao
atributo `text`, que ninguém tocou, saía antes como trocado por inteiro.

Os dois comandos dizem o que diria um clone novo do mesmo commit que recebesse os
arquivos da pasta e um `git add -A`. A matriz do `testes/diff-revisado.sh` compara
cada combinação de conteúdo, modo, tipo, marca, tempos, `git add` e
sparse-checkout, com estas exceções:

- fora do cone: arquivo ausente com `skip-worktree`, sob sparse-checkout, não
  conta como apagado, e vale o que está no índice;
- só no índice: arquivo ignorado incluído com `git add -f` ou tirado com
  `git rm --cached` segue o índice, e o encerramento também lista o conteúdo que
  só o `git add` guardou;
- CRLF anterior ao atributo `text`: o arquivo parado não aparece; depois de um
  `git add`, o git o normaliza, e ele aparece.

O submódulo entra pelo commit em que está. Alteração sem commit dentro dele não
vai ao revisor nem aparece no encerramento, porque o git de fora não roda ali.

Limites:

- O encerramento lista as pendências antes de parar a sessão e não as confere de
  novo depois do `kill-session`: o que o agente gravar enquanto você responde
  some com o clone.
- Repositório raso não é revisado nem integrado, como antes: falta a história
  que o espelho confere. A mensagem traz o `git fetch --unshallow`.
- Reler todos os arquivos custa: com 20 mil arquivos e 170 MB, a revisão com
  revisor falso passou de 2,6 s para 4,3 s, e a lista de pendências do
  encerramento, de 0,03 s para 1,4 s.
- No `--direto` e na sessão antiga em worktree, as refs e os objetos são os da
  raiz. O agente do `--direto` move o ramo base, e a revisão parte de onde ele
  estiver.
- As listas do encerramento leem objetos do clone sem recalcular o hash. Um
  objeto trocado pode omitir trabalho do próprio agente, nunca pôr algo na raiz.

## Casa mínima

Desde 30/10/2026 é o padrão (antes, só com `JANGADA_ISOLAR_CASA=minima`): a
pasta pessoal vira uma pasta vazia em memória antes das outras montagens. Por
cima dela voltam, somente leitura:

- as pastas do `PATH` dentro da pasta pessoal, `~/.local/bin`, `~/.local/lib`,
  `~/.local/share/claude`, `~/.local/share/mise` e `~/.config/mise`;
- a cópia instalada, a configuração e o estado do jangada;
- `~/.gitconfig`, `~/.config/git` e `~/R`;
- `~/.claude.json`, `~/.gemini` e `~/.codex`, cada um só se o provedor for
  concedido;
- o que estiver em `JANGADA_ISOLAR_CASA_LER`, separado por `:`.

As regras de graváveis, somente leitura e ocultos valem como antes, por cima.
Documentos, outros projetos, o histórico do shell e o `~/.Renviron` deixam de
existir para o agente. O que ele grava solto na pasta pessoal fica em memória
e some no fim.

Os arquivos de início do shell (`.zshrc`, `.bashrc`, `.profile` e os demais)
ficam de fora desde 05/10/2026: é neles que se exporta token. Quem precisa
deles no agente acrescenta em `JANGADA_ISOLAR_CASA_LER`.

A lista cobre o que o jangada conhece: `~/.cargo`, `~/.nvm`, o
`~/.Rprofile` ou dados que o projeto alcança por link (`.jangada/links`)
precisam entrar em `JANGADA_ISOLAR_CASA_LER`. O que fica fora da pasta
pessoal (`/etc`, `/mnt`, outros discos) segue legível. A casa mínima vale
também nos perfis de verificação; o perfil `implementacao` tem montagem
própria.

Revisor instalado fora da lista (o `codex` em `~/.local/share/npm`, com um
link em `~/.local/bin`) é achado fora do isolamento e falha dentro dele em
poucos segundos, porque o link fica sem destino. Depois da falha, o
`jangada-validar` confere dentro do isolamento se o executável aparece e, se
não aparece, acrescenta:

```text
jangada-validar: o isolamento não mostra o executável do codex: /home/u/.local/share/npm/lib/node_modules/@openai/codex/bin/codex.js; acrescente a pasta da instalação que o contém em JANGADA_ISOLAR_CASA_LER no jangada.conf (docs/isolamento.md, "Casa mínima")
```

A pasta a acrescentar é a da instalação inteira (no exemplo,
`~/.local/share/npm`), não só a do executável. O `jangada-validar` não muda
essa lista. A linha não sai na casa inteira, fora da pasta pessoal, em caminho
de `JANGADA_ISOLAR_OCULTAR` ou `JANGADA_ISOLAR_OCULTAR_EXTRA`, nas pastas de
dados dos provedores e quando a conferência não dá resposta certa.

`JANGADA_ISOLAR_CASA=inteira` volta à casa inteira legível, menos os
ocultos, e avisa a cada abertura. Os logins de provedor não concedido
continuam ocultos nesse modo.

**Pasta do agy ausente, com catálogo de contas.** Com o catálogo, a pasta
`~/.gemini/antigravity-cli` de fora fica sempre oculta. Se ela não existe e
a parte da casa onde estaria aparece (casa inteira, ou `.gemini` visível na
casa mínima), a pasta de cima que existe (`.gemini` ou a casa) vira memória,
e cada item dela volta somente leitura, menos o caminho da pasta do agy; um
link volta como link, com o mesmo alvo. No fim essa memória fica somente
leitura, como a casa de fora. Assim a pasta (ou o `.gemini`) criada no disco
depois da abertura não aparece dentro, e nada é criado na casa de fora. Na
casa inteira sem `.gemini`, item novo criado no nível de cima da casa depois
da abertura também não aparece; as subpastas seguem como fora. Se a pasta do
agy ou o `.gemini` existe e não é pasta (arquivo, link quebrado ou link para
arquivo), o isolamento recusa abrir.

## Keyring por item

Com catálogo de contas do agy, o keyring fica fechado em todos os perfis,
mesmo com `JANGADA_ISOLAR_KEYRING_ITEM` ou `JANGADA_ISOLAR_KEYRING=servico`.
O proxy não busca nem libera itens, coleções ou `CreateItem`. O agy prefere
um item global (`service=gemini username=antigravity`) ao arquivo da conta;
liberar esse item faria um login sobrescrever os demais e o login padrão.
Sem acesso ao serviço, ele usa `antigravity-oauth-token`.

No perfil `agente`, esse arquivo vem da conta escolhida e é gravável, para
persistir login e renovação. Se faltar, o isolador cria `{}` com permissão
0600 antes de montar, para o primeiro login não ficar só na sessão efêmera.
Isso só acontece em conta da área `contas/` do estado e fora de `--mostrar`;
conta do catálogo apontada para a pasta padrão do agy só recebe um aviso.
Nos executores privados ele continua somente leitura; com catálogo, o
implementador aninhado dispensa o soquete de keyring do autor e abre sem
D-Bus, sem proxy na pasta em memória do autor. As restrições de
keyring e soquete descritas abaixo valem para instalações sem catálogo.
O roteiro para refazer o login está em
[subagentes e delegação](subagentes-e-delegacao.md#login-de-cada-conta).

A investigação de 02/11/2026 usou o agy 1.4.12 numa casa temporária com
credencial fictícia, sem rede, sem `/home` real e sem o barramento da sessão.
O registro informou `Failed to load stored token from keyring, falling back
to file`, e `inotifywait` confirmou abertura e leitura do arquivo. A análise
das funções `fileTokenStorage.SaveToken` e `updateStoredToken` do binário
confirmou gravação por `os.WriteFile` com permissão 0600, sem troca por
`rename`. A renovação com OAuth real não foi executada. Os testes com
cliente fictício conferem primeiro login, renovação e persistência ao
reabrir, sem alterar outra conta nem o login padrão.

Sem catálogo, mantém-se a política a seguir.

`JANGADA_ISOLAR_KEYRING_ITEM` recebe os atributos do item do agy no keyring,
em pares `atributo=valor` separados por espaço. Na abertura, fora do
isolamento, o `jangada-isolar` procura os itens com esses atributos e o proxy
passa a liberar só eles. O resto do serviço fica assim:

- leitura de outro item (`GetSecret`, propriedades) e leitura em lote
  (`Service.GetSecrets`): negadas;
- busca por atributos na coleção: liberada, devolve caminhos e não segredos;
- `CreateItem` na coleção: liberado, porque o agy regrava o token por ele.
  Com isso o agente ainda cria item e sobrescreve um item cujos atributos
  conheça, sem ler o valor antigo;
- destrancar a coleção e responder ao pedido de senha: liberados.

Um item criado durante a sessão só fica legível na abertura seguinte. Valor
fora do formato fecha a leitura do keyring e avisa no terminal.

### Implementador chamado de dentro do isolamento

O proxy do implementador não pode ser encadeado atrás do proxy do autor: o
`xdg-dbus-proxy` interno envia chamadas com número de série 0xFFFF0000, que o
proxy externo trata como inválido e por isso derruba a conexão. O agy do
implementador ficaria sem o item do keyring e sairia sem login. Além disso, o
proxy do autor nega `Service.SearchItems`, e a busca do item ficaria vazia.

Por isso, na abertura da sessão do autor (perfil `agente`, com
`JANGADA_ISOLAR_KEYRING_ITEM`), o `jangada-isolar` de fora sobe um segundo
proxy, com o filtro do implementador, e o liga em
`$XDG_RUNTIME_DIR/bus-implementacao`. O filtro do implementador é subconjunto
do filtro do autor: só `GetSecret` e propriedades do item, busca na coleção e
nada de `CreateItem`. A chamada aninhada não sobe proxy nem busca itens: só
monta esse soquete como `bus` do implementador. O caminho é fixo e precisa ser
soquete, não link, e ponto de montagem em `/proc/self/mountinfo` (com os
escapes `\040` e afins do caminho tratados). Um soquete
que o autor criou na própria pasta em memória, ou em outro `XDG_RUNTIME_DIR`,
e que repasse ao `bus` dele (com `CreateItem`) não é montagem e é recusado
com o código 69.

Risco residual aceito pelo dono em 25/10/2026: um autor que monte o próprio
`bus` nesse caminho, num namespace de usuário dele, entrega ao implementador
o filtro do autor (`*@item` e `CreateItem`). Dentro da sessão o autor controla
tudo o que o isolar aninhado enxerga, então não existe referência de origem
que ele não possa trocar; identificar o cliente do soquete também não adianta,
pois o autor roda com o mesmo uid. O implementador não passa do que o autor já
alcança. Fechar o caso exige tirar `CreateItem` e `*@item` do filtro do autor,
para que o filtro dele seja igual ao do implementador e forjar não acrescente
nada. É tarefa à parte: o agy do autor deixa de regravar o token dentro da
sessão, e a renovação do login passa a ser feita fora do isolamento.

Sem o soquete, a chamada aninhada sai com código 69 e a linha
`jangada-isolar: sem login do agy no keyring: ...`. O `jangada-delegar` grava
`motivo_codigo` `sem_login_agy` e o `implementacao.py` mostra "o agy do
implementador ficou sem login no keyring". Fora do isolamento, o perfil
`implementacao` com busca vazia também sai com 69.

`sem_login_agy` vale só quando o isolador detecta a falta: sessão sem o
soquete do implementador, item ausente no keyring ou código 69. Com o item
presente e a credencial do agy vencida ou inválida, o agy sai com código 1 e
o registro diz `erro_execucao`, com o código de saída no `motivo`. A
renovação do login é feita fora do isolamento. Não há sinal confiável da
falha de autenticação sem o agy real, pois a mensagem de login também aparece
nas chamadas boas. O dono decidiu esse escopo em 25/10/2026.

Os atributos do item do agy não estão documentados. Para listar os de todos
os itens, sem os segredos, num terminal fora do isolamento:

```bash
for i in $(gdbus call --session --dest org.freedesktop.secrets \
    --object-path /org/freedesktop/secrets \
    --method org.freedesktop.Secret.Service.SearchItems '@a{ss} {}' \
    | grep -oE '/org/freedesktop/secrets/collection/[A-Za-z0-9_]+/[A-Za-z0-9_]+'); do
  gdbus call --session --dest org.freedesktop.secrets --object-path "$i" \
    --method org.freedesktop.DBus.Properties.Get org.freedesktop.Secret.Item Attributes
done
```

## Ambiente mínimo

Desde 30/10/2026 é o padrão em todos os perfis (antes, só com
`JANGADA_ISOLAR_AMBIENTE=minimo`). Cada variável exportada passa por esta
ordem, e a primeira regra que vale decide:

1. família de um provedor (`CLAUDE_*` e `ANTHROPIC_*`; `CODEX_*` e
   `OPENAI_*`; `GEMINI_*`, `GOOGLE_*`, `AGY_*` e `ANTIGRAVITY_*`): passa só
   se o provedor for concedido;
2. nome em `JANGADA_ISOLAR_AMBIENTE_MANTER` (separado por `:`): passa;
3. nome que parece credencial (contém `TOKEN`, `SECRET`, `PASSWORD`,
   `PASSWD`, `PASSPHRASE`, `CREDENTIAL`, `API_KEY`, `APIKEY`,
   `PRIVATE_KEY`, `ACCESS_KEY` ou `SENHA`, tem `AUTH` ou `AUTHORIZATION`
   como parte separada por `_`, ou termina em `_PAT`): sai,
   inclusive nas famílias da lista (`MISE_GITHUB_TOKEN`, `NODE_AUTH_TOKEN`);
4. lista base: `HOME`, `USER`, `LOGNAME`, `SHELL`, `PATH`, `PWD`, `TERM`,
   `COLORTERM`, `LANG`, `LANGUAGE`, `TZ`, `TMPDIR`, `EDITOR`, `VISUAL`,
   `PAGER`, `NO_COLOR`, `DBUS_SESSION_BUS_ADDRESS`, `SSL_CERT_FILE`,
   `SSL_CERT_DIR`, os de proxy, `R_LIBS`, `R_LIBS_USER`, `R_LIBS_SITE`,
   `R_PROFILE_USER`, `R_ENVIRON_USER`, `R_LINTR_LINTER_FILE`, a identidade
   do git (`GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`,
   `GIT_COMMITTER_EMAIL`), `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_NOSYSTEM` e as famílias
   `LC_*`, `XDG_*`, `JANGADA_*`, `MISE_*`, `__MISE_*` e `NODE_*`: passa;
5. o resto sai.

A lista fixa (`GH_TOKEN`, `GITHUB_TOKEN`, `AWS_SECRET_ACCESS_KEY`,
`VAULT_TOKEN`, `PGPASSWORD` e as demais no `jangada-isolar`) sai sempre, mesmo
listada em `JANGADA_ISOLAR_AMBIENTE_MANTER`. As variáveis saem por nome
(`--unsetenv`), e nenhum valor vai à linha de comando do `bwrap` nem à saída
do `--mostrar`.

`JANGADA_ISOLAR_AMBIENTE=herdado` volta a herdar o ambiente, com aviso a cada
abertura; as regras 1 a 3 e a lista fixa continuam valendo.

O shell que o agente abre dentro do isolamento lê de novo os arquivos de
início: o que eles exportam volta, a menos que a casa mínima os deixe de fora
(o padrão).

## Modos e transição

Os padrões de 30/10/2026 mudam o que a sessão enxerga. Cada um tem uma
variável no `jangada.conf` para voltar ao modo antigo, sempre com aviso no
terminal a cada abertura. Valor fora da lista é recusado com código 1, para
que um erro de digitação não desligue a proteção calado.

| Variável | Padrão | Valores | Modo antigo |
|---|---|---|---|
| `JANGADA_ISOLAR_CASA` | `minima` | `minima`, `inteira` | `inteira` |
| `JANGADA_ISOLAR_AMBIENTE` | `minimo` | `minimo`, `herdado` | `herdado` |
| `JANGADA_ISOLAR_KEYRING` | `itens` | `itens`, `servico` | `servico` (sem `JANGADA_ISOLAR_KEYRING_ITEM`) |
| `JANGADA_ISOLAR_PROVEDORES` | vazio | `claude`, `codex`, `agy` separados por `:` | `claude:codex:agy` |

Os ajustes finos, sem voltar ao modo antigo, são `JANGADA_ISOLAR_CASA_LER`
(caminhos) e `JANGADA_ISOLAR_AMBIENTE_MANTER` (nomes de variável). Veja
também [atualização e migrações](atualizacao-e-migracoes.md).

## Limitações desta proteção

- Não é certificação de segurança geral nem homologação dos provedores
  reais: os testes usam provedores e credenciais fictícios.
- O agente lê o login dos provedores concedidos e pode enviá-lo pela rede.
- O filtro de variáveis olha o nome, não o valor.
- Um SIGKILL no `jangada-isolar` não deixa o próprio processo limpar nada.
  O `bwrap` com `--die-with-parent` encerra o agente, e o proxy do D-Bus sai
  quando o cano que o prende fecha. O arquivo do soquete
  (`$XDG_RUNTIME_DIR/jangada-isolar/bus-PID`) pode sobrar sem ninguém
  escutando; não guarda segredo e só é apagado quando outra abertura recebe
  o mesmo PID. A cópia do login do Codex tem recuperação própria, que só
  apaga resíduo do mesmo usuário, com mais de 60 segundos e sem trava viva
  (veja [Codex](codex.md)).

## Falhas

- Sem `bwrap`: o `jangada-isolar` recusa com código 1 e nenhum agente abre;
  instale o pacote `bubblewrap`.
- Sem proxy do D-Bus (programa ausente ou sem resposta em 5 segundos): o
  agente abre sem D-Bus; o agy depende do arquivo de login.
- Apagar ramo ou tag e o `git gc` falham dentro de um worktree, porque
  regravam o `packed-refs`, que fica na raiz somente leitura.
- Dentro de um worktree, o agente não move `main` nem outro ramo fora de
  `agente/` e `backup/`, e não cria tag, stash nem ref de remoto: `git stash`,
  `git tag`, `git fetch` e `git branch outro-nome` falham. Os ramos das outras
  sessões ficam na mesma pasta `agente/` e seguem ao alcance. Num repositório
  com `reftable`, todas as refs ficam numa pasta só e seguem graváveis.

## Restauração

```mermaid
flowchart TD
    A[jangada-agentes --restaurar] --> B[lê o estado da sessão]
    B --> C{campos conferidos?<br>agente, pasta, conversa,<br>perfil, revisor}
    C -- não --> R[recusa: nada foi executado]
    C -- sim --> D[monta o comando<br>dos campos conferidos]
    D --> F[prefixo jangada-isolar]
    F --> H[refazer_protocolo]
    H --> I[sessão tmux]
```

`restaurar` em `bin/jangada-agentes` nunca executa o `.comando` nem lê o
`.isolar` do estado: o arquivo fica numa pasta que o agente grava, e um
agente poderia trocar o comando ou desligar o isolamento da próxima abertura.
Nem o perfil nem a configuração desligam o isolamento na restauração: todo
agente recebe o prefixo.
O protocolo é refeito numa gravação por `mv -fT`, que não segue um link plantado.

A sessão aberta com o projeto num provedor só é refeita da cópia protegida, e
não do estado: autor, perfil, revisor, delegação, modelos, raiz e pasta. Do
estado sai só o id da conversa. Ela não reabre depois que o modo vence, é
desligado, fica inválido ou é ligado de novo
([provedor único](provedor-unico.md#sessões-do-modo)).

## Testes

O processo externo também observa as gravações do arquivo de estado da
sessão com `inotifywait`. Apenas o nome de sessão conferido é observado;
o conteúdo do arquivo não é executado. Cada mudança avisa a Waybar com
o sinal 10. Isso permite atualização imediata, pois o hook isolado não
enxerga o processo da barra no namespace de PID do host. O observador
e o processo de `inotifywait` são encerrados junto com o isolamento.

| Arquivo | O que cobre |
|---|---|
| `testes/isolar.sh` | argumentos do bwrap (gravável, somente leitura, oculto, `/tmp`, marca), repositório direto, `JANGADA_AGENTE_ISOLAR=0` ignorado com aviso, variável sem marca não dispensa, recusa sem bwrap e um isolamento de verdade: gravação, commit, chave oculta, D-Bus restrito e PID próprio; oculto dentro da configuração, no modo normal e no `--p3`, na abertura e depois de trocado ou criado lá fora |
| `testes/isolar-sessao.sh` | registros da sessão com bwrap real: a sessão com pasta própria não alcança as outras, hooks e delegação gravam na pasta dela, travas valem entre sessões, um caso por recusa, argumentos iguais aos de antes para a sessão antiga, `agentes/` vazia sem sessão, só as pastas da chamada ao agy, o ciclo completo da sessão nova e da antiga num tmux próprio, e o Codex aberto e restaurado com `JANGADA_AGENTE_ISOLAR=0`, com o protocolo legível lá dentro |
| `testes/git-alternates.sh` | `alternates`, `objects/info` e `objects` trocados de dentro do bwrap não mostram pasta alheia na reabertura; cópia protegida inválida, FIFO e link recusados pelo `jangada-isolar` e pelos comandos de fora; troca antes do `kill-session`; usos legítimos no repositório direto |
| `testes/git-prazo.py` | sete locais de FIFO, prazo e memória, filhos e interrupção, transferência pelo espelho e rebase interrompido; com `--tmux-real`, encerramento de pergunta, arquivamento e retirada de marcas, inclusive pela limpeza em processo separado |
| `testes/diff-revisado.sh` | `replace`, `grafts`, `shallow`, `commit-graph`, objeto da base e índice trocados no clone não tiram arquivo da revisão nem da lista da integração; raiz com trocas do dono é revisada e integrada; o diff honesto é o do git na pasta, byte a byte, em clone, worktree e repositório direto |
| `testes/git-forjado.sh` | `.git` forjado, link e `commondir` para fora recusados pelo `jangada-isolar`, pelo `jangada-agente` e pela restauração, sem mudança na vítima; repositório comum, clone, worktree, submódulo e repositório nu abrem no bwrap |
| `testes/rodar.sh` | `--p3` com bwrap real e `jangada.conf` hostil, `.git` forjado, links em `--cwd` e no script, protocolo, `proibir_flags`, prazo, corte, registro e teto, sinais, encerramento com execução ativa e códigos do `jangada-rodar` |
| `testes/restaurar.sh` | comando gravado e `.isolar: false` ignorados, `JANGADA_AGENTE_ISOLAR=0` mantém o isolamento, campos inválidos recusados, perfil não desliga o isolamento, protocolo refeito sem seguir link, delegação passada ao isolamento |
| `testes/isolar-provedores.py` | isolamento real com credenciais fictícias: cada provedor lê só o próprio login, comando comum não recebe nenhum, delegação concede só o destino, conta do agy só a escolhida, transição com aviso, execuções simultâneas separadas, sessão aninhada recusa provedor não concedido, modos inválidos recusados |
| `testes/modo-unico.py` | projeto num provedor só: autor, revisor, delegação e modelos por origem da escolha e estado do modo, uma recusa por caso, estado adulterado sem efeito na restauração, comando, registros e `--mostrar` iguais aos de antes sem o modo e, com bwrap real, só o login do provedor congelado |
| `testes/dados-provedores.sh` | isolamento real com cliente fictício: duas sessões simultâneas não veem conversa, histórico nem memória uma da outra, a restauração retoma a própria conversa, execução efêmera apagada, `CLAUDE_CONFIG_DIR` e `CODEX_HOME` alternativos, recusas (variável de caminho do agy, caminho relativo, pasta trocada por link), conta do catálogo, renovação do login chega a fora, transição copia só a conversa da própria sessão e só na primeira abertura |

Dentro de uma sessão do agente, o `testes/isolar.sh` passa, mas pula o caso
do D-Bus (o endereço do barramento não entra no teste) e a leitura da casa
mínima (`/var/tmp` é somente leitura). A conferência completa é num terminal
comum.

Veja também o [ciclo da tarefa](ciclo-da-tarefa.md) e a seção de isolamento
da skill em `agentes/claude/skills/jangada/agentes.md`.

## Isolamento da implementação delimitada

O perfil `implementacao` sempre cria outro isolamento. Ele expõe fontes
copiadas e arquivos exatos, sem liberar worktree, Git ou estado persistente.
O estado do CLI é temporário. Com catálogo, o token da conta é somente
leitura e o keyring fica fechado; sem catálogo, o item selecionado do
keyring é somente leitura.
Veja o [contrato do piloto](coordenacao-central/10-executor-agy.md).

## Ajustes pessoais das montagens

`JANGADA_ISOLAR_ESCRITA` acrescenta pastas graváveis separadas por `:`, como
`~/dados:~/R`. `JANGADA_ISOLAR_OCULTAR` substitui a lista de ocultos;
definida vazia, remove os ocultos opcionais. Para acrescentar caminhos sem
perder a lista padrão, use `JANGADA_ISOLAR_OCULTAR_EXTRA`.
As pastas protegidas do controlador continuam ocultas independentemente dessas opções.
Nas listas de ocultos, item relativo parte da pasta pessoal, e `~/` no começo
de qualquer item vale a pasta pessoal.

### Oculto dentro da configuração do jangada

Um item estritamente dentro de `~/.config/jangada`, como
`JANGADA_ISOLAR_OCULTAR_EXTRA=~/.config/jangada/calendario.url`, não aparece em
nenhum momento da sessão, no modo normal e no `--p3`, exista ou não na abertura.
No lugar da montagem da pasta:

- A pasta vira memória, e cada item de fora volta somente leitura, menos o
  oculto. Link volta como link, com o mesmo alvo. No fim a memória fica somente
  leitura.
- Com o oculto mais fundo (`waybar/x`), cada pasta do caminho recebe o mesmo
  tratamento. Pasta do caminho que não existe fica omitida; a que é link fica de
  fora inteira.
- O item vale pelo texto e pelo caminho real. Se `~/.config/jangada` é link e a
  pasta real também aparece, ela recebe o mesmo tratamento, e também o lugar que
  chega a ela por link, como uma pasta do `PATH`.
- Se o oculto, ou uma pasta do caminho, é link para fora da configuração, o
  destino também some, com a montagem comum dos outros ocultos.
- Um oculto que é a própria pasta, ou uma acima dela, não a esconde: a
  configuração volta somente leitura.

O custo: item trocado ou criado durante a sessão na raiz de
`~/.config/jangada`, ou numa subpasta do caminho de um oculto, só aparece na
próxima abertura. Isso inclui o `jangada.conf` e o `delegacao.json` lidos pelos
comandos de dentro. As outras subpastas seguem como fora.

O isolamento não abre, com mensagem, quando a lista não pode ser montada: pasta
do caminho ilegível, configuração ausente num lugar que apareceria depois,
oculto que é link para uma pasta necessária (a da tarefa, a pessoal, a cópia
instalada ou o estado) e oculto escrito por um link que está em pasta gravável
pelo agente.

Dois limites. Com a casa inteira, ou com `~/.config` em
`JANGADA_ISOLAR_CASA_LER`, trocar lá fora a própria pasta `~/.config/jangada` por
outra (`mv` e uma pasta nova no lugar) mostra a nova à sessão aberta. E os
ocultos fora da configuração, inclusive o destino de um link, seguem cobertos
por uma montagem sobre o arquivo: trocá-lo por `rename` a desfaz, e o que não
existe na abertura aparece quando é criado.

## Política de projeto

O dono pode gravar `$JANGADA_CONFIG/projetos/<slug>.json`, usando o mesmo
nome de projeto normalizado pelo `jangada-agente`. O Core só lê esse arquivo;
nunca cria nem altera `projetos/`. A pasta e o arquivo devem pertencer ao
usuário, sem escrita para grupo ou outros, sem ligações simbólicas.
O arquivo deve ser regular, ter uma única ligação e até 64 KiB.
`JANGADA_CONFIG` pode ser ligação simbólica. Quando `projetos/` existe,
a pasta de configuração resolvida também precisa pertencer ao usuário, sem
escrita para grupo ou outros. Configuração ausente ou que não seja pasta
é tratada como política ausente.

Exemplo mínimo:

```json
{"versao":1,"raiz":"/caminho/absoluto/do/projeto"}
```

`raiz` é obrigatória, absoluta e precisa resolver para a raiz do repositório.
Projetos homônimos com raízes diferentes são recusados antes da criação
da sessão. JSON precisa ser UTF-8 estrito, sem chaves repetidas ou desconhecidas.
Os campos opcionais são `mediacao` (booleano, padrão `false`),
`timeout_max_s` (inteiro de 1 a 600, padrão 180), `saida_max_bytes`
(inteiro de 1024 a 1048576, padrão 262144) e `executar` (até 64 regras,
padrão vazio). Booleanos não substituem inteiros.

Cada regra tem `id` único de 1 a 64 letras ASCII, números, pontos,
sublinhados ou hífens. Exige exatamente um entre `binario` e
`script_relativo`. `binario` aceita apenas esses caracteres, exceto `.` e
`..`; comandos `jangada`, `jangada-*`, nomes terminados em `ctl` e a lista
restritiva de `nucleo/politica.py` são recusados. `script_relativo` não
aceita caminho absoluto, componentes vazios, `.` ou `..`, nem controles.
O script é resolvido dentro do isolamento, na hora de executar.
`prefixo_obrigatorio` e `proibir_flags` são listas opcionais de textos sem
controle; `argumentos_obrigatorios` só aceita lista vazia.

O controlador lê e confere antes de criar a sessão e congela os padrões
preenchidos e o hash em `revisoes/SESSAO.json`, oculta no isolamento.
As opções redutoras são aplicadas após conferir o arquivo inteiro.
Editar `projetos/` depois não altera sessões abertas ou restauradas.
A recusa dentro do isolamento é um aviso ao usuário; a fronteira de
proteção é a cópia protegida em `revisoes/`.

A política libera comandos só pelo `jangada-rodar` e não muda permissões.
Mesmo um interpretador permitido, como `python3`, pode rodar qualquer
código do clone. A proteção é o isolamento, não a lista de nomes recusados.

## Execução pela política

O agente isolado pede ao atendente, pelo `jangada-rodar`, uma das regras de
`executar`. O atendente usa a política e a pasta da tarefa lidas na partida:
trocar o arquivo depois não muda a sessão aberta. O comando roda fora da
sessão do agente, em `jangada-isolar --p3`.

**O código executado grava no clone, como o autor.** Scripts, testes e
interpretadores rodam o que estiver no clone, inclusive o que o agente acabou
de escrever. A regra diz por onde se começa, não o que o programa faz.

### O que o --p3 monta

O `--p3` só restringe e vale mais que o ambiente e o `jangada.conf`:

- Perfil `verificacao`, casa e ambiente mínimos, nenhum provedor, sem rede.
  `JANGADA_ISOLAR_ESCRITA`, `_AMBIENTE_MANTER`, `_PROVEDORES`, `_FOTO` e
  `_DADOS` são ignoradas.
- Só a pasta da tarefa é gravável. `$JANGADA_ESTADO` inteiro é uma pasta vazia
  em memória, montada por último.
- A lista padrão de ocultos vale mesmo com `JANGADA_ISOLAR_OCULTAR` definida;
  `_OCULTAR_EXTRA` soma, inclusive para
  [item dentro da configuração](#oculto-dentro-da-configuração-do-jangada). `_CASA_LER` e a leitura do `~/.cache` continuam,
  porque o autor já as tem; o que se grava no cache some no fim.
- O `.git` da pasta é somente leitura, e um `.git` que é link é recusado. O
  git que fica fora da pasta não é montado, e nada é criado nele.
- **Parte do git falha.** Num worktree, o `.git` é um arquivo que aponta para
  fora: nenhum comando git acha o repositório. Num clone com `.git` próprio, a
  leitura funciona, e o que grava falha (`add`, `commit`, `checkout`).
  Ferramenta que chama o git precisa tolerar isso.
- Recusa `--conta`, `--provedor`, `--delegar`, soquete na entrada, na saída ou
  nos erros, e o uso dentro do isolamento. Falha do comando não vira registro
  em `falhas-isolamento`.

### O pedido

Uma linha JSON em UTF-8, terminada em `\n`, até 16 KiB e em 5 s, sem chave
extra ou repetida: `{"acao":"listar"}` ou
`{"acao":"executar","id","args","cwd_rel","timeout_s"}`, com todas as chaves.
O cliente fica conectado até a resposta; desconectar é desistir.

- `cwd_rel` é vazio ou relativo, sem componente vazio, `.` ou `..`. Subpasta e
  script são resolvidos dentro do isolamento: um link para fora só alcança o
  que o isolamento mostra, sem escrita.
- O pedido só entra como argumento; nada dele é lido por um shell.
- Uma execução por vez, separada da revisão. A segunda recebe `OCUPADO`.
- No prazo ou na desistência: SIGTERM no grupo, 3 s e SIGKILL. O prazo é o
  menor entre o do pedido e `timeout_max_s`. Quando o comando sai, o que ele
  deixou rodando também morre.
- Ficam os últimos `saida_max_bytes` de cada fluxo.
- Cada execução fica em `revisoes/execucoes-SESSAO.jsonl`
  ([registros](registros.md#14-execucoes-sessaojsonl)).

`proibir_flags` recusa a opção exata, com `=valor`, abreviada e, com uma
letra, agrupada (`-xvf`) ou com o valor colado. Na dúvida, recusa: `-x`
proibida também barra `-max`. Só os argumentos do pedido são conferidos, não
o `prefixo_obrigatorio`. É proteção contra engano, não fronteira: um arquivo
de configuração do clone pode ligar a mesma opção.

## Perguntas ao coordenador

Com `mediacao: true` na política congelada, o autor pergunta pelo
`jangada-perguntar`, e o coordenador ou o dono responde por
`jangada-agentes --responder`. Sem ela não há `perguntar.sock`, registro nem
permissão nova, e o comando diz que o canal está desligado.

**A resposta nunca vem pelo soquete.** O atendente só grava perguntas; a
resposta é lida de `revisoes/mensagens/SESSAO.jsonl`, que o agente não vê
([registros](registros.md#15-mensagenssessaojsonl)).

### O pedido do autor

Uma linha JSON, até 24 KiB e em 5 s, sem chave extra ou repetida:
`{"acao":"perguntar","tipo","texto","esperar_s"}` ou
`{"acao":"consultar","id","esperar_s"}`.

- O texto vai até 8 KiB, sem controle além da quebra de linha, sem caractere
  que troca a direção da escrita e sem os separadores de linha do Unicode.
- Uma pergunta aberta por vez e 100 por execução da sessão.
- A espera confere o registro a cada 0,5 s. Ela não toma a trava da revisão nem
  a do `jangada-rodar` e cai com a sessão. Quatro esperas por vez; além
  delas, a consulta devolve a situação na hora.
- Desconectar encerra a espera, e a pergunta continua aberta.

### Quem responde

`--mensagens` e `--responder` só rodam fora do isolamento, e nenhuma opção
escolhe o remetente:

- **Dono:** nem o ambiente nem a cadeia de processos indicam agente, pela mesma
  apuração do `jangada-modo`.
- **Coordenador:** há agente na cadeia, e `JANGADA_COORDENADOR` e
  `JANGADA_ATUACAO_ID` levam a uma atuação aberta, do mesmo provedor e do
  projeto da sessão. O ambiente com que o agente nasceu precisa concordar com
  o do comando.
- **Coordenador de ambiente ilegível:** um agente pode impedir a leitura do
  próprio ambiente. Aí as variáveis do comando só dizem que atuação ele alega,
  e quem confirma é o processo imediatamente acima do agente mais alto da
  cadeia. O ambiente com que esse nasceu tem de se ler e trazer as duas
  variáveis iguais às alegadas; senão, recusa. Processo abaixo do agente não
  conta, porque é ele que o abre, nem outro mais acima.
  - O `jangada-coordenador` passa as variáveis ao painel. Um `node codex.js`
    que continue como pai do binário nativo as declara.
  - O `codex.js` 0.179.0 troca o próprio processo pelo binário quando o Node
    tem `process.execve`. Acima do Codex fica então o servidor tmux, que não
    declara a atuação: com o ambiente ilegível, a resposta é recusada.
- **Outro caso:** recusa, também para ler. Um Claude aberto à mão não responde.

**Limite:** o coordenador roda com o usuário do dono. Um que solte um processo
fora da própria cadeia passa por dono, com o ambiente limpo, ou por outra
atuação, com uma cadeia montada para isso. Um que grave direto em `revisoes/`
forja a linha. A apuração evita engano entre atuações; a fronteira de proteção
é entre o autor isolado e o que está fora.

### O estado da sessão

O `aguardando` da pergunta é publicado a partir do registro de mensagens, lido
com a pasta da sessão já travada. Quem grava pergunta ou resposta publica em
seguida, e a abertura também: a ordem em que chegam não importa, porque o
último lê o que vale. Essa leitura não toma a trava do registro de mensagens,
que o encerramento segura enquanto pede a da pasta.

### O texto é dado

Cada saída cerca o texto com marcas de 16 dígitos sorteados na hora e põe `| `
no começo de cada linha dele. Um texto que imite a marca sai prefixado e sem o
sorteio certo. A do coordenador avisa que não é do dono, e nenhuma autoriza
envio, instalação, exclusão nem execução fora da proteção.
