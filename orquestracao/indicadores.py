"""Resume os registros locais de custo, revisão e destino."""

import argparse
import json
import math
import os
import re
import stat
import statistics
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'nucleo'))
import pasta_sessao  # noqa: E402


NUMERO_MAX = 2 ** 53


def inteiro_opcional(valor):
    return valor if type(valor) is int and 0 <= valor <= NUMERO_MAX else None


def inteiro(valor):
    n = inteiro_opcional(valor)
    return 0 if n is None else n


def numero(valor):
    """Número não negativo e finito dentro do teto; recusa bool e inteiro gigante."""
    if type(valor) is int:
        return valor if 0 <= valor <= NUMERO_MAX else None
    if type(valor) is float and math.isfinite(valor) and 0 <= valor <= NUMERO_MAX:
        return valor
    return None


def texto_opcional(valor, padrao=None):
    return re.sub(r'[\ud800-\udfff]', '', valor) if isinstance(valor, str) else padrao


def tokens(d, autor):
    dados = d.get('tokens') if isinstance(d.get('tokens'), dict) else d
    return {
        'entrada': inteiro_opcional(dados.get('entrada', d.get('entrada'))),
        'saida': inteiro_opcional(dados.get('saida', d.get('saida'))),
        'cache_lido': inteiro_opcional(dados.get('cache_lido', d.get('cache_lido'))),
        'modelo': texto_opcional(dados.get('modelo', d.get('modelo'))),
        'motivo': texto_opcional(dados.get('motivo', d.get('motivo'))),
    }


def texto_terminal(valor):
    return re.sub(r'[\x00-\x1f\x7f\ud800-\udfff]', '', str(valor))


# O último é a aprovação do modelo do próprio provedor (docs/provedor-unico.md):
# conta como rodada, mas não é revisão independente.
UNICO = 'aprovado_provedor_unico'
COM_PARECER = ('aprovado', 'revisar', UNICO)
TEXTO_UNICO = 'aprovada só pelo próprio provedor'


def rodada_valida(registro):
    return registro.get('etapa') == 'revisor' and registro.get('resultado') in COM_PARECER


def rodada_unica(registro):
    """A linha é de sessão de um provedor só: o jangada-validar grava o campo em
    todas. O resultado vale por si na linha do agente que omite o campo."""
    return registro.get('provedor_unico') is True or registro.get('resultado') == UNICO


def carregar(estado, projeto, desde):
    consumos, validacoes, delegacoes = [], [], []
    with pasta_sessao.pasta_leitura(estado.resolve()) as fd_estado:
        if fd_estado is not None:
            consumos_brutos = pasta_sessao.ler_jsonl_seguro(fd_estado, 'consumo-tarefas.jsonl', cauda_se_exceder=True)
            consumos = [x for x in consumos_brutos
                        if isinstance(x.get('sessao'), str) and x['sessao']
                        and (x.get('execucao') is None or isinstance(x.get('execucao'), str))]
            origens = pasta_sessao.OrigensProtegidas(fd_estado, consumos=consumos_brutos)
            validacoes = [dict(x, origem='sessao')
                          for x in pasta_sessao.ler_historico(fd_estado, 'validar.jsonl', origens=origens)]
            try:
                with pasta_sessao.pasta_leitura('revisoes', fd_estado) as fd_rev:
                    if fd_rev is not None:
                        validacoes += [dict(x, origem='protegida')
                                       for x in pasta_sessao.ler_jsonl_seguro(fd_rev, 'validar.jsonl', cauda_se_exceder=True)]
            except OSError:
                pass
            delegacoes = pasta_sessao.ler_historico(fd_estado, 'delegacoes.jsonl', origens=origens)
    if desde:
        consumos = [x for x in consumos if isinstance(x.get('fim'), str) and x['fim'][:10] >= desde]
        validacoes = [x for x in validacoes if isinstance(x.get('data'), str) and x['data'][:10] >= desde]
        delegacoes = [x for x in delegacoes if isinstance(x.get('data'), str) and x['data'][:10] >= desde]
    if projeto:
        consumos = [x for x in consumos if x.get('projeto') == projeto]
        validacoes = [x for x in validacoes if x.get('projeto') == projeto]
        delegacoes = [x for x in delegacoes if x.get('projeto') == projeto]
    return consumos, validacoes, delegacoes


def montar(estado, projeto='', desde=''):
    return montar_com_datas(estado, projeto, desde)[0]


