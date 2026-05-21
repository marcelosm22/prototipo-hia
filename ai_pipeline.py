"""HIA AI pipeline — extrai dados estruturados de uma conversa de WhatsApp
entre gestor e operador, aplica regras logísticas e calcula KPIs.

Adaptado do protótipo original em hia.py (Colab).
"""
import json
import os
from openai import OpenAI

_PROMPT_TEMPLATE = """
Você é um assistente especializado em logística de transporte rodoviário.

Analise a conversa abaixo e extraia os dados em JSON.

Regras:
- Retorne APENAS JSON válido.
- Não escreva explicações fora do JSON.
- Se uma informação não aparecer, use null.
- Datas devem estar no formato YYYY-MM-DD.
- Valores monetários devem ser números.
- Foque em logística operacional.

Estrutura obrigatória:

{{
  "contrato": {{
    "tipo": "transporte rodoviario",
    "resumo_operacao": null
  }},
  "partes": {{
    "contratante": null,
    "transportador": null
  }},
  "carga": {{
    "produto": null,
    "quantidade": null,
    "valor_mercadoria": null,
    "observacoes_carga": null
  }},
  "rota": {{
    "origem_nome": null,
    "origem_endereco": null,
    "origem_cidade": null,
    "origem_estado": null,
    "destino_nome": null,
    "destino_endereco": null,
    "destino_cidade": null,
    "destino_estado": null
  }},
  "datas": {{
    "data_coleta": null,
    "data_entrega_prevista": null,
    "prazo_texto": null
  }},
  "financeiro": {{
    "valor_frete": null,
    "forma_pagamento": null
  }},
  "risco": {{
    "tem_seguro": null,
    "responsavel_por_perda": null,
    "multa_atraso": null
  }},
  "logistica": {{
    "status": "contratado",
    "prioridade": null,
    "pendencias": [],
    "observacoes_operacionais": []
  }}
}}

Conversa:
{conversa}
"""


def extrair_dados(conversa: str) -> dict:
    """Chama OpenAI e retorna o JSON estruturado da conversa."""
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    prompt = _PROMPT_TEMPLATE.format(conversa=conversa)
    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        response_format={"type": "json_object"},
    )
    return json.loads(resp.choices[0].message.content)


def aplicar_regras(dados: dict) -> dict:
    """Aplica regras de negócio: cláusulas, alertas e pendências."""
    clausulas, alertas, pendencias = [], [], []

    carga = dados.get("carga") or {}
    risco = dados.get("risco") or {}
    datas = dados.get("datas") or {}
    rota = dados.get("rota") or {}
    financeiro = dados.get("financeiro") or {}

    valor_mercadoria = carga.get("valor_mercadoria")
    tem_seguro = risco.get("tem_seguro")
    valor_frete = financeiro.get("valor_frete")

    if valor_mercadoria and valor_mercadoria >= 50000:
        alertas.append("Carga de alto valor. Recomenda-se validação de seguro e responsabilidade.")
        clausulas.append(
            f"Em caso de perda, avaria, roubo ou extravio da carga, a responsabilidade "
            f"será atribuída conforme definido entre as partes, considerando o valor "
            f"declarado da mercadoria de R$ {valor_mercadoria:,.2f}."
        )

    if tem_seguro is False:
        alertas.append("Carga sem seguro informado.")
        clausulas.append(
            "As partes declaram ciência de que não foi informado seguro para a carga. "
            "A responsabilidade por perdas, danos ou extravio seguirá o acordo definido na contratação."
        )

    if datas.get("data_entrega_prevista"):
        clausulas.append(
            "O transportador deverá cumprir o prazo de entrega previsto. "
            "Atrasos deverão ser comunicados imediatamente ao contratante."
        )

    if not rota.get("origem_endereco"):
        pendencias.append("Endereço completo de coleta não identificado.")
    if not rota.get("destino_endereco"):
        pendencias.append("Endereço completo de entrega não identificado.")
    if not valor_frete:
        pendencias.append("Valor do frete não identificado.")
    if not datas.get("data_coleta"):
        pendencias.append("Data de coleta não identificada.")

    return {"clausulas": clausulas, "alertas": alertas, "pendencias": pendencias}


