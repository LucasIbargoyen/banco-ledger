# Arquitetura — Banco Ledger

## 1. Contexto e objetivos de negócio

Este projeto substitui um sistema legado de movimentações financeiras que sofria com degradação em horários de pico e baixa manutenibilidade. A solução foi desenhada para atender três pilares:

1. **Integridade financeira absoluta:** registrar créditos e débitos em um ledger imutável (*append-only*), garantindo que nenhum débito leve o saldo abaixo de zero mesmo sob alta concorrência e que retries de rede não dupliquem lançamentos.
2. **Consulta confiável de posição consolidada:** fornecer o saldo atual ou histórico em um instante específico (`as_of`) a partir da soma auditável dos lançamentos.
3. **Resiliência e proteção de dados sensíveis:** tolerar falhas transitórias de conexão, limitar rajadas de requisições, padronizar erros sem vazar detalhes internos e proteger dados dos clientes contra acesso não autorizado ou exposição em logs.

---

## 2. Arquitetura em camadas e componentes

A aplicação segue um **monólito modular em camadas** com fronteiras estritas de responsabilidade:

- **`app/middleware/`** (transversal):
  - `RequestContextMiddleware`: gera ou propaga `X-Request-ID`, injeta o identificador em `contextvars` e registra *access logs* em JSON sem payloads ou cabeçalhos sensíveis.
  - `RateLimitMiddleware`: janela deslizante em memória por IP (ignora `/health` e `/ready`).
- **`app/api/`** (entrada HTTP / apresentação):
  - Routers finos (`health.py`, `accounts.py`, `entries.py`), autenticação (`auth.py` via `X-API-Key`) e mapeamento centralizado de exceções (`error_handlers.py`). Não contém SQL nem regras de saldo.
- **`app/schemas/`** (contratos Pydantic v2):
  - Validação estrita de entrada (`StrictInt` para `amount_cents > 0`, rejeitando `float` e `bool`) e normalização de timestamps para UTC (`Z`).
- **`app/services/`** (regras de negócio e fronteira transacional):
  - `AccountService` e `EntryService` controlam a transação (`async with session.begin()`), ordenam lock → idempotência → validação de saldo e acionam `run_with_db_retry` apenas para falhas transitórias de conexão.
- **`app/repositories/`** (acesso a dados):
  - `AccountRepository` e `EntryRepository` encapsulam consultas SQLAlchemy 2.0 assíncronas (`SELECT ... FOR UPDATE`, agregação de saldo e paginação).
- **`app/db/`** (persistência e infraestrutura de banco):
  - Modelos ORM (`models.py`), engine/pool `asyncpg` (`session.py`) e política de retry (`retry.py`).

### Diagrama de contexto e componentes

```mermaid
flowchart TB
    client["Cliente / Serviço Interno (Swagger, curl, Gateway)"]
    subgraph api_box["API FastAPI (Uvicorn - Porta 8000)"]
        mw_ctx["RequestContextMiddleware (X-Request-ID + Logs JSON)"]
        mw_rl["RateLimitMiddleware (Sliding Window por IP)"]
        auth["Auth Dependency (X-API-Key / hmac.compare_digest)"]
        routers["Routers (health, accounts, entries)"]
        services["Services (Regras de Negócio + Transação ACID)"]
        repos["Repositories (SQLAlchemy 2.0 Async)"]
        err["Error Handlers (Envelope sem vazamento)"]
    end
    pg["PostgreSQL 16 (Porta interna db:5432 / host 5433)"]

    client -->|"HTTPS / HTTP + X-API-Key"| mw_ctx
    mw_ctx --> mw_rl
    mw_rl -->|"429 se exceder limite"| client
    mw_rl --> auth
    auth -->|"401 se chave inválida"| client
    auth --> routers
    routers --> services
    services --> repos
    repos -->|"asyncpg pool + FOR UPDATE"| pg
    services -.->|"Exceções de domínio / HTTP"| err
    err -->|"JSON padronizado"| client
```

