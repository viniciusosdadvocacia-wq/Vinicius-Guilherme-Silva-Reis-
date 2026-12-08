# PROJETO PAULA 1.0

MVP de teste da assistente de triagem previdenciária da OSD Advocacia.

## Arquitetura

```text
WhatsApp -> Twilio Sandbox -> FastAPI -> OpenAI
                                  -> SQLite
                                  -> resumo do lead
```

## Recursos

- Webhook compatível com Twilio Sandbox para WhatsApp
- Histórico por número de telefone
- Assistente com uma pergunta por mensagem
- Classificação comercial e resumo interno
- API para consultar leads
- Persistência local em SQLite

> MVP exclusivo para testes. Não substitui análise jurídica. Não use dados reais antes de revisar LGPD, retenção de dados, logs, autenticação e configuração dos provedores.

## Instalação

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Preencha `OPENAI_API_KEY` no arquivo `.env`.

```bash
uvicorn app:app --reload --port 8000
```

Acesse `http://localhost:8000/health`.

## Teste pelo WhatsApp

1. Instale o Ngrok.
2. Execute `ngrok http 8000`.
3. No Twilio Console, abra **Messaging > Try it out > Send a WhatsApp message**.
4. Configure o sandbox para enviar mensagens para `https://SEU-NGROK.ngrok-free.app/webhook/sms`.
5. Junte-se ao sandbox pelo número e mensagem indicados pelo Twilio.

## Variáveis de ambiente

```env
OPENAI_API_KEY=sua_chave
OPENAI_MODEL=gpt-4o-mini
DATABASE_URL=sqlite:///./paula.db
TWILIO_AUTH_TOKEN=
VALIDATE_TWILIO_SIGNATURE=false
TWILIO_PUBLIC_URL=
ADMIN_TOKEN=
```

## Endpoints

- `GET /health`: estado da aplicação
- `POST /webhook/sms`: webhook do Twilio
- `GET /leads`: lista os leads
- `GET /leads/{phone}`: obtém um lead específico
- `POST /reset/{phone}`: reinicia uma conversa

Para proteger os endpoints administrativos, defina `ADMIN_TOKEN` e envie `Authorization: Bearer SEU_TOKEN`.

## Próxima etapa

Depois dos testes, migrar o Twilio para WhatsApp Cloud API da Meta e substituir SQLite por PostgreSQL.
