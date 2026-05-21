"""HIA — CRM logístico (protótipo de aula).

Roda local com:  python app.py
"""
import os
from datetime import datetime
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    abort,
)

import storage
import ai_pipeline

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "hia-dev-secret")


# ---------- helpers ----------

def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def _cliente_nome(cli_id):
    c = storage.find_by_id("clientes", cli_id)
    return c["nome"] if c else "—"


def _operador_nome(op_id):
    o = storage.find_by_id("operadores", op_id)
    return o["nome"] if o else "—"


@app.context_processor
def inject_globals():
    return {
        "current_user": session.get("user_email"),
        "current_year": datetime.now().year,
    }


@app.template_filter("brl")
def brl(value):
    if value is None or value == "":
        return "—"
    try:
        return f"R$ {float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return value


@app.template_filter("status_label")
def status_label(status):
    return {
        "contratado": "Contratado",
        "em_rota": "Em rota",
        "entregue": "Entregue",
        "problema": "Problema",
    }.get(status, status)


# ---------- auth ----------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        if not email:
            flash("Informe um e-mail.", "error")
            return render_template("login.html")
        session["logged_in"] = True
        session["user_email"] = email
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- dashboard ----------

@app.route("/")
@login_required
def home():
    return redirect(url_for("dashboard"))


@app.route("/dashboard")
@login_required
def dashboard():
    operacoes = storage.load("operacoes")
    contratos = storage.load("contratos")

    ativas = [o for o in operacoes if o["status"] in ("contratado", "em_rota")]
    entregues = [o for o in operacoes if o["status"] == "entregue"]
    problemas = [o for o in operacoes if o["status"] == "problema"]

    faturamento = sum((o.get("financeiro") or {}).get("valor_frete") or 0 for o in operacoes)
    score_medio = (
        round(sum(o.get("score", 0) for o in operacoes) / len(operacoes))
        if operacoes else 0
    )
    total_alertas = sum(o.get("alertas", 0) for o in operacoes)

    # últimas 5 operações
    ultimas = sorted(operacoes, key=lambda o: o["data_criacao"], reverse=True)[:5]
    for o in ultimas:
        o["_cliente"] = _cliente_nome(o.get("cliente_id"))
        o["_operador"] = _operador_nome(o.get("operador_id"))

    # alertas consolidados
    alertas_lista = []
    for o in operacoes:
        if o["status"] in ("contratado", "em_rota") and o.get("alertas", 0) > 0:
            alertas_lista.append({
                "operacao_id": o["id"],
                "rota": f"{o['rota']['origem_cidade']} → {o['rota']['destino_cidade']}",
                "cliente": _cliente_nome(o.get("cliente_id")),
                "qtd": o["alertas"],
                "sem_seguro": not (o.get("risco") or {}).get("tem_seguro"),
            })
    alertas_lista = alertas_lista[:5]

    # dados para gráfico (frete vs mercadoria, últimas 6)
    chart_ops = sorted(operacoes, key=lambda o: o["data_criacao"], reverse=True)[:6]
    chart_ops.reverse()
    chart_labels = [o["id"].replace("ops-", "#") for o in chart_ops]
    chart_fretes = [(o.get("financeiro") or {}).get("valor_frete") or 0 for o in chart_ops]
    chart_mercadorias = [(o.get("carga") or {}).get("valor_mercadoria") or 0 for o in chart_ops]

    return render_template(
        "dashboard.html",
        kpi_ativas=len(ativas),
        kpi_entregues=len(entregues),
        kpi_problemas=len(problemas),
        kpi_faturamento=faturamento,
        kpi_score=score_medio,
        kpi_alertas=total_alertas,
        kpi_contratos_ia=len(contratos),
        ultimas=ultimas,
        alertas_lista=alertas_lista,
        chart_labels=chart_labels,
        chart_fretes=chart_fretes,
        chart_mercadorias=chart_mercadorias,
    )


# ---------- operações ----------

@app.route("/operacoes")
@login_required
def operacoes_lista():
    status_filtro = request.args.get("status", "")
    operacoes = storage.load("operacoes")
    if status_filtro:
        operacoes = [o for o in operacoes if o["status"] == status_filtro]
    for o in operacoes:
        o["_cliente"] = _cliente_nome(o.get("cliente_id"))
        o["_operador"] = _operador_nome(o.get("operador_id"))
    operacoes = sorted(operacoes, key=lambda o: o["data_criacao"], reverse=True)
    return render_template(
        "operacoes/lista.html",
        operacoes=operacoes,
        status_filtro=status_filtro,
    )


