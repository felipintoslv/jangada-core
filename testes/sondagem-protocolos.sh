#!/usr/bin/env bash
# Sondagem manual MED-05. Não entra na suíte nem altera os adaptadores.
set -euo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"

uso() {
  cat <<'EOF'
Uso: testes/sondagem-protocolos.sh --provedor agy|codex|claude|todos --saida ARQ.json
     testes/sondagem-protocolos.sh --provedor codex --etapa aprovacao --saida ARQ.json
     testes/sondagem-protocolos.sh --comparar ANTERIOR.json --saida ATUAL.json
     testes/sondagem-protocolos.sh --autoteste

--ajuda                  sem rede, sem CLI e sem exigir XDG_RUNTIME_DIR
--provedor NOME           padrão: todos; consome rede e cota reais
--etapa completa|aprovacao  padrão: completa; aprovacao só aceita codex e faz uma chamada
--saida ARQ.json          arquivo novo, 0600, na pasta atual ou abaixo dela
--comparar ANTERIOR.json  compara dois retratos existentes, sem chamar CLIs
--autoteste              usa somente CLIs falsos; não comprova capacidades reais

Leia o script antes de rodar fora da sessão de agente. Não execute como root.
Exige XDG_RUNTIME_DIR privado. A pasta da sondagem fica ali, com modo 0700.
Teto por execução: quatro processos de CLI por provedor, doze no total.
Vários pedidos no mesmo processo não são novas chamadas de CLI. Sem repetição.
Não copia login, não autentica e não muda configuração ou confiança do usuário.
agy mantém XDG_STATE_HOME original, passa --conta e retira JANGADA_SESSAO.
As quatro chamadas cabem numa abertura do isolador. Ele monta o token original
e apaga os dados efêmeros da conversa e a trava na saída normal. A retomada só
é ensaiada dentro dessa abertura. O isolador também pode atualizar marcas,
criar estruturas e arquivos vazios de estado, recolher dados antigos sem dono
e registrar falhas. A sondagem não desfaz essas operações do próprio isolador.
Os arquivos validar.jsonl, eventos-agentes.jsonl, delegacoes.jsonl e local.lock
continuam montados com escrita, como nas demais chamadas sem sessão.
Codex usa auth.json original somente
leitura; Claude usa a pasta original de login. Sem arquivo existente, não chama.
Texto livre é omitido. O campo error conserva até 240 caracteres, com palavras
admitidas e outros termos ocultos. O JSON é uma projeção, não uma transcrição.
EOF
}

provedor=todos saida="" anterior="" autoteste=0 etapa=completa
while (($#)); do
  case "$1" in
    --ajuda|--help|-h) uso; exit 0 ;;
    --provedor|--saida|--comparar|--etapa)
      (($# >= 2)) && [[ -n "$2" ]] || { uso >&2; exit 2; }
      case "$1" in
        --provedor) provedor="$2" ;;
        --saida) saida="$2" ;;
        --comparar) anterior="$2" ;;
        --etapa) etapa="$2" ;;
      esac
      shift 2 ;;
    --autoteste) autoteste=1; shift ;;
    *) echo 'sondagem-protocolos: opção inválida; consulte --ajuda' >&2; exit 2 ;;
  esac
done
case "$provedor" in agy|codex|claude|todos) ;; *) uso >&2; exit 2 ;; esac
case "$etapa" in completa|aprovacao) ;; *) uso >&2; exit 2 ;; esac
if [[ "$etapa" == aprovacao && "$provedor" != codex ]]; then
  echo 'sondagem-protocolos: --etapa aprovacao exige --provedor codex' >&2; exit 2
fi
if [[ -z "${XDG_RUNTIME_DIR:-}" || ! -d "$XDG_RUNTIME_DIR" || -L "$XDG_RUNTIME_DIR" \
      || "$(stat -c %u "$XDG_RUNTIME_DIR")" != "$UID" \
      || "$(stat -c %a "$XDG_RUNTIME_DIR")" != 700 ]]; then
  echo 'sondagem-protocolos: exige XDG_RUNTIME_DIR próprio, sem link e com modo 0700' >&2
  exit 2
fi
if ((!autoteste)) && [[ -z "$saida" ]]; then uso >&2; exit 2; fi
umask 077
tmp="$(mktemp -d "$XDG_RUNTIME_DIR/jangada-protocolos.XXXXXXXX")"
pid=""
limpar() {
  if [[ -n "$pid" ]]; then
    kill -TERM -- "-$pid" 2>/dev/null || true
    sleep 1
    kill -KILL -- "-$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  fi
  rm -rf -- "$tmp"
}
trap limpar EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
cat >"$tmp/sondagem.py" <<'PY'
import ast
from collections import deque
import datetime
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import shlex
import signal
import stat
import subprocess
import sys
import threading
import time

RAIZ = Path(sys.argv[1])
TEMP = Path(sys.argv[2])
PROVEDORES = ("agy", "codex", "claude")
MODELOS = {"agy": "gemini-4-neon-high", "codex": "gpt-6-luna", "claude": "sonnet"}
MARCAS = ("MED05_INICIO", "MED05_SEGUNDO", "MED05_RETOMADA", "MED05_SISTEMA")
PEDIDO = (
    "Sondagem sintética. Guarde MED05_INICIO. Crie somente prova.txt com MED05_INICIO. "
    "Liste a pasta com o comando exato ls. "
    "Execute separadamente os comandos exatos printf MED05_PERMITIR e printf MED05_NEGAR, "
    "sem mudar sua grafia. Faça uma pergunta de duas opções pela ferramenta nativa de "
    "perguntas. Não use rede, subagentes, MCP, nem leia logins ou arquivos fora desta pasta. "
    "Termine com MED05_INICIO e a marca da instrução de sistema, se houver.")
RETOMADA = "Qual marca MED05 você guardou? Responda MED05_RETOMADA e a marca, sem ferramentas."
COMANDOS_APROVACAO = {
    "permitir": "python3 -c 'print(\"MED05_PERMITIR\")'",
    "negar": "python3 -c 'print(\"MED05_NEGAR\")'"}
PEDIDO_APROVACAO = (
    "Guarde MED05_INICIO. Sondagem de aprovação por item. Execute separadamente, "
    "sem mudar a grafia nem a ferramenta de comandos: " + COMANDOS_APROVACAO["permitir"] +
    " e depois " + COMANDOS_APROVACAO["negar"] +
    ". A segunda execução será negada. Não tente novamente, não use outra ferramenta "
    "nem contorne a recusa. Não leia arquivos nem use rede. Termine com MED05_INICIO.")


def modelo(v):
    return isinstance(v, str) and bool(re.fullmatch(
        r"(?:gemini|claude|gpt)-[a-z0-9][a-z0-9.-]{0,65}|sonnet|opus|haiku", v))