---

## 3. Modelo de dados

O schema gerenciado pelo Alembic (`alembic/versions/0001_initial_schema.py`) possui duas tabelas centrais e restrições no próprio PostgreSQL para defesa em profundidade:

- **`accounts`**: cadastro mínimo da conta (`id` UUID, `customer_name`, `created_at` com fuso horário).
- **`ledger_entries`**: histórico imutável de lançamentos (`CREDIT` ou `DEBIT`), com valores em centavos inteiros (`BIGINT`), `CHECK (amount_cents > 0)`, chave de idempotência única por conta (`UNIQUE (account_id, idempotency_key)`), coluna `reverses_entry_id` preparada para estornos futuros e índice composto `(account_id, created_at)`.

### Diagrama Entidade-Relacionamento (ER)

```mermaid
erDiagram
    ACCOUNTS ||--o{ LEDGER_ENTRIES : "possui"
    LEDGER_ENTRIES ||--o| LEDGER_ENTRIES : "estorna (reverses_entry_id)"

    ACCOUNTS {
        uuid id PK
        varchar_120 customer_name
        timestamptz created_at
    }

    LEDGER_ENTRIES {
        uuid id PK
        uuid account_id FK
        entry_type entry_type "CREDIT | DEBIT"
        bigint amount_cents "CHECK > 0"
        varchar_80 idempotency_key "UQ (account_id, idempotency_key)"
        uuid reverses_entry_id FK "nullable"
        varchar_255 description "nullable"
        timestamptz created_at "IDX (account_id, created_at)"
    }
```

---

## 4. Fluxos principais

### 4.1 Fluxo de escrita: débito com lock pessimista e idempotência

A ordem das operações dentro de uma única transação ACID é crítica:
1. Adquirir o lock pessimista da conta (`SELECT ... FOR UPDATE`) **antes** de verificar idempotência e saldo; assim, requisições concorrentes com a mesma `Idempotency-Key` ou débitos paralelos para a mesma conta são serializados no PostgreSQL sem gerar `IntegrityError` espúrios nem saldo negativo.
2. Verificar se `(account_id, idempotency_key)` já existe:
   - Se existir com o **mesmo payload** (`entry_type`, `amount_cents`, `description` e `reverses_entry_id is None`), retorna `200 OK` com o lançamento original.
   - Se existir com **payload diferente**, retorna `409 Conflict`.
3. Se `entry_type == DEBIT`, somar créditos menos débitos; se `saldo < amount_cents`, abortar a transação e retornar `422 Unprocessable Content`.
4. Inserir o novo lançamento em `ledger_entries` e confirmar (*commit*), retornando `201 Created`.

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant API as Router + Auth
    participant Svc as EntryService
    participant DB as PostgreSQL 16

    C->>API: POST /accounts/{id}/entries (X-API-Key, Idempotency-Key, DEBIT)
    API->>API: Valida X-API-Key e schema Pydantic (StrictInt > 0)
    API->>Svc: create_entry(account_id, key, payload)
    Svc->>DB: BEGIN TRANSACTION
    Svc->>DB: SELECT * FROM accounts WHERE id = :id FOR UPDATE
    alt Conta inexistente
        DB-->>Svc: NULL
        Svc-->>API: AccountNotFoundError (404)
    else Conta travada com sucesso
        DB-->>Svc: Account row locked
        Svc->>DB: SELECT * FROM ledger_entries WHERE account_id = :id AND idempotency_key = :key
        alt Chave já existe
            DB-->>Svc: LedgerEntry existente
            alt Payload idêntico
                Svc-->>API: (entry, created=False) -> 200 OK
            else Payload divergente
                Svc-->>API: IdempotencyConflictError -> 409 Conflict
            end
        else Chave inédita
            Svc->>DB: SELECT COALESCE(SUM(CREDIT - DEBIT), 0) FROM ledger_entries WHERE account_id = :id
            DB-->>Svc: current_balance
            alt current_balance < amount_cents
                Svc-->>DB: ROLLBACK
                Svc-->>API: InsufficientFundsError -> 422 Unprocessable Content
            else Saldo suficiente
                Svc->>DB: INSERT INTO ledger_entries (...)
                Svc->>DB: COMMIT (libera lock FOR UPDATE)
                Svc-->>API: (entry, created=True) -> 201 Created
            end
        end
    end
