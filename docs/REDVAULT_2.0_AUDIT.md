# REDVAULT 2.0 — Auditoria completa do repositório

**Data:** 29/11/2026
**Escopo:** repositório `https://github.com/lunalully/redvault`, branch `main` no
commit `97442d4` (antes da modernização).
**Método:** leitura integral do código de aplicação, dos 97 manifestos de
laboratório, do currículo das 18 trilhas de programa, do banco de dados gerado,
das suítes de teste e execução real da plataforma em `127.0.0.1` com navegador
headless para inspeção visual.

> Este documento descreve **o que existia** antes das mudanças. Tudo o que foi
> implementado está em [`REDVAULT_2.0_CHANGELOG.md`](REDVAULT_2.0_CHANGELOG.md).

---

## 1. Visão geral da arquitetura

O REDVAULT é uma aplicação **local-first de operador único**. Não há cadastro,
login, multiusuário nem nuvem: a plataforma sobe em `127.0.0.1:8000`, identifica
o operador local de forma implícita (`app/security.py::local_user`) e cada alvo é
um processo Flask próprio em uma porta loopback dedicada.

```text
Browser ──► FastAPI (1 processo)
             ├── web.py        rotas HTML (painel, catálogo, detalhe, perfil…)
             ├── v2 (novo)     camada 2.0 (desafios, trilhas, aprendizagem…)
             ├── lp_web.py     trilhas de programa (/learning-paths)
             ├── api.py        JSON usado pelo frontend (start/stop/reset/hints/flags)
             ├── internal.py   callback dos labs + bot de navegador
             ├── content.py    descoberta/validação/seed de labs, paths, conquistas
             ├── kb_*          biblioteca técnica (FTS5) e importadores
             ├── services/     progresso, XP, conquistas
             └── lab_manager   ciclo de vida dos labs (portas 42000–42999, bwrap, prlimit)
SQLite data/redvault.db  +  segredo HMAC data/secret.key  +  estado de cada lab
```

Pontos fortes encontrados:

- **Alvos reais.** Cada um dos 97 manifestos aponta para um `app.py` Flask
  executável, com exploit automatizado equivalente em `tests/test_labs*.py`.
- **Flags derivadas em runtime.** HMAC-SHA256 sobre o slug e o segredo local;
  valores nunca ficam no banco nem na página (conferido no teste
  `test_html_and_catalog_never_leak_flag_values`).
- **Objetivo verificado no servidor.** 57 alvos exigem callback autenticado do
  lab antes de aceitar a flag (`requires_objective`).
- **Isolamento razoável.** `bwrap` (sistema somente leitura, PID namespace,
  tmpfs), `prlimit` (AS, fds, fsize), portas loopback, reset com novo diretório
  de estado.
- **CSRF em toda mutação**, CSP por hash (sem `unsafe-inline`), cabeçalhos de
  segurança no middleware.
- **Currículo real.** 18 programas com 788 atividades validadas contra o
  catálogo; nenhuma referência inventada (testes `test_*_scope_is_real_content`).

## 2. Stack tecnológica existente

| Camada | Tecnologia | Versão pinada |
| --- | --- | --- |
| Plataforma | FastAPI + Uvicorn | 0.143.3 / 0.53.0 |
| Templates | Jinja2 | 3.1.6 |
| ORM / banco | SQLAlchemy + SQLite (WAL) | 2.0.52 |
| Labs | Flask | 3.1.3 |
| Bots XSS | Selenium + Chromium (opcional) | 4.24.0 |
| Conteúdo | Markdown, bleach, PyYAML, lxml | — |
| Testes | pytest | 9.1.1 |
| Frontend | HTML server-rendered, CSS próprio (4 arquivos), JS vanilla (`app.js`, ~540 linhas) | — |
| Fontes | Inter, Space Grotesk, JetBrains Mono (locais, OFL) | — |

Não há bundler, npm, framework SPA, Dockerfile nem CI. O deploy é
`python run.py` (documentado em INSTALL.md, com opção de systemd e modo LAN).

## 3. Inventário completo dos laboratórios

97 alvos publicados: **89 desafios** (`kind: challenge`) e **8 máquinas**
(`kind: machine`/`realistic`). Todos têm 1 label de flag por slot (as máquinas
têm 3: usuário, API, root), 3 dicas progressivas, walkthrough, causa raiz,
mitigação e ao menos uma referência.

### 3.1 Por categoria

