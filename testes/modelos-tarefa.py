#!/usr/bin/env python3
"""Valores fechados, precedência e recomposição sem comandos do registro."""

import ambiente
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("modelos", RAIZ / "delegacao/modelos.py")
modelos = importlib.util.module_from_spec(spec)
spec.loader.exec_module(modelos)


class Modelos(unittest.TestCase):
    def test_autores_e_revisores(self):
        for autor, modelo, esforco, revisor, forte in (
            ("codex", "gpt-6-luna", "medium", "claude", "opus"),
            ("codex", "gpt-6.1-sol", "high", "claude", "opus"),
            ("claude", "sonnet", "high", "codex", "gpt-6.1-sol"),
            ("claude", "opus", "high", "codex", "gpt-6.1-sol"),
            ("agy", "gemini-4-neon-high", "high", "claude", "opus"),
            ("agy", "gemini-4-hydrogen-high", "high", "codex", "gpt-6.1-sol"),
        ):
            selecao = modelos.selecionar(autor, revisor, modelo, esforco)
            self.assertEqual(selecao["revisor"]["modelo"], forte)
            self.assertEqual(modelos.conferir(selecao, autor, revisor), selecao)

    def test_par_do_mesmo_provedor_so_no_modo_unico(self):
        for provedor, (autor, revisor) in {"claude": ("sonnet", "opus"), "codex": ("gpt-6-luna", "gpt-6.1-sol"),
                                           "agy": ("gemini-4-neon-high", "gemini-4-hydrogen-high")}.items():
            with self.subTest(provedor):
                par = modelos.par_unico(provedor)
                self.assertEqual([(p, par[p]["provedor"], par[p]["modelo"]) for p in par],
                                 [("autor", provedor, autor), ("revisor", provedor, revisor)])
                self.assertEqual(par["autor"]["esforco"], modelos.AUTORES[provedor][autor])
                with self.assertRaises(ValueError):
                    modelos.selecionar(provedor, provedor, autor, "", revisor)
                with self.assertRaises(ValueError):
                    modelos.conferir(par, provedor, provedor)
        with self.assertRaises(ValueError):
            modelos.par_unico("gemini")

    def test_antigos_sem_modelo_preservados(self):
        self.assertEqual(modelos.selecionar("codex", "codex"), {})

    def test_valores_invalidos_e_autorrevisao_recusados(self):
        for a, r, m, e in (("codex", "claude", "opus", "high"),
                            ("codex", "codex", "gpt-6.1-sol", "high"),
                            ("codex", "claude", "gpt-6-luna", "high"),
                            ("agy", "agy", "gemini-4-neon-high", "high"),
                            ("agy", "claude", "gemini-4-argon-high", "high"),
                            ("agy", "claude", "gemini-4-neon-high", "medium"),
                            ("claude", "agy", "opus", "high"),
                            ("codex", "claude", "$(touch /tmp/invadido)", "high")):
            with self.assertRaises(ValueError):
                modelos.selecionar(a, r, m, e)
        with self.assertRaises(ValueError):
            modelos.selecionar("codex", "claude", "gpt-6.1-sol", "high", "sonnet")

    def test_agy_sempre_com_modelo_e_sem_esforco_no_comando(self):
        script = '''source bin/jangada-config
PERFIL_AMBIENTE=()
selecao="$(jangada_modelos_tarefa agy claude)"
jangada_modelo_argumentos "$selecao" agy; echo
jangada_modelo_argumentos "$(jangada_modelos_tarefa agy claude gemini-4-hydrogen-high)" agy; echo
jangada_modelos_tarefa claude codex
'''
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        with tempfile.TemporaryDirectory() as tmp:
            env.update(JANGADA_CORE_PATH=str(RAIZ), XDG_CONFIG_HOME=tmp, JANGADA_AGY_AUTOR_MODELO="outro")
            p = subprocess.run(["bash", "-c", script], cwd=RAIZ, env=env, capture_output=True, text=True, check=True)
        self.assertEqual(p.stdout.splitlines(),
                         [" --model gemini-4-neon-high", " --model gemini-4-hydrogen-high", "{}"])

    def test_precedencia_e_argumentos(self):
        script = '''source bin/jangada-config
PERFIL_AMBIENTE=(JANGADA_AUTOR_MODELO=gpt-6.1-sol JANGADA_AUTOR_ESFORCO=high)
selecao="$(jangada_modelos_tarefa codex claude gpt-6-luna medium)"
printf '%s\\n' "$selecao"
jangada_modelo_argumentos "$selecao" codex
'''
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        p = subprocess.run(["bash", "-c", script], cwd=RAIZ, capture_output=True, text=True,
                           env={**env, "JANGADA_CORE_PATH": str(RAIZ)})
        self.assertEqual(p.returncode, 0, p.stderr)
        linhas = p.stdout.splitlines()
        selecao = json.loads(linhas[0])
        self.assertEqual(selecao["autor"]["modelo"], "gpt-6-luna")
        self.assertIn("--model gpt-6-luna", linhas[1])
        self.assertIn("model_reasoning_effort=", linhas[1])

    def test_modelo_explicito_deduz_esforco_sem_herdar_outro_par(self):
        script = '''source bin/jangada-config
PERFIL_AMBIENTE=(JANGADA_AUTOR_MODELO=gpt-6.1-sol JANGADA_AUTOR_ESFORCO=high
                JANGADA_VALIDAR_MODELO=opus JANGADA_VALIDAR_ESFORCO=medium)
jangada_modelos_tarefa codex claude gpt-6-luna '' opus ''
'''
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        p = subprocess.run(["bash", "-c", script], cwd=RAIZ, capture_output=True, text=True,
                           env={**env, "JANGADA_CORE_PATH": str(RAIZ)})
        self.assertEqual(p.returncode, 0, p.stderr)
        selecao = json.loads(p.stdout)
        self.assertEqual(selecao["autor"]["esforco"], "medium")
        self.assertEqual(selecao["revisor"]["esforco"], "high")

    def test_perfis_legados_aceitam_revisor_e_argumentos_extras(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        with tempfile.TemporaryDirectory() as tmp:
            env.update(JANGADA_CORE_PATH=str(RAIZ), XDG_CONFIG_HOME=tmp)
            for extras in (("--revisor", "agy"), ("--revisor", "mesmo"), ("--", "--version")):
                p = subprocess.run([str(RAIZ / "bin/jangada-agente"), "--perfil", "codex-claude",
                                    "--projeto", str(Path(tmp) / "ausente"), *extras],
                                   env=env, capture_output=True, text=True)
                self.assertNotEqual(p.returncode, 0)
                self.assertNotIn("modelos da tarefa:", p.stderr)
                self.assertNotIn("argumentos do autor vazios", p.stderr)

    def test_perfil_invalido_nao_derruba_catalogo_publico(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp) / "jangada/agentes"
            pasta.mkdir(parents=True)
            (pasta / "invalido.conf").write_text("COMANDO=codex\nJANGADA_AUTOR_MODELO=inexistente\n")
            env.update(JANGADA_CORE_PATH=str(RAIZ), XDG_CONFIG_HOME=tmp)
            p = subprocess.run([str(RAIZ / "bin/jangada-agente"), "--perfis", "--json"],
                               env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            nomes = {perfil["nome"] for perfil in json.loads(p.stdout)}
            self.assertEqual(nomes, {"agy-claude", "agy-codex", "claude-codex", "codex-claude"})
            self.assertIn("perfil invalido", p.stderr)
            (pasta / "invalido.conf").unlink()
            (pasta / "claude-flash.conf").write_text("COMANDO=claude\nJANGADA_VALIDAR_REVISOR=agy\n")
            env["JANGADA_AUTOR_MODELO"] = "gpt-6-luna"
            p = subprocess.run([str(RAIZ / "bin/jangada-agente"), "--perfis", "--json"],
                               env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual([p["nome"] for p in json.loads(p.stdout)], ["codex-claude"])
            self.assertIn("perfil claude-flash", p.stderr)
            self.assertIn("perfil agy-claude", p.stderr)
            self.assertIn("perfil agy-codex", p.stderr)

    def test_abertura_recusa_opcoes_incompletas_args_e_selecao_isolada(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        with tempfile.TemporaryDirectory() as tmp:
            env.update(JANGADA_CORE_PATH=str(RAIZ), XDG_CONFIG_HOME=tmp)
            comando = [str(RAIZ / "bin/jangada-agente"), "--perfil", "codex-claude",
                       "--projeto", str(Path(tmp) / "ausente")]
            for opcoes, mensagem in ((["--revisor-modelo", "opus"], "exigem modelo do autor"),
                                     (["--revisor-esforco", "high"], "exigem modelo do autor"),
                                     (["--autor-modelo", "gpt-6-luna", "--", "--version"], "argumentos do autor vazios")):
                p = subprocess.run([*comando, *opcoes], env=env, capture_output=True, text=True)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(mensagem, p.stderr)
            env["JANGADA_ISOLADO"] = "1"
            p = subprocess.run([*comando, "--autor-modelo", "gpt-6-luna"], env=env, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("registro protegido", p.stderr)
            p = subprocess.run(comando, env=env, capture_output=True, text=True)
            self.assertNotIn("registro protegido", p.stderr)
            self.assertFalse((Path(tmp) / "ausente").exists())

    def test_abertura_confere_somente_argumentos_efetivos(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "jangada"
            (cfg / "agentes").mkdir(parents=True)
            (cfg / "jangada.conf").write_text("JANGADA_AGENTE_ARGS=--version\n")
            env.update(JANGADA_CORE_PATH=str(RAIZ), XDG_CONFIG_HOME=tmp)
            comum = [str(RAIZ / "bin/jangada-agente"), "--projeto", str(Path(tmp) / "ausente"),
                     "--autor-modelo", "gpt-6-luna", "--revisor", "claude"]
            p = subprocess.run([*comum, "--perfil", "codex-claude"], env=env, capture_output=True, text=True)
            self.assertNotIn("argumentos do autor vazios", p.stderr)
            self.assertIn("ausente", p.stderr)
            p = subprocess.run([*comum, "--agente", "codex"], env=env, capture_output=True, text=True)
            self.assertIn("argumentos do autor vazios", p.stderr)
            (cfg / "agentes/com-args.conf").write_text("COMANDO=codex\nARGS=--version\nJANGADA_VALIDAR_REVISOR=claude\n")
            p = subprocess.run([*comum, "--perfil", "com-args"], env=env, capture_output=True, text=True)
            self.assertIn("argumentos do autor vazios", p.stderr)

    def test_restauracao_usa_selecao_protegida_e_ignora_comando(self):
        codigo = (RAIZ / "bin/jangada-agentes").read_text()
        inicio = codigo.index("restaurar() {")
        fim = codigo.index("\n# Histórico de foco", inicio)
        marca = codigo.index("marca_papel() {")
        marca_papel = codigo[marca:codigo.index("\n}\n", marca) + 3]
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            estado = pasta / "estado/jangada/agentes"
            estado.mkdir(parents=True)
            protegido = pasta / "estado/jangada/revisoes"
            protegido.mkdir()
            selecao = modelos.selecionar("codex", "claude", "gpt-6-luna", "medium")
            gravavel = {"agente": "codex", "dir": str(pasta), "estado": "interrompido",
                        "comando": "touch /tmp/invadido", "modelos_tarefa": {"autor": "injetado"}}
            (estado / "s.json").write_text(json.dumps(gravavel))
            (protegido / "s.json").write_text(json.dumps({"revisor": "claude", "modelos_tarefa": selecao}))
            script = '''set -eu
source bin/jangada-config
estado_dir="$JANGADA_ESTADO/agentes"
restauravel() { return 0; }
pasta_restauravel() { printf '%s\\n' "$1"; }
confianca() { return 0; }
refazer_protocolo() { return 0; }
marcar() { return 0; }
python3() { [[ "$1" == */confianca.py ]] || command python3 "$@"; }
tmux_falso() { printf '%s\\n' "$@" >>"$TESTE_LOG"; [[ "$1" != has-session ]]; }
JANGADA_TMUX=(tmux_falso)
''' + marca_papel + codigo[inicio:fim] + "\nrestaurar s\n"
            base_env = {k: v for k, v in os.environ.items() if not k.startswith("JANGADA_")}
            env = {**base_env, "JANGADA_CORE_PATH": str(RAIZ), "XDG_STATE_HOME": str(pasta / "estado"),
                   "XDG_CONFIG_HOME": str(pasta / "config"), "TESTE_LOG": str(pasta / "log")}
            env.pop("JANGADA_ISOLADO", None)
            p = subprocess.run(["bash", "-c", script], cwd=RAIZ, env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            log = (pasta / "log").read_text()
            linhas = log.splitlines()
            self.assertIn("new-session", linhas)
            self.assertNotIn("send-keys", linhas)
            self.assertIn("--model\ngpt-6-luna", log)
            self.assertIn("JANGADA_VALIDAR_MODELO=opus", linhas)
            self.assertIn("model_reasoning_effort=", log)
            self.assertIn("remain-on-exit\nfailed", log)
            self.assertTrue(any(linha.startswith("PATH=") for linha in linhas))
            self.assertNotIn("touch /tmp/invadido", log)
            self.assertNotIn("injetado", log)
            (pasta / "log").unlink()
            (protegido / "s.json").unlink()
            p = subprocess.run(["bash", "-c", script], cwd=RAIZ, env=env, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertNotIn("new-session", (pasta / "log").read_text())
            self.assertNotIn("send-keys", (pasta / "log").read_text())
            del gravavel["modelos_tarefa"]
            (estado / "s.json").write_text(json.dumps(gravavel))
            (pasta / "log").unlink()
            p = subprocess.run(["bash", "-c", script], cwd=RAIZ, env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            log = (pasta / "log").read_text()
            self.assertIn("new-session", log)
            self.assertNotIn("send-keys", log)
            self.assertIn("remain-on-exit\nfailed", log)
            self.assertNotIn("touch /tmp/invadido", log)
            self.assertNotIn("--model\ngpt-6-luna", log)


if __name__ == "__main__":
    unittest.main()