def montar_com_datas(estado, projeto='', desde=''):
    """Devolve também a data mais recente de cada tarefa, na ordem de `tarefas`."""
    estado = Path(estado)
    consumos, validacoes, delegacoes = carregar(estado, projeto, desde)
    por_chave = {}
    for c in consumos:
        chave = (c.get('sessao'), c.get('execucao'))
        por_chave[chave] = c
    def sessao_aberta(sessao, execucao):
        if not isinstance(sessao, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+', sessao) or sessao in {'.', '..'}:
            return False
        copia = estado / 'revisoes' / f'{sessao}.json'
        try:
            if not stat.S_ISREG(copia.lstat().st_mode):
                return False
            with copia.open(encoding='utf-8', errors='replace') as f:
                d = json.load(f)
            return isinstance(d, dict) and d.get('sessao') == sessao and d.get('execucao') == execucao
        except (OSError, ValueError):
            return False

    for registro in validacoes:
        sessao = registro.get('rotulo')
        if (registro.get('origem') != 'protegida' or not isinstance(sessao, str)
                or sessao in {'.', '..'} or not re.fullmatch(r'[A-Za-z0-9_.-]+', sessao)
                or not rodada_valida(registro)):
            continue
        execucao = registro.get('execucao') if isinstance(registro.get('execucao'), str) else None
        chave = (sessao, execucao)
        aberta = sessao_aberta(sessao, execucao)
        motivo = ('tarefa aberta; consumo medido no encerramento' if aberta
                  else 'consumo não registrado no encerramento')
        por_chave.setdefault(chave, dict(sessao=sessao, projeto=None, execucao=execucao, autor=None,
            tokens=dict(entrada=None, saida=None, cache_lido=None, modelo=None, motivo=motivo), inicio=None, fim=None,
            contexto_inicial=None, motivo_contexto=motivo))

    tarefas, datas = {}, {}
    for (sessao, execucao), c in por_chave.items():
        relacionadas = [x for x in validacoes if x.get('rotulo') == sessao and x.get('execucao') == execucao]
        protegidas = [x for x in relacionadas if x.get('origem') == 'protegida' and rodada_valida(x)]
        sessao_v = [x for x in relacionadas if x.get('origem') == 'sessao' and rodada_valida(x)]
        ds = [x for x in delegacoes if x.get('sessao') == sessao and x.get('execucao') == execucao]
        ultima = protegidas[-1] if protegidas else {}
        t = tokens(c, c.get('autor'))
        contexto = inteiro_opcional(c.get('contexto_inicial'))
        if contexto is not None:
            motivo_contexto = None
        elif isinstance(c.get('motivo_contexto'), str):
            motivo_contexto = texto_opcional(c['motivo_contexto'])
        elif 'contexto_inicial' not in c:
            motivo_contexto = 'registro anterior à medição do contexto inicial'
        else:
            motivo_contexto = 'contexto inicial não medido'
        datas[f'{sessao}:{execucao or ""}'] = max(
            [x for x in [c.get('fim')] + [v.get('data') for v in relacionadas if v.get('origem') == 'protegida'] if isinstance(x, str)],
            default='')
        tarefas[f'{sessao}:{execucao or ""}'] = dict(sessao=texto_opcional(sessao), autor=texto_opcional(c.get('autor')), tokens=t,
            contexto_inicial=contexto, motivo_contexto=motivo_contexto,
            rodadas=len(protegidas), rodadas_sessao=len(sessao_v), ultimo_resultado=texto_opcional(ultima.get('resultado')),
            delegacoes=[dict(
                papel=texto_opcional(x.get('papel')),
                destino=texto_opcional(x.get('destino')),
                modelo=texto_opcional(x.get('modelo')),
                origem='sessao',
                tokens_entrada=inteiro_opcional(x.get('tokens_local_entrada')) if x.get('destino') == 'local' else None,
                tokens_saida=inteiro_opcional(x.get('tokens_local_saida')) if x.get('destino') == 'local' else None,
                tokens_agy=inteiro_opcional(x.get('tokens_agy')))
                for x in ds],
            segundos_revisao=sum(s for x in protegidas if (s := numero(x.get('segundos'))) is not None))
        # Qualquer linha protegida serve, também a de erro, limite ou verificação local.
        if any(x.get('origem') == 'protegida' and rodada_unica(x) for x in relacionadas):
            tarefas[f'{sessao}:{execucao or ""}']['provedor_unico'] = True
    grupos = {}

    def grupo(revisor, modelo, origem, unico):
        """Conta do revisor. As rodadas de um provedor só têm conta à parte, com o campo provedor_unico."""
        k = (revisor or '?', modelo or '?', origem, unico)
        return grupos.setdefault(k, dict(revisor=k[0], modelo=k[1], origem=k[2], pareceres=0, apontamentos=0,
            procedentes=0, rejeitados=0, sem_classificacao=0, casos=0, **({'provedor_unico': True} if unico else {})))
    for v in validacoes:
        if not rodada_valida(v): continue
        revisor = texto_opcional(v.get('revisor'), '?')
        modelo = texto_opcional(v.get('modelo'), '?')
        origem = v.get('origem')
        unico = rodada_unica(v)
        g = grupo(revisor, modelo, origem, unico)
        g['pareceres'] += 1; g['apontamentos'] += inteiro(v.get('itens'))
        r = v.get('resposta')
        responde_a = v.get('responde_a')
        if isinstance(r, dict) and isinstance(responde_a, dict):
            revisor_alvo = texto_opcional(responde_a.get('revisor'), '?')
            modelo_alvo = texto_opcional(responde_a.get('modelo'), '?')
            classificado = grupo(revisor_alvo, modelo_alvo, origem, unico)
            classificado['procedentes'] += inteiro(r.get('corrigidos'))
            classificado['rejeitados'] += inteiro(r.get('rejeitados'))
            classificado['sem_classificacao'] += inteiro(r.get('sem_classificar'))
            classificado['casos'] += sum(inteiro(r.get(x)) for x in ('corrigidos', 'rejeitados', 'sem_classificar'))
    revisores = []
    for g in grupos.values():
        n = g['procedentes'] + g['rejeitados']
        g['taxa_procedencia'] = g['procedentes'] / n if n else None
        g['casos_taxa'] = n
        revisores.append(g)
    destinos = {}
    for d in delegacoes:
        destino = texto_opcional(d.get('destino'), '?')
        papel = texto_opcional(d.get('papel'), '?')
        tent = d.get('tentativas') if isinstance(d.get('tentativas'), list) else []
        if destino != 'local' and any(x.get('destino') == 'local' for x in tent if isinstance(x, dict)):
            local = destinos.setdefault((papel or '?', 'local'), dict(papel=papel or '?', destino='local', origem='sessao',
                chamadas=0, sucesso=0, recusas=0, segundos=[], tokens_entrada=None, tokens_saida=None,
                mudancas_local=0))
            local['mudancas_local'] += 1
        if destino not in {'local', 'agy'}:
            continue
        k = (papel, destino)
        g = destinos.setdefault(k, dict(papel=papel, destino=destino, origem='sessao', chamadas=0, sucesso=0, recusas=0,
            segundos=[], tokens_entrada=None, tokens_saida=None, mudancas_local=0))
        g['chamadas'] += 1
        g['sucesso'] += int(type(d.get('codigo_saida')) is int and d.get('codigo_saida') == 0 and not d.get('recusa'))
        g['recusas'] += int(bool(d.get('recusa')))
        seg = numero(d.get('segundos'))
        if seg is not None:
            g['segundos'].append(seg)
        ti = inteiro_opcional(d.get('tokens_local_entrada')) if destino == 'local' else None
        ts = inteiro_opcional(d.get('tokens_local_saida')) if destino == 'local' else None
        if ti is not None:
            g['tokens_entrada'] = (g['tokens_entrada'] or 0) + ti
        if ts is not None:
            g['tokens_saida'] = (g['tokens_saida'] or 0) + ts
    for g in destinos.values():
        segundos = g.pop('segundos')
        g['segundos_medianos'] = statistics.median(segundos) if segundos else None
    dados = dict(versao=1, tarefas=list(tarefas.values()), revisores=revisores, local_vs_agy=list(destinos.values()))
    return dados, [datas[k] for k in tarefas]


def valor(v, unidade=''):
    return 'sem dado' if v is None else f'{texto_terminal(v)}{unidade}'


def soma(valores):
    return sum(v for v in valores if type(v) is int)


def texto(dados, datas, todas=False, limite=10):
    tarefas = dados['tarefas']
    ordem = sorted(range(len(tarefas)), key=lambda i: datas[i], reverse=True)
    if not todas:
        ordem = ordem[:limite]
    sem_medicao = sum(1 for t in tarefas if type(t['tokens'].get('entrada')) is not int)
    linhas = [f"Tarefas: {len(tarefas)}"
              + (f" (as {len(ordem)} mais recentes; --todas lista todas)" if len(ordem) < len(tarefas) else ''),
              f"  total: entrada {soma(t['tokens'].get('entrada') for t in tarefas)}, "
              f"saída {soma(t['tokens'].get('saida') for t in tarefas)}, "
              f"cache lido {soma(t['tokens'].get('cache_lido') for t in tarefas)}, sem medição {sem_medicao}, "
              f"rodadas {sum(t['rodadas'] for t in tarefas)}, "
              f"rodadas sessão {sum(t['rodadas_sessao'] for t in tarefas)}, "
              f"revisão {sum(t['segundos_revisao'] for t in tarefas)} s"]
    unicas = [t for t in tarefas if t.get('provedor_unico')]
    if unicas:
        linhas.append(f"  de um provedor só: {len(unicas)} tarefa(s), {sum(t['rodadas'] for t in unicas)} rodada(s) "
                      "sem revisão independente")
    for i in ordem:
        t = tarefas[i]
        tk = t['tokens']
        linhas.append(f"  {texto_terminal(t['sessao'])}: entrada {valor(tk.get('entrada'))}, "
                      f"saída {valor(tk.get('saida'))}, cache lido {valor(tk.get('cache_lido'))}, "
                      f"contexto inicial {valor(t['contexto_inicial'])}, rodadas {t['rodadas']}, rodadas sessão {t['rodadas_sessao']}, "
                      f"revisão {t['segundos_revisao']} s"
                      + ('' if not t.get('provedor_unico') else ', ' + (
                          TEXTO_UNICO if t['ultimo_resultado'] == UNICO else 'sem revisão independente')))
    linhas += texto_revisores('Revisores', [r for r in dados['revisores'] if not r.get('provedor_unico')])
    unicos = [r for r in dados['revisores'] if r.get('provedor_unico')]
    if unicos:
        linhas += texto_revisores('Revisão só do próprio provedor, fora das contas acima', unicos)
    destinos = dados['local_vs_agy']
    linhas.append(f"Local e agy: {len(destinos)}; total: {sum(d['chamadas'] for d in destinos)} chamadas, "
                  f"{sum(d['sucesso'] for d in destinos)} sucesso(s), {sum(d['recusas'] for d in destinos)} recusa(s)")
    for d in destinos:
        linhas.append(f"  {texto_terminal(d['destino'])} / {texto_terminal(d['papel'])} [{d['origem']}]: "
                      f"{d['chamadas']} chamadas, {d['sucesso']} sucesso(s), "
                      f"{d['recusas']} recusa(s), mediana {valor(d['segundos_medianos'], ' s')}, "
                      f"tokens entrada {valor(d['tokens_entrada'])}, saída {valor(d['tokens_saida'])}, "
                      f"local transferido {d['mudancas_local']}")
    return '\n'.join(linhas)


def texto_revisores(titulo, revisores):
    totais = []
    for origem in ('protegida', 'sessao'):
        grupo = [r for r in revisores if r['origem'] == origem]
        procedentes = sum(r['procedentes'] for r in grupo)
        casos = procedentes + sum(r['rejeitados'] for r in grupo)
        totais.append(f"{origem}: {sum(r['pareceres'] for r in grupo)} pareceres, {procedentes} procedentes, "
                      f"{casos - procedentes} rejeitados, "
                      f"taxa {f'{procedentes / casos:.0%} ({casos} casos)' if casos else 'sem casos'}")
    linhas = [f"{titulo}: {len(revisores)}"]
    linhas.extend(f"  total {t}" for t in totais)
    for r in revisores:
        taxa = 'sem casos' if r['taxa_procedencia'] is None else f"{r['taxa_procedencia']:.0%} ({r['casos_taxa']} casos)"
        linhas.append(f"  {texto_terminal(r['revisor'])} / {texto_terminal(r['modelo'])} [{r['origem']}]: "
                      f"{r['procedentes']} procedentes, {r['rejeitados']} rejeitados, taxa {taxa}")
    return linhas


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--estado', default=os.environ.get('JANGADA_ESTADO', str(Path.home() / '.local/state/jangada')))
    p.add_argument('--json', action='store_true'); p.add_argument('--projeto', default=''); p.add_argument('--desde', default='')
    p.add_argument('--todas', action='store_true')
    a = p.parse_args()
    dados, datas = montar_com_datas(a.estado, a.projeto, a.desde)
    if a.json:
        print(json.dumps(dados, ensure_ascii=False, allow_nan=False))
    else:
        print(texto(dados, datas, a.todas))


if __name__ == '__main__': main()
