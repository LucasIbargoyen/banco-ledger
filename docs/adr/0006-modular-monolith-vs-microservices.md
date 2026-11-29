# ADR-0006: Monólito modular em camadas em vez de microsserviços

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Um sistema de ledger financeiro exige transações ACID envolvendo conta e lançamentos, baixa latência entre validação e persistência e simplicidade operacional para o time manter e evoluir com segurança dentro do prazo.

## Decisão

Construir a aplicação como um **monólito modular em camadas** (`api` → `schemas` → `services` → `repositories` → `db`, com `middleware` transversal), onde cada camada tem responsabilidade única e regras de negócio ficam isoladas do HTTP e do SQL.

## Alternativas consideradas

1. **Microsserviços separados (Contas, Lançamentos, Saldo) desde a v1:** introduz latência de rede, transações distribuídas (Sagas/2PC), múltiplos bancos/deploys e complexidade operacional desnecessária para o volume e tamanho de time atuais.
2. **Arquitetura sem camadas (SQL dentro dos routers FastAPI):** acelera protótipos, mas acopla regra financeira a HTTP, dificulta testes unitários e degrada a manutenibilidade — justamente o problema do sistema legado do banco.

## Consequências e trade-offs

- **Prós:** transações ACID locais no PostgreSQL, deploy único via Docker, testes rápidos e fronteiras claras que permitem extrair o módulo de leitura de saldo (CQRS) ou notificações (Outbox) para serviços independentes no futuro sem reescrever o domínio.
- **Contras:** escala de deployment acoplada por enquanto (mitigada por API stateless que escala horizontalmente atrás de load balancer).