| Categoria (`slug`) | Nome exibido | Desafios | Máquinas | Total |
| --- | --- | ---: | ---: | ---: |
| recon | Recon & Discovery | 5 | — | 5 |
| auth | Autenticação | 10 | 1 | 11 |
| access | Controle de Acesso | 8 | — | 8 |
| sqli | SQL Injection | 7 | — | 7 |
| xss | Cross-Site Scripting | 6 | — | 6 |
| server | Ataques Server-Side | 9 | — | 9 |
| api | Segurança de API | 5 | — | 5 |
| logic | Lógica de Negócio | 8 | — | 8 |
| upload | Upload de Arquivos | 4 | — | 4 |
| client | Segurança Client-Side | 4 | — | 4 |
| advanced | Ataques Web Avançados | 5 | — | 5 |
| chain | Encadeamento | 9 | 7 | 16 |

### 3.2 Por dificuldade

| Dificuldade | Alvos |
| --- | ---: |
| Iniciante | 6 |
| Fácil | 26 |
| Médio | 31 |
| Difícil | 30 |
| Insano | 4 |

### 3.3 Máquinas completas

| Slug | Codinome | Categoria | Dificuldade | Foco técnico |
| --- | --- | --- | --- | --- |
| `machine-meridian-bank` | MERIDIAN | auth | hard | JWT, IDOR/BOLA, command injection |
| `machine-nexus-commerce` | NEXUS | chain | hard | acesso a objetos, escalação |
| `realistic-horizon-health` | HORIZON | chain | hard | multietapa healthcare |
| `machine-hr-onboarding` | ATLAS HR | chain | medium | portal de RH, invoices, conversor |
| `machine-fintech-support` | FINCH | chain | hard | backup de onboarding, BOLA |
| `machine-insurance-claims` | HARBOR | chain | hard | portal de seguros, material de migração |
| `machine-saas-admin-console` | ORBIT | chain | hard | secret JWT vazado, SSRF |
| `machine-logistics-api` | WAYLINE | chain | hard | docs de API, SSRF, command injection |

### 3.4 Ficha por alvo (nome atual, id, categoria, dificuldade, execução, validação)

