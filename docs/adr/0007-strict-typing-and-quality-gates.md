# ADR-0007: Tipagem estrita, validação rigorosa e padronização de qualidade

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Em sistemas financeiros, erros sutis de tipo (como aceitar `float` ou `bool` em valores monetários, ignorar `None` em consultas ou deixar avisos de depreciação passarem silenciosamente) geram defeitos críticos em produção.

## Decisão

Adotar verificação automática rigorosa desde a base do projeto:
- `mypy --strict` (com plugin `pydantic.mypy`) sobre `app` e `tests`;
- `ruff check` e `ruff format --check` com regras de estilo, imports, bugbear (`B`), simplificação (`SIM`) e async (`ASYNC`);
- `pytest` com `filterwarnings = ["error"]` para falhar diante de qualquer warning.

## Alternativas consideradas

1. **Tipagem opcional / sem `mypy --strict`:** reduz atrito inicial, mas permite regressões de `None` e coerções implícitas perigosas.

## Consequências e trade-offs

- **Prós:** contratos explícitos entre camadas, detecção precoce de bugs de `None` ou tipagem assíncrona e compilação limpa sem erros nem warnings.
- **Contras:** exige anotação completa de tipos em código novo e testes.
