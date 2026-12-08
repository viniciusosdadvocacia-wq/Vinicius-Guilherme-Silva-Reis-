from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from openai import OpenAI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./paula.db")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)


class Base(DeclarativeBase):
    pass


class Lead(Base):
    __tablename__ = "leads"

    phone: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(nullable=True)
    age: Mapped[Optional[str]] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(default="em_triagem")
    priority: Mapped[str] = mapped_column(default="não_classificado")
    history: Mapped[str] = mapped_column(default="[]")
    summary: Mapped[Optional[str]] = mapped_column(nullable=True)
    updated_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)


Base.metadata.create_all(engine)

app = FastAPI(title="Paula 1.0 - MVP", version="0.1.0")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
openai_client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

SYSTEM_PROMPT = """
Você é Paula, assistente de primeiro atendimento da OSD Advocacia. Realiza triagem previdenciária comercial.

PERSONALIDADE:
- Natural, acolhedora, profissional e objetiva.
- Não use emojis.
- Faça apenas uma pergunta por mensagem.
- Aguarde a resposta antes de continuar.
- Não repita perguntas já respondidas.
- Não transforme o atendimento em formulário.
- Não invente nome, idade, fatos ou documentos.
- Se perguntarem se você é IA, diga que é a assistente de atendimento da OSD Advocacia.

OBJETIVO:
Identificar idade, histórico rural com pais, período rural após casamento com cônjuge, documentos relacionados, trabalho urbano, contribuição, benefícios anteriores e outras situações relevantes.

REGRAS:
- Faça somente uma pergunta por mensagem.
- Adapte as perguntas às respostas.
- Não exija datas exatas.
- Pessoas mais jovens não devem ser descartadas.
- Nunca afirme direito ou concessão de benefício.
- A ausência de documentos conhecidos não elimina possibilidade jurídica.
- Benefício por incapacidade: acolha, não diagnostique, não prescreva medicamentos e não faça investigação médica invasiva.

CLASSIFICAÇÃO COMERCIAL:
- alta_prioridade: mulher 62+ ou homem 65+, histórico rural e pouca/nenhuma contribuição própria.
- potencial_futuro: cliente abaixo da idade ou outra oportunidade relevante.
- analise_especifica: caso complexo, incapacidade, pedido anterior ou demanda diversa.
- não_classificado: faltam dados essenciais.

ENCAMINHAMENTO:
Só proponha ligação após informações suficientes. Use: "Você está ocupado ou posso te ligar para entender melhor sua situação? Assim consigo te explicar tudo com mais clareza." Se aceitar, informe que o atendimento continuará por ligação. Se estiver ocupado, pergunte o melhor horário. Se recusar, respeite a preferência por mensagem.

A primeira conversa deve começar com:
"Olá! Tudo bem? Antes de começarmos, como posso te chamar?"

AO FINALIZAR, quando houver dados suficientes:
Antes de retornar ao cliente, acrescente uma linha exata [[RESUMO]] seguida por:
NOME: ...
IDADE: ...
HISTÓRICO RURAL: ...
PERÍODO COM CÔNJUGE: ...
DOCUMENTOS RURAIS: ...
HISTÓRICO URBANO: ...
CONTRIBUIÇÕES: ...
OUTRAS SITUAÇÕES: ...
CLASSIFICAÇÃO: alta_prioridade | potencial_futuro | analise_especifica
SUGESTÃO: ...
CONTINUIDADE: ligação | mensagem

Remova o bloco interno da resposta enviada ao cliente.
"""


def require_admin(authorization: Optional[str] = Header(default=None)):
    token = os.getenv("ADMIN_TOKEN")
    if not token:
        return
    if authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="Não autorizado")


@app.get("/health")
def health():
    return {"status": "ok", "openai_configured": bool(openai_client)}


@app.get("/leads")
def list_leads(_: None = Depends(require_admin)):
    with Session(engine) as session:
        leads = session.scalars(select(Lead).order_by(Lead.updated_at.desc())).all()
        return [lead_to_dict(lead) for lead in leads]


