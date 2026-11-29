# ADR-0010: Estratégia de resiliência, observabilidade segura e evolução sob alta demanda

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Em ambiente financeiro, a aplicação precisa resistir a picos de tráfego, falhas transitórias de rede/banco e consultas automatizadas, ao mesmo tempo em que **protege dados sensíveis dos clientes** (nomes, saldos, valores, chaves e detalhes internos de infraestrutura) contra vazamentos em logs ou respostas de erro.

## Decisão

Implementar uma camada enxuta de resiliência e proteção de dados nesta versão, separando claramente o que entra no código agora e o que compõe a evolução horizontal:

### Implementado na aplicação
1. **Pool de conexões e timeouts no SQLAlchemy/asyncpg:** `pool_pre_ping=True`, `pool_size`, `max_overflow`, `pool_timeout` e `command_timeout`/`timeout` configuráveis via variáveis de ambiente.
2. **Probes separados (`/health` e `/ready`):** `/health` responde liveness do processo; `/ready` executa `SELECT 1` no PostgreSQL e retorna `503` genérico em caso de falha, sem expor credenciais ou host.
3. **Respostas de erro padronizadas e sem vazamento:** envelope único `{"code", "detail", "request_id"}`. Erros `422` de validação removem o eco do valor bruto enviado (`input`), e erros `500` retornam mensagem genérica (`"Internal server error"`), registrando apenas o nome da classe da exceção.
4. **Logs estruturados em JSON com `request_id`:** middleware propaga/gera `X-Request-ID` via `contextvars` e registra apenas método, rota, status HTTP e latência, com redação defensiva de campos sensíveis (`customer_name`, `amount_cents`, `balance_cents`, `authorization`, `idempotency_key`, etc.).
5. **Rate limiting simples por IP:** janela deslizante em memória (`RateLimitMiddleware`), ignorando `/health` e `/ready`, retornando `429` com `Retry-After`.
6. **Retry com backoff exponencial + jitter apenas em falhas transitórias:** `run_with_db_retry` tenta novamente apenas erros de conexão/timeout antes de qualquer commit bem-sucedido, nunca repetindo erros de regra de negócio (`422`/`409`/`404`) ou violação de integridade.

### Evoluções arquiteturais documentadas (próximos passos em escala)
- **Circuit Breaker:** proteger chamadas externas ou o próprio pool do banco abrindo circuito quando a taxa de falhas superar um limiar, falhando rápido com `503` para evitar *cascading failures*.
- **Fila / Transactional Outbox:** gravar eventos de movimentação na tabela `outbox` dentro da mesma transação ACID do ledger e publicá-los de forma assíncrona (Kafka/SQS) para notificações, antifraude e analytics sem bloquear o caminho crítico.
- **Réplicas de leitura (CQRS leve):** direcionar `GET /accounts/{id}/balance` e `GET /accounts/{id}/entries` para réplicas assíncronas quando o cliente tolerar consistência eventual de milissegundos, mantendo escritas e leituras fortes no primário.
- **Particionamento por data do `ledger_entries`:** particionamento nativo do PostgreSQL por `RANGE (created_at)` (ex.: mensal) quando a tabela atingir dezenas/centenas de milhões de linhas, mantendo índices menores em memória.
- **Cache de saldo (Redis):** armazenar saldo consolidado com invalidação na escrita ou TTL curto apenas para consultas frequentes que aceitem leitura cacheada, mantendo o ledger como fonte da verdade.

## Alternativas consideradas

1. **Dependências externas pesadas desde a v1 (Redis para rate limit, OpenTelemetry Collector, bibliotecas de circuit breaker):** aumentam infraestrutura local e acoplamento sem necessidade imediata para o escopo atual.
2. **Não configurar pool/timeouts ou retornar mensagens padrão do FastAPI:** em erros de validação ou falhas inesperadas, o framework pode expor valores de entrada ou falhas de driver, aumentando o risco de vazamento de dados.

## Consequências e trade-offs

- **Prós:** proteção imediata contra vazamento de dados sensíveis em logs e respostas de erro, comportamento previsível sob falhas transitórias e zero dependências de infraestrutura além do PostgreSQL.
- **Contras:** o rate limiter em memória atua por instância da API; ao escalar horizontalmente para múltiplas réplicas, deve ser substituído por rate limiting distribuído (Redis ou API Gateway).
