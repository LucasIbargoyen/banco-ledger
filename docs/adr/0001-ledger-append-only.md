# ADR-0001: Ledger financeiro append-only (somente inserção)

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Movimentações financeiras precisam de trilha de auditoria íntegra e confiável. Editar ou excluir lançamentos históricos destrói a rastreabilidade contábil, dificulta investigações de divergência e inviabiliza reconstruir o saldo de um cliente em instantes passados.

## Decisão

Modelar `ledger_entries` como uma tabela **estritamente append-only**: registros nunca sofrem `UPDATE` nem `DELETE` pela aplicação. Eventuais correções devem ser modeladas como um novo lançamento compensatório de sinal oposto referenciando o lançamento original via `reverses_entry_id`.

## Alternativas consideradas

1. **Permitir `UPDATE` ou `DELETE` em lançamentos errados:** simples inicialmente, mas apaga histórico contábil e quebra a reprodutibilidade de saldos históricos (`?at=...`).
2. **Soft delete (`deleted_at`):** mantém registros na tabela, porém complica todas as agregações e abre margem para filtros esquecidos em consultas de saldo.

## Consequências e trade-offs

- **Prós:** auditabilidade completa, histórico imutável, reconstrução determinística do saldo em qualquer instante do tempo e compatibilidade com restrição de privilégios no PostgreSQL (usuário da aplicação sem `UPDATE`/`DELETE` em `ledger_entries`).
- **Contras:** a tabela cresce continuamente ao longo do tempo, exigindo planejamento futuro de particionamento por data e/ou snapshots de saldo em cenários de altíssimo volume.
