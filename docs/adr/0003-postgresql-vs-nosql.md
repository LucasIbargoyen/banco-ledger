# ADR-0003: PostgreSQL como banco principal em vez de NoSQL

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Um ledger bancário exige consistência forte (ACID), garantia absoluta contra saldo negativo sob requisições concorrentes, unicidade por `(account_id, idempotency_key)` e agregações eficientes ordenadas por conta e data.

## Decisão

Adotar **PostgreSQL 16** como banco relacional único da solução, utilizando transações ACID, `CHECK` constraints, `UNIQUE` constraints, índices compostos e locks pessimistas de linha (`SELECT ... FOR UPDATE`).

## Alternativas consideradas

1. **Bancos NoSQL (MongoDB, DynamoDB, Cassandra):** escalam horizontalmente com facilidade em escritas independentes, mas não oferecem o mesmo conjunto nativo de transações multi-registro simples com `FOR UPDATE`, `CHECK` constraints e consultas ad-hoc temporais sem modelagem complexa de partições/transações distribuídas.
2. **SQLite:** útil apenas para testes locais rápidos em memória; não suporta concorrência real com `FOR UPDATE` em produção.

## Consequências e trade-offs

- **Prós:** consistência forte garantida pelo motor transacional, integridade referencial entre `accounts` e `ledger_entries` e ferramental maduro de observabilidade, réplicas de leitura e particionamento nativo.
- **Contras:** o nó primário de escrita possui limite vertical antes de exigir estratégias como particionamento, sharding por conta ou réplicas de leitura para desafogar consultas.