| Slug (preservado) | Nome atual | Cat. | Dif. | Execução | Validação |
| --- | --- | --- | --- | --- | --- |
| recon-backup-vault | A exportação esquecida | recon | beginner | Flask: arquivo estático exposto | flag |
| recon-js-bundle | Segredos no bundle | recon | beginner | Flask: bundle JS | flag |
| recon-source-map | O mapa deixado para trás | recon | easy | Flask: source map | flag |
| recon-api-docs | Documentação para o que não está listado | recon | easy | Flask: OpenAPI | flag |
| recon-cloud-listing | O bucket que continuou público | recon | easy | Flask: listing S3 simulado | flag |
| auth-username-enum | A mesa de identidade | auth | beginner | Flask: login | flag |
| auth-jwt-weak-key | Assinado com luz do sol | auth | easy | JWT HS256 fraco | flag |
| auth-reset-host | O host confiável | auth | easy | host header no reset | flag |
| auth-otp-bruteforce | Quatro dígitos | auth | easy | OTP sem rate limit | flag |
| auth-mfa-bypass-response | Quem decide sobre o MFA é o cliente | auth | medium | resposta client-side | flag |
| auth-session-fixation | Fixada | auth | medium | cookie de sessão | flag |
| auth-password-reset-poison | E-mail de reset que pertence a outra pessoa | auth | medium | reset poisoning + bot | objetivo + flag |
| auth-jwt-alg-confusion | O outro algoritmo | auth | hard | JWT alg confusion | flag |
| auth-jwt-kid-traversal | Chave por nome | auth | hard | JWT kid path traversal | flag |
| auth-jwt-jku-injection | Injeção de chave jku | auth | hard | JWT jku | flag |
| auth-sso-assertion-replay | Asserção assinada, de outra pessoa | auth | hard | SAML/XSW | flag |
| access-idor-invoices | Acesso sequencial | access | beginner | IDOR em faturas | flag |
| access-bola-accounts | Objeto de interesse | access | easy | BOLA em API | flag |
| access-bfla-admin | O endpoint oculto | access | easy | BFLA | flag |
| access-mass-assignment | Campos não listados | access | easy | mass assignment | flag |
| access-tenant-header | O header de tenant | access | easy | tenant header | flag |
| access-http-parameter-pollution | Dívida a duplicata | access | medium | HPP | flag |
| access-method-override | O método de escrita | access | medium | method override | flag |
| access-trust-proxy-header | A rede do escritório é o que você disser | access | medium | X-Forwarded-For | flag |
| sqli-login-bypass | A porta booleana | sqli | beginner | login SQL | flag |
| sqli-union-catalog | Três colunas até o cofre | sqli | easy | UNION | flag |
| sqli-order-by-case | Ordenação do catálogo | sqli | easy | ORDER BY/CASE | flag |
| sqli-blind-boolean | O cofre de um bit | sqli | medium | blind booleano | flag |
| sqli-second-order | O relatório lembra | sqli | medium | second-order | flag |
| sqli-stacked-update | Busca de suporte empilhada | sqli | medium | stacked | flag |
| sqli-waf-bypass | O filtro que não era | sqli | hard | WAF bypass | flag |
| xss-reflected-search | Refletido na query | xss | easy | XSS refletido + bot | objetivo + flag |
| xss-stored-guestbook | O livro de visitas se lembra | xss | easy | XSS armazenado | flag |
| xss-dom-hash | Fragmento de execução | xss | easy | DOM XSS via hash | flag |
| xss-attribute-injection | Aspas na caixa de busca | xss | easy | injeção de atributo | flag |
| xss-csp-nonce-bypass | Console de nonce | xss | hard | bypass de CSP nonce | flag |
| xss-csp-jsonp | Callback JSONP | xss | hard | CSP + JSONP | flag |
| xss-dom-clobber | Mesa de clobbering | xss | hard | DOM clobbering | flag |
| xss-blind-support | Fila da mesa noturna | xss | hard | XSS cego + bot | objetivo + flag |
| command-ping | Sonda com shell | server | easy | command injection | flag |
| lfi-document-reader | Fora do document root | server | easy | LFI | flag |
| ssrf-image-fetcher | O proxy de preview | server | easy | SSRF | flag |
| server-blind-cmdi | Resolver silencioso | server | medium | blind command injection | flag |
| server-nosql-auth | O operador na query | server | medium | NoSQL injection | flag |
| server-ssrf-webhook | O loopback do webhook | server | medium | SSRF interno | flag |
| server-xxe-reader | A entidade no pedido | server | medium | XXE | flag |
| ssti-card | Hello, {{ Operator }} | server | medium | SSTI | flag |
| server-ssti-jinja-sandbox | Em sandbox, disseram | server | hard | escape de sandbox Jinja | flag |
| server-deserialization-pickle | Assinado, não confiável | server | hard | pickle RCE | flag |
| api-excessive-data | O objeto inteiro | api | beginner | excessive data exposure | flag |
| api-pagination-leak | A página de reconciliação | api | easy | paginação | flag |
| api-version-downgrade | A porta obsoleta | api | easy | version downgrade | flag |
| api-graphql-field-auth | Vazamento de campo no GraphQL | api | medium | GraphQL field auth | flag |
| api-batch-endpoint-auth | Uma verificação, muitas operações | api | medium | batch endpoint | flag |
| logic-signup-bonus-loop | Loop do bônus de boas-vindas | logic | easy | lógica | flag |
| logic-coupon-stack | Aplique de novo | logic | easy | cupom empilhado | flag |
| logic-invite-reuse | O convite de administrador | logic | easy | convite reutilizado | flag |
| logic-negative-cart | Valor negativo | logic | easy | quantidade negativa | flag |
| logic-refund-abuse | Loop de reembolso | logic | medium | reembolso | flag |
| logic-workflow-skip | Confirme sem pagar | logic | medium | workflow | flag |
| logic-approval-self | Assine o próprio cheque | logic | medium | autoaprovação | flag |
| logic-race-withdraw | Dois relógios, um saldo | logic | medium | race condition | flag |
| logic-cart-quantity-rounding | Arredondado a nada | logic | medium | arredondamento | flag |
| logic-coupon-race | Estouro do contador de cupons | logic | hard | race | flag |
| upload-content-type-confusion | Bucket de avatares | upload | medium | content-type | flag |
| upload-svg-avatar | Arte com instruções | upload | medium | SVG com script | flag |
| upload-filename-xss | Dê um nome ao seu próprio payload | upload | medium | nome de arquivo XSS | flag |
| upload-polyglot-image | Galeria de fotos | upload | hard | polyglot | flag |
| upload-zip-slip | Theme Forge | upload | hard | zip slip | flag |
| upload-archive-traversal | Importação de bundle | upload | hard | archive traversal | flag |
| client-clickjacking-frame | Transferência enquadrada | client | easy | clickjacking | flag |
| client-cors-reflect | Qualquer origem serve | client | medium | CORS | flag |
| client-postmessage | Confiança em mensagens | client | medium | postMessage | flag |
| client-prototype-pollution | Estúdio de preferências | client | medium | prototype pollution | flag |
| client-websocket-csrf | O socket confia no cookie | client | medium | WebSocket CSRF | flag |
| adv-cache-deception | O cache do privado | advanced | hard | cache deception | flag |
| adv-cache-key-normalization | O cache nunca leu a query | advanced | medium | cache key | flag |
| adv-cache-poison-header | Um visitante envenena a página | advanced | hard | cache poisoning | flag |
| adv-csrf-token-reuse | Um token que qualquer um pode usar | advanced | medium | CSRF token reuse | flag |
| adv-http-host-header-reset | A região que nunca existiu | advanced | hard | host header | flag |
| chain-jwt-to-sqli | Assinado para dentro do banco | chain | hard | JWT → SQLi | flag |
| chain-idor-to-admin | Do objeto ao operador | chain | hard | IDOR → admin | flag |
| chain-xss-to-csrf-admin | O reflexo do moderador | chain | hard | XSS → CSRF + bot | objetivo + flag |
| chain-ssti-to-flask-config | Template de confiança | chain | hard | SSTI → config | flag |
| chain-open-redirect-to-token-theft | O registro de redirects | chain | hard | open redirect | flag |
| chain-lfi-to-rce | Leitor, log, compilador | chain | insane | LFI → log → compilador | flag |
| chain-sqli-to-admin | Uma aspa basta | chain | insane | SQLi → admin | flag |
| chain-ssrf-internal | A corrente da lâmpada | chain | insane | SSRF interno | flag |
| chain-upload-to-rce | Três portas | chain | insane | upload → RCE | flag |
| (8 máquinas) | ver 3.3 | chain/auth | — | Flask multietapa | flags usuário/API/root |

