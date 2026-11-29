# ADR-0004: Lock pessimista por conta (`SELECT ... FOR UPDATE`) contra concorrência

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Sob alta demanda, múltiplas requisições concorrentes de débito ou retries idênticos podem atingir a mesma conta simultaneamente. Sem serialização por conta, duas transações poderiam ler o mesmo saldo positivo e aprovar débitos que, somados, deixariam o saldo negativo.

## Decisão

Adotar **lock pessimista na linha da conta** (`SELECT ... FROM accounts WHERE id = :id FOR UPDATE`) logo no início da transação de escrita, antes de verificar a `Idempotency-Key` e calcular o saldo atual.

## Alternativas consideradas

1. **Lock otimista (coluna `version` + retry em conflito):** reduz contenção em cenários com raros conflitos, porém sob rajadas de débitos na mesma conta aumenta drasticamente a taxa de *rollbacks* e retentativas na aplicação.
2. **Isolamento `SERIALIZABLE` global:** previne anomalias de escrita, mas gera erros de serialização (`40001`) em cargas mistas exigindo loops complexos de retry na camada de serviço.

## Consequências e trade-offs

- **Prós:** garante estritamente que apenas uma transação de escrita por vez modifique o saldo de uma mesma conta (sem afetar contas diferentes), além de serializar retries concorrentes com a mesma `Idempotency-Key` antes mesmo da checagem de duplicidade.
- **Contras:** requisições simultâneas para a **mesma** conta aguardam em fila pelo lock da linha (por isso `command_timeout` e `pool_timeout` são configurados para evitar travamento indefinido). Em contas de altíssima contenção (ex.: conta-mãe de liquidação), o padrão evolutivo é particionar em subcontas ou enfileirar por chave de conta.
