# Banco Ledger

API financeira em Python para registro de movimentações de clientes (créditos e débitos) em um ledger imutável (*append-only*) e consulta sob demanda do saldo consolidado atual ou histórico, projetada com foco em consistência forte, controle de concorrência, resiliência e proteção de dados sensíveis.

## Visão geral e stack

- **Linguagem e API:** Python 3.12, FastAPI, Pydantic v2, `pydantic-settings`, Uvicorn
- **Persistência:** PostgreSQL 16, SQLAlchemy 2.0 (assíncrono com `asyncpg`), Alembic
- **Infraestrutura:** Docker e Docker Compose
- **Qualidade e testes:** `ruff` (lint e formatação), `mypy --strict`, `pytest`, `pytest-asyncio`, `pytest-cov`, `httpx`, `aiosqlite`
- **Documentação arquitetural:** [docs/architecture.md](file:///home/lucas/banco-ledger/docs/architecture.md) e ADRs em [docs/adr/](file:///home/lucas/banco-ledger/docs/adr/)

## Pré-requisitos

- Docker e Docker Compose
- Python 3.12 (opcional, para rodar testes, linters e migrations localmente fora do container)

## Como rodar localmente (passo a passo)

1. **Crie o arquivo de variáveis de ambiente a partir do exemplo:**

   ```bash
   cp .env.example .env
   ```

   > **Importante:** mantenha as atribuições no `.env` **sem espaços** ao redor do `=` (por exemplo: `API_KEY=change-me-local-dev-key`), e ajuste `POSTGRES_PASSWORD` e `API_KEY` como desejar antes de subir os containers.

2. **Suba o PostgreSQL 16 e a API:**

   ```bash
   docker compose up --build
   ```

   O container `api` aguarda o banco ficar saudável (`service_healthy`), executa `alembic upgrade head` automaticamente e inicia o servidor na porta `8000`.

   > **Observação sobre a porta do Postgres:** no host local, o PostgreSQL está mapeado na porta **`5433`** (`5433:5432` no `docker-compose.yml`), pois a `5432` pode estar ocupada por uma instalação local. Internamente entre containers, a API conecta em `db:5432`.

3. **Verifique os endpoints de saúde e documentação interativa:**

   - **Liveness:** `http://localhost:8000/health` → `{"status":"ok"}`
   - **Readiness (checa conexão com Postgres):** `http://localhost:8000/ready` → `{"status":"ready"}`
   - **Interface web (console):** `http://localhost:8000/` — informe a `API_KEY` no topo e clique em **Conectar** para criar/abrir contas, registrar créditos e débitos, ver o extrato e consultar o saldo em um momento passado
   - **Swagger UI:** `http://localhost:8000/docs`
     - Para testar rotas protegidas no Swagger UI, clique em **Authorize**, informe o valor de `API_KEY` definido no seu `.env` (padrão do `.env.example`: `change-me-local-dev-key`) e clique novamente em **Authorize**.

## Exemplos de uso com `curl` (fluxo completo)

Defina a mesma `API_KEY` configurada no `.env`:

```bash
export API_KEY="change-me-local-dev-key"
```

```bash
# 0) Verificar liveness e readiness (rotas públicas)
curl -s http://localhost:8000/health
curl -s http://localhost:8000/ready

# 1) Criar uma conta
ACCOUNT_ID=$(curl -s -X POST http://localhost:8000/accounts \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -d '{"customer_name": "Maria Silva"}' | python3 -c "import sys, json; print(json.load(sys.stdin)['id'])")
echo "Account ID: $ACCOUNT_ID"

# 2) Consultar dados da conta (200 OK)
curl -i http://localhost:8000/accounts/$ACCOUNT_ID \
  -H "X-API-Key: $API_KEY"

# 3) Registrar um crédito de R$ 100,00 (10000 centavos) -> 201 Created
curl -i -X POST http://localhost:8000/accounts/$ACCOUNT_ID/entries \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: cred-001" \
  -d '{"entry_type": "CREDIT", "amount_cents": 10000, "description": "Deposito inicial"}'

# 4) Testar idempotência (mesma chave + mesmo payload) -> 200 OK (retorna o original sem duplicar)
curl -i -X POST http://localhost:8000/accounts/$ACCOUNT_ID/entries \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: cred-001" \
  -d '{"entry_type": "CREDIT", "amount_cents": 10000, "description": "Deposito inicial"}'

# 5) Testar conflito de idempotência (mesma chave + payload diferente) -> 409 Conflict
curl -i -X POST http://localhost:8000/accounts/$ACCOUNT_ID/entries \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: cred-001" \
  -d '{"entry_type": "CREDIT", "amount_cents": 20000, "description": "Deposito inicial"}'

# 6) Registrar um débito válido de R$ 40,00 (4000 centavos) -> 201 Created
curl -i -X POST http://localhost:8000/accounts/$ACCOUNT_ID/entries \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: deb-001" \
  -d '{"entry_type": "DEBIT", "amount_cents": 4000, "description": "Compra no debito"}'

# 7) Testar saldo insuficiente (tentar debitar R$ 70,00 tendo R$ 60,00) -> 422 Unprocessable Content
curl -i -X POST http://localhost:8000/accounts/$ACCOUNT_ID/entries \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: deb-002" \
  -d '{"entry_type": "DEBIT", "amount_cents": 7000, "description": "Compra acima do saldo"}'

# 8) Consultar saldo atual -> balance_cents: 6000
curl -s http://localhost:8000/accounts/$ACCOUNT_ID/balance \
  -H "X-API-Key: $API_KEY"

# 9) Consultar saldo histórico em um instante ISO 8601 (ex.: UTC)
curl -s "http://localhost:8000/accounts/$ACCOUNT_ID/balance?at=2026-11-28T18:00:00Z" \
  -H "X-API-Key: $API_KEY"

# 10) Consultar extrato paginado
curl -s "http://localhost:8000/accounts/$ACCOUNT_ID/entries?limit=20&offset=0" \
  -H "X-API-Key: $API_KEY"
```

## Qualidade, testes e cobertura

### Ambiente virtual local

```bash
python3.12 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

### Linters, tipagem estrita e suíte de testes

```bash
ruff check .
ruff format --check .
mypy app tests
pytest -v --cov=app --cov-report=term-missing
```

### Testes de concorrência contra PostgreSQL real

Os testes em [tests/test_postgres_concurrency.py](file:///home/lucas/banco-ledger/tests/test_postgres_concurrency.py) validam `SELECT ... FOR UPDATE` e idempotência concorrente diretamente no PostgreSQL 16 (porta `5433` no host):

```bash
docker compose up -d db
REQUIRE_POSTGRES_TESTS=1 TEST_DATABASE_URL="postgresql+asyncpg://bank:bank@localhost:5433/bank" pytest -v tests/test_postgres_concurrency.py
```

*(Caso use usuário/senha diferentes no `.env`, ajuste a `TEST_DATABASE_URL` acima. Quando o Postgres não está acessível e `REQUIRE_POSTGRES_TESTS` não está definido como `1`, os 3 testes de concorrência fazem skip automático na suíte padrão.)*

## Teste de carga (alta demanda)

O script [`scripts/load_test.py`](scripts/load_test.py) dispara centenas de requisições simultâneas contra a API e, no final, confere se o ledger continuou consistente (saldos corretos, sem duplicação e sem saldo negativo).

| Cenário | O que faz | O que valida |
|---|---|---|
| `contention` | N débitos ao mesmo tempo na **mesma conta** | saldo nunca negativo; exatamente metade dos débitos aceita (201) e o resto recusado (422) |
| `idempotency` | N envios com a **mesma** `Idempotency-Key` | um único lançamento gravado (1 resposta 201, o resto 200) |
| `mixed` | créditos, débitos e leituras em 10 contas | o saldo de cada conta bate com a soma dos lançamentos aceitos |

### Pré-requisitos

- Docker e Docker Compose (os mesmos usados para subir a aplicação);
- Python 3.12 ou superior na máquina (o script roda fora do Docker e só precisa da biblioteca `httpx`).

### Passo a passo

Execute todos os comandos na **raiz do projeto** (a pasta que contém o `docker-compose.yml`).

**1. Suba a aplicação com o rate limit aumentado.** Por padrão a API aceita 100 requisições por minuto por IP, e acima disso responde `429`. Para o teste de carga, suba assim:

```bash
cp .env.example .env        # só na primeira vez
RATE_LIMIT_REQUESTS=100000 docker compose up -d --build
```

> No Windows (PowerShell):
> ```powershell
> Copy-Item .env.example .env
> $env:RATE_LIMIT_REQUESTS=100000; docker compose up -d --build
> ```

**2. Confirme que a API está pronta.** Deve responder `{"status":"ready"}`:

```bash
curl http://localhost:8000/ready
```

**3. Prepare o ambiente Python do script** (apenas na primeira vez):

```bash
python3 -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install httpx
```

**4. Rode o teste de carga.** O script usa por padrão a chave `change-me-local-dev-key`, a mesma do `.env.example`. Se você alterou `API_KEY` no `.env`, informe a nova com `--api-key`.

```bash
# 500 requisições por cenário, 100 simultâneas (os 3 cenários)
python scripts/load_test.py --requests 500 --concurrency 100

# 1000 requisições por cenário
python scripts/load_test.py --requests 1000 --concurrency 100

# só um cenário, com chave própria
python scripts/load_test.py -n 1000 -c 200 --scenario contention --api-key SUA_CHAVE
```

No Windows, use `python` no lugar de `python3` se o comando `python3` não existir.

**5. Volte ao rate limit padrão ao terminar** (opcional):

```bash
docker compose up -d --force-recreate
```

### Como interpretar o resultado

Para cada cenário o script mostra a quantidade de requisições por status HTTP, a latência (p50, p95, p99 e máxima), a vazão em req/s e uma linha `[OK]` ou `[FALHOU]` por verificação. Resultado esperado no final:

```text
RESULTADO: OK — nenhuma inconsistência encontrada
```

O código de saída é `0` quando tudo está consistente e `1` quando alguma verificação falha. Os tempos variam conforme a máquina; o que importa é a ausência de inconsistência.

Opções disponíveis: `--base-url`, `--api-key`, `--requests/-n`, `--concurrency/-c`, `--accounts`, `--scenario {all,contention,idempotency,mixed}` e `--seed`.

### Problemas comuns

| Sintoma | Causa e solução |
|---|---|
| `API inacessível em http://localhost:8000` | A aplicação não está no ar. Rode o passo 1 e confirme com o passo 2. |
| `ModuleNotFoundError: No module named 'httpx'` | O ambiente virtual não está ativo ou o `httpx` não foi instalado. Refaça o passo 3. |
| `error: externally-managed-environment` ao rodar `pip install` | Use o ambiente virtual do passo 3 em vez de instalar no Python do sistema. |
| Muitas respostas `429` e o aviso de rate limit | A API subiu com o limite padrão. Refaça o passo 1 com `RATE_LIMIT_REQUESTS=100000`. |
| `Falha: ... -> 401` | A chave não confere. Use em `--api-key` o valor de `API_KEY` do `.env`. |
| `address already in use` ao subir o Docker | A porta 8000 ou 5433 está ocupada. Libere a porta ou altere o mapeamento em `docker-compose.yml`.

## Estrutura do projeto

```text
banco-ledger/
├── alembic/                    # Configuração assíncrona e migrations (0001_initial_schema.py)
├── app/
│   ├── api/                    # Routers (health, accounts, entries), auth (X-API-Key) e error handlers
│   ├── middleware/             # RequestContextMiddleware (X-Request-ID/logs) e RateLimitMiddleware
│   ├── schemas/                # Contratos Pydantic v2 e validadores UTC/estritos
│   ├── services/               # Regras de negócio, transações ACID e exceções de domínio
│   ├── repositories/           # Consultas SQLAlchemy 2.0 assíncronas (inclui FOR UPDATE)
│   ├── db/                     # Modelos ORM, engine/pool asyncpg e retry transitório
│   ├── config.py               # Settings carregadas via variáveis de ambiente
│   ├── logging.py              # Formatter JSON com redação de dados sensíveis
│   └── main.py                 # Aplicação FastAPI e registro de middlewares/routers
├── docs/
│   ├── architecture.md         # Documentação arquitetural detalhada + diagramas Mermaid
│   └── adr/                    # Registros de decisões arquiteturais (ADR-0001 a ADR-0011)
├── tests/                      # Testes unitários, de API, segurança, resiliência e concorrência Postgres
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
└── .env.example
```