**Observação de integridade:** 9 manifestos não declaram `kind`; o seed trata o
campo ausente como `challenge`, o que é correto, mas deixa a intenção implícita
(`auth-jwt-alg-confusion`, `client-cors-reflect`, `logic-refund-abuse`,
`logic-workflow-skip`, `server-ssrf-webhook`, `upload-filename-xss`,
`upload-zip-slip`, `xss-attribute-injection`, `xss-blind-support`).

## 4. Inventário de funcionalidades existentes

| Área | O que existia | Persistência |
| --- | --- | --- |
| Painel `/` | saudação, "continuar" com a primeira trilha, 4 alvos recomendados por dificuldade, estatísticas, atividade, conquistas recentes, trilhas | `progress`, `activity` |
| Catálogo `/challenges` | busca por texto, filtro por categoria/dificuldade/estado/tag, contagens | — |
| Máquinas `/machines` | cartões com flags, plataforma, estado | — |
| Detalhe `/challenges/<slug>`, `/machines/<slug>` | briefing, objetivo, regras, dicas, walkthrough bloqueado, flags, notas, controle do lab | `progress`, `flag_submissions`, `hint_unlocks`, `objective_states`, `lab_sessions` |
| Sala `/lab/<slug>` | mesma tela em layout "tela cheia" | idem |
| Ambientes `/environments` | labs ativos, portas, reset/stop, histórico | `lab_sessions` |
| Trilhas curadas `/paths` | 10 sequências de alvos, progresso, pré-requisitos | `paths`, `path_challenges` |
| Programas `/learning-paths` | 18 currículos, 788 atividades, avaliações com nota, anotações, capstone, certificado privado, recomendações | `lp_*` |
| Academy | 17 artigos por técnica, filtros, referências | arquivos Markdown |
| Biblioteca `/kb` | 1.303 documentos / 1.716 payloads (após importação), FTS5, favoritos | `kb_*` |
| Perfil `/profile` | XP, nível, desafios/máquinas, precisão, gráfico de 14 dias, proficiência por categoria, conquistas, histórico, envios, dicas | `progress`, `activity` |
| Configurações `/settings` | nome de exibição, rotação de sessão, exportação JSON, reset de progresso | `user_settings` |
| Busca `Ctrl K` | desafios, máquinas e artigos | — |
| Gamificação | XP com penalidade de dica (+25% sem dicas), 15 conquistas, 8 níveis com títulos | `progress.xp_awarded`, `user_achievements` |

## 5. Problemas identificados

