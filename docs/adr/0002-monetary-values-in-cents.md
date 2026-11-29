# ADR-0002: Valores monetários representados em centavos inteiros

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

Números de ponto flutuante binários (`float` em Python / `DOUBLE PRECISION` em SQL) não representam frações decimais exatamente (por exemplo, `0.1 + 0.2 != 0.3`), causando erros silenciosos de arredondamento em somatórios financeiros.

## Decisão

Representar todos os valores monetários (`amount_cents`, `balance_cents`) como **inteiros de 64 bits em centavos** (`BIGINT` no PostgreSQL e `StrictInt` no Pydantic), com `CHECK (amount_cents > 0)` no banco e validação estrita na entrada que rejeita `float` e `bool`.

## Alternativas consideradas

1. **`Decimal` / `NUMERIC(18, 2)`:** preciso para múltiplas casas decimais, porém mais lento em operações aritméticas em Python, exige cuidado constante com contexto de arredondamento e serialização JSON (string vs número).
2. **`float`:** totalmente inadequado para sistemas financeiros devido a imprecisão binária.

## Consequências e trade-offs

- **Prós:** aritmética exata de inteiros, serialização JSON sem ambiguidade, validação direta contra `BIGINT` (`<= 2^63 - 1`) e desempenho superior no PostgreSQL.
- **Contras:** assume moeda com duas casas decimais (BRL centavos); se houver necessidade futura de taxas com fração de centavo ou múltiplas moedas, será necessário incluir campo de moeda (`currency`) e escala explícita.
