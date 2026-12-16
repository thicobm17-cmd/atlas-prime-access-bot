"""Fixtures locais do receptor Kiwify; não inicia Flask, banco, CRM nem Telegram."""
import ast
import hashlib
import hmac
import json
import os
import re
import unittest
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace as Obj
from typing import Optional
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
SEGREDO_TESTE = "fixture-somente-local-sem-acesso-producao"

def carregar_funcoes(arquivo, nomes, contexto):
    fonte = (RAIZ / arquivo).read_text(encoding="utf-8")
    arvore = ast.parse(fonte, filename=arquivo)
    compile(arvore, arquivo, "exec")
    definicoes = [
        no for no in arvore.body
        if isinstance(no, ast.FunctionDef) and no.name in nomes
    ]
    modulo = ast.Module(body=definicoes, type_ignores=[])
    exec(compile(modulo, arquivo, "exec"), contexto)

def compra_atual(produto="Plano Brasil", centavos=2390):
    return {
        "order_id": "pedido-fixture-001",
        "webhook_event_type": "order_approved",
        "order_status": "paid",
        "refunded_at": None,
        "Product": {"product_id": "produto-fixture", "product_name": produto},
        "Customer": {"email": " TESTE@EXAMPLE.INVALID ", "full_name": "Cliente de Teste"},
        "Commissions": {
            "product_base_price": centavos, "product_base_price_currency": "BRL",
            "charge_amount": centavos + 13, "currency": "BRL",
        },
    }

class WebhookSeguroKiwify(unittest.TestCase):
    def setUp(self):
        self.rotas, self.local, self.crm = {}, [], []

        def rota(caminho, methods):
            def registrar(funcao):
                self.rotas[(caminho, tuple(methods))] = funcao
                return funcao
            return registrar

        self.ctx = {
            "datetime": datetime, "timedelta": timedelta, "Decimal": Decimal,
            "InvalidOperation": InvalidOperation, "Optional": Optional,
            "os": os, "re": re, "hmac": hmac, "jsonify": lambda dados: dados,
            "app": Obj(route=rota, logger=Obj(error=lambda *args: None)),
            "add_or_update_cliente": lambda **dados: self.local.append(dados),
            "enviar_para_crm": lambda dados: self.crm.append(dados) or True,
        }
        carregar_funcoes("utils.py", {
            "hoje_str", "calcular_vigencia", "identificar_plano",
            "identificar_ciclo_por_valor",
        }, self.ctx)
        carregar_funcoes("webhook.py", {
            "assinatura_kiwify_valida", "objeto_kiwify", "valor_kiwify_brl", "webhook_kiwify",
        }, self.ctx)
        self.webhook = self.rotas[("/webhook/kiwify", ("POST",))]

    def chamar(self, payload, *, assinatura="fixture", segredo=SEGREDO_TESTE):
        corpo = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        assinaturas = (
            [hmac.new(SEGREDO_TESTE.encode(), corpo, hashlib.sha1).hexdigest()]
            if assinatura == "fixture" else assinatura
        )
        self.ctx["request"] = Obj(
            args=Obj(getlist=lambda chave: assinaturas),
            get_data=lambda cache=True: corpo,
            get_json=lambda silent=True: json.loads(corpo),
        )
        with patch.dict(os.environ, {"KIWIFY_WEBHOOK_SECRET": segredo}):
            return self.webhook()

    def test_sem_configuracao_falha_fechado(self):
        self.assertEqual(self.chamar(compra_atual(), segredo="")[1], 503)
        self.assertFalse(self.local or self.crm)

    def test_ausencia_ou_assinatura_invalida_nunca_grava(self):
        for assinaturas in [[], ["invalida"], ["0"*40], ["0"*40, "1"*40]]:
            with self.subTest(assinaturas=assinaturas):
                self.assertEqual(self.chamar(compra_atual(), assinatura=assinaturas)[1], 401)
        self.assertFalse(self.local or self.crm)

    def test_eventos_nao_aprovados_nao_gravam_mesmo_assinados(self):
        for evento, status in [
            ("subscription_canceled", "paid"), ("order_refunded", "refunded"),
            ("chargeback", "paid"), ("pix_created", "waiting_payment"),
            ("order_approved", "refunded"), ("order_approved", None),
            (None, "paid"),
        ]:
            with self.subTest(evento=evento, status=status):
                payload = {**compra_atual(), "webhook_event_type": evento, "order_status": status}
                self.assertEqual(self.chamar(payload), ({"ok": True, "ignorado": True}, 200))
        self.assertFalse(self.local or self.crm)

    def test_compra_com_marcador_de_reembolso_nao_grava(self):
        payload = {**compra_atual(), "refunded_at": "2026-12-16 10:00"}
        self.assertEqual(self.chamar(payload), ({"ok": True, "ignorado": True}, 200))
        self.assertFalse(self.local or self.crm)

    def test_compra_aprovada_documentada_converte_centavos_e_preserva_planos(self):
        casos = [
            ("Plano Regional", 1990, "regional", "mensal"),
            ("Plano Regional", 21900, "regional", "anual"),
            ("Plano Brasil", 2390, "brasil", "mensal"),
            ("Plano Brasil", 27000, "brasil", "anual"),
            ("Plano VIP", 3990, "vip", "mensal"),
            ("Plano Elite", 39700, "vip", "anual"),
        ]
        for nome, centavos, plano, ciclo in casos:
            with self.subTest(nome=nome, ciclo=ciclo):
                data, status = self.chamar(compra_atual(nome, centavos))
                self.assertEqual(status, 200)
                self.assertEqual((data["plano"], data["ciclo"]), (plano, ciclo))
                self.assertEqual(self.local[-1]["email"], "teste@example.invalid")
                self.assertEqual(self.crm[-1]["plano"], plano)
                self.assertNotIn("email", data)
                self.assertEqual(self.local[-1]["validacao_documental"], "pendente" if plano == "vip" else "validado")

    def test_alternativa_legacy_em_reais_ainda_funciona_quando_assinada_e_paga(self):
        payload = compra_atual()
        payload.pop("Product")
        payload.pop("Customer")
        payload.pop("Commissions")
        payload.update({
            "product": {"name": "Plano Brasil"},
            "customer": {"email": "teste@example.invalid"},
            "order": {"full_price": "23,90"},
        })
        self.assertEqual(self.chamar(payload)[0]["ciclo"], "mensal")
        self.assertEqual(len(self.local), 1)
        self.assertEqual(len(self.crm), 1)

    def test_valor_documentado_alternativo_em_centavos(self):
        payload = compra_atual()
        payload["Commissions"] = {"currency": "BRL", "charge_amount": 2390}
        self.assertEqual(self.chamar(payload)[0]["plano"], "brasil")
        self.assertEqual(len(self.local), 1)

    def test_preco_produto_moeda_e_email_invalidos_nao_gravam(self):
        entradas = [
            (compra_atual("Plano Brasil", 15), 422),
            (compra_atual("Outro Produto", 2390), 422),
            ({**compra_atual(), "Commissions": {"currency": "USD", "charge_amount": 2390}}, 422),
            ({**compra_atual(), "Customer": {"email": None}}, 400),
            ([], 400),
        ]
        for payload, esperado in entradas:
            self.assertEqual(self.chamar(payload)[1], esperado)
        self.assertFalse(self.local or self.crm)

if __name__ == "__main__":
    unittest.main()
