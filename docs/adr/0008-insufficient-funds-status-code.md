# ADR-0008: Código HTTP 422 para saldo insuficiente

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Ao processar um lançamento de débito (`POST /accounts/{account_id}/entries`), a regra de negócio impede que o saldo da conta fique negativo. Precisamos definir qual código HTTP retornar quando o débito excede o saldo disponível, garantindo clareza para clientes da API e distinção em relação a outros erros (como conflito de idempotência).

## Decisão

Retornar **HTTP 422 Unprocessable Content** (`422`) com mensagem descritiva informando o saldo disponível e o valor solicitado.

## Alternativas consideradas

1. **HTTP 409 Conflict:** representa conflito com o estado atual do recurso (saldo insuficiente no momento da operação). Porém, `409` já é utilizado para conflito de `Idempotency-Key` (mesma chave reutilizada com payload diferente), o que exigiria inspeção adicional do corpo do erro para diferenciar os cenários.
2. **HTTP 400 Bad Request:** genérico demais; costuma indicar erro sintático de requisição malformada.

## Consequências e trade-offs

- **Prós:** separa semanticamente erro de regra de negócio sobre uma requisição válida (`422`) de conflito de chave idempotente (`409`), facilitando o tratamento automático de retries pelo cliente (`422` não deve ser retentado sem aporte de saldo).
- **Contras:** clientes que esperam `409` para qualquer regra dependente de estado precisam tratar `422` explicitamente (documentado no OpenAPI/README).