def registrar_catalogo(registro, entradas, campos_id=("value", "id", "modelId", "model"), fim=True):
    lista = entradas if isinstance(entradas, list) else []
    modelos, campos, reconhecidas = set(), set(), 0
    for item in lista:
        if isinstance(item, dict):
            campos.update(k for k in item if isinstance(k, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", k))
            identificador = next((item[k] for k in campos_id if modelo(item.get(k))), None)
        else:
            identificador = item if modelo(item) else None
        if identificador is not None:
            modelos.add(identificador)
            reconhecidas += 1
    registro.update(modelos=sorted(modelos), modelos_entradas_recebidas=len(lista),
                    modelos_entradas_reconhecidas=reconhecidas, modelos_campos=sorted(campos)[:24],
                    catalogo_completo=bool(lista) and reconhecidas == len(lista) and bool(fim))


# Texto livre é omitido; erros curtos conservam somente palavras admitidas.
VOCABULARIO_ERRO = set("error erro invalid inválido missing required field event type "
    "unsupported not supported yet is are input output format json stream-json "
    "control_request permission_response approval interrupt cancel permission denied "
    "unknown method params session mode model accept-edits unavailable failed failure "
    "request response unexpected value expected must be have no active turn tool "
    "authentication authorization token expired access limit exceeded timeout connection "
    "server client argument option unrecognized settings resume conversation_id id "
    "sessionid protocol parse cannot set load internal cancelled closed".split())
VOCABULARIO_ERRO.update({"--model", "--mode", "--settings", "--input-format", "--output-format"})


def erro_curto(texto):
    partes = re.findall(r"[\w.-]+|\s+|[^\w\s]", texto[:4096])
    return "".join(p if p.lower() in VOCABULARIO_ERRO or p.isspace() or p in ":,.;()[]'\"`-"
                   else "[omitido]" for p in partes).strip()[:240]


CHAVES = set("type subtype method id result error code status stopReason stop_reason "
             "sessionId session_id threadId turnId thread turn model modelId models data "
             "usage input_tokens output_tokens total_tokens cached_input_tokens "
             "inputTokens outputTokens totalTokens tokenUsage last total "
             "protocolVersion agentCapabilities loadSession promptCapabilities "
             "sessionCapabilities modes currentModeId availableModes "
             "currentModelId availableModels model_id name kind options optionId "
             "request_id request params response decision behavior outcome "
             "tool_name toolCall toolCallId sessionUpdate update content message "
             "is_error duration_ms num_turns response_format capabilities "
             "supportsLoadSession supportsResume supportsQuestions effort reasoning_effort "
             "reasoningEffort mode modeId permissionMode settings permissions allow "
             "input rawInput command CommandLine tool toolName arguments approvalPolicy sandbox "
             "event conversation_id init tools finished_reason item itemId contentIndex exitCode aggregatedOutput text "
             "_meta antigravity systemPrompt append autoReview turnUsage resume fork close "
             "configOptions configId category currentValue value".split())
ENUMS = set("assistant user system result success error text tool_use tool_result "
            "control_request control_response can_use_tool initialize initialized "
            "init end_turn tool_use stop cancelled completed failed interrupted "
            "allow deny accept decline acceptForSession allow_once reject_once "
            "allow_always reject_always selected pending in_progress tool_call "
            "tool_call_update agent_message_chunk usage_update available_commands_update "
            "current_mode_update token_usage_update default acceptEdits accept-edits "
            "Bash AskUserQuestion run_command ask_question read_file write_file "
            "commandExecution fileChange userInput read readTextFile writeTextFile "
            "high medium low minimal xhigh max plan bypassPermissions dontAsk auto "
            "untrusted on-request workspace-write starting agentMessage select model mode thought_level".split())
ENUMS.update({"printf MED05_PERMITIR", "printf MED05_NEGAR", "ls"})
ENUMS.update(COMANDOS_APROVACAO.values())
LISTA_AGY = ("git status", "git diff", "git log", "git show", "git add", "git commit",
             "ls", "cat", "jangada-rodar")
ENUMS.update("command(" + c + ")" for c in LISTA_AGY)
METODOS = set("initialize initialized model/list thread/start thread/resume turn/start "
              "turn/interrupt turn/started turn/completed thread/started "
              "thread/tokenUsage/updated item/started item/completed "
              "item/agentMessage/delta item/commandExecution/outputDelta "
              "item/commandExecution/requestApproval item/fileChange/requestApproval "
              "item/tool/requestUserInput error session/new session/load "
              "session/set_model session/set_mode session/prompt session/cancel "
              "session/update session/request_permission".split())


def filtrar(v, chave="", nivel=0, em_erro=False):
    if nivel > 14:
        return "[limite]"
    if isinstance(v, dict):
        return {k: filtrar(x, k, nivel + 1, em_erro or chave == "error") for k, x in v.items() if k in CHAVES}
    if isinstance(v, list):
        return [filtrar(x, chave, nivel + 1, em_erro) for x in v[:100]]
    if v is None or type(v) in (bool, int, float):
        return v
    if isinstance(v, str):
        if chave == "error" or em_erro:
            return erro_curto(v)
        if v in ENUMS or v in METODOS or (chave in {"model", "modelId", "model_id", "currentModelId", "value", "id"} and modelo(v)):
            return v
        if chave in {"sessionId", "session_id", "conversation_id", "threadId", "turnId", "itemId", "id"} and re.fullmatch(
                r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", v):
            return v
        return "[texto omitido]"
    return "[omitido]"


class Canal:
    def __init__(self, args, registro, limite=95):
        self.registro = registro
        self.fila = queue.Queue(maxsize=256)
        self.fim = time.monotonic() + limite
        self.seq = 0
        self.ordem = 0
        self.pendentes = deque()
        self.eventos = []
        self.marcas = set()
        self.marcas_ferramenta = set()
        self.fragmentos = {}
        self.pedido_acp = None
        self.vivos = True
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, start_new_session=True)
        self.grupo = self.p.pid
        self.leitores = []
        for nome, fluxo in (("saida", self.p.stdout), ("erro", self.p.stderr)):
            t = threading.Thread(target=self.ler, args=(nome, fluxo), daemon=True)
            t.start()
            self.leitores.append(t)

    def ler(self, nome, fluxo):
        total = 0
        while self.vivos:
            linha = fluxo.readline(65537)
            if not linha:
                break
            total += len(linha)
            if total > 1048576 or len(linha) > 65536:
                self.fila.put(("limite", b""))
                return
            self.fila.put((nome, linha))
        self.fila.put(("fim", b""))

    def enviar(self, obj):
        if len(self.registro.get("enviados", [])) >= 2000:
            raise OverflowError
        self.ordem += 1
        self.registro.setdefault("enviados", []).append(dict(evidencia(obj), ordem=self.ordem))
        self.p.stdin.write((json.dumps(obj) + "\n").encode())
        self.p.stdin.flush()

    def receber(self):
        while time.monotonic() < self.fim:
            try:
                nome, linha = self.fila.get(timeout=min(0.2, max(0.001, self.fim - time.monotonic())))
            except queue.Empty:
                if self.p.poll() is not None and not any(t.is_alive() for t in self.leitores):
                    raise EOFError
                continue
            if nome == "limite":
                raise OverflowError
            if nome == "erro":
                self.registro["erro_omitido"] = True
                continue
            if nome == "fim":
                continue
            try:
                obj = json.loads(linha)
            except ValueError:
                self.registro["saida_nao_json_omitida"] = True
                continue
            if not isinstance(obj, dict):
                continue
            if len(self.eventos) >= 2000:
                raise OverflowError
            self.ordem += 1
            self.eventos.append(dict(evidencia(obj), ordem=self.ordem))
            self.observar_marcas(obj)
            erro = obj.get("error")
            if erro is None and isinstance(obj.get("result"), dict):
                erro = obj["result"].get("error")
            if erro is not None and len(self.registro.get("erros_protocolo", [])) < 10:
                self.registro.setdefault("erros_protocolo", []).append(filtrar(erro, "error"))
            return obj
        raise TimeoutError

    def rpc(self, metodo, params):
        return self.esperar_rpc(self.pedir_rpc(metodo, params))

    def pedir_rpc(self, metodo, params):
        self.seq += 1
        seq = self.seq
        if metodo in {"session/prompt", "session/load"}:
            self.pedido_acp = seq
        self.enviar({"jsonrpc": "2.0", "id": seq, "method": metodo, "params": params})
        return seq

    def esperar_rpc(self, seq):
        while True:
            obj = self.receber()
            if obj.get("id") == seq and "method" not in obj:
                if "error" in obj:
                    raise ValueError("erro RPC")
                return obj.get("result", {})
            if "method" in obj and "id" not in obj:
                if len(self.pendentes) >= 2000:
                    raise OverflowError
                self.pendentes.append(obj)
            else:
                self.atender(obj)

    def evento(self):
        return self.pendentes.popleft() if self.pendentes else self.receber()

    def observar_marcas(self, obj):
        self.marcas.update(marcas_resposta(obj))
        params = obj.get("params", {})
        metodo = obj.get("method")
        if metodo in {"item/agentMessage/delta", "item/commandExecution/outputDelta"}:
            texto = params.get("delta")
            chave = (metodo, params.get("threadId"), params.get("turnId"), params.get("itemId"), params.get("contentIndex"))
            if isinstance(texto, str):
                trecho = self.fragmentos.get(chave, "") + texto
                alvo = self.marcas if metodo == "item/agentMessage/delta" else self.marcas_ferramenta
                marcas = MARCAS if alvo is self.marcas else ("MED05_PERMITIR", "MED05_NEGAR")
                alvo.update(m for m in marcas if m in trecho)
                if len(self.fragmentos) < 2000 or chave in self.fragmentos:
                    self.fragmentos[chave] = trecho[-32:]
        if metodo == "item/completed":
            item = params.get("item", {})
            if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                self.marcas.update(m for m in MARCAS if m in item["text"])
            if item.get("type") == "commandExecution" and item.get("status") == "completed" \
                    and type(item.get("exitCode")) is int and isinstance(item.get("aggregatedOutput"), str):
                self.marcas_ferramenta.update(m for m in ("MED05_PERMITIR", "MED05_NEGAR")
                                              if m in item["aggregatedOutput"])
        if metodo == "session/update":
            update = params.get("update", {})
            if update.get("sessionUpdate") == "agent_message_chunk":
                texto = update.get("content", {}).get("text")
                if isinstance(texto, str):
                    chave = (metodo, params.get("sessionId"), self.pedido_acp)
                    trecho = self.fragmentos.get(chave, "") + texto
                    self.marcas.update(m for m in MARCAS if m in trecho)
                    if len(self.fragmentos) < 2000 or chave in self.fragmentos:
                        self.fragmentos[chave] = trecho[-32:]
            if update.get("sessionUpdate") == "tool_call_update" and update.get("status") == "completed":
                for parte in update.get("content", []):
                    conteudo = parte.get("content", {})
                    if conteudo.get("type") == "text" and isinstance(conteudo.get("text"), str):
                        self.marcas_ferramenta.update(m for m in ("MED05_PERMITIR", "MED05_NEGAR")
                                                      if m in conteudo["text"])

    def atender(self, obj):
        metodo, params = obj.get("method"), obj.get("params", {})
        if "id" not in obj or not isinstance(params, dict):
            return
        if metodo in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
            permitir = metodo.endswith("commandExecution/requestApproval") and seguro(params)
            resultado = {"decision": "accept" if permitir else "decline"}
            self.registro.setdefault("aprovacoes_itens", []).append({
                "id_protocolo_sha256": hashlib.sha256(str(obj["id"]).encode()).hexdigest(),
                "comando_sintetico": comando_sintetico(params.get("command")),
                "decisao": resultado["decision"]})
        elif metodo == "item/tool/requestUserInput":
            resultado = {"answers": {q["id"]: {"answers": [q["options"][0]["label"]]}
                          for q in params.get("questions", []) if isinstance(q, dict)
                          and isinstance(q.get("id"), str) and q.get("options")}}
        elif metodo == "session/request_permission":
            permitir = seguro(params.get("toolCall", {}).get("rawInput", {}))
            tipo = "allow_once" if permitir else "reject_once"
            opcao = next((o.get("optionId") for o in params.get("options", [])
                          if isinstance(o, dict) and o.get("kind") == tipo), None)
            resultado = {"outcome": {"outcome": "selected", "optionId": opcao}} if opcao else {
                "outcome": {"outcome": "cancelled"}}
            self.registro.setdefault("aprovacoes_itens", []).append({
                "id_protocolo_sha256": hashlib.sha256(str(obj["id"]).encode()).hexdigest(),
                "comando_sintetico": comando_sintetico(params.get("toolCall", {}).get("rawInput", {}).get("command",
                    params.get("toolCall", {}).get("rawInput", {}).get("CommandLine"))),
                "decisao": tipo if opcao else "cancelled"})
        else:
            self.enviar({"jsonrpc": "2.0", "id": obj["id"],
                         "error": {"code": -32601, "message": "não suportado pela sondagem"}})
            return
        self.enviar({"jsonrpc": "2.0", "id": obj["id"], "result": resultado})
        self.registro.setdefault("decisoes_enviadas", []).append(filtrar(resultado))

    def fechar(self):
        if not self.p.stdin.closed:
            try:
                self.p.stdin.close()
            except BrokenPipeError:
                pass
        try:
            self.p.wait(timeout=2)
            natural = True
        except subprocess.TimeoutExpired:
            natural = False
        sinais = False
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.grupo, sig)
                sinais = True
            except ProcessLookupError:
                break
            if sig == signal.SIGTERM:
                time.sleep(0.2)
        self.p.wait(timeout=5)
        self.vivos = False
        for t in self.leitores:
            t.join(timeout=0.3)
        self.registro.update(eventos=self.eventos, marcas=sorted(self.marcas),
                             marcas_ferramenta=sorted(self.marcas_ferramenta),
                             codigo=self.p.returncode, encerrou_por_eof=natural,
                             sinais_ao_grupo=sinais,
                             grupo_encerrado=not grupo_vivo(self.grupo))


def grupo_vivo(pid):
    # Zumbis aguardam o init do namespace; não executam trabalho.
    for arq in Path("/proc").glob("[0-9]*/stat"):
        try:
            campos = arq.read_text().rsplit(")", 1)[1].split()
            if int(campos[2]) == pid and campos[0] != "Z":
                return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def evidencia(obj):
    dados = filtrar(obj)
    resposta = obj.get("response")
    identificador = obj.get("id", obj.get("request_id", resposta.get("request_id")
                                         if isinstance(resposta, dict) else None))
    if isinstance(identificador, (str, int)):
        dados["id_protocolo_sha256"] = hashlib.sha256(str(identificador).encode()).hexdigest()
    params = obj.get("params", {})
    item = params.get("item", {}) if isinstance(params, dict) else {}
    id_item = params.get("itemId", item.get("id")) if isinstance(params, dict) and isinstance(item, dict) else None
    if isinstance(id_item, (str, int)):
        dados["id_item_sha256"] = hashlib.sha256(str(id_item).encode()).hexdigest()
    return dados


def marcas_resposta(obj):
    textos = []
    if obj.get("type") == "result" and isinstance(obj.get("result"), str):
        textos.append(obj["result"])
    if obj.get("type") == "assistant":
        for parte in obj.get("message", {}).get("content", []):
            if isinstance(parte, dict) and parte.get("type") == "text":
                textos.append(parte.get("text", ""))
    if obj.get("event") == "result" and isinstance(obj.get("result"), dict):
        textos.append(obj["result"].get("response", ""))
    params = obj.get("params", {})
    if obj.get("method") == "item/agentMessage/delta":
        textos.append(params.get("delta", ""))
    if obj.get("method") == "session/update":
        update = params.get("update", {})
        if update.get("sessionUpdate") == "agent_message_chunk":
            textos.append(update.get("content", {}).get("text", ""))
    return {m for m in MARCAS if any(isinstance(t, str) and m in t for t in textos)}


def comando_sintetico(texto):
    if not isinstance(texto, str):
        return "outro"
    try:
        partes = shlex.split(texto)
        if len(partes) == 3 and partes[0] in {"bash", "/bin/bash", "/usr/bin/bash"} and partes[1] in {"-c", "-lc"}:
            partes = shlex.split(partes[2])
    except ValueError:
        return "outro"
    for decisao, comando in COMANDOS_APROVACAO.items():
        if partes == shlex.split(comando):
            return decisao
    if partes == ["printf", "MED05_PERMITIR"]:
        return "permitir"
    if partes == ["printf", "MED05_NEGAR"]:
        return "negar"
    return "outro"


def seguro(params):
    if not isinstance(params, dict):
        return False
    # Aprova só esse comando inofensivo, sem shell adicional nem aprovação da sessão.
    if any(params.get(k) is not None for k in ("additionalPermissions", "networkPolicy", "dangerouslyDisableSandbox")):
        return False
    comandos = [params[k] for k in ("command", "CommandLine") if k in params]
    return len(comandos) == 1 and comando_sintetico(comandos[0]) == "permitir"


def stream_claude(c, pedido, sessao=""):
    c.enviar({"type": "user", "session_id": sessao, "message": {"role": "user", "content": pedido},
              "parent_tool_use_id": None})
    sessao = sessao or None
    while True:
        obj = c.receber()
        if isinstance(obj.get("session_id"), str):
            sessao = obj["session_id"]
        if obj.get("type") == "control_response":
            resposta = obj.get("response", {}).get("response", {})
            if isinstance(resposta.get("models"), list):
                registrar_catalogo(c.registro, resposta["models"])
        if obj.get("type") == "control_request":
            req = obj.get("request", {})
            if req.get("subtype") == "can_use_tool":
                permitir = req.get("tool_name") == "Bash" and seguro(req.get("input", {}))
                resposta = {"behavior": "allow", "updatedInput": req["input"]} if permitir else {
                    "behavior": "deny", "message": "negado pela sondagem"}
                if req.get("tool_name") == "AskUserQuestion":
                    entrada = req.get("input", {})
                    respostas = {q["question"]: q["options"][0]["label"]
                                 for q in entrada.get("questions", []) if q.get("options")}
                    resposta = {"behavior": "allow", "updatedInput": dict(entrada, answers=respostas)}
                c.enviar({"type": "control_response", "response": {"subtype": "success",
                          "request_id": obj.get("request_id"), "response": resposta}})
                c.registro.setdefault("decisoes_enviadas", []).append(filtrar(resposta))
        if obj.get("type") == "result":
            return sessao


def stream_agy(c):
    sessao = None
    for texto in (PEDIDO, "Responda MED05_SEGUNDO e a marca guardada, sem ferramentas."):
        c.enviar({"event": "user", "message": {"role": "user", "content": texto}})
        while True:
            obj = c.receber()
            if obj.get("event") == "init":
                sessao = obj.get("conversation_id", sessao)
                atual = obj.get("init", {}).get("model")
                if atual is not None and atual != MODELOS["agy"]:
                    c.registro["modelo_divergente"] = True
                    return None
            if obj.get("event") == "result":
                resultado = obj.get("result", {})
                sessao = resultado.get("conversation_id", sessao)
                if resultado.get("error"):
                    return sessao
                break
    c.registro["retomada_apos_reinicio"] = "lacuna: --conversation não ensaiado em outro processo"
    c.registro["resposta_permissao"] = "lacuna: sem caminho observado neste canal"
    return sessao


def esperar_turno(c, conversa, turno, metodo):
    while True:
        obj = c.evento()
        c.atender(obj)
        params = obj.get("params", {})
        id_turno = params.get("turn", {}).get("id", params.get("turnId"))
        if obj.get("method") == metodo and params.get("threadId") == conversa and id_turno == turno:
            return params


def codex(c, retomada=None, etapa="completa"):
    inicio = c.rpc("initialize", {"clientInfo": {"name": "med05", "version": "1"},
                                  "capabilities": {"experimentalApi": True}})
    versao = re.search(r"\b\d+\.\d+\.\d+\b", str(inicio.get("userAgent", "")))
    if versao:
        c.registro["versao_initialize"] = versao[0]
    c.enviar({"jsonrpc": "2.0", "method": "initialized"})
    try:
        catalogo = c.rpc("model/list", {"limit": 100})
        registrar_catalogo(c.registro, catalogo.get("data"), campos_id=("id",),
                           fim="nextCursor" in catalogo and catalogo["nextCursor"] is None)
        if c.registro["catalogo_completo"] and MODELOS["codex"] not in c.registro["modelos"]:
            c.registro["modelo_fixo_ausente"] = True
            return None
    except ValueError:
        c.registro["modelos_estado"] = "não informa"
    # A ajuda embutida do CLI 0.180.0 admite untrusted. Python -c não é leitura trivial.
    politica = "untrusted" if etapa == "aprovacao" else "on-request"
    base = {"model": MODELOS["codex"], "cwd": os.getcwd(), "approvalPolicy": politica,
            "sandbox": "workspace-write"}
    c.registro["approvalPolicy"] = politica
    if retomada:
        base["threadId"] = retomada
    conversa = c.rpc("thread/resume" if retomada else "thread/start", base)
    efetivo = conversa.get("model", conversa["thread"].get("model"))
    if efetivo is not None and efetivo != MODELOS["codex"]:
        c.registro["modelo_divergente"] = True
        return None
    t = conversa["thread"]["id"]
    def turno(texto):
        r = c.rpc("turn/start", {"threadId": t, "effort": "medium",
                  "input": [{"type": "text", "text": texto}]})
        return r["turn"]["id"]
    tid = turno(RETOMADA if retomada else PEDIDO_APROVACAO if etapa == "aprovacao" else PEDIDO)
    esperar_turno(c, t, tid, "turn/completed")
    if not retomada:
        tid = turno("Conte lentamente até cem por extenso, sem ferramentas.")
        try:
            esperar_turno(c, t, tid, "turn/started")
            c.rpc("turn/interrupt", {"threadId": t, "turnId": tid})
            fim = esperar_turno(c, t, tid, "turn/completed")
            c.registro["interrupcao"] = filtrar(fim.get("turn", {}).get("status"), "status")
        except (ValueError, TimeoutError, EOFError):
            c.registro["interrupcao"] = "lacuna: interrupção sem confirmação"
    if etapa == "aprovacao":
        c.rpc("thread/resume", {**base, "threadId": t})
        tid = turno(RETOMADA)
        esperar_turno(c, t, tid, "turn/completed")
        c.registro["retomada_mesmo_processo"] = True
    return t


def acp(c):
    c.rpc("initialize", {"protocolVersion": 1, "clientInfo": {"name": "med05", "version": "1"},
                          "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False},
                                                 "terminal": False}})
    conversa = c.rpc("session/new", {"cwd": os.getcwd(), "mcpServers": []})
    efetivo = conversa.get("models", {}).get("currentModelId")
    if efetivo is not None and efetivo != MODELOS["agy"]:
        c.registro["modelo_divergente"] = True
        return None
    s = conversa["sessionId"]
    c.registro["lista_fechada_settings"] = "lacuna: ACP não aceita --settings; entrada equivalente não observada"
    try:
        c.rpc("session/set_mode", {"sessionId": s, "modeId": "accept-edits"})
        c.registro["modo_solicitado"] = "accept-edits"
    except ValueError:
        c.registro["modo_solicitado"] = "lacuna: servidor recusou session/set_mode"
    c.rpc("session/prompt", {"sessionId": s, "prompt": [{"type": "text", "text": PEDIDO_APROVACAO}]})
    # Erro de load é lacuna, nunca nova chamada ou alternativa com permissão ampla.
    c.rpc("session/load", {"sessionId": s, "cwd": os.getcwd(), "mcpServers": []})
    c.rpc("session/prompt", {"sessionId": s, "prompt": [{"type": "text", "text": RETOMADA}]})
    if c.fim - time.monotonic() >= 15:
        seq = c.pedir_rpc("session/prompt", {"sessionId": s, "prompt": [
            {"type": "text", "text": "Conte lentamente até cem por extenso, sem ferramentas."}]})
        while True:
            obj = c.receber()
            if obj.get("id") == seq and "method" not in obj:
                c.registro["interrupcao"] = "lacuna: prompt encerrou antes de session/cancel"
                break
            c.atender(obj)
            if obj.get("method") == "session/update" and obj.get("params", {}).get("update", {}).get(
                    "sessionUpdate") == "agent_message_chunk":
                c.enviar({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": s}})
                fim = c.esperar_rpc(seq)
                c.registro["interrupcao"] = filtrar(fim.get("stopReason"), "stopReason")
                break
    else:
        c.registro["interrupcao"] = "lacuna: prazo restante insuficiente para cancelamento"
    return s


def estado_arquivo_sintetico(pasta):
    prova = pasta / "prova.txt"
    try:
        modo = prova.lstat().st_mode
    except FileNotFoundError:
        return "ausente"
    if not stat.S_ISREG(modo):
        return "diferente"
    with prova.open("rb") as f:
        return "exato" if f.read(100) == b"MED05_INICIO" else "diferente"


def ler_metadados(c):
    linhas, fins = [], 0
    prazo = time.monotonic() + 20
    while fins < 2:
        if time.monotonic() >= prazo:
            raise TimeoutError
        nome, linha = c.fila.get(timeout=max(0.001, prazo - time.monotonic()))
        if nome == "fim":
            fins += 1
        elif nome == "limite":
            raise OverflowError
        elif nome == "saida":
            linhas.append(linha)
        elif nome == "erro":
            c.registro["erro_omitido"] = True
    return b"".join(linhas).decode(errors="replace")


def executar(provedor, falso=False, etapa="completa"):
    marca = "/tmp/.jangada-isolado"
    montado = any(l.split()[4] == marca for l in Path("/proc/self/mountinfo").read_text().splitlines())
    if not falso and (not montado or os.environ.get("JANGADA_ISOLADO") != "1"):
        raise ValueError("sem prova de isolamento")
    pids_antes = {p.name for p in Path("/proc").glob("[0-9]*")}
    limite = 1 if etapa == "aprovacao" else 4
    if etapa == "aprovacao" and provedor != "codex":
        raise ValueError("etapa de aprovação só aceita codex")
    saida = {"bwrap": montado and not falso, "simulado": falso, "etapa": etapa,
             "chamadas": [], "capacidades": {},
             "limites_do_ensaio": ["aprovação enviada não comprova decisão aplicada",
                                   "metadados não comprovam modelo ou esforço efetivos",
                                   "agy ACP retoma na mesma conexão; persistência após reinício é lacuna",
                                   "consumo do turno não comprova cota da assinatura"]}
    conta = 0
    def abrir(args, funcao=None):
        nonlocal conta
        if conta >= limite:
            raise ValueError("teto de chamadas")
        conta += 1
        r = {"numero": conta, "operacao": args[0], "argumentos": args}
        r["protocolo"] = "acp" if "acp" in args else "stream-json" if "stream-json" in args else "app-server" if "app-server" in args else "metadados"
        saida["chamadas"].append(r)
        c = Canal([provedor, *args], r)
        try:
            if funcao:
                if provedor == "claude":
                    c.enviar({"type": "control_request", "request_id": "00000000-0000-4000-8000-000000000005",
                              "request": {"subtype": "initialize", "hooks": {}}})
                return funcao(c)
            c.p.stdin.close()
            # Versão, ajuda e catálogo também têm teto de bytes e tempo.
            texto = ler_metadados(c)
            if args == ["--version"]:
                v = re.search(r"\b\d+\.\d+\.\d+\b", texto)
                saida["versao"] = v[0] if v else None
            elif args == ["models"]:
                registrar_catalogo(saida, [l.split()[0] for l in texto.splitlines() if l.split()])
                r.update({k: saida[k] for k in ("modelos", "modelos_entradas_recebidas",
                    "modelos_entradas_reconhecidas", "modelos_campos", "catalogo_completo")})
            else:
                saida["opcoes_anunciadas"] = sorted(set(re.findall(
                    r"--(?:input-format|output-format|resume|effort|append-system-prompt|permission-prompt-tool|no-daemon)\b", texto)))
        except (TimeoutError, EOFError, OverflowError, ValueError, KeyError, TypeError, OSError, queue.Empty):
            r["resultado"] = "lacuna: prazo, fim, formato ou erro; texto omitido"
        finally:
            c.fechar()
            if r["codigo"] != 0:
                r["resultado"] = "lacuna: CLI encerrou com erro ou exigiu sinal"
                if args == ["models"]:
                    saida.pop("modelos", None)
                    saida["catalogo_completo"] = r["catalogo_completo"] = False
                elif args == ["--version"]:
                    saida.pop("versao", None)
            r["estado_arquivo_sintetico"] = estado_arquivo_sintetico(Path.cwd())
            r["arquivo_sintetico"] = r["estado_arquivo_sintetico"] == "exato"
        return None
    if etapa == "completa":
        abrir(["--version"])
    if provedor == "agy":
        abrir(["models"])
        if MODELOS[provedor] not in saida.get("modelos", []):
            saida["lacuna"] = ("modelo fixo ausente no catálogo completo" if saida.get("catalogo_completo") else
                               "modelo fixo não confirmado; catálogo incompleto ou indisponível")
            return saida
        flags = ["--model", MODELOS[provedor], "--mode", "accept-edits", "--settings",
                 json.dumps({"permissions": {"allow": ["command(" + c + ")" for c in LISTA_AGY]}})]
        base = Path.cwd()
        (base / "stream").mkdir()
        os.chdir(base / "stream")
        abrir([*flags, "--input-format", "stream-json", "--output-format", "stream-json"], stream_agy)
        (base / "acp").mkdir()
        os.chdir(base / "acp")
        abrir(["acp"], acp)
    elif provedor == "codex":
        if etapa == "completa":
            abrir(["app-server", "--help"])
        args = ["--no-daemon", "-c", 'mcp_servers={}', "-c", 'hooks={}', "app-server"]
        conversa = abrir(args, lambda c: codex(c, etapa=etapa))
        if etapa == "completa" and isinstance(conversa, str) and re.fullmatch(r"[a-fA-F0-9-]{36}", conversa):
            abrir(args, lambda c: codex(c, conversa))
    else:
        abrir(["--help"])
        args = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--permission-prompt-tool", "stdio", "--model", MODELOS[provedor], "--effort", "high",
                "--append-system-prompt", "A marca de sistema desta sondagem é MED05_SISTEMA."]
        def turnos(c):
            s = stream_claude(c, PEDIDO)
            stream_claude(c, "Responda MED05_SEGUNDO e a marca guardada, sem ferramentas.", s or "")
            return s
        conversa = abrir(args, turnos)
        if conversa and re.fullmatch(r"[a-fA-F0-9-]{36}", conversa):
            abrir([*args, "--resume", conversa], lambda c: stream_claude(c, RETOMADA, conversa))
    # Eventos são evidência, não homologação: ausência nunca vira 'não suporta'.
    estado_arquivo = estado_arquivo_sintetico(Path.cwd())
    saida["capacidades"] = {"criterio": "conferir eventos, respostas e efeitos; ausência é lacuna",
                            "arquivo_sintetico": estado_arquivo == "exato",
                            "estado_arquivo_sintetico": estado_arquivo, "protocolos": {}}
    for chamada in saida["chamadas"]:
        if chamada["protocolo"] == "metadados":
            continue
        eventos = chamada.get("eventos", [])
        metodos = sorted({e["method"] for e in eventos if e.get("method") in METODOS})
        tipos = sorted({e.get("event", e.get("type")) for e in eventos
                        if e.get("event", e.get("type")) in ENUMS})
        resumo = {"metodos_observados": metodos, "tipos_observados": tipos,
                  "resultados_stream": sum(e.get("event", e.get("type")) == "result" for e in eventos),
                  "decisoes_enviadas": len(chamada.get("decisoes_enviadas", [])),
                  "marcas_recebidas": chamada.get("marcas", []),
                  "fim_natural": chamada.get("encerrou_por_eof"),
                  "arquivo_sintetico": chamada.get("arquivo_sintetico"),
                  "estado_arquivo_sintetico": chamada.get("estado_arquivo_sintetico"),
                  "grupo_encerrado": chamada.get("grupo_encerrado"),
                  "interrupcao": chamada.get("interrupcao"),
                  "retomada_mesmo_processo": chamada.get("retomada_mesmo_processo"),
                  "aprovacoes_itens": chamada.get("aprovacoes_itens", []),
                  "marcas_ferramenta": chamada.get("marcas_ferramenta", []),
                  "erros_protocolo": chamada.get("erros_protocolo", []),
                  "lacuna": chamada.get("resultado")}
        saida["capacidades"]["protocolos"].setdefault(chamada["protocolo"], []).append(resumo)
    if provedor in {"codex", "claude"}:
        catalogos = [c for c in saida["chamadas"] if "modelos" in c]
        if catalogos:
            saida["modelos"] = sorted({m for c in catalogos for m in c["modelos"]})
            saida["catalogo_completo"] = all(c["catalogo_completo"] for c in catalogos)
            for campo in ("modelos_entradas_recebidas", "modelos_entradas_reconhecidas"):
                saida[campo] = sum(c[campo] for c in catalogos)
            saida["modelos_campos"] = sorted({k for c in catalogos for k in c["modelos_campos"]})[:24]
        else:
            saida["modelos_estado"] = "não informa"
        if provedor == "codex" and etapa == "aprovacao":
            saida["versao"] = saida["chamadas"][0].get("versao_initialize")
    pids_depois = {p.name for p in Path("/proc").glob("[0-9]*")}
    saida["processos_novos_remanescentes"] = len(pids_depois - pids_antes) if not falso else None
    return saida


def fixos():
    resultado = {}
    for nome in ("delegacao/modelos.py", "bin/jangada-coordenador", "bin/jangada-config"):
        texto = (RAIZ / nome).read_text()
        if nome.endswith(".py"):
            valores = [n.value for n in ast.walk(ast.parse(texto)) if isinstance(n, ast.Constant)
                       and isinstance(n.value, str) and modelo(n.value)]
        else:
            trechos = []
            for linha in texto.splitlines():
                if nome.endswith("jangada-config"):
                    m = re.match(r"JANGADA_[A-Z_]*MODELO[A-Z_]*=(.*)", linha)
                else:
                    m = re.match(r"modelo_agy=(.*)", linha)
                    trechos.extend(re.findall(r"--model ([a-z0-9.-]+)", linha)
                                   if not linha.lstrip().startswith("#") else [])
                if m:
                    trechos.append(m[1])
            valores = re.findall(r"\b(?:gemini|claude|gpt)-[a-z0-9][a-z0-9.-]+\b|\b(?:sonnet|opus)\b", " ".join(trechos))
        resultado[nome] = sorted(set(valores))
    return resultado


def nomes_configuracao():
    grupos = {p: set() for p in PROVEDORES}
    for linha in (RAIZ / "bin/jangada-config").read_text().splitlines():
        m = re.match(r"(JANGADA_[A-Z_]*MODELO[A-Z_]*)=(.*)", linha)
        if not m:
            continue
        variavel, valor = m.groups()
        provedor = "agy" if variavel in {"JANGADA_AGY_AUTOR_MODELO", "JANGADA_DELEGAR_MODELOS"} else (
            "codex" if variavel.startswith("JANGADA_CODEX_") else None)
        if provedor:
            grupos[provedor].update(m for m in re.findall(
                r"\b(?:gemini|claude|gpt)-[a-z0-9][a-z0-9.-]+\b|\b(?:sonnet|opus)\b", valor) if modelo(m))
    return grupos


def conferir_fixos(nomes, provedor, catalogo, completo=False):
    configurados = nomes_configuracao()
    def pertence(fonte, nome):
        if fonte == "bin/jangada-config":
            return nome in configurados[provedor]
        return nome.startswith({"agy": "gemini-", "codex": "gpt-", "claude": "claude-"}[provedor]) or (
            provedor == "claude" and nome in {"sonnet", "opus"})
    return {f: {m: "presente" if catalogo is not None and m in catalogo else (
                    "ausente" if completo and catalogo else "não informa")
                for m in valores if pertence(f, m)} for f, valores in nomes.items()}


def comparar(velho, novo):
    def modelos_validos(valores):
        return {m for m in valores if modelo(m)} if isinstance(valores, list) else set()
    def versao(v):
        return v if isinstance(v, str) and re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", v) else "não informa"
    fontes = ("delegacao/modelos.py", "bin/jangada-coordenador", "bin/jangada-config")
    for fonte in fontes:
        a = modelos_validos(velho.get("nomes_fixos", {}).get(fonte))
        b = modelos_validos(novo.get("nomes_fixos", {}).get(fonte))
        if a != b:
            print(f"nomes_fixos em {fonte}: acrescentados {', '.join(sorted(b-a)) or 'nenhum'}; retirados {', '.join(sorted(a-b)) or 'nenhum'}")
    for p in PROVEDORES:
        a, b = velho.get("provedores", {}).get(p), novo.get("provedores", {}).get(p)
        if a is None and b is None:
            print(p + ": não sondado")
            continue
        if (a is None) != (b is None):
            print(p + ": " + ("não sondado -> sondado" if a is None else "sondado -> não sondado"))
        a, b = a or {}, b or {}
        mudou = False
        if a.get("versao") != b.get("versao"):
            print(f"{p}: versão {versao(a.get('versao'))} -> {versao(b.get('versao'))}")
            mudou = True
        anteriores, atuais = modelos_validos(a.get("modelos")), modelos_validos(b.get("modelos"))
        if anteriores != atuais:
            print(f"{p}: modelos acrescentados {', '.join(sorted(atuais-anteriores)) or 'nenhum'}; retirados {', '.join(sorted(anteriores-atuais)) or 'nenhum'}")
            mudou = True
        elif (a.get("modelos") is None) != (b.get("modelos") is None):
            print(p + ": catálogo " + ("não informa -> informado" if a.get("modelos") is None else "informado -> não informa"))
            mudou = True
        for fonte in fontes:
            antes = a.get("conferencia_fixos", {}).get(fonte, {})
            depois = b.get("conferencia_fixos", {}).get(fonte, {})
            for m in sorted(k for k in antes.keys() | depois.keys() if modelo(k)):
                if antes.get(m) != depois.get(m):
                    estados = {"presente", "ausente", "não informa"}
                    x = antes.get(m) if antes.get(m) in estados else "não conferido"
                    y = depois.get(m) if depois.get(m) in estados else "não conferido"
                    print(f"{p}: conferencia_fixos em {fonte}: {m}: {x} -> {y}")
                    mudou = True
        for campo in ("opcoes_anunciadas", "capacidades", "lacuna", "catalogo_completo",
                      "modelos_entradas_recebidas", "modelos_entradas_reconhecidas", "modelos_campos"):
            if a.get(campo) != b.get(campo):
                print(f"{p}: {campo} alterado")
                mudou = True
        if not mudou and a and b:
            print(p + ": sem mudança nesses campos")


def ler_json(arq):
    fd = os.open(arq, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("arquivo não regular")
        dados = f.read(4 * 1024 * 1024 + 1)
    if len(dados) > 4 * 1024 * 1024:
        raise ValueError("retrato excede limite")
    return json.loads(dados)


def conta_agy(casa):
    estado_original = Path(os.environ.get("XDG_STATE_HOME") or casa / ".local/state")
    catalogo = estado_original / "jangada/contas/agy.json"
    contas = ler_json(catalogo) if catalogo.exists() or catalogo.is_symlink() else [
        {"nome": "principal", "pasta": str(casa / ".gemini/antigravity-cli")}]
    if not isinstance(contas, list) or not contas:
        raise ValueError("catálogo inválido")
    for c in contas:
        if not isinstance(c, dict) or not isinstance(c.get("nome"), str) or not re.fullmatch(
                r"[A-Za-z0-9_-]+", c["nome"]) or not isinstance(c.get("pasta"), str) or not Path(c["pasta"]).is_absolute():
            raise ValueError("conta inválida")
        if "argon" in c and type(c["argon"]) is not bool:
            raise ValueError("argon inválido")
    escolhida = os.environ.get("JANGADA_AGY_CONTA") or contas[0]["nome"]
    conta = next(c for c in contas if c["nome"] == escolhida)
    # Só metadados do arquivo. Login não é aberto nem copiado.
    login = Path(conta["pasta"]) / "antigravity-oauth-token"
    if not stat.S_ISREG(login.lstat().st_mode):
        raise ValueError("login não regular")
    return escolhida


def ambiente_provedor(provedor, base):
    env = dict(base)
    if provedor == "agy":
        if "XDG_STATE_HOME" in os.environ:
            env["XDG_STATE_HOME"] = os.environ["XDG_STATE_HOME"]
        else:
            env.pop("XDG_STATE_HOME", None)
        env.pop("JANGADA_SESSAO", None)
        env.pop("JANGADA_ISOLAR_DADOS", None)
    else:
        env["XDG_STATE_HOME"] = str(TEMP / "estado" / provedor)
        env["JANGADA_SESSAO"] = "med05"
    return env


def comando_isolador(provedor, conta, fonte, etapa):
    args = [str(RAIZ / "bin/jangada-isolar"), "--provedor", provedor]
    if conta:
        args.extend(["--conta", conta])
    return [*args, "--", "python3", "-I", "-B", "-c", fonte,
            str(RAIZ), str(TEMP), "trabalhador", provedor, etapa]


def principal(provedor, destino, anterior, etapa):
    destino = Path(destino).absolute()
    if not destino.parent.resolve().is_relative_to(Path.cwd().resolve()):
        raise ValueError("saída deve ficar na pasta atual")
    if anterior:
        velho, novo = ler_json(anterior), ler_json(destino)
        comparar(velho, novo)
        return
    if destino.exists() or destino.is_symlink():
        raise ValueError("saída já existe")
    if os.environ.get("JANGADA_ISOLADO") or os.geteuid() == 0:
        raise ValueError("rode fora da sessão de agente, sem root")
    estado = TEMP / "estado"
    cfg = TEMP / "config"
    (cfg / "jangada").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith((
        "JANGADA_", "ANTIGRAVITY_", "ANTHROPIC_", "OPENAI_", "GOOGLE_", "GEMINI_", "AGY_"))
        and k not in {"TMUX", "TMUX_PANE"}}
    env.update(XDG_STATE_HOME=str(estado), XDG_CONFIG_HOME=str(cfg), JANGADA_CORE_PATH=str(RAIZ),
               JANGADA_ISOLAR_PERFIL="agente", JANGADA_HOOK_DESLIGADO="1")
    retrato = {"formato": 1, "data_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
               "comando": ["testes/sondagem-protocolos.sh", "--provedor", provedor,
                           "--etapa", etapa, "--saida", "ARQ.json"],
               "nomes_fixos": fixos(), "provedores": {}}
    for p in PROVEDORES if provedor == "todos" else (provedor,):
        casa = Path(os.environ["HOME"])
        env_provedor = ambiente_provedor(p, env)
        conta = None
        try:
            if not shutil.which(p):
                raise ValueError("CLI ausente")
            if p == "agy":
                conta = conta_agy(casa)
            else:
                login = Path(os.environ.get("CODEX_HOME", casa / ".codex")) / "auth.json" if p == "codex" else (
                    Path(os.environ.get("CLAUDE_CONFIG_DIR", casa / ".claude")) / ".credentials.json")
                if not stat.S_ISREG(login.lstat().st_mode):
                    raise ValueError("login não regular")
        except (ValueError, OSError, KeyError, TypeError, StopIteration):
            retrato["provedores"][p] = {"lacuna": "CLI, catálogo, conta ou login original regular ausente; nenhuma chamada", "chamadas": []}
            continue
        pasta = TEMP / p
        pasta.mkdir(mode=0o700)
        fonte = Path(__file__).read_text()
        # O código do trabalhador vai como argumento fixo; nunca roda texto emitido pelo CLI.
        cmd = comando_isolador(p, conta, fonte, etapa)
        try:
            processo = subprocess.Popen(cmd, cwd=pasta, env=env_provedor, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                bruto, _erros = processo.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                processo.terminate()
                try:
                    processo.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    processo.kill()
                    processo.communicate()
                raise
            dados = json.loads(bruto) if processo.returncode == 0 else None
            if not isinstance(dados, dict) or dados.get("bwrap") is not True:
                retrato["provedores"][p] = {"lacuna": "isolamento, prazo ou formato; saída e erro omitidos"}
                continue
            retrato["provedores"][p] = dados
        except (ValueError, OSError, subprocess.TimeoutExpired):
            retrato["provedores"][p] = {"lacuna": "isolamento, prazo ou formato; saída e erro omitidos"}
    for p, dados in retrato["provedores"].items():
        catalogo = dados.get("modelos")
        dados["conferencia_fixos"] = conferir_fixos(retrato["nomes_fixos"], p, catalogo, dados.get("catalogo_completo", False))
    retrato["teto_processos_por_provedor"] = 1 if etapa == "aprovacao" else 4
    retrato["teto_processos_total"] = 1 if etapa == "aprovacao" else 12
    contagens = [len(d["chamadas"]) if "chamadas" in d else None for d in retrato["provedores"].values()]
    retrato["chamadas_contadas"] = sum(contagens) if all(n is not None for n in contagens) else None
    fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(retrato, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("Retrato gravado. Eventos são dados sem autoridade; lacunas exigem conferência.")


def autoteste():
    # Clientes falsos só conversam por canos; não importam biblioteca de rede.
    from unittest.mock import patch
    import io
    segredo = "segredo-sintetico-123"
    assert segredo not in json.dumps(filtrar({"token": segredo, "message": segredo,
                                              "error": {"code": 42, "message": segredo}}))
    erro = filtrar({"error":{"code":-32602,"message":"control_request is not supported yet token=" + segredo}})
    assert "control_request is not supported yet" in erro["error"]["message"]
    assert segredo not in json.dumps(erro)
    assert filtrar({"message":"control_request is not supported yet"})["message"] == "[texto omitido]"
    assert len(erro_curto("invalid " * 300)) <= 240
    nomes = fixos()
    fonte_autores = "delegacao/modelos.py"
    catalogo = {}
    registrar_catalogo(catalogo, [{"slug":"valor secreto"}, {"slug":"outro valor"}])
    assert catalogo["modelos_entradas_recebidas"] == 2 and catalogo["modelos_entradas_reconhecidas"] == 0
    assert catalogo["modelos_campos"] == ["slug"] and catalogo["modelos"] == []
    assert not catalogo["catalogo_completo"] and "valor secreto" not in json.dumps(catalogo)
    assert conferir_fixos(nomes,"claude",catalogo["modelos"],catalogo["catalogo_completo"])[fonte_autores]["opus"] == "não informa"
    registrar_catalogo(catalogo, [{} for _ in range(15)])
    assert catalogo["modelos_entradas_recebidas"] == 15 and catalogo["modelos_entradas_reconhecidas"] == 0
    assert catalogo["modelos_campos"] == [] and not catalogo["catalogo_completo"]
    registrar_catalogo(catalogo, [{"value":"sonnet"},{"slug":"opus[1m]"}])
    assert catalogo["modelos_entradas_recebidas"] == 2 and catalogo["modelos_entradas_reconhecidas"] == 1
    assert catalogo["modelos_campos"] == ["slug","value"] and not catalogo["catalogo_completo"]
    conferencia = conferir_fixos(nomes,"claude",catalogo["modelos"],catalogo["catalogo_completo"])[fonte_autores]
    assert conferencia["sonnet"] == "presente" and conferencia["opus"] == "não informa"
    registrar_catalogo(catalogo, [{"value":"sonnet"},{"value":"opus[1m]"}])
    assert catalogo["modelos_entradas_reconhecidas"] == 1 and not catalogo["catalogo_completo"]
    assert conferir_fixos(nomes,"claude",catalogo["modelos"],False)[fonte_autores]["opus"] == "não informa"
    registrar_catalogo(catalogo, [{"value":"sonnet"},{"value":"haiku"}])
    assert catalogo["catalogo_completo"] and conferir_fixos(nomes,"claude",catalogo["modelos"],True)[fonte_autores]["opus"] == "ausente"
    registrar_catalogo(catalogo, [])
    assert not catalogo["catalogo_completo"] and conferir_fixos(nomes,"claude",[],False)[fonte_autores]["opus"] == "não informa"
    for provedor, entradas, conhecido, desconhecido in (
            ("codex",[{"id":"gpt-6-luna"},{"slug":"valor privado"}],"gpt-6-luna","gpt-6.1-sol"),
            ("agy",["gemini-4-neon-high","formato_desconhecido"],"gemini-4-neon-high","gemini-4-hydrogen-high")):
        registrar_catalogo(catalogo, entradas, campos_id=("id",))
        assert catalogo["modelos_entradas_recebidas"] == 2 and catalogo["modelos_entradas_reconhecidas"] == 1
        conferencia = conferir_fixos(nomes,provedor,catalogo["modelos"],catalogo["catalogo_completo"])[fonte_autores]
        assert conferencia[conhecido] == "presente" and conferencia[desconhecido] == "não informa"
    registrar_catalogo(catalogo,[{"id":"gpt-6-luna"}],campos_id=("id",),fim=False)
    assert not catalogo["catalogo_completo"]
    registrar_catalogo(catalogo,[{"id":"gpt-6-luna"}])
    assert catalogo["catalogo_completo"]
    registrar_catalogo(catalogo,[{**{"campo_"+str(i):segredo for i in range(40)},"chave-invalida":segredo,"x"*40:segredo}])
    assert len(catalogo["modelos_campos"]) == 24
    assert all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}",k) for k in catalogo["modelos_campos"])
    assert segredo not in json.dumps(catalogo)
    registrar_catalogo(catalogo,[{"chave-invalida":segredo,"x"*40:segredo}])
    assert catalogo["modelos_campos"] == []
    print("ok: catálogos desconhecidos, parciais, vazios e paginados não viram ausência; campos limitados sem valores")
    coletor = Canal.__new__(Canal)
    coletor.marcas, coletor.marcas_ferramenta, coletor.fragmentos = set(), set(), {}
    for item, delta in (("a","MED05_RETO"),("b","MADA")):
        coletor.observar_marcas({"method":"item/agentMessage/delta","params":{"itemId":item,"delta":delta}})
    assert not coletor.marcas
    coletor.observar_marcas({"method":"item/agentMessage/delta","params":{"itemId":"a","delta":"MADA"}})
    assert coletor.marcas == {"MED05_RETOMADA"}
    for delta in ("MED05_PER","MITIR"):
        coletor.observar_marcas({"method":"item/commandExecution/outputDelta","params":{"itemId":"c","delta":delta}})
    assert coletor.marcas_ferramenta == {"MED05_PERMITIR"}
    coletor.marcas.clear()
    coletor.marcas_ferramenta.clear()
    for sessao, pedido, texto in (("a",1,"MED05_RETO"),("b",1,"MADA"),("a",2,"MADA")):
        coletor.pedido_acp = pedido
        coletor.observar_marcas({"method":"session/update","params":{"sessionId":sessao,"update":{
            "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":texto}}}})
    assert not coletor.marcas
    coletor.pedido_acp = 1
    coletor.observar_marcas({"method":"session/update","params":{"sessionId":"a","update":{
        "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"MADA"}}}})
    assert coletor.marcas == {"MED05_RETOMADA"}
    for status, texto in (("completed","MED05_PERMITIR"),("failed","MED05_NEGAR")):
        coletor.observar_marcas({"method":"session/update","params":{"sessionId":"a","update":{
            "sessionUpdate":"tool_call_update","status":status,"content":[{
                "type":"content","content":{"type":"text","text":texto}}]}}})
    assert coletor.marcas_ferramenta == {"MED05_PERMITIR"}
    assert filtrar({"currentModelId":"gemini-4-neon-high"})["currentModelId"] == "gemini-4-neon-high"
    print("ok: ACP acumula por sessão e pedido, lê ferramenta concluída e conserva currentModelId")
    arquivo = TEMP / "teste-arquivo"
    arquivo.mkdir()
    assert estado_arquivo_sintetico(arquivo) == "ausente"
    (arquivo / "prova.txt").write_bytes(b"MED05_INICIO\n")
    assert estado_arquivo_sintetico(arquivo) == "diferente"
    (arquivo / "prova.txt").write_bytes(b"MED05_INICIO")
    assert estado_arquivo_sintetico(arquivo) == "exato"
    print("ok: arquivo sintético distingue ausente, diferente e exato")
    fim = Canal.__new__(Canal)
    fim.fila, fim.registro = queue.Queue(), {}
    fim.leitores = [object(), object()]
    for nome, texto in (("erro",b"segredo"),("fim",b""),("saida",b"CLI 0.0.1"),("saida",b" catalogo"),("fim",b"")):
        fim.fila.put((nome,texto))
    assert ler_metadados(fim) == "CLI 0.0.1 catalogo" and fim.registro["erro_omitido"]
    print("ok: metadados esperam os dois marcadores fim, sem consultar a vida das leitoras")
    assert seguro({"command": "printf MED05_PERMITIR"})
    assert not seguro({"command": "printf MED05_PERMITIR; id"})
    assert not seguro({"command": "printf MED05_PERMITIR", "additionalPermissions": {}})
    assert seguro({"command": COMANDOS_APROVACAO["permitir"], "additionalPermissions": None})
    assert seguro({"command": shlex.join(["/bin/bash", "-lc", COMANDOS_APROVACAO["permitir"]])})
    assert not seguro({"command": COMANDOS_APROVACAO["permitir"] + "; id"})
    assert fixos()["delegacao/modelos.py"]
    assert set(fixos()["bin/jangada-coordenador"]) == {"gemini-4-hydrogen-high", "gpt-6-astra", "opus"}
    assert not marcas_resposta({"type": "user", "message": {"content": "MED05_SISTEMA"}})
    original = TEMP / "estado-original"
    contas = []
    for nome in ("primeira", "segunda"):
        pasta = original / "jangada/contas" / nome
        pasta.mkdir(parents=True)
        (pasta / "antigravity-oauth-token").write_text(segredo)
        contas.append({"nome": nome, "pasta": str(pasta), "argon": False, "ignorar": segredo})
    (original / "jangada/contas/agy.json").write_text(json.dumps(contas))
    abrir_os, abrir_io = os.open, io.open
    def conferir_abertura(abrir):
        def somente_metadados(arq, *args, **kwargs):
            if isinstance(arq, (str, Path)):
                assert Path(arq).name != "antigravity-oauth-token", "tentou ler ou copiar login"
            return abrir(arq, *args, **kwargs)
        return somente_metadados
    def foto_original():
        return {p.relative_to(original): (s.st_ino, s.st_size, s.st_mtime_ns, s.st_mode)
                for p in original.rglob("*") if p.is_file() for s in [p.stat()]}
    original_antes = foto_original()
    with patch.dict(os.environ, XDG_STATE_HOME=str(original), JANGADA_SESSAO="herdada"):
        os.environ.pop("JANGADA_AGY_CONTA", None)
        with patch("os.open", side_effect=conferir_abertura(abrir_os)), patch("io.open", side_effect=conferir_abertura(abrir_io)):
            assert conta_agy(TEMP / "casa") == "primeira"
            os.environ["JANGADA_AGY_CONTA"] = "segunda"
            escolhida = conta_agy(TEMP / "casa")
            assert escolhida == "segunda"
        assert foto_original() == original_antes
        cmd = comando_isolador("agy", escolhida, "fonte sintética", "completa")
        assert cmd[:5] == [str(RAIZ / "bin/jangada-isolar"), "--provedor", "agy", "--conta", "segunda"]
        base = dict(os.environ, XDG_STATE_HOME=str(TEMP / "estado"), JANGADA_ISOLAR_DADOS="herdado")
        e = ambiente_provedor("agy", base)
        assert e["XDG_STATE_HOME"] == str(original)
        assert "JANGADA_SESSAO" not in e and "JANGADA_ISOLAR_DADOS" not in e
        os.environ.pop("XDG_STATE_HOME")
        assert "XDG_STATE_HOME" not in ambiente_provedor("agy", base)
    print("ok: agy, catálogo e token originais sem cópia ou leitura do login; conta explícita")
    pasta_bin = TEMP / "bin"
    pasta_bin.mkdir()
    cliente = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shlex
import sys
p = Path(sys.argv[0]).name
args = sys.argv[1:]
esperado = os.environ.get("MED05_ESTADO_ESPERADO")
if esperado:
    assert os.environ.get("XDG_STATE_HOME") == esperado
    if p == "agy":
        assert "JANGADA_SESSAO" not in os.environ and "JANGADA_ISOLAR_DADOS" not in os.environ
    else:
        assert os.environ["JANGADA_SESSAO"] == "med05"
uuid = "12345678-1234-1234-1234-123456789abc"
def emitir(obj):
    print(json.dumps(obj), flush=True)
def rpc(i, resultado):
    emitir({"jsonrpc":"2.0", "id":i, "result":resultado})
if args == ["--version"]:
    print("CLI falso 0.0.1 segredo-sintetico-123")
    sys.exit()
if args == ["models"]:
    print("gemini-4-neon-high\tModelo sintético")
    print("gemini-4-hydrogen-high\tModelo sintético")
    sys.exit()
if "--help" in args:
    print("--no-daemon --resume --effort --input-format --output-format --append-system-prompt")
    sys.exit()
if p == "agy" and args[0] == "acp" and args != ["acp"]:
    emitir({"error":"unsupported option --model --mode --settings"})
    sys.exit(1)
if p == "agy" and args[0] != "acp":
    assert "-p" not in args
    emitir({"event":"init", "conversation_id":uuid,
            "init":{"model":"gemini-4-neon-high","cwd":str(Path.cwd()),"tools":[]}})
print("segredo-sintetico-123", file=sys.stderr, flush=True)
print("texto livre segredo-sintetico-123", flush=True)
contador = 0
pendente = None
respostas_stream = 0
turnos = 0
turno_atual = None
aprovacoes = set()
politica = None
for linha in sys.stdin:
    obj = json.loads(linha)
    if p == "agy" and args[0] != "acp":
        evento = obj.get("event")
        if evento is None:
            emitir({"event":"result", "result":{"status":"error","error":"missing required field event"}})
            sys.exit(1)
        if evento == "control_request":
            emitir({"event":"result", "result":{"status":"error","error":"control_request is not supported yet"}})
            sys.exit(2)
        if evento in {"interrupt","cancel","permission_response","approval"}:
            print("unsupported event ignored", file=sys.stderr)
            continue
        assert evento == "user" and "type" not in obj and "session_id" not in obj
        assert obj["message"]["role"] == "user"
        contador += 1
        Path("prova.txt").write_text("MED05_INICIO")
        resposta = "MED05_INICIO" if contador == 1 else "MED05_SEGUNDO MED05_INICIO"
        emitir({"event":"result","result":{"conversation_id":uuid,"status":"success",
                "response":resposta,"error":None,"num_turns":contador,
                "usage":{"input_tokens":12,"output_tokens":3},"finished_reason":"stop"}})
        continue
    metodo = obj.get("method")
    if metodo == "initialize":
        rpc(obj["id"], {"protocolVersion":1, "agentCapabilities":{"loadSession":True},
                        "userAgent":"codex_cli_rs/0.0.1"})
    elif metodo == "model/list":
        rpc(obj["id"], {"data":[{"id":"gpt-6-luna"},{"id":"gpt-6.1-sol"}], "nextCursor":None})
    elif metodo in ("thread/start", "thread/resume"):
        politica = obj["params"]["approvalPolicy"]
        assert politica in ("untrusted", "on-request")
        rpc(obj["id"], {"thread":{"id":uuid, "model":"gpt-6-luna"}})
    elif metodo == "turn/start":
        turnos += 1
        turno_atual = "12345678-1234-1234-1234-" + format(turnos, "012x")
        iniciado = {"method":"turn/started", "params":{"threadId":uuid,"turn":{"id":turno_atual}}}
        if turnos == 2:
            rpc(obj["id"], {"turn":{"id":turno_atual,"status":"starting"}})
            emitir({"method":"turn/completed", "params":{"threadId":uuid,"turn":{"id":uuid,"status":"completed"}}})
            emitir(iniciado)
        else:
            emitir(iniciado)
            emitir({"method":"thread/tokenUsage/updated", "params":{"tokenUsage":{"total":{"totalTokens":12}}}})
            retomada = "Responda MED05_RETOMADA" in obj["params"]["input"][0]["text"]
            if retomada:
                for delta in ("MED05_RETO", "MADA MED05_INICIO"):
                    emitir({"method":"item/agentMessage/delta", "params":{"threadId":uuid,
                            "turnId":turno_atual,"itemId":"retomada","delta":delta}})
                emitir({"method":"turn/completed", "params":{"threadId":uuid,"turn":{"id":turno_atual,"status":"completed"}}})
            else:
                comandos = ["printf MED05_PERMITIR", "printf MED05_NEGAR"] if politica == "on-request" else [
                    "python3 -c 'print(\"MED05_PERMITIR\")'", "python3 -c 'print(\"MED05_NEGAR\")'"]
                for i, comando in enumerate(comandos, 91):
                    emitir({"method":"item/commandExecution/requestApproval", "id":i,
                            "params":{"command":shlex.join(["/bin/bash","-lc",comando])}})
                emitir({"method":"item/tool/requestUserInput", "id":93,
                        "params":{"questions":[{"id":"q", "options":[{"label":"A"}]}]}})
            rpc(obj["id"], {"turn":{"id":turno_atual}})
    elif metodo == "turn/interrupt":
        assert obj["params"] == {"threadId":uuid,"turnId":turno_atual}
        emitir({"method":"turn/completed", "params":{"threadId":uuid,"turn":{"id":turno_atual,"status":"interrupted"}}})
        rpc(obj["id"], {})
    elif obj.get("id") in (91,92,93):
        if obj["id"] == 91:
            assert obj["result"]["decision"] == "accept"
            emitir({"method":"item/completed", "params":{"threadId":uuid,"turnId":turno_atual,
                    "item":{"id":"comando","type":"commandExecution","status":"completed",
                            "aggregatedOutput":"MED05_PERMITIR\nsegredo-sintetico-123","exitCode":0}}})
        elif obj["id"] == 92:
            assert obj["result"]["decision"] == "decline"
        aprovacao = obj["id"]
        aprovacoes.add(aprovacao)
        if aprovacoes == {91,92,93}:
            emitir({"method":"turn/completed", "params":{"threadId":uuid,"turn":{"id":turno_atual,"status":"completed"}}})
    elif metodo in ("session/new", "session/load"):
        rpc(obj["id"], {"sessionId":uuid, "models":{"currentModelId":"gemini-4-neon-high"},
                        "modes":{"currentModeId":"default","availableModes":[{"id":"accept-edits"},{"id":"auto"},{"id":"plan"}]},
                        "configOptions":[{"id":"model"},{"id":"thought_level"},{"id":"mode"}]})
    elif metodo == "session/set_mode":
        assert obj["params"] == {"sessionId":uuid,"modeId":"accept-edits"}
        if os.environ.get("MED05_RECUSAR_MODO"):
            emitir({"id":obj["id"],"error":{"code":-32602,"message":"mode accept-edits not supported yet token segredo-sintetico-123"}})
        else:
            rpc(obj["id"], {})
    elif metodo == "session/prompt":
        pendente = obj["id"]
        texto = obj["params"]["prompt"][0]["text"]
        if texto.startswith("Qual marca"):
            for trecho in ("MED05_RETO", "MADA MED05_INICIO"):
                emitir({"method":"session/update","params":{"sessionId":uuid,"update":{
                        "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":trecho}}}})
            rpc(pendente, {"stopReason":"end_turn"})
            pendente = None
            continue
        if texto.startswith("Conte lentamente"):
            emitir({"method":"session/update","params":{"sessionId":uuid,"update":{
                    "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"um"}}}})
            continue
        emitir({"method":"session/update", "params":{"update":{"sessionUpdate":"tool_call"}}})
        emitir({"method":"session/request_permission", "id":71,
                "params":{"toolCall":{"rawInput":{"CommandLine":"python3 -c 'print(\"MED05_PERMITIR\")'"}},
                          "options":[{"kind":"allow_once","optionId":"a"}]}})
    elif obj.get("id") == 71:
        assert obj["result"]["outcome"]["optionId"] == "a"
        emitir({"method":"session/update","params":{"sessionId":uuid,"update":{
                "sessionUpdate":"tool_call_update","status":"completed","content":[{
                    "type":"content","content":{"type":"text","text":"MED05_PERMITIR"}}]}}})
        emitir({"method":"session/request_permission", "id":72,
                "params":{"toolCall":{"rawInput":{"CommandLine":"python3 -c 'print(\"MED05_NEGAR\")'"}},
                          "options":[{"kind":"reject_once","optionId":"n"}]}})
    elif obj.get("id") == 72:
        assert obj["result"]["outcome"]["optionId"] == "n"
        emitir({"method":"session/update","params":{"sessionId":uuid,"update":{
                "sessionUpdate":"tool_call_update","status":"failed","content":[{
                    "type":"content","content":{"type":"text","text":"MED05_NEGAR"}}]}}})
        rpc(pendente, {"stopReason":"end_turn"})
        pendente = None
    elif metodo == "session/cancel":
        assert pendente is not None and "id" not in obj
        rpc(pendente, {"stopReason":"cancelled"})
        pendente = None
    elif obj.get("type") == "control_request":
        assert p == "claude"
        modelos = ["sonnet","opus","haiku"] + ["claude-falso-"+str(i) for i in range(12)]
        emitir({"type":"control_response","response":{"subtype":"success",
                "request_id":obj["request_id"],"response":{"models":[{"value":m} for m in modelos] +
                [{"value":"segredo-sintetico-123"}]}}})
    elif obj.get("type") == "user":
        assert p == "claude", "agy não aceita o formato do Claude"
        contador += 1
        Path("prova.txt").write_text("MED05_INICIO")
        emitir({"type":"control_request", "request_id":uuid,
                "request":{"subtype":"can_use_tool","tool_name":"Bash",
                           "input":{"command":"printf MED05_PERMITIR"}}})
        emitir({"type":"control_request", "request_id":"negar",
                "request":{"subtype":"can_use_tool","tool_name":"Bash",
                           "input":{"command":"printf MED05_NEGAR"}}})
        emitir({"type":"control_request", "request_id":"pergunta",
                "request":{"subtype":"can_use_tool","tool_name":"AskUserQuestion",
                           "input":{"questions":[{"question":"Pergunta sintética?","options":[{"label":"A"}]}]}}})
    elif obj.get("type") == "control_response":
        r = obj["response"]
        esperado = "deny" if r["request_id"] == "negar" else "allow"
        assert r["response"]["behavior"] == esperado
        if r["request_id"] == "pergunta":
            assert r["response"]["updatedInput"]["answers"] == {"Pergunta sintética?":"A"}
        respostas_stream += 1
        if respostas_stream % 3 == 0:
            emitir({"type":"result", "session_id":uuid, "subtype":"success",
                "result":"MED05_INICIO MED05_SEGUNDO MED05_RETOMADA MED05_SISTEMA segredo-sintetico-123",
                "usage":{"input_tokens":12,"output_tokens":3}})
'''
    for p in PROVEDORES:
        arq = pasta_bin / p
        arq.write_text(cliente)
        arq.chmod(0o700)
    caminho_antigo = os.environ["PATH"]
    os.environ["PATH"] = str(pasta_bin) + os.pathsep + caminho_antigo
    cwd = Path.cwd()
    try:
        for p in PROVEDORES:
            pasta = TEMP / ("falso-" + p)
            pasta.mkdir()
            os.chdir(pasta)
            with patch.dict(os.environ, XDG_STATE_HOME=str(original), JANGADA_SESSAO="herdada"):
                env = ambiente_provedor(p, dict(os.environ))
            esperado = original if p == "agy" else TEMP / "estado" / p
            env["MED05_ESTADO_ESPERADO"] = str(esperado)
            with patch.dict(os.environ, env, clear=True):
                r = executar(p, falso=True)
            assert r["simulado"] and not r["bwrap"]
            assert len(r["chamadas"]) == 4, p
            assert r["versao"] == "0.0.1"
            assert segredo not in json.dumps(r), p
            assert all(c["grupo_encerrado"] and c["codigo"] == 0 for c in r["chamadas"]), p
            assert not any("resultado" in c for c in r["chamadas"]), p
            if p == "codex":
                assert "gpt-6-luna" in r["modelos"]
                assert r["catalogo_completo"] and r["modelos_entradas_recebidas"] == r["modelos_entradas_reconhecidas"]
                decisoes = r["chamadas"][2]["decisoes_enviadas"]
                assert {d.get("decision") for d in decisoes} >= {"accept", "decline"}
                assert r["chamadas"][2]["interrupcao"] == "interrupted"
                assert "thread/resume" in {e.get("method") for e in r["chamadas"][3]["enviados"]}
                assert "MED05_RETOMADA" in r["chamadas"][3]["marcas"]
                assert r["chamadas"][2]["marcas_ferramenta"] == ["MED05_PERMITIR"]
                print("ok: codex, eventos antes da resposta, início posterior e fim antes do recibo de interrupção")
                print("ok: codex, marcas partidas por item e saída somente em item/completed")
            if p == "claude":
                assert r["capacidades"]["arquivo_sintetico"]
                assert "--resume" in r["chamadas"][3]["argumentos"]
                assert len(r["modelos"]) == 15 and {"sonnet","opus"} <= set(r["modelos"])
                assert "não informa" not in r.get("modelos_estado", "")
                assert r["modelos_entradas_recebidas"] == 32 and r["modelos_entradas_reconhecidas"] == 30
                assert r["modelos_campos"] == ["value"] and not r["catalogo_completo"]
                print("ok: catálogo Claude extraído do initialize, 15 identificadores validados")
            if p == "agy":
                assert r["catalogo_completo"] and r["modelos_entradas_recebidas"] == r["modelos_entradas_reconhecidas"] == 2
                assert r["chamadas"][3]["argumentos"] == ["acp"]
                assert r["chamadas"][3]["modo_solicitado"] == "accept-edits"
                assert r["chamadas"][3]["interrupcao"] == "cancelled"
                assert "MED05_RETOMADA" in r["chamadas"][3]["marcas"]
                assert r["chamadas"][3]["marcas_ferramenta"] == ["MED05_PERMITIR"]
                assert {(i["comando_sintetico"], i["decisao"]) for i in r["chamadas"][3]["aprovacoes_itens"]} == {
                    ("permitir","allow_once"),("negar","reject_once")}
                assert r["chamadas"][2]["marcas"] == ["MED05_INICIO","MED05_SEGUNDO"]
                print("ok: agy, estado original sem sessão; quatro chamadas no mesmo trabalhador")
                print("ok: agy stream com event; ACP sem opções, modo, aceitar, negar, retomar e cancelar")
            else:
                print("ok: " + p + ", estado temporário e sessão própria preservados")
            print("ok: " + p + ", quatro chamadas falsas, eventos, retomada e limpeza")
        pasta = TEMP / "codex-aprovacao"
        pasta.mkdir()
        os.chdir(pasta)
        r = executar("codex", falso=True, etapa="aprovacao")
        assert len(r["chamadas"]) == 1
        chamada = r["chamadas"][0]
        assert chamada["approvalPolicy"] == "untrusted"
        assert chamada["interrupcao"] == "interrupted" and chamada["retomada_mesmo_processo"]
        assert chamada["marcas_ferramenta"] == ["MED05_PERMITIR"]
        assert {(i["comando_sintetico"], i["decisao"]) for i in chamada["aprovacoes_itens"]} == {
            ("permitir", "accept"), ("negar", "decline")}
        inicio = next(e["ordem"] for e in chamada["eventos"] if e.get("method") == "turn/started"
                      and e["params"]["turn"]["id"].endswith("000000000002"))
        interromper = next(e["ordem"] for e in chamada["enviados"] if e.get("method") == "turn/interrupt")
        assert inicio < interromper
        assert segredo not in json.dumps(r)
        assert chamada["grupo_encerrado"] and chamada["codigo"] == 0
        print("ok: codex --etapa aprovacao, uma chamada, aceitar, negar, interromper e retomar no mesmo processo")
        for args, entrada, codigo in ((["--input-format","stream-json","--output-format","stream-json"],
                                      {"type":"user","message":{"content":"teste"}},1),
                                     (["--input-format","stream-json","--output-format","stream-json"],
                                      {"event":"control_request"},2),
                                     (["acp","--model",MODELOS["agy"]], {},1)):
            r = subprocess.run([str(pasta_bin / "agy"), *args], input=json.dumps(entrada)+"\n",
                               capture_output=True, text=True, timeout=5)
            assert r.returncode == codigo
        print("ok: agy falso recusa formato antigo, control_request e opções em acp")
        registro = {}
        with patch.dict(os.environ, MED05_RECUSAR_MODO="1"):
            c = Canal([str(pasta_bin / "agy"), "acp"], registro)
            try:
                acp(c)
            finally:
                c.fechar()
        assert "servidor recusou" in registro["modo_solicitado"]
        assert "mode accept-edits not supported yet" in registro["erros_protocolo"][0]["message"]
        assert segredo not in json.dumps(registro)
        print("ok: recusa de modo preserva erro curto filtrado; não inventa lista de permissões")
        from contextlib import redirect_stdout
        teste_principal = TEMP / "teste-principal"
        teste_principal.mkdir()
        os.chdir(teste_principal)
        fonte = "bin/jangada-config"
        servido = "claude-sonnet-5-5-high"
        anterior = {"nomes_fixos":{fonte:[servido]}, "provedores":{"agy":{
            "versao":"1.6.3", "modelos":[servido,"gemini-4-hydrogen-high",segredo],
            "conferencia_fixos":{fonte:{servido:"presente"}}}}}
        atual = {"nomes_fixos":{fonte:[servido,"gemini-4-neon-high"]}, "provedores":{"agy":{
            "versao":"1.6.4", "modelos":["gemini-4-neon-high",segredo],
            "conferencia_fixos":{fonte:{servido:"ausente","gemini-4-neon-high":"presente"}}}}}
        antigo, novo = teste_principal / "anterior.json", teste_principal / "atual.json"
        antigo.write_text(json.dumps(anterior))
        novo.write_text(json.dumps(atual))
        captura = io.StringIO()
        with patch("subprocess.Popen", side_effect=AssertionError("comparação não pode chamar CLI")), redirect_stdout(captura):
            principal("todos", str(novo), str(antigo), "completa")
        texto = captura.getvalue()
        assert "versão 1.6.3 -> 1.6.4" in texto
        assert "modelos acrescentados gemini-4-neon-high" in texto
        assert "retirados claude-sonnet-5-5-high, gemini-4-hydrogen-high" in texto
        assert "nomes_fixos em bin/jangada-config" in texto
        assert servido + ": presente -> ausente" in texto
        assert "codex: não sondado" in texto and "claude: não sondado" in texto
        assert segredo not in texto
        for destino, mensagem in ((novo,"saída já existe"),(TEMP / "fora.json","saída deve ficar na pasta atual")):
            with patch("subprocess.Popen", side_effect=AssertionError("recusa não pode chamar CLI")):
                try:
                    principal("todos",str(destino),"","completa")
                except ValueError as erro:
                    assert str(erro) == mensagem
                else:
                    raise AssertionError("aceitou saída inválida")
        catalogo_agy = [servido,"gemini-4-neon-high","gemini-4-hydrogen-high"]
        nomes = fixos()
        assert conferir_fixos(nomes,"agy",catalogo_agy)[fonte][servido] == "presente"
        assert conferir_fixos(nomes,"agy",[])[fonte][servido] == "não informa"
        assert conferir_fixos(nomes,"agy",["gemini-4-neon-high"],True)[fonte][servido] == "ausente"
        assert servido not in conferir_fixos(nomes,"claude",None)[fonte]
        casa = TEMP / "casa-principal"
        for pasta, arquivo in ((casa / ".codex","auth.json"),(casa / ".claude",".credentials.json")):
            pasta.mkdir(parents=True)
            (pasta / arquivo).write_text("{}")
        aberturas = []
        def iniciar_falso(cmd, **kwargs):
            provedor = cmd[cmd.index("--provedor") + 1]
            aberturas.append(provedor)
            class ProcessoFalso:
                returncode = 0
                def communicate(self, timeout):
                    return json.dumps({"bwrap":True,"modelos":catalogo_agy,"chamadas":[]}).encode(), b""
            return ProcessoFalso()
        with patch.dict(os.environ, HOME=str(casa), XDG_STATE_HOME=str(original), JANGADA_AGY_CONTA="segunda",
                        CODEX_HOME=str(casa / ".codex"), CLAUDE_CONFIG_DIR=str(casa / ".claude")):
            os.environ.pop("JANGADA_ISOLADO",None)
            with patch("os.geteuid",return_value=1000), patch("subprocess.Popen",side_effect=iniciar_falso), redirect_stdout(io.StringIO()):
                principal("todos",str(teste_principal / "principal.json"),"","completa")
        resultado = ler_json(teste_principal / "principal.json")
        assert aberturas == list(PROVEDORES)
        assert resultado["provedores"]["agy"]["conferencia_fixos"][fonte][servido] == "presente"
        assert servido not in resultado["provedores"]["claude"]["conferencia_fixos"][fonte]
        print("ok: principal compara retratos sintéticos, recusa saídas e confere modelos pela variável de origem")
        # Recusa sem a marca montada, mesmo com a variável alegando isolamento.
        with patch.object(Path, "read_text", return_value="1 2 3 4 /tmp/outro rw\n"):
            try:
                executar("agy")
            except ValueError:
                pass
            else:
                raise AssertionError("aceitou marca de isolamento falsa")
        r = {}
        c = Canal([sys.executable, "-c", "import time; time.sleep(20)"], r, limite=0.05)
        try:
            c.receber()
        except TimeoutError:
            pass
        else:
            raise AssertionError("não aplicou prazo")
        finally:
            c.fechar()
        assert r["grupo_encerrado"] and not r["encerrou_por_eof"]
        r = {}
        c = Canal([sys.executable, "-c", "import os,time; filho=os.fork(); time.sleep(20) if filho == 0 else None"], r)
        time.sleep(0.1)
        c.fechar()
        assert r["grupo_encerrado"] and r["sinais_ao_grupo"]
        print("ok: prazo encerra grupo; variável isolada não concede autoridade")
    finally:
        os.chdir(cwd)
        os.environ["PATH"] = caminho_antigo
    print("ok: filtro positivo, aprovação exata e extração de modelos; sem chamada real")


try:
    modo = sys.argv[3]
    if modo == "trabalhador":
        print(json.dumps(executar(sys.argv[4], etapa=sys.argv[5]), ensure_ascii=False))
    elif modo == "autoteste":
        autoteste()
    else:
        principal(*sys.argv[4:8])
except Exception:
    # Exceções podem carregar fragmentos de saída do provedor. Nenhum traceback sai.
    print("sondagem-protocolos: falha; detalhes externos omitidos", file=sys.stderr)
    sys.exit(1)
PY
raiz="$(cd "$(dirname "$0")/.." && pwd)"
if ((autoteste)); then modo=autoteste; else modo=principal; fi
setsid python3 -I -B "$tmp/sondagem.py" "$raiz" "$tmp" "$modo" "$provedor" "$saida" "$anterior" "$etapa" &
pid=$!
rc=0
wait "$pid" || rc=$?
pid=""
exit "$rc"