_DISTANCIAS_MOCK = {
    ("goiânia", "campinas"): 850,
    ("goiania", "campinas"): 850,
    ("ribeirão preto", "campinas"): 240,
    ("são paulo", "rio de janeiro"): 430,
    ("são paulo", "curitiba"): 410,
}


def estimar_distancia(origem: str | None, destino: str | None) -> int:
    if not origem or not destino:
        return 500
    key = (origem.lower().strip(), destino.lower().strip())
    return _DISTANCIAS_MOCK.get(key, 500)


def calcular_kpis(dados: dict, regras: dict) -> dict:
    """Calcula KPIs operacionais da operação."""
    carga = dados.get("carga") or {}
    financeiro = dados.get("financeiro") or {}
    rota = dados.get("rota") or {}
    risco = dados.get("risco") or {}

    valor_frete = financeiro.get("valor_frete") or 0
    valor_mercadoria = carga.get("valor_mercadoria") or 0

    dist_km = estimar_distancia(rota.get("origem_cidade"), rota.get("destino_cidade"))
    horas = dist_km / 60
    dias_estimados = round(horas / 8, 1)
    custo_km = round(valor_frete / dist_km, 2) if dist_km else 0

    risco_score = 0
    if risco.get("tem_seguro") is False:
        risco_score += 2
    if valor_mercadoria and valor_mercadoria > 50000:
        risco_score += 2
    if len(regras.get("pendencias", [])) > 0:
        risco_score += 1

    eficiencia = max(0, 100 - risco_score * 10)

    score = 100 - risco_score * 10 - len(regras.get("pendencias", [])) * 5
    if custo_km and custo_km < 3:
        score -= 10
    score = max(score, 0)

    return {
        "distancia_km": dist_km,
        "tempo_horas": round(horas, 1),
        "dias_estimados": dias_estimados,
        "custo_por_km": custo_km,
        "valor_frete": valor_frete,
        "valor_mercadoria": valor_mercadoria,
        "risco_score": risco_score,
        "eficiencia": eficiencia,
        "qtd_alertas": len(regras.get("alertas", [])),
        "qtd_pendencias": len(regras.get("pendencias", [])),
        "score_final": score,
        "classificacao": _classificar(score),
    }


def _classificar(score: int) -> str:
    if score >= 80:
        return "saudavel"
    if score >= 60:
        return "moderada"
    return "critica"


def processar_conversa(conversa: str) -> dict:
    """Pipeline completo: extrai dados → aplica regras → calcula KPIs.

    Retorna dict com chaves: dados, regras, kpis.
    """
    dados = extrair_dados(conversa)

    # resumo executivo
    carga = dados.get("carga") or {}
    rota = dados.get("rota") or {}
    financeiro = dados.get("financeiro") or {}
    resumo = (
        f"Transporte de {carga.get('quantidade') or '?'} de "
        f"{carga.get('produto') or '?'} de {rota.get('origem_cidade') or '?'} "
        f"para {rota.get('destino_cidade') or '?'}, "
        f"com frete de R$ {financeiro.get('valor_frete') or '?'}."
    )
    dados.setdefault("contrato", {})["resumo_operacao"] = resumo

    regras = aplicar_regras(dados)
    kpis = calcular_kpis(dados, regras)

    return {"dados": dados, "regras": regras, "kpis": kpis}


CONVERSA_EXEMPLO = """[Gestor]: Bom dia Carlos, preciso de um caminhão para levar 20 toneladas de soja.
[Caminhoneiro]: De onde para onde?
[Gestor]: Coleta na Fazenda Santa Rita, BR-153 km 22, Goiânia - GO.
[Gestor]: Entrega no Armazém Central, Av. Industrial 500, Campinas - SP.
[Caminhoneiro]: Consigo buscar dia 05/05/2026 e entregar até 07/05/2026.
[Gestor]: O valor da carga é uns 80 mil reais.
[Caminhoneiro]: Faço o frete por 5 mil reais.
[Gestor]: Pagamento na entrega via Pix.
[Caminhoneiro]: Não tenho seguro da carga.
[Gestor]: Fechado, mas se houver perda da carga você fica responsável."""