@app.route("/operacoes/<op_id>")
@login_required
def operacoes_detalhe(op_id):
    op = storage.find_by_id("operacoes", op_id)
    if not op:
        abort(404)
    op["_cliente"] = storage.find_by_id("clientes", op.get("cliente_id"))
    op["_operador"] = storage.find_by_id("operadores", op.get("operador_id"))
    contrato = None
    if op.get("contrato_id"):
        contrato = storage.find_by_id("contratos", op["contrato_id"])
    return render_template("operacoes/detalhe.html", op=op, contrato=contrato)


# ---------- contrato IA ----------

@app.route("/contrato-ia")
@login_required
def contrato_ia_nova():
    return render_template(
        "contrato_ia/nova_conversa.html",
        exemplo=ai_pipeline.CONVERSA_EXEMPLO,
    )


@app.route("/contrato-ia/processar", methods=["POST"])
@login_required
def contrato_ia_processar():
    conversa = (request.form.get("conversa") or "").strip()
    if not conversa:
        flash("Cole a conversa antes de gerar.", "error")
        return redirect(url_for("contrato_ia_nova"))

    try:
        resultado = ai_pipeline.processar_conversa(conversa)
    except Exception as e:
        flash(f"Erro ao chamar a IA: {e}", "error")
        return redirect(url_for("contrato_ia_nova"))

    contrato_id = storage.next_id("contratos", "ctr")
    contrato = {
        "id": contrato_id,
        "operacao_id": None,
        "data_geracao": storage.now_iso(),
        "conversa_original": conversa,
        "dados": resultado["dados"],
        "regras": resultado["regras"],
        "kpis": resultado["kpis"],
    }
    storage.append("contratos", contrato)
    return redirect(url_for("contrato_ia_resultado", contrato_id=contrato_id))


@app.route("/contrato-ia/<contrato_id>")
@login_required
def contrato_ia_resultado(contrato_id):
    contrato = storage.find_by_id("contratos", contrato_id)
    if not contrato:
        abort(404)
    return render_template("contrato_ia/resultado.html", contrato=contrato)


@app.route("/contrato-ia/<contrato_id>/cadastrar-operacao", methods=["POST"])
@login_required
def contrato_ia_cadastrar_operacao(contrato_id):
    contrato = storage.find_by_id("contratos", contrato_id)
    if not contrato:
        abort(404)

    dados = contrato["dados"]
    kpis = contrato["kpis"]
    regras = contrato["regras"]

    op_id = storage.next_id("operacoes", "ops")
    op = {
        "id": op_id,
        "data_criacao": datetime.now().strftime("%Y-%m-%d"),
        "status": "contratado",
        "cliente_id": None,
        "operador_id": None,
        "carga": dados.get("carga") or {},
        "rota": dados.get("rota") or {},
        "datas": dados.get("datas") or {},
        "financeiro": dados.get("financeiro") or {},
        "risco": dados.get("risco") or {},
        "score": kpis.get("score_final", 0),
        "alertas": len(regras.get("alertas", [])),
        "pendencias": len(regras.get("pendencias", [])),
        "contrato_id": contrato_id,
        "_partes": dados.get("partes") or {},
    }
    storage.append("operacoes", op)

    # atualiza contrato com operação vinculada
    contratos = storage.load("contratos")
    for c in contratos:
        if c["id"] == contrato_id:
            c["operacao_id"] = op_id
    storage.save("contratos", contratos)

    flash(f"Operação {op_id} cadastrada com sucesso.", "success")
    return redirect(url_for("operacoes_detalhe", op_id=op_id))


# ---------- operadores ----------

@app.route("/operadores")
@login_required
def operadores_lista():
    operadores = storage.load("operadores")
    return render_template("operadores/lista.html", operadores=operadores)


@app.route("/operadores/novo", methods=["GET", "POST"])
@login_required
def operadores_novo():
    if request.method == "POST":
        novo = {
            "id": storage.next_id("operadores", "op"),
            "nome": request.form.get("nome", "").strip(),
            "cpf": request.form.get("cpf", "").strip(),
            "cnh": request.form.get("cnh", "").strip(),
            "cnh_validade": request.form.get("cnh_validade", "").strip(),
            "placa": request.form.get("placa", "").strip().upper(),
            "telefone": request.form.get("telefone", "").strip(),
            "email": request.form.get("email", "").strip(),
            "veiculo": request.form.get("veiculo", "").strip(),
            "capacidade_ton": int(request.form.get("capacidade_ton") or 0),
            "score": 80,
            "fretes_realizados": 0,
        }
        if not novo["nome"]:
            flash("Nome é obrigatório.", "error")
            return render_template("operadores/form.html", op=novo)
        storage.append("operadores", novo)
        flash(f"Operador {novo['nome']} cadastrado.", "success")
        return redirect(url_for("operadores_lista"))
    return render_template("operadores/form.html", op={})