### 5.1 Bloqueantes (corrigidos nesta entrega)

1. **Labs não iniciavam fora de `/usr`.** Quando o Flask estava em
   `~/.local/lib/python3.13/site-packages` (instalação com `pip --user`) ou em um
   virtualenv, **todo** start de lab falhava com
   `ModuleNotFoundError: No module named 'flask'`. O `bwrap` montava apenas
   `/usr`, `/bin`, `/lib`, `/lib64`, `/etc` e rodava com `HOME=/tmp`, então o
   módulo `site` procurava pacotes em `/tmp/.local`. Efeito: 5 dos 9 módulos de
   teste falhavam (`test_platform`, `test_platform_phase3`, `test_traffic`,
   `test_lan_mode`) e nenhum alvo abria em instalações desse tipo.
2. **`--setenv` depois das flags de filesystem no `bwrap`.** O `PYTHONPATH`
   era definido com `--setenv` *após* `--bind/--tmpfs`, quando o filesystem já
   estava selado; o lab não enxergava `labkit`.

### 5.2 Arquitetura e manutenção

3. **Sem framework de migração.** `create_all` + `_migrate_columns` manual;
   cada coluna nova exige edição em dois lugares.
4. **Nenhum lint/type-check**, sem `ruff`/`mypy`, sem CI. O único gate é a suíte
   pytest.
5. **Rota de login morta** (`/login`, `/setup`) mantida só para compatibilidade,
   sem documentação no código de navegação.
6. **Duplicação de telas**: `/challenges/<slug>` e `/lab/<slug>` renderizam o
   mesmo template; `/environments` e `/ambientes` divergem.
7. Conteúdo de currículo **sem nível**: um operador experiente precisa passar por
   introduções de fundamentos para chegar à prática avançada.

### 5.3 Experiência do usuário

8. **Dashboard não responde à primeira pergunta do operador.** "Continuar
   trilha" apontava para a *primeira* trilha curada (Fundamentos), não para o
   último alvo aberto; as recomendações ignoravam o que a pessoa já fez e o
   nível dela; "Trilha de aprendizado" aparecia duas vezes na navegação.
9. **"Em andamento" falso**: abrir qualquer página de detalhe cria um
   `Progress(in_progress)`. O painel então dizia "você tem X em andamento" sem o
   operador ter feito nada — progresso inventado na borda.
10. **Navegação longa e sem hierarquia de produto**: 19 itens fixos, dois itens
    para trilhas, "Histórico" e "Estatísticas" como entradas de menu que apenas
    navegam para âncoras do perfil.
11. **Sala do laboratório é uma parede de painéis**: briefing, dicas,
    walkthrough, flags, notas e dados aparecem ao mesmo tempo; não há "entenda
    antes de atacar" e o debrief (causa raiz/mitigação) só existia depois de
    desbloquear as 3 dicas.
12. **Hints sem progressão guiada**: os títulos existiam, mas não havia um bloco
    educacional separando conceito, estratégia e prática.
13. **Status "Reset" na sala nunca habilitado** (`js-lab-reset` sem lógica
    própria de estado) e o contador de porta da sala divergia do painel lateral
    (`id` duplicado `lab-port`).
14. **Sem estados vazios úteis** em categorias sem conteúdo, sem orientação no
    primeiro acesso.

### 5.4 Acessibilidade e responsividade

15. O `lab-mode` não tinha *skip link* nem navegação lateral em telas médias.
16. Vários indicadores de estado dependiam **apenas de cor** (ex.: pips de flag,
    estado do lab).
17. Texto de 10–11 px em metadados do catálogo; contraste de `--text-dim` sobre
    `--surface-1` abaixo de 4.5:1 em alguns pontos.
18. Tabelas de histórico sem *scroll* acessível em mobile.
19. Barra de progresso sem `role="progressbar"` em parte das telas novas (a
    macro existente já tinha, mas cartões antigos usavam `div.bar` cru).

### 5.5 Gamificação e perfil

20. Conquistas só reavaliadas ao concluir alvo; sem página dedicada, sem
    progressão visível.
21. Skill matrix inexistente (havia "proficiência por categoria", que mistura
    web/api/chain em eixos inconsistentes com a formação do operador).
22. Nível puramente numérico; nenhum onboarding, nenhuma personalização.

### 5.6 Segurança

23. `SECURITY.md` e `ARCHITECTURE.md` descrevem corretamente as limitações, mas
    o modelo de confiança do *operador único* significa que qualquer processo
    local pode usar o CSRF token da sessão se obtiver o cookie — aceitável para
    uso local, documentado.
