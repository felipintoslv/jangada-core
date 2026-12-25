"""Atendente da revisão: roda fora do isolamento e atende o jangada-validar de dentro.

Uso: atendente.py PASTA SESSAO VALIDAR PID_DO_PAI

O jangada-isolar o abre numa sessão de agente. Ele cria PASTA/soquete e escreve
"pronto" na saída padrão. Cada conexão traz um sha e a resposta ao parecer
anterior, dados do agente: são conferidos aqui e vão como argumentos, sem
shell, a "VALIDAR --atendido". Sai quando o pai muda ou com SIGTERM ou SIGHUP,
encerra a revisão em curso e apaga o soquete e a pasta.
"""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import unicodedata

CONEXOES = 8
TETO = 512 * 1024
LIMITE = 41 + 8192

revisao = threading.Lock()
conexoes = threading.BoundedSemaphore(CONEXOES)
filho = []


def fechar_descritores():
    for nome in os.listdir('/proc/self/fd'):
        if int(nome) > 2:
            try:
                os.close(int(nome))
            except OSError:
                pass


def abrir_soquete(caminho):
    servidor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    servidor.bind(caminho)
    servidor.listen(CONEXOES)
    servidor.settimeout(1)
    return servidor


def encerrar(pasta, caminho):
    for p in filho:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass
    for apagar, alvo in ((os.unlink, caminho), (os.rmdir, pasta)):
        try:
            apagar(alvo)
        except OSError:
            pass
    os._exit(0)


def enviar(con, texto):
    try:
        con.sendall(texto.encode())
    except OSError:
        pass


def ler_pedido(con):
    """Lê até o fim do envio ou um byte além do limite; None se não acabou em 5 s."""
    con.settimeout(5)
    dados = b''
    try:
        while len(dados) <= LIMITE:
            parte = con.recv(LIMITE + 1 - len(dados))
            if not parte:
                break
            dados += parte
    except OSError:
        return None
    return dados


def descartar_excedente(con):
    # Fechar com bytes por ler manda RST, e a recusa se perde no cliente.
    try:
        for _ in range(64):
            if not con.recv(1024):
                break
    except OSError:
        pass


def revisar(con, sessao, argumentos):
    """Roda o jangada-validar e devolve o processo, a saída e os erros."""
    enviar(con, 'ACEITO\n')
    ambiente = dict(os.environ, JANGADA_SESSAO=sessao)
    p = subprocess.Popen(argumentos, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ambiente, cwd='/',
                         start_new_session=True)
    filho.append(p)
    saida, erros = p.communicate()
    filho.remove(p)
    return p, saida, erros


def responder(con, sessao, validar):
    dados = ler_pedido(con)
    if dados is None:
        return enviar(con, 'RECUSADO pedido incompleto em 5 s\n')
    if len(dados) > LIMITE:
        enviar(con, 'RECUSADO a resposta passa de 8 KiB\n')
        return descartar_excedente(con)
    sha, _, resposta = dados.partition(b'\n')
    if not re.fullmatch(rb'[0-9a-f]{40}', sha):
        return enviar(con, 'RECUSADO o pedido não é um sha de 40 caracteres hexadecimais\n')
    try:
        resposta = resposta.decode('utf-8')
    except UnicodeDecodeError:
        return enviar(con, 'RECUSADO a resposta não é UTF-8 válido\n')
    if any(c != '\n' and unicodedata.category(c) == 'Cc' for c in resposta):
        return enviar(con, 'RECUSADO a resposta tem caracteres de controle além da quebra de linha\n')
    argumentos = [validar, '--atendido', sha.decode()]
    if resposta.strip():
        argumentos += ['--resposta', resposta]
    if not revisao.acquire(blocking=False):
        return enviar(con, 'OCUPADO\n')
    try:
        p, saida, erros = revisar(con, sessao, argumentos)
    finally:
        revisao.release()
    codigo = p.returncode if 0 <= p.returncode <= 255 else 1
    enviar(con, json.dumps({'codigo': codigo, 'saida': saida[:TETO].decode('utf-8', 'replace'),
                            'erros': erros[-TETO:].decode('utf-8', 'replace')}, ensure_ascii=False) + '\n')


def atender(con, sessao, validar):
    try:
        responder(con, sessao, validar)
    finally:
        con.close()
        conexoes.release()


def servir(servidor, pai, sessao, validar):
    while os.getppid() == pai:
        try:
            con, _ = servidor.accept()
        except (socket.timeout, InterruptedError):
            continue
        if not conexoes.acquire(blocking=False):
            con.close()
            continue
        threading.Thread(target=atender, args=(con, sessao, validar), daemon=True).start()


def main(argumentos):
    pasta, sessao, validar, pai = argumentos[0], argumentos[1], argumentos[2], int(argumentos[3])
    fechar_descritores()
    caminho = os.path.join(pasta, 'soquete')
    servidor = abrir_soquete(caminho)

    def ao_sinal(*_):
        encerrar(pasta, caminho)

    signal.signal(signal.SIGTERM, ao_sinal)
    signal.signal(signal.SIGHUP, ao_sinal)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    print('pronto', flush=True)
    sys.stdout.close()
    servir(servidor, pai, sessao, validar)
    encerrar(pasta, caminho)


if __name__ == '__main__':
    main(sys.argv[1:])
