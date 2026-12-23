"""Offline regression: never contacts Telegram or the CRM."""
import ast, asyncio, json, logging, re, unicodedata, tempfile, os
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from types import SimpleNamespace as Obj

src=(Path(__file__).resolve().parents[1] / "handlers.py").read_text()
nodes=ast.parse(src).body
funcs={"normalizar_texto_livre","extrair_trecho_cotacao","mensagem_parece_cotacao","data_cotacao_oficial","salvar_cotacao_cache","carregar_cotacao_cache","montar_texto_cotacao","cotacao","capturar_cotacao_controle"}
selected=[n for n in nodes if (isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in funcs) or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id.startswith("COTACAO_") for t in n.targets))]
with tempfile.TemporaryDirectory() as temp:
    os.environ['MD2_COTACAO_OWNER_ID']='1001'
    os.environ['MD2_COTACAO_SOURCE_ID']='1002'
    ns=dict(os=os,re=re,unicodedata=unicodedata,datetime=datetime,ZoneInfo=ZoneInfo,logging=logging,json=json,Path=Path,Update=Obj,ContextTypes=Obj(DEFAULT_TYPE=object),GROUP_CONTROLE=-100123,QUOTATION_CACHE_FILE=Path(temp)/"quotation_cache.json")
    exec(compile(ast.Module(body=selected,type_ignores=[]),"handlers.py","exec"),ns)
    programa=["Latam Pass","Smiles","Azul Fidelidade","Azul no Mundo","Azul Viagens","TAP Miles&Go","Iberia Plus","Privilege Club","AAdvantage","ConnectMiles","Executive Club","Finnair Plus","Mileage Plan","Asia Miles","JAL Mileage","Frequent Flyer","MileagePlus","LifeMiles (Avianca)","Aeroplan (AirCanada)","Miles&More","KrisFlyer","ANA Mileage","Miles+Bonus","ShebaMiles","Miles&Smiles","Flying Blue","SkyMiles","Premier","SUMA","Flying Club","Skywards","Etihad Guest"]
    secoes=[(0,5,"🇧🇷 CIAS NACIONAIS"),(5,10,"🌎 INTERNACIONAIS"),(10,16,"⭐ CIAS ONEWORLD"),(16,25,"⭐ CIAS STAR ALLIANCE"),(25,29,"⭐ CIAS SKYTEAM"),(29,32,"📌 CIAS SEM ALIANÇA")]
    # All prices in this fixture are mock values, not the live bulletin.
    lines=["Introdução de teste","✈️ COTAÇÃO DO DIA ANTERIOR",""]
    for a,b,titulo in secoes:
        lines += [titulo,""] + [f"• R$ {i+10},01\u00a0- {programa[i]}" for i in range(a,b)] + [""]
    lines += ["⚠️ NOTA: exemplo de metodologia.","","🔥 Venha participar do grupo."]
    texto="\n".join(lines)
    trecho=ns["extrair_trecho_cotacao"](texto)
    assert sum(bool(ns["COTACAO_LINHA"].fullmatch(l)) for l in trecho.splitlines())==32
    assert all(p in trecho for p in programa)
    assert "CIAS SEM ALIANÇA" in trecho and "CIAS SKYTEAM" in trecho
    assert "NOTA:" in trecho and "Venha participar" not in trecho and "Introdução" not in trecho
    assert ns["extrair_trecho_cotacao"](texto.split("LifeMiles")[0]) is None
    assert ns["extrair_trecho_cotacao"](texto.replace("R$ 28,01","R$ ???")) is None
    now=datetime.now(ns["COTACAO_TZ"])
    results=[]
    async def reply_text(s): results.append(s)
    def update(chat_type="private",sender=None,source=None,age=0,content=texto):
        return Obj(effective_chat=Obj(id=-100123 if chat_type=="supergroup" else ns["COTACAO_OWNER_ID"],type=chat_type),effective_user=Obj(id=ns["COTACAO_OWNER_ID"] if sender is None else sender),effective_message=Obj(text=content,caption=None,message_id=55,reply_text=reply_text,forward_origin=Obj(type="user",sender_user=Obj(id=ns["COTACAO_SOURCE_ID"] if source is None else source,is_bot=True),date=now-timedelta(days=age))),message=Obj(reply_text=reply_text))
    capture=ns["capturar_cotacao_controle"]
    asyncio.run(capture(update(sender=123),None))
    asyncio.run(capture(update(source=123),None))
    asyncio.run(capture(update(age=1),None))
    assert ns["carregar_cotacao_cache"]() is None
    asyncio.run(capture(update(chat_type="supergroup"),None))
    cache=ns["carregar_cotacao_cache"]()
    assert cache["program_count"]==32 and cache["bulletin_date"]==now.date().isoformat()
    asyncio.run(ns["cotacao"](update(),None))
    assert len(results)==1 and "Aeroplan (AirCanada)" in results[0] and "Etihad Guest" in results[0]
    assert len(results[0])<4096 and "Fonte: Balcão de Milhas" in results[0]
    asyncio.run(capture(update(),None))
    assert len(results)==1  # Same bulletin cannot duplicate writes.
    cache["bulletin_date"]=(now-timedelta(days=1)).date().isoformat()
    assert "Ainda não recebemos o boletim de hoje" in ns["montar_texto_cotacao"](cache)
    assert "não tenho uma cotação completa" in ns["montar_texto_cotacao"]({"quotation_text":"old"})
    ns["QUOTATION_CACHE_FILE"].unlink()
    asyncio.run(capture(update(),None))
    assert results[-1]=="✅ Cotação MD2 atualizada: 32 programas."
    assert ns["carregar_cotacao_cache"]()["program_count"]==32
print("PASS: 32 linhas, todas as seções, fonte/data, rejeições, atualização privada/central, deduplicação e /cotacao.")