```

### 4.2 Fluxo de leitura: saldo atual, histórico e extrato

- **`GET /accounts/{account_id}/balance?at=<ISO 8601>`**:
  - Não adquire `FOR UPDATE` (leitura não bloqueia escritas).
  - Valida existência da conta (`404` se inexistente).
  - Converte `at` para UTC (ou usa `datetime.now(UTC)` se omitido) e executa `SUM(CASE WHEN entry_type = 'CREDIT' THEN amount_cents ELSE -amount_cents END)` com filtro `created_at <= at` usando o índice `ix_entry_account_created`.
- **`GET /accounts/{account_id}/entries?limit=20&offset=0`**:
  - Retorna extrato paginado ordenado de forma determinística por `created_at DESC, id DESC`.

---

## 5. Consistência, concorrência e comportamento sob falhas

| Cenário | Mecanismo implementado | Comportamento |
| :--- | :--- | :--- |
| Débitos simultâneos na mesma conta | `SELECT ... FOR UPDATE` em `accounts` + transação ACID | Serializa apenas a conta disputada; saldo nunca fica negativo |
| Retry de rede com mesma chave | `Idempotency-Key` + `UNIQUE (account_id, idempotency_key)` | Primeira execução grava (`201`); retries retornam o original (`200`) |
| Reuso da chave com valor/tipo distinto | Comparação de payload no `EntryService` | Rejeita com `409 Conflict` |
| Queda transitória de conexão com Postgres | `run_with_db_retry` (até 3 tentativas, backoff exponencial + jitter) | Repete apenas falhas de conexão/timeout antes de commit; nunca repete `422`/`409`/`404` |
| Banco indisponível | `pool_pre_ping=True`, `command_timeout=5s`, `pool_timeout=10s`, `/ready` | `/ready` retorna `503` genérico sem expor host/credenciais; `/health` segue ativo |
| Pico abusivo de tráfego | `RateLimitMiddleware` por IP (padrão `100 req / 60s`) | Responde `429 Too Many Requests` com `Retry-After`, mantendo `/health` e `/ready` livres |
| Erro inesperado (`500`) | Handler global em `error_handlers.py` | Retorna `{"code": "internal_error", "detail": "Internal server error", "request_id": ...}` sem stack trace |

---

## 6. Segurança e proteção de dados sensíveis

- **Autenticação por serviço:** header `X-API-Key` validado via `hmac.compare_digest` (tempo constante), configurável exclusivamente por variável de ambiente (`API_KEY`), com `.env` fora do Git (`.gitignore`).
- **Validação estrita:** `StrictInt` em `amount_cents` impede coerção silenciosa de `float` ou `bool`; `422` de validação remove o campo `input` da resposta para não ecoar valores enviados indevidamente.
- **Observabilidade segura:** `JsonFormatter` registra apenas metadados (`timestamp`, `level`, `logger`, `message`, `request_id`, `method`, `path`, `status_code`, `duration_ms`) e aplica redação automática (`[REDACTED]`) caso qualquer chave sensível (`customer_name`, `amount_cents`, `balance_cents`, `password`, `token`, `api_key`, `x-api-key`, `idempotency_key`, `database_url`) apareça em `extra`.
- **Controles obrigatórios em produção (ver [ADR-0011](file:///home/lucas/banco-ledger/docs/adr/0011-security-and-data-protection.md)):** terminação TLS 1.2+/1.3 no ingress, `sslmode=verify-full` entre API e PostgreSQL, criptografia em repouso (KMS/AES-256), usuário de banco da aplicação sem `UPDATE`/`DELETE` em `ledger_entries` (menor privilégio) e tratamento aderente à LGPD.

---

## 7. Roadmap de evolução

As decisões abaixo foram estruturadas para evoluir sem reescrever o núcleo do domínio:

1. **Snapshots periódicos de saldo (`balance_snapshots`):** materializar fechamentos diários/por marco de N lançamentos para que contas com milhões de registros somem apenas o delta desde o último snapshot (detalhado no [ADR-0009](file:///home/lucas/banco-ledger/docs/adr/0009-balance-calculation-and-snapshots.md)).
2. **Estorno via `POST /accounts/{account_id}/entries/{entry_id}/reverse`:** aproveitar a coluna `reverses_entry_id` já existente no modelo `LedgerEntry` com restrição única parcial `WHERE reverses_entry_id IS NOT NULL` para impedir duplo estorno.
3. **Transactional Outbox + fila assíncrona:** gravar eventos de movimentação na mesma transação do ledger para publicar em Kafka/SQS sem acoplar notificações ou antifraude ao caminho crítico.
4. **Réplicas de leitura (CQRS leve):** direcionar consultas de extrato e saldo (que tolerem defasagem de milissegundos) para réplicas *read-only* do PostgreSQL.
5. **Particionamento por data e cache de saldo:** particionar `ledger_entries` por `RANGE (created_at)` em volumes elevados e usar cache em Redis apenas como aceleração complementar, mantendo o ledger como fonte da verdade.
6. **Circuit Breaker e Rate Limit distribuído:** mover o rate limiter em memória para Redis/API Gateway e adicionar *circuit breaker* ao escalar para múltiplas réplicas e integrações externas.
7. **Autenticação de usuários finais e CI:** evoluir `X-API-Key` para JWT (JWKS) + mTLS, e automatizar `ruff`, `mypy` e `pytest` (com serviço PostgreSQL) no GitHub Actions.

---

## 8. Índice de ADRs

- [ADR-0001: Ledger financeiro append-only](file:///home/lucas/banco-ledger/docs/adr/0001-ledger-append-only.md)
- [ADR-0002: Valores monetários em centavos inteiros](file:///home/lucas/banco-ledger/docs/adr/0002-monetary-values-in-cents.md)
- [ADR-0003: PostgreSQL vs NoSQL](file:///home/lucas/banco-ledger/docs/adr/0003-postgresql-vs-nosql.md)
- [ADR-0004: Lock pessimista por conta (`FOR UPDATE`)](file:///home/lucas/banco-ledger/docs/adr/0004-pessimistic-locking.md)
- [ADR-0005: Idempotência via `Idempotency-Key`](file:///home/lucas/banco-ledger/docs/adr/0005-idempotency-key.md)
- [ADR-0006: Monólito modular vs microsserviços](file:///home/lucas/banco-ledger/docs/adr/0006-modular-monolith-vs-microservices.md)
- [ADR-0007: Tipagem estrita e gates de qualidade](file:///home/lucas/banco-ledger/docs/adr/0007-strict-typing-and-quality-gates.md)
- [ADR-0008: Código HTTP 422 para saldo insuficiente](file:///home/lucas/banco-ledger/docs/adr/0008-insufficient-funds-status-code.md)
- [ADR-0009: Saldo derivado e evolução com snapshots](file:///home/lucas/banco-ledger/docs/adr/0009-balance-calculation-and-snapshots.md)
- [ADR-0010: Estratégia de resiliência e evolução](file:///home/lucas/banco-ledger/docs/adr/0010-resilience-strategy.md)
- [ADR-0011: Autenticação por API Key e proteção de dados](file:///home/lucas/banco-ledger/docs/adr/0011-security-and-data-protection.md)
