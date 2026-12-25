#!/usr/bin/env bash
# Confere a leitura restrita e a vinculação da política congelada ao projeto.
set -euo pipefail
# shellcheck source=testes/ambiente.sh
source "$(dirname "$0")/ambiente.sh"
cd "$(dirname "$0")/.."
python3 -I -B - "$PWD" <<'PY'
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("politica", base / "nucleo/politica.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
n = 0

def recusa(funcao, *args):
    global n
    try:
        funcao(*args)
    except (ValueError, OSError, TypeError):
        n += 1
        return
    raise AssertionError(f"recusa esperada: {args!r}")

with tempfile.TemporaryDirectory() as t:
    config = Path(t) / "config"
    projeto = Path(t) / "app"
    projeto.mkdir()
    politica = {"versao": 1, "raiz": str(projeto)}
    assert p.ler(config, "app", projeto) == {}
    config.mkdir()
    pasta = config / "projetos"
    pasta.mkdir()
    arquivo = pasta / "app.json"
    def gravar(obj):
        arquivo.write_text(json.dumps(obj), encoding="utf-8")
        arquivo.chmod(0o600)
    gravar(politica)
    completa = p.ler(config, "app", projeto)
    assert completa["politica_sessao"] == dict(politica, mediacao=False, timeout_max_s=180,
                                               saida_max_bytes=262144, executar=[])
    for slug in ("", ".", "..", "../app", "a/b", "a\n"):
        recusa(p.ler, config, slug, projeto)
    for obj in ([], {}, dict(politica, versao=True), dict(politica, versao=2),
                dict(politica, extra=0), dict(politica, mediacao=1),
                dict(politica, raiz=str(Path(t)/"outro"))):
        gravar(obj)
        recusa(p.ler, config, "app", projeto)
    for campo, valores in {"timeout_max_s": [True, 0, 601, 1.5, "180"],
                           "saida_max_bytes": [True, 1023, 1048577],
                           "executar": [False, {}, [dict(id="a", binario="ls")]*65]}.items():
        for valor in valores:
            gravar(dict(politica, **{campo: valor}))
            recusa(p.ler, config, "app", projeto)
    for nome in sorted(p.RECUSADOS | {"jangada", "jangada-qualquer", "hyprctl", "systemctl", "loginctl", ".", "..", "/bin/ls"}):
        recusa(p.conferir, dict(politica, executar=[dict(id="a", binario=nome)]), projeto)
    regras_ruins = [{}, dict(id=""), dict(id="x"*65, binario="ls"),
                    dict(id="a", binario="ls", script_relativo="a"),
                    dict(id="a", binario="ls", extra=0),
                    dict(id="a", binario="ls", argumentos_obrigatorios=["x"])]
    for campo in ("prefixo_obrigatorio", "proibir_flags", "argumentos_obrigatorios"):
        for valor in ("a", [1], ["a\n"], ["\x7f"], ["\u0085"]):
            regras_ruins.append(dict(id="a", binario="ls", **{campo: valor}))
    for script in ("", "/a", "a/", "a//b", "./a", "a/../b", "a/./b", "a\n"):
        regras_ruins.append(dict(id="a", script_relativo=script))
    for regra in regras_ruins:
        recusa(p.conferir, dict(politica, executar=[regra]), projeto)
    recusa(p.conferir, dict(politica, executar=[dict(id="a", binario="ls")]*2), projeto)
    for dados in (b'{"versao":1,"versao":1}', b'\xff', b'NaN', b'{' , b' '*65537):
        arquivo.write_bytes(dados)
        recusa(p.ler, config, "app", projeto, True, True)
    gravar(politica)
    arquivo.chmod(0o620)
    recusa(p.ler, config, "app", projeto)
    arquivo.chmod(0o600)
    pasta.chmod(0o722)
    recusa(p.ler, config, "app", projeto)
    pasta.chmod(0o700)
    os.link(arquivo, pasta / "ligacao")
    recusa(p.ler, config, "app", projeto)
    (pasta / "ligacao").unlink()
    arquivo.unlink()
    arquivo.symlink_to(projeto / "ausente")
    recusa(p.ler, config, "app", projeto)
    arquivo.unlink()
    os.mkfifo(arquivo)
    resultado = subprocess.run(["python3", "-I", "-B", str(base/"nucleo/politica.py"),
                               "ler", str(config), "app", str(projeto)], timeout=3, capture_output=True)
    assert resultado.returncode != 0
    arquivo.unlink()
    pasta.rmdir()
    pasta.symlink_to(projeto, target_is_directory=True)
    recusa(p.ler, config, "app", projeto)
    pasta.unlink()
    pasta.mkdir()
    link = Path(t)/"config-link"
    link.symlink_to(config, target_is_directory=True)
    recusa(p.ler, link, "app", projeto)
    gravar(dict(politica, mediacao=True, executar=[dict(id="a", binario="python3"),
                                                 dict(id="b", script_relativo="testes/verificar.sh")]))
    congelada = p.ler(config, "app", projeto)
    for sm, sp in ((True, False), (False, True), (True, True)):
        nova = p.ler(config, "app", projeto, sm, sp)["politica_sessao"]
        assert nova["mediacao"] == (not sm)
        assert bool(nova["executar"]) == (not sp)
    registro = dict(congelada, raiz=str(projeto), worktree="")
    assert p.conferir_congelada(registro)
    gravar(politica)
    assert p.conferir_congelada(registro)
    for chave in ("politica_sessao", "politica_sha256"):
        ruim = dict(registro)
        del ruim[chave]
        recusa(p.conferir_congelada, ruim)
    recusa(p.conferir_congelada, dict(registro, politica_sha256="0"*64))
    recusa(p.conferir_congelada, dict(registro, raiz=str(Path(t)/"outro")))
    ruim = copy.deepcopy(registro)
    ruim["politica_sessao"]["timeout_max_s"] = True
    ruim["politica_sha256"] = p.resumo(ruim["politica_sessao"])
    recusa(p.conferir_congelada, ruim)
    protegido = Path(t)/"sessao.json"
    protegido.write_text(json.dumps(registro))
    p.conferir_registro(protegido, projeto)
    recusa(p.conferir_registro, protegido, Path(t)/"outro")
    protegido.write_text("{")
    recusa(p.conferir_registro, protegido, projeto)
    protegido.unlink()
    protegido.symlink_to(arquivo)
    recusa(p.conferir_registro, protegido, projeto)
    protegido.unlink()
    protegido.mkdir()
    recusa(p.conferir_registro, protegido, projeto)
    protegido.rmdir()
    p.conferir_registro(protegido, projeto)
print(f"ok: política, {n} recusas e conferências de padrões, redução e congelamento")
PY