# ---------- clientes ----------

@app.route("/clientes")
@login_required
def clientes_lista():
    clientes = storage.load("clientes")
    return render_template("clientes/lista.html", clientes=clientes)


@app.route("/clientes/novo", methods=["GET", "POST"])
@login_required
def clientes_novo():
    if request.method == "POST":
        novo = {
            "id": storage.next_id("clientes", "cli"),
            "nome": request.form.get("nome", "").strip(),
            "cnpj": request.form.get("cnpj", "").strip(),
            "contato": request.form.get("contato", "").strip(),
            "telefone": request.form.get("telefone", "").strip(),
            "email": request.form.get("email", "").strip(),
            "cidade": request.form.get("cidade", "").strip(),
            "estado": request.form.get("estado", "").strip().upper(),
            "endereco": request.form.get("endereco", "").strip(),
        }
        if not novo["nome"]:
            flash("Nome é obrigatório.", "error")
            return render_template("clientes/form.html", cli=novo)
        storage.append("clientes", novo)
        flash(f"Cliente {novo['nome']} cadastrado.", "success")
        return redirect(url_for("clientes_lista"))
    return render_template("clientes/form.html", cli={})


# ---------- financeiro ----------

@app.route("/financeiro")
@login_required
def financeiro():
    operacoes = storage.load("operacoes")

    total_faturado = 0  # entregues
    a_receber = 0        # contratado + em_rota
    em_risco = 0         # problema
    soma_custo_km = 0.0
    qtd_com_km = 0

    linhas = []
    for o in operacoes:
        valor = (o.get("financeiro") or {}).get("valor_frete") or 0
        forma = (o.get("financeiro") or {}).get("forma_pagamento") or "—"
        status = o["status"]

        if status == "entregue":
            total_faturado += valor
            pagamento = "Pago"
        elif status == "problema":
            em_risco += valor
            pagamento = "Em disputa"
        else:
            a_receber += valor
            pagamento = "A receber"

        # estimativa simples de custo/km usando distância mock
        origem = (o.get("rota") or {}).get("origem_cidade")
        destino = (o.get("rota") or {}).get("destino_cidade")
        dist = ai_pipeline.estimar_distancia(origem, destino)
        custo_km = round(valor / dist, 2) if dist else 0
        if custo_km:
            soma_custo_km += custo_km
            qtd_com_km += 1

        linhas.append({
            "id": o["id"],
            "cliente": _cliente_nome(o.get("cliente_id")),
            "operador": _operador_nome(o.get("operador_id")),
            "rota": f"{origem} → {destino}",
            "valor": valor,
            "forma": forma,
            "pagamento": pagamento,
            "status": status,
            "custo_km": custo_km,
        })

    custo_km_medio = round(soma_custo_km / qtd_com_km, 2) if qtd_com_km else 0
    linhas.sort(key=lambda l: l["id"], reverse=True)

    # totais por cliente para gráfico
    por_cliente = {}
    for o in operacoes:
        nome = _cliente_nome(o.get("cliente_id"))
        por_cliente[nome] = por_cliente.get(nome, 0) + ((o.get("financeiro") or {}).get("valor_frete") or 0)
    chart_clientes_labels = list(por_cliente.keys())
    chart_clientes_valores = list(por_cliente.values())

    return render_template(
        "financeiro.html",
        total_faturado=total_faturado,
        a_receber=a_receber,
        em_risco=em_risco,
        custo_km_medio=custo_km_medio,
        linhas=linhas,
        chart_clientes_labels=chart_clientes_labels,
        chart_clientes_valores=chart_clientes_valores,
    )


# ---------- configurações ----------

@app.route("/configuracoes", methods=["GET", "POST"])
@login_required
def configuracoes():
    config = storage.load("config") or {}
    if request.method == "POST":
        config["empresa_nome"] = request.form.get("empresa_nome", "").strip()
        config["empresa_cnpj"] = request.form.get("empresa_cnpj", "").strip()
        config["empresa_endereco"] = request.form.get("empresa_endereco", "").strip()
        config["empresa_telefone"] = request.form.get("empresa_telefone", "").strip()
        config["empresa_email"] = request.form.get("empresa_email", "").strip()
        config["openai_model"] = request.form.get("openai_model", "gpt-4o-mini").strip()
        storage.save("config", config)
        flash("Configurações salvas.", "success")
        return redirect(url_for("configuracoes"))
    return render_template("configuracoes.html", config=config)


# ---------- entry point ----------

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
