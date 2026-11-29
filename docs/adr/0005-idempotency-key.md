# ADR-0005: Idempotência via `Idempotency-Key` por conta

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Em redes instáveis, clientes e gateways frequentemente reenviam requisições `POST` quando ocorre timeout ou queda de conexão após o servidor já ter processado a operação. Sem idempotência, um retry duplicaria créditos ou débitos do cliente.

## Decisão

Exigir o header obrigatório `Idempotency-Key` em `POST /accounts/{account_id}/entries`, garantido por restrição única `UNIQUE (account_id, idempotency_key)` no PostgreSQL:
- **Mesma chave + mesmo payload:** retorna `200 OK` com o lançamento original, sem criar novo registro.
- **Mesma chave + payload diferente:** retorna `409 Conflict` para alertar reutilização indevida da chave.

## Alternativas consideradas

1. **Chave idempotente global sem escopo por conta:** força clientes diferentes a coordenar chaves entre si. O escopo `(account_id, idempotency_key)` evita colisões entre contas distintas.
2. **Armazenar tabela separada de chaves com TTL e hash completo do request:** útil quando há campos não persistidos no payload ou necessidade de expurgo periódico; mantido como evolução caso o contrato cresça.

## Consequências e trade-offs

- **Prós:** retries seguros de rede sem risco de cobrança/crédito duplicado e detecção explícita (`409`) de reuso acidental de chave com parâmetros distintos.
- **Contras:** a comparação usa os campos persistidos (`entry_type`, `amount_cents`, `description` normalizada e `reverses_entry_id is None`); caso surjam campos extras no body no futuro, será necessário persistir um `request_hash` (SHA-256).
