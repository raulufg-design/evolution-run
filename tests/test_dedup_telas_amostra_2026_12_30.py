# -*- coding: utf-8 -*-
"""Lote DEDUP TELAS AMOSTRA (30/12/2026) — trava de regressão.

O defeito (irmão do lote DEDUP E-MAIL SEMANA 1, publicado em
5bf053e): nas TELAS de resultado da amostra (o quiz embutido da
/venda, PT, e o quiz do /en, EN), o parágrafo do aviso da
construção da primeira maratona aparecia DUAS vezes, palavra por
palavra — uma no topo (a tela renderiza a lista `avisos` do
payload) e outra no Raio-X do ciclo (a tela renderiza
raio_x_ciclo.construcao_primeira_maratona.aviso) — porque o MESMO
aviso entra no payload por dois caminhos independentes
(avisos_do_plano e _raio_x_ciclo). No Raio-X ainda havia a
terceira versão resumida da mesma ideia logo antes do parágrafo
completo, composta pela própria tela.

Desenho aprovado (o mesmo do e-mail): fica UMA ocorrência, a do
Raio-X; a cópia do topo é suprimida NA MONTAGEM DA TELA
(venda.html / en.html — não no gerador do payload, que alimenta
os dois consumidores) e a frase resumida do Raio-X (ramo
não-bloqueado) sai junto; a frase do longo construível do ramo
bloqueado FICA (dado objetivo, não redundante). Guarda: a
supressão só age quando o Raio-X vai de fato exibir o aviso —
sem Raio-X no payload, o aviso continua no topo.

Como a trava renderiza de verdade: as telas montam o resultado
em JS no navegador; a trava executa as funções de renderização
EXTRAÍDAS do próprio HTML da página (montarResultadoQE /
renderResult) sob Node com um mini-DOM, alimentadas pelo payload
real dos endpoints /amostra e /en/sample, e conta as ocorrências
no texto visível resultante. Sem Node no ambiente, a trava pula
declarada (o CI e a VM da casa têm Node).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main  # noqa: F401  (a trava sobe o app via TestClient)

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None,
    reason="trava das telas precisa de Node para renderizar o JS")

RAIZ = Path(__file__).resolve().parent.parent

PAR_LIMPO_PT = ("Construção da primeira maratona: este ciclo se "
                "organiza para chegar a 28-30 km de longo")
PAR_AJUSTADO_PT = "Construção da primeira maratona ajustada"
PAR_BLOQUEADO_PT = ("Prontidão para a maratona incompleta neste "
                    "desenho")
RESUMIDA_PT = "o ciclo sobe por marcos graduais até"
FRASE_BLOQUEADO_PT = "Longo construível neste desenho"
CAB_RX_PT = "Raio-X do seu ciclo"

PAR_LIMPO_EN = "First-marathon build: this cycle is organized"
PAR_BLOQUEADO_EN = ("Marathon readiness is incomplete in this "
                    "design")
RESUMIDA_EN = "the cycle climbs in gradual milestones up to"
FRASE_BLOQUEADO_EN = "Buildable long run in this design"
CAB_RX_EN = "Cycle X-ray"

_DIAS5_PT = ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
_DIAS5_EN = ["Tue", "Wed", "Thu", "Sat", "Sun"]

PERFIL_PT = dict(
    objetivo="42 km", nivel="iniciante", rotina="forte",
    dor="nenhuma", idade_faixa="30_39", dias_treino=_DIAS5_PT,
    tempo_distancia="10 km", tempo_recente="0:55:00")
CORPO_EN = dict(
    goal="marathon", level="beginner", routine="strong",
    days=_DIAS5_EN, pain="none", age="30_39",
    time_distance="10k", time_recent="0:55:00")
RESPOSTAS_EN = dict(
    goal="marathon", level="beginner", routine="strong",
    days=_DIAS5_EN, pain="none", age="30_39")

_HARNESS_JS = r'''
'use strict';
const fs = require('fs');
const [, , htmlPath, lang, payloadPath, respostasPath] = process.argv;
const src = fs.readFileSync(htmlPath, 'utf8');
const payload = JSON.parse(fs.readFileSync(payloadPath, 'utf8'));
const respostas = JSON.parse(fs.readFileSync(respostasPath, 'utf8'));
function scanBalanced(s, start, open, close) {
  let depth = 0, i = start, str = null;
  while (i < s.length) {
    const c = s[i];
    if (str) {
      if (c === '\\') { i += 2; continue; }
      if (c === str) str = null;
      i++; continue;
    }
    if (c === '/' && s[i + 1] === '/') {
      const nl = s.indexOf('\n', i);
      i = nl < 0 ? s.length : nl + 1; continue;
    }
    if (c === '/' && s[i + 1] === '*') {
      const fim = s.indexOf('*/', i + 2);
      i = fim < 0 ? s.length : fim + 2; continue;
    }
    if (c === "'" || c === '"' || c === '`') { str = c; i++; continue; }
    if (c === open) depth++;
    else if (c === close) { depth--; if (depth === 0) return i; }
    i++;
  }
  throw new Error('scanBalanced: sem fechamento');
}
function extractFunction(s, name) {
  const sig = 'function ' + name + '(';
  const at = s.indexOf(sig);
  if (at < 0) throw new Error('funcao nao achada: ' + name);
  const brace = s.indexOf('{', at);
  const end = scanBalanced(s, brace, '{', '}');
  return s.slice(at, end + 1);
}
function extractArray(s, decl) {
  const at = s.indexOf(decl);
  if (at < 0) throw new Error('array nao achado: ' + decl);
  const br = s.indexOf('[', at);
  const end = scanBalanced(s, br, '[', ']');
  return s.slice(br, end + 1);
}
function extractLine(s, prefix) {
  const at = s.indexOf(prefix);
  if (at < 0) throw new Error('linha nao achada: ' + prefix);
  const nl = s.indexOf('\n', at);
  let line = s.slice(at, nl).trim();
  if (line.endsWith(';')) line = line.slice(0, -1);
  return line;
}
function stripTags(html) {
  return html
    .replace(/<\/(p|div|h[1-6]|li|tr)>/gi, '\n')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<[^>]*>/g, '')
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
    .replace(/&amp;/g, '&');
}
function makeNode(tag) {
  const n = {
    tagName: tag, children: [], _text: '', _html: null,
    className: '', style: {}, dataset: {},
    appendChild(c) { n.children.push(c); return c; },
    setAttribute() {}, getAttribute() { return null; },
    addEventListener() {},
  };
  Object.defineProperty(n, 'textContent', {
    get() { let t = n._text; for (const c of n.children) t += c.textContent; return t; },
    set(v) { n._text = v == null ? '' : String(v); n.children = []; n._html = null; },
  });
  Object.defineProperty(n, 'innerHTML', {
    get() { return n._html || ''; },
    set(v) { n._html = String(v); n.children = []; n._text = ''; },
  });
  return n;
}
function serialize(n, out) {
  if (n._html) { const t = stripTags(n._html).trim(); if (t) out.push(t); }
  if (n._text) out.push(n._text);
  for (const c of n.children) serialize(c, out);
  return out;
}
let lines;
if (lang === 'pt') {
  const perguntas = eval(extractArray(src, 'var PERGUNTAS_QE ='));
  const documentStub = {
    createElement: makeNode,
    getElementById: () => makeNode('div'),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  const linhaTreinoQE = new Function('document',
    extractFunction(src, 'linhaTreinoQE') + '\nreturn linhaTreinoQE;')(documentStub);
  const elResultado = makeNode('div');
  const montar = new Function(
    'document', 'elResultado', 'PERGUNTAS_QE', 'respostasQE', 'semProvaQE',
    'linhaTreinoQE', 'window', 'blocoLeadQE', 'mostrarQE', 'secao',
    'eventoQE', 'pixelQE',
    extractFunction(src, 'montarResultadoQE') + '\nreturn montarResultadoQE;')(
    documentStub, elResultado, perguntas, respostas, false,
    linhaTreinoQE, {}, () => makeNode('div'), () => {},
    { scrollIntoView() {} }, () => {}, () => {});
  montar(payload);
  lines = serialize(elResultado, []);
} else {
  const questions = eval(extractArray(src, 'const QUESTIONS='));
  const esc = eval(extractLine(src, 'const esc=').replace(/^const esc=/, ''));
  const els = {};
  const $ = id => els[id] || (els[id] = {
    style: {}, hidden: false, _t: '', _h: '',
    set textContent(v) { this._t = v; }, get textContent() { return this._t; },
    set innerHTML(v) { this._h = v; }, get innerHTML() { return this._h; },
    addEventListener() {},
  });
  const render = new Function('$', 'esc', 'QUESTIONS', 'answers',
    'semProvaEN', 'ligarBlocoLeadEN',
    extractFunction(src, 'renderResult') + '\nreturn renderResult;')(
    $, esc, questions, respostas, false, () => {});
  render(payload);
  lines = stripTags(els['q-result'].innerHTML).split('\n');
}
process.stdout.write(lines.map(l => l.trim()).filter(Boolean).join('\n') + '\n');
'''


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def _renderizar(tmp_path, pagina, lang, payload, respostas):
    js = tmp_path / "render_tela.js"
    js.write_text(_HARNESS_JS, encoding="utf-8")
    p_payload = tmp_path / "payload.json"
    p_payload.write_text(json.dumps(payload, ensure_ascii=False),
                         encoding="utf-8")
    p_resp = tmp_path / "respostas.json"
    p_resp.write_text(json.dumps(respostas, ensure_ascii=False),
                      encoding="utf-8")
    out = subprocess.run(
        ["node", str(js), str(RAIZ / pagina), lang,
         str(p_payload), str(p_resp)],
        capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


def _payload_pt(client, **sobrescrever):
    corpo = dict(PERFIL_PT)
    corpo.update(sobrescrever)
    r = client.post("/amostra", json=corpo)
    assert r.status_code == 200, r.text[:300]
    return r.json(), corpo


def _payload_en(client, **sobrescrever):
    corpo = dict(CORPO_EN)
    corpo.update(sobrescrever)
    r = client.post("/en/sample", json=corpo)
    assert r.status_code == 200, r.text[:300]
    respostas = dict(RESPOSTAS_EN)
    for chave in ("goal", "level", "routine", "days", "pain", "age"):
        if chave in sobrescrever:
            respostas[chave] = sobrescrever[chave]
    return r.json(), respostas


def test_tela_pt_aviso_construcao_uma_ocorrencia_no_raio_x(
        client, tmp_path):
    payload, respostas = _payload_pt(client)
    texto = _renderizar(tmp_path, "venda.html", "pt", payload, respostas)
    assert texto.count(PAR_LIMPO_PT) == 1
    assert RESUMIDA_PT not in texto
    # A ocorrência que fica é a do Raio-X (depois do cabeçalho dele).
    assert texto.index(PAR_LIMPO_PT) > texto.index(CAB_RX_PT)


def test_tela_pt_variantes_do_aviso(client, tmp_path):
    # Ajustado (idade 60+)
    payload, respostas = _payload_pt(client, idade_faixa="60_mais")
    respostas["idade_faixa"] = "60_mais"
    texto = _renderizar(tmp_path, "venda.html", "pt", payload, respostas)
    assert texto.count(PAR_AJUSTADO_PT) == 1
    assert RESUMIDA_PT not in texto
    # Bloqueado por dor: o aviso aparece 1x e a frase do longo
    # construível FICA (dado objetivo, não redundante).
    payload, respostas = _payload_pt(client, dor="atual")
    respostas["dor"] = "atual"
    texto = _renderizar(tmp_path, "venda.html", "pt", payload, respostas)
    assert texto.count(PAR_BLOQUEADO_PT) == 1
    assert texto.count(FRASE_BLOQUEADO_PT) == 1


def test_tela_en_aviso_construcao_uma_ocorrencia_no_raio_x(
        client, tmp_path):
    payload, respostas = _payload_en(client)
    texto = _renderizar(tmp_path, "en.html", "en", payload, respostas)
    assert texto.count(PAR_LIMPO_EN) == 1
    assert RESUMIDA_EN not in texto
    assert texto.index(PAR_LIMPO_EN) > texto.index(CAB_RX_EN)


def test_tela_en_bloqueado_mantem_frase_do_longo(client, tmp_path):
    payload, respostas = _payload_en(client, pain="current")
    texto = _renderizar(tmp_path, "en.html", "en", payload, respostas)
    assert texto.count(PAR_BLOQUEADO_EN) == 1
    assert texto.count(FRASE_BLOQUEADO_EN) == 1


def test_sem_raio_x_o_aviso_fica_no_topo_pt_e_en(client, tmp_path):
    """Guarda da supressão: payload sem raio_x_ciclo (o Raio-X não
    vai exibir o aviso) — o aviso da lista continua na tela, nos
    dois idiomas; nada some em silêncio."""
    payload, respostas = _payload_pt(client)
    sem_rx = json.loads(json.dumps(payload))
    sem_rx["semana"].pop("raio_x_ciclo", None)
    texto = _renderizar(tmp_path, "venda.html", "pt", sem_rx, respostas)
    assert texto.count(PAR_LIMPO_PT) == 1

    payload, respostas = _payload_en(client)
    sem_rx = json.loads(json.dumps(payload))
    sem_rx["semana"].pop("raio_x_ciclo", None)
    texto = _renderizar(tmp_path, "en.html", "en", sem_rx, respostas)
    assert texto.count(PAR_LIMPO_EN) == 1
