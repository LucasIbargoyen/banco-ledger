# ADR-0009: Saldo derivado via índice composto e evolução com snapshots

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

O sistema precisa responder consultas de saldo atual e saldo histórico em um determinado instante (`GET /accounts/{account_id}/balance?at=...`) com consistência forte e baixa latência, mesmo conforme o volume de lançamentos cresce.

## Decisão

Calcular o saldo sob demanda pela soma algébrica dos lançamentos (`CREDIT - DEBIT`) filtrados por `account_id` (e `created_at <= at` quando informado), apoiada pelo índice composto `ix_entry_account_created (account_id, created_at)`. Não implementar tabela de `balance_snapshots` nesta primeira entrega, mantendo-a planejada como evolução documentada.

## Alternativas consideradas

1. **Coluna mutável `balance_cents` na tabela `accounts`:** leitura `O(1)`, porém exige atualização sincronizada em toda escrita, aumenta acoplamento, introduz risco de divergência caso falhe uma atualização e **não resolve** consultas de saldo histórico (`?at=...`).
2. **Tabela `balance_snapshots` desde a v1:** armazena fechamentos periódicos (ex.: diários ou a cada N lançamentos) para somar apenas o delta a partir do último snapshot. Reduz custo em contas com milhões de registros, porém adiciona complexidade operacional (job/trigger de materialização, tratamento de fuso/corte temporal e reconciliação).

## Consequências e trade-offs

- **Prós:** zero duplicação de estado (fonte única da verdade no ledger append-only), suporte natural a consultas temporais (`as_of`) e uso direto do índice `(account_id, created_at)` para varreduras rápidas por conta.
- **Contras:** o tempo de cálculo cresce linearmente com a quantidade de lançamentos da conta após o corte; para contas de altíssimo volume (ex.: contas-corrente corporativas ou de liquidação), será necessário introduzir `balance_snapshots` periódicos somando apenas `created_at > snapshot.as_of` e `created_at <= at`.