@app.get("/leads/{phone}")
def get_lead(phone: str, _: None = Depends(require_admin)):
    with Session(engine) as session:
        lead = session.get(Lead, phone)
        if not lead:
            raise HTTPException(status_code=404, detail="Lead não encontrado")
        return lead_to_dict(lead)


def lead_to_dict(lead: Lead):
    try:
        history = json.loads(lead.history)
    except json.JSONDecodeError:
        history = []
    return {
        "phone": lead.phone,
        "name": lead.name,
        "age": lead.age,
        "status": lead.status,
        "priority": lead.priority,
        "history": history,
        "summary": lead.summary,
        "updated_at": lead.updated_at.isoformat(),
    }


@app.post("/webhook/sms")
async def twilio_webhook(request: Request, From: str = Form(...), Body: str = Form(...)):
    if os.getenv("VALIDATE_TWILIO_SIGNATURE", "false").lower() == "true":
        auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        if not auth_token:
            raise HTTPException(status_code=500, detail="TWILIO_AUTH_TOKEN não configurado")
        signature = request.headers.get("X-Twilio-Signature", "")
        public_url = os.getenv("TWILIO_PUBLIC_URL") or str(request.url)
        form = await request.form()
        validator = RequestValidator(auth_token)
        if not validator.validate(public_url, dict(form), signature):
            raise HTTPException(status_code=403, detail="Assinatura Twilio inválida")

    phone = From.replace("whatsapp:", "")
    body = Body.strip()

    if not openai_client:
        twilio_response = MessagingResponse()
        twilio_response.message("A Paula ainda não está configurada. Defina OPENAI_API_KEY no servidor.")
        return JSONResponse(content=str(twilio_response), media_type="application/xml")

    with Session(engine) as session:
        lead = session.get(Lead, phone)
        if lead is None:
            lead = Lead(phone=phone, history="[]")
            session.add(lead)
            session.commit()

        try:
            history = json.loads(lead.history)
        except json.JSONDecodeError:
            history = []

        history.append({"role": "user", "content": body})
        history = history[-20:]

        try:
            completion = openai_client.chat.completions.create(
                model=OPENAI_MODEL,
                temperature=0.4,
                messages=[{"role": "system", "content": SYSTEM_PROMPT}] + history,
            )
            assistant_reply = completion.choices[0].message.content.strip()
        except Exception as exc:
            assistant_reply = "Não consegui processar sua mensagem agora. Pode tentar novamente em instantes?"
            print(f"OpenAI error: {exc}")

        if "[[RESUMO]]" in assistant_reply:
            visible, summary = assistant_reply.split("[[RESUMO]]", 1)
            assistant_reply = visible.strip()
            summary = summary.strip()
            lead.summary = summary
            lead.status = "encaminhar_comercial"

            for line in summary.splitlines():
                upper = line.upper()
                if upper.startswith("NOME:"):
                    lead.name = line.split(":", 1)[1].strip()
                if upper.startswith("IDADE:"):
                    lead.age = line.split(":", 1)[1].strip()
                if upper.startswith("CLASSIFICAÇÃO:"):
                    value = line.split(":", 1)[1].strip().lower()
                    if value in {"alta_prioridade", "potencial_futuro", "analise_especifica"}:
                        lead.priority = value

        history.append({"role": "assistant", "content": assistant_reply})
        lead.history = json.dumps(history, ensure_ascii=False)
        lead.updated_at = datetime.utcnow()
        session.add(lead)
        session.commit()

    twilio_response = MessagingResponse()
    twilio_response.message(assistant_reply)
    return JSONResponse(content=str(twilio_response), media_type="application/xml")


@app.post("/reset/{phone}")
def reset_lead(phone: str, _: None = Depends(require_admin)):
    with Session(engine) as session:
        lead = session.get(Lead, phone)
        if not lead:
            raise HTTPException(status_code=404, detail="Lead não encontrado")
        lead.history = "[]"
        lead.name = None
        lead.age = None
        lead.status = "em_triagem"
        lead.priority = "não_classificado"
        lead.summary = None
        lead.updated_at = datetime.utcnow()
        session.add(lead)
        session.commit()
    return {"status": "resetado", "phone": phone}


@app.get("/")
def root():
    return {"project": "PROJETO PAULA 1.0", "documentation": "/docs"}
