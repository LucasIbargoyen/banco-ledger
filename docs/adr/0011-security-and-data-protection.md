# ADR-0011: Autenticação por API Key e proteção de dados sensíveis

**Status:** Aceita  
**Data:** 2026-11-28

## Contexto

O sistema de ledger registra movimentações financeiras e saldos de clientes — dados sensíveis sujeitos a requisitos bancários e à LGPD. É necessário impedir acesso não autorizado às rotas de contas e lançamentos sem introduzir complexidade desnecessária de gestão de identidade nesta primeira entrega.

## Decisão

Adotar autenticação via header **`X-API-Key`** configurada exclusivamente por variável de ambiente (`API_KEY`) e validada em tempo constante (`hmac.compare_digest`), protegendo todas as rotas `/accounts*` enquanto `/health` e `/ready` permanecem acessíveis para probes de infraestrutura.

## Alternativas consideradas

1. **JWT (PyJWT) + tabela de usuários com hash Argon2/bcrypt:** necessária quando clientes finais autenticam diretamente na API com papéis e escopos individuais (`sub`, `scope`, expiração curta e rotação de chaves JWKS). Exige novas tabelas, migrations e fluxo de login/emissão de tokens.
2. **Sem autenticação na API (confiar apenas em rede privada):** insuficiente mesmo para serviços internos; viola defesa em profundidade caso ocorra exposição acidental de porta ou movimento lateral na rede.

## Consequências e trade-offs

- **Prós:** implementação enxuta, sem alteração de schema, zero segredos no código-fonte (`.env` fora do Git e integração nativa com o botão *Authorize* do Swagger UI) e evolução direta para JWT/OAuth2 ou mTLS no gateway de API.
- **Contras:** chave compartilhada de serviço não identifica o usuário final nem suporta RBAC granular por conta; recomenda-se evoluir para JWT + mTLS quando o sistema sair do consumo exclusivo *service-to-service*.

## Controles obrigatórios para ambiente de produção

- **TLS em trânsito:** terminação TLS 1.2+/1.3 no load balancer/ingress para tráfego externo e conexão criptografada com o PostgreSQL (`sslmode=verify-full` em produção).
- **Criptografia em repouso:** discos/volumes e backups do PostgreSQL cifrados via KMS (AES-256).
- **Menor privilégio no banco:** usuário da aplicação em produção com permissão restrita a `SELECT` e `INSERT` em `ledger_entries` (sem `UPDATE`, `DELETE` ou DDL), executando migrations com usuário administrativo separado.
- **LGPD:** coleta mínima de dados pessoais (`customer_name`), identificação operacional por UUID sem expor dados cadastrais em logs/erros, e eventual exclusão/anonimização de dados cadastrais em `accounts` sem comprometer a integridade histórica do ledger financeiro.
