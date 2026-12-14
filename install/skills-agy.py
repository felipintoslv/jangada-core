#!/usr/bin/env python3
"""Copia skills do agy; o registro só reconhece a cópia, nunca orienta remoções."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import time

REGISTRO = '.jangada-skill.json'


def arvore(pasta, fonte=False):
    itens = {}
    def percorrer(atual, relativo=''):
        itens[relativo] = ['d', stat.S_IMODE(atual.stat().st_mode)]
        for entrada in sorted(atual.iterdir()):
            if entrada.name == '__pycache__' or entrada.name.endswith('.pyc'):
                continue
            if not relativo and entrada.name == REGISTRO:
                if fonte:
                    raise ValueError('origem usa o nome reservado do registro')
                continue
            nome = relativo + entrada.name
            modo = stat.S_IMODE(entrada.lstat().st_mode)
            if entrada.is_symlink():
                if fonte:
                    raise ValueError('link na origem: ' + nome)
                itens[nome] = ['l', modo, os.readlink(entrada)]
            elif entrada.is_dir():
                percorrer(entrada, nome + '/')
            else:
                with os.fdopen(os.open(entrada, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as arquivo:
                    if not stat.S_ISREG(os.fstat(arquivo.fileno()).st_mode):
                        raise ValueError('entrada não regular: ' + nome)
                    itens[nome] = ['f', modo, hashlib.file_digest(arquivo, 'sha256').hexdigest()]
    if pasta.is_symlink():
        raise ValueError('link no lugar da skill')
    percorrer(pasta)
    return itens


def carregar(pasta):
    def unico(pares):
        if len(dict(pares)) != len(pares):
            raise ValueError('chave repetida')
        return dict(pares)
    with os.fdopen(os.open(pasta / REGISTRO, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as arquivo:
        if not stat.S_ISREG(os.fstat(arquivo.fileno()).st_mode):
            raise ValueError('registro não regular')
        texto = arquivo.read(1024 * 1024 + 1)
    doc = json.loads(texto, object_pairs_hook=unico) if len(texto) <= 1024 * 1024 else None
    if not isinstance(doc, dict) or set(doc) != {'versao', 'arquivos'} or type(doc['versao']) is not int or doc['versao'] != 1:
        raise ValueError('versão do registro')
    itens = doc['arquivos']
    if not isinstance(itens, dict) or '' not in itens or 'SKILL.md' not in itens:
        raise ValueError('lista do registro')
    for nome, item in itens.items():
        if not isinstance(item, list) or len(item) not in (2, 3) or item[0] not in ('d', 'f'):
            raise ValueError('tipo do registro')
        if type(item[1]) is not int or not 0 <= item[1] <= 0o7777:
            raise ValueError('modo do registro')
        caminho = nome.removesuffix('/') if item[0] == 'd' else nome
        if '\0' in nome or (nome and (any(p in ('', '.', '..') for p in caminho.split('/')) or nome != caminho + ('/' if item[0] == 'd' else ''))):
            raise ValueError('caminho do registro')
        if (item[0] == 'd' and len(item) != 2) or (item[0] == 'f' and (len(item) != 3 or not isinstance(item[2], str) or not re.fullmatch('[0-9a-f]{64}', item[2]))):
            raise ValueError('soma do registro')
    if itens[''][0] != 'd' or itens['SKILL.md'][0] != 'f':
        raise ValueError('raiz ou SKILL.md inválido')
    return itens


def guardar_se_editada(pasta, estado):
    if pasta.is_symlink():
        return
    try:
        if carregar(pasta) == arvore(pasta):
            return
    except (OSError, ValueError, RecursionError):
        pass
    backup = Path(tempfile.mkdtemp(prefix='anterior-' + time.strftime('%Y%m%d-%H%M%S-'), suffix='.bak', dir=estado))
    shutil.copytree(pasta, backup, symlinks=True, dirs_exist_ok=True)
    print('!! skill editada; cópia de segurança: ' + str(backup), file=sys.stderr)


def sincronizar(origem, destino, estado, simular):
    esperado = arvore(origem, fonte=True)
    editada, existe = False, destino.exists() or destino.is_symlink()
    if destino.is_symlink():
        alvo = os.readlink(destino)
        if not (alvo == str(origem) or alvo.endswith(('/agentes/claude/skills/' + origem.name, '/default/claude/skills/' + origem.name))):
            print('!! link alheio mantido: ' + str(destino), file=sys.stderr)
            return
    elif existe:
        try:
            registro = carregar(destino)
        except (OSError, ValueError, RecursionError):
            print('!! pasta alheia ou registro inválido; mantida: ' + str(destino), file=sys.stderr)
            return
        atual = arvore(destino)
        if atual == registro == esperado:
            print((' [simulação] manteria: ' if simular else 'ok skill já igual: ') + str(destino))
            return
        editada = atual != registro
    if simular:
        print(' [simulação] ' + ('renovaria: ' if existe else 'copiaria: ') + str(destino))
        if editada:
            print(' [simulação] guardaria edição em: ' + str(estado))
        return
    with tempfile.TemporaryDirectory(prefix='.jangada-skill-', dir=destino.parent.parent) as temporario:
        nova, anterior = Path(temporario) / 'nova', Path(temporario) / 'anterior'
        shutil.copytree(origem, nova, symlinks=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        itens = arvore(nova, fonte=True)
        (nova / REGISTRO).write_text(json.dumps({'versao': 1, 'arquivos': itens}, sort_keys=True))
        if existe:
            os.rename(destino, anterior)
        try:
            if existe:
                guardar_se_editada(anterior, estado)
            os.rename(nova, destino)
        except BaseException:
            if existe:
                os.rename(anterior, destino)
            raise
    print('ok skill do agy copiada: ' + origem.name)


def main():
    origens, destino, estado = (Path(p) for p in sys.argv[1:4])
    destino = Path(os.path.realpath(destino.parent)) / destino.name
    if destino.is_symlink():
        print('!! pasta skills em link; mantida: ' + str(destino), file=sys.stderr)
        return 0
    simular = sys.argv[4] == '1'
    if not simular:
        destino.mkdir(parents=True, exist_ok=True)
        estado.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(estado / '.skills-agy.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), 'w') as trava:
            fcntl.flock(trava, fcntl.LOCK_EX)
            return copiar(origens, destino, estado, simular)
    return copiar(origens, destino, estado, simular)


def copiar(origens, destino, estado, simular):
    erros = 0
    if not simular:
        for sobra in sorted(destino.parent.glob('.jangada-skill-*')):
            if sobra.is_symlink() or not sobra.is_dir():
                continue
            try:
                anterior = sobra / 'anterior'
                if anterior.exists() or anterior.is_symlink():
                    guardar_se_editada(anterior, estado)
                shutil.rmtree(sobra)
            except (OSError, ValueError, RecursionError) as exc:
                erros += 1
                print('!! sobra preservada: ' + str(sobra) + ': ' + str(exc), file=sys.stderr)
    for origem in sorted(origens.iterdir()):
        if not (origem / 'SKILL.md').is_file():
            continue
        try:
            sincronizar(origem, destino / origem.name, estado, simular)
        except (OSError, ValueError, RecursionError) as exc:
            erros += 1
            print('!! skill ' + origem.name + ': ' + str(exc), file=sys.stderr)
    return int(bool(erros))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print('!! cópias das skills do agy: ' + str(exc), file=sys.stderr)
        sys.exit(1)