24. Labs compartilham a rede do host por padrão (egress existe), como o
    `ARCHITECTURE.md` admite; não há `seccomp` nem limite de memória por cgroup.
25. O bot de navegador é serializado por lock global — um XSS lento atrasa outro.
26. **Nenhum teste de acessibilidade automatizado** além de checagens simples de
    `lang`, `title` e breakpoints.

### 5.7 Qualidade e cobertura

27. 199 testes, mas nenhum cobre onboarding, nível de experiência, dashboard
    baseado em histórico real, skill matrix, página de conquistas, filtro por
    nível de currículo ou debrief.
28. `run_tests.py` roda cada módulo em processo separado por causa de
    `REDVAULT_DATA` importado cedo — funciona, mas é frágil.

## 6. Fragilidades de UX/UI (resumo)

- Hierarquia visual boa no detalhe, fraca no painel (6 blocos concorrendo).
- Vocabulário misto: "Learning Paths", "Trilhas curadas", "Trilhas de
  aprendizado" significando coisas diferentes.
- Falta de "onde estou / o que faço agora" em telas intermediárias.
- CTA primário do painel não era o de retomar.
- Cartões de desafio no painel tinham altura irregular e três colunas vazias.

## 7. Limitações técnicas

- SQLite, um processo; sem escala horizontal.
- Sem TLS; loopback.
- `bwrap` é sandbox de processo, não VM.
- Sem migração versionada.
- Sem busca semântica (FTS5 sobre texto).
- 9 manifestos sem `kind` explícito.

## 8. Considerações de segurança (mantidas e reforçadas)

- Flags **continuam** derivadas por HMAC em runtime e validadas só no servidor.
- A nova camada 2.0 **não** expõe flags, walkthrough ou causas raiz em HTML
  antes do desbloqueio; o debrief só aparece com `status == completed` ou
  `solution_unlocked` (mesma regra do walkthrough).
- XP e conquistas continuam calculados no servidor a partir de `Progress` e
  `UserAchievement`; nenhuma rota nova aceita XP do cliente.
- Novas mutações (`POST /bem-vindo`) exigem CSRF.
- Filtro por habilidade só filtra slugs de manifestos reais no servidor.

## 9. Melhorias recomendadas (prioridade)

| # | Prioridade | Item |
| --- | --- | --- |
| 1 | crítica | Corrigir o start dos labs fora de `/usr` (bwrap/site) |
| 2 | alta | Painel orientado a "continuar de onde parei" e a dados reais |
| 3 | alta | Sala do laboratório em 7 etapas com bloco "Entenda" e debrief |
| 4 | alta | Navegação por produto (Painel, Desafios, Trilhas, Aprendizagem, Ambientes, Conquistas, Perfil, Biblioteca) |
| 5 | alta | Onboarding por nível de experiência (4 níveis) sem bloquear conteúdo |
| 5b | média | `/paths/<slug>` renderizava `<built-in method title of str object>`: a rota passava `path` (a trilha) e o template de detalhe usava `path` como prefixo de URL, apagando o objeto |
| 6 | média | Skill matrix derivada de laboratórios concluídos |
| 7 | média | Página de conquistas e escada de níveis |
| 8 | média | Filtro e marcação de nível dentro dos programas |
| 9 | média | Identidade visual refinada (grafite, carvão, vermelho, azul, verde, laranja) |
| 10 | média | Acessibilidade: foco, contraste, `aria`, tabelas responsivas |
| 11 | baixa | Alias de URLs antigas e documentação de migração |
| 12 | baixa | Testes completos das novas funcionalidades |

## 10. Roadmap executado

1. Correção do sandbox (start de labs).
2. Design system: tokens de grafite, componentes de catálogo/lab/perfil.
3. Navegação reorganizada + busca no menu.
4. Painel: saudação, continuar, estatísticas reais, recomendações por nível,
   atividade, debrief recente, exploração.
5. Sala do laboratório em 7 etapas.
6. Trilhas e programas separados e organizados por nível.
7. Onboarding e nível de experiência persistido.
8. Gamificação visível (conquistas, escada de níveis).
9. Perfil com matriz de habilidades.
10. Responsividade e acessibilidade.
11. Testes e documentação.
12. Commits lógicos e push da branch `feat/redvault-2.0-overhaul`.

O detalhamento de cada entrega, os arquivos alterados e os resultados de teste
estão no changelog e no relatório final.