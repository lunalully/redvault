# REDVAULT 2.0 — Registro de mudanças

Branch: `feat/redvault-2.0-overhaul`
Base: `main` @ `97442d4`
Idioma: interface integralmente em português do Brasil (nomes técnicos
consagrados — JWT, SSRF, IDOR, REST — permanecem em inglês).

Este documento registra **o que mudou** e **por quê**. A auditoria do estado
anterior está em [`REDVAULT_2.0_AUDIT.md`](REDVAULT_2.0_AUDIT.md).

---

## 1. Correções bloqueantes

### 1.1 Labs não iniciavam quando o Flask estava fora de `/usr`

- **Sintoma:** `POST /api/challenges/<slug>/start` respondia 503 com
  `ModuleNotFoundError: No module named 'flask'`. Reproduzido com o Flask em
  `~/.local/lib/python3.13/site-packages` (pip `--user`) e em virtualenv.
- **Causa:** o `bwrap` montava apenas `/usr`, `/bin`, `/lib`, `/lib64`, `/etc`, e
  o lab rodava com `HOME=/tmp`. O módulo `site` do Python procurava os pacotes
  do usuário em `/tmp/.local`, e o `site-packages` real não existia no sandbox.
- **Correção** (`app/lab_manager.py`):
  - `_sandbox_paths()` descobre os diretórios que **realmente** contêm `flask`
    (prefixo do virtualenv e `site.getusersitepackages()`) e os monta
    somente-leitura;
  - `PYTHONUSERBASE` aponta para o home real para o `site` achar o diretório
    montado;
  - `--setenv PYTHONPATH=/shared` passou para **antes** das flags de filesystem
    (`--ro-bind`), ordem exigida pelo `bwrap`;
  - resolve symlinks realpath (`.venv/bin/python3 → /usr/bin/python3`).
- **Efeito:** as suítes `test_platform`, `test_platform_phase3`, `test_traffic` e
  `test_lan_mode` voltam a passar; qualquer alvo abre em instalações com Flask de
  usuário ou virtualenv.

## 2. Arquitetura de navegação

Nova hierarquia (baseada em produto, não em estrutura de banco):

| Seção | Rota | Conteúdo |
| --- | --- | --- |
| Painel | `/` | início, continuar, estatísticas, recomendações, debrief recente |
| Desafios | `/desafios` | catálogo de 89 alvos com busca e filtros |
| Trilhas | `/trilhas` | 10 trilhas de laboratório + 18 programas, por nível |
| Aprendizagem | `/aprendizagem` | os 4 níveis e seus currículos |
| Ambientes | `/ambientes` | labs ativos, reset/stop, histórico |
| Conquistas | `/conquistas` | conquistas, XP, escada de níveis |
| Perfil | `/perfil` | identidade, matriz de habilidades, recomendações, atividade |
| Biblioteca | `/biblioteca` → `/kb` | biblioteca técnica |
| Academy | `/academy` | artigos por técnica |
| Configurações | `/settings` | identidade, nível, sessão, exportação, reset |
| Comece aqui | `/bem-vindo` | onboarding por nível |

- Barra lateral reorganizada em 4 grupos (Explorar, Progresso, Biblioteca) com
  item **Buscar** que abre o command palette (`Ctrl K`).
- Compatibilidade: `/challenges`, `/machines`, `/paths`, `/environments`,
  `/profile` redirecionam com **308** (preserva query e método). Detalhes
  (`/challenges/<slug>`, `/machines/<slug>`, `/lab/<slug>`), `/profile/export`
  e a API continuam nos caminhos originais.
- Breadcrumbs na sala do laboratório (`Desafios / Categoria / Alvo`).
- Busca `Ctrl K` agora inclui **trilhas e programas** além de desafios, máquinas
  e artigos, e todos os resultados abrem direto no laboratório.

## 3. Identidade visual

- Tokens refinados em `app/static/css/v2.css`: grafite profundo (`#0d0e11`),
  carvão, vermelho como acento principal, azul para informação, verde para
  verificação, laranja para alerta/dificuldade.
- Fundo com brilho vermelho discreto e malha mais espaçada (34px) — sem neon.
- Tipografia preservada (Inter, Space Grotesk, JetBrains Mono, locais).
- Componentes novos: cartão de laboratório com codinome + subtítulo, cartão de
  trilha, cartão de programa, cartões de nível, matriz de habilidades, debrief,
  escada de níveis, sala do laboratório em etapas.
- Estados de foco visíveis em todos os controles novos; nada depende apenas de
  hover; nenhum texto informativo abaixo de 12px.

## 4. Painel (dashboard)

- **Saudação** com nível, callsign e o próximo passo real (`Continue learning`).
- **Continuar de onde parou:** usa `Progress` com atividade real (dicas, tempo,
  envios ou notas) — abrir uma página não conta mais como "em andamento".
- **Estatísticas reais:** XP, desafios, máquinas, conquistas, programas,
  conclusão do catálogo, sequência de dias.
- **Início do zero:** operador novo recebe o "Passo zero" com 3 movimentos
  concretos (reconhecer → entender HTTP → validar acesso) e CTA para o onboarding.
- **Recomendados:** derivados do nível de experiência e do histórico; em
  instalação nova seguem a ordem do *primer* (reconhecimento antes de exploit).
- **Debrief do último alvo concluído** em forma compacta.
- **Programas** em andamento e trilhas do nível.
- **Atividade recente** e **matriz de habilidades** resumida.
- **Exploração:** atalhos para iniciantes, difíceis, trilhas, biblioteca,
  Academy e ambientes.

## 5. Catálogo de desafios (`/desafios`)

- Busca por título, codinome, resumo, tags e tecnologia.
- Filtros: disciplina, dificuldade, **nível de experiência**, estado, tag.
- Chips de disciplina com ícone e contagem; chips de tags frequentes.
- Filtro por **eixo de habilidade** (`?slugs=`), usado pela matriz do perfil.
- Cartões mostram codinome, subtítulo técnico, categoria, dificuldade,
  recompensa, estimativa, progresso de flags e estado.
- Estados vazios com orientação.

## 6. Sala do laboratório

Reestruturada em sete etapas acessíveis por barra fixa:

1. **Briefing** — contexto, objetivo e regras em blocos destacados, além da
   lista de objetivos verificáveis (com marcação "requer exploit registrado").
2. **Entenda antes de atacar** — conceito, estratégia de investigação e
   pré-requisitos, com link para a documentação da técnica.
3. **Explore** — URL, iniciar/parar/reset, porta, hora de início e política de
   desligamento; botões dos dois painéis agora executam a mesma ação.
4. **Execute** — anotações do operador, persistidas.
5. **Hints progressivos** — pergunta de investigação primeiro, custo em XP.
6. **Valide** — flags com estado de objetivo e resultado em tempo real.
7. **Debrief** — liberado ao concluir o alvo (ou com walkthrough), nunca antes.

O debrief (`app/reviews.py` + `partials/debrief.html`) apresenta: o que
aconteceu, por que a falha existe, como identificar, impacto, como corrigir e
referências — sempre a partir do manifesto, sem inventar texto.

## 7. Trilhas e programas

- `/trilhas` separa **trilhas de laboratório** (sequências de alvos) de
  **programas** (currículos), com filtros por nível.
- `/aprendizagem` apresenta os quatro níveis, o currículo recomendado e a
  prática imediata para cada nível.
- Programas ganharam **nível por atividade** (`lp_activities.level`) e marcação
  de atividades avançadas como **opcionais** (`required=False`), para que um
  operador experiente possa ir direto à prática. Filtro `?nivel=` na página do
  programa oculta apenas a introdução; o universo completo segue acessível.
- Renomeações de UI: "Learning Paths" → "Programas", "Trilhas curadas" →
  "Trilhas de laboratório"; a área de aprendizagem é único destino.

## 8. Onboarding e níveis de experiência

- Quatro níveis: **New Recruit** (fundação), **Field Operator** (intermediário),
  **Specialist** (avançado) e **Elite Operator** (especialista).
- Escolha em `/bem-vindo` (também acessível depois em Configurações), persistida
  em `user_settings.experience_level` + `onboarded_at`.
- O nível **orienta** recomendações; não bloqueia conteúdo.
- Peso de dificuldade → nível usado no catálogo (mecânica `difficulty → nível`).

## 9. Gamificação e perfil

- Página `/conquistas`: conquistadas, em aberto, ocultas, bônus de XP e a escada
  dos 8 níveis (XP, título, callsign).
- Perfil `/perfil`: identidade, XP, estatísticas, matriz de habilidades
  (14 eixos), recomendações, programas, conquistas, atividade e envios.
- **Matriz de habilidades** (`app/skills.py`): progresso calculado **apenas** de
  laboratórios concluídos, ponderado por dificuldade; cada eixo tem um nível
  (sem prática, iniciando, fundamentos, operacional, avançado, dominado). Eixos
  sem alvo dedicado são marcados como "treinado em máquinas"; nenhum número é
  estimado.
- Callsigns por nível (cosmético): IDENT, PROBE, TRACE, BREACH, CHAIN, GHOST,
  VECTOR, VAULT.

## 10. Nomenclatura dos laboratórios

- Cada alvo ganhou um **codinome** memorável e mantém o **subtítulo técnico**.
  A regra foi aplicada a todos os 97 manifestos (`subtitle` = título
  descritivo anterior; `codename` preenchido onde faltava).
- **Nenhum slug mudou**; progresso, flags, dicas, walkthroughs, trilhas e
  programa apontam para o mesmo identificador. `challenges.title` continua
  guardando o subtítulo técnico, então registros históricos exibem o mesmo nome.
- Exemplos: `SCOUT SEARCH — Refletido na query`, `PRISM ARCHIVE — A exportação
  esquecida`, `QUERY BREACH` (SQL) segue a convenção sugerida; nomes existentes
  foram preservados quando já eram memoráveis.

## 11. Banco de dados e migração

- Novas colunas (migração aditiva em `app/database.py`, idempotente):
  - `challenges.subtitle VARCHAR(160) DEFAULT ''`
  - `lp_activities.level VARCHAR(40) DEFAULT ''`
- Nenhum registro é apagado; a renomeação de exibição não toca em `progress`,
  `flag_submissions`, `activity` ou `user_achievements`.
- Procedimento: parar a plataforma, atualizar o código, iniciar de novo — as
  colunas são criadas no boot e o seed preenche `subtitle` e `level`.
- `user_settings` ganhou as chaves `experience_level` e `onboarded_at`
  (sem alteração de schema: tabela chave/valor já existente).

## 12. Segurança

- Debrief só renderiza com `status == completed` ou `solution_unlocked` (mesma
  regra do walkthrough); não há nova rota que revele flags.
- `POST /bem-vindo` exige CSRF.
- Filtro por habilidade é resolvido no servidor a partir dos manifestos.
- Nenhum valor de flag é escrito no HTML das telas novas (teste automatizado).

## 13. Acessibilidade e responsividade

- Skip link na sala do laboratório; foco visível em novos controles.
- Estados de flag com texto (não só cor); `aria-current` na navegação;
  `role="progressbar"` nas barras novas; `aria-label` em ícones-botão.
- Layouts responsivos em 1180, 960, 720 e 420 px; a sala do laboratório empilha
  o painel lateral e transforma a barra de etapas em navegação horizontal.
- Tabelas de histórico com scroll horizontal acessível.

## 13.1 Correções encontradas durante a validação

- **Alias pt-BR da biblioteca** (`/biblioteca`, `/biblioteca/payloads`,
  `/biblioteca/fontes`) — a navegação apontava para essas rotas e recebia 404
  quando a base de conhecimento estava instalada.
- **Referência de currículo quebrada:** `active-directory-pentesting` aponteava
  para o documento `…-ad-certificates-2`, que não existe na HackTricks; com a
  base importada o seed abortava a carga das 18 trilhas. Corrigido para
  `…-ad-certificates-account-persistence` (também no gerador
  `scripts/build_path_ad.py`). Validação: 1.282 documentos, 0 referências
  quebradas.
- **"Em andamento" honesto:** dicas vivem em `HintUnlock`, não no `Progress`;
  um alvo em que só se abriu uma dica agora conta como atividade real.
- **Testes ajustados ao novo layout** (rótulos e rotas), sem enfraquecer
  nenhuma verificação.
- **CI** (`.github/workflows/tests.yml`): instala dependências, roda
  `python run_tests.py` e valida o currículo com
  `scripts/check_learning_paths.py`.
- **Detalhe de trilha corrompido:** `/paths/<slug>` renderizava
  `&lt;built-in method title of str object&gt;` porque a rota passava `path` (a
  trilha) e o template reescrevia `path.title` → `path_item.title` e `path.` →
  `lab_path.` sobre a *string* do nome do arquivo. O detalhe passou a receber
  `lab_path` e o índice de `/paths` voltou a existir (lista das trilhas de
  laboratório, com o codinome de cada alvo no percurso).

## 14. Arquivos criados

| Arquivo | Papel |
| --- | --- |
| `app/v2_web.py` | rotas 2.0 (`/desafios`, `/trilhas`, `/aprendizagem`, `/conquistas`, `/perfil`, `/ambientes`, `/bem-vindo`) |
| `app/catalog.py` | carregador de catálogo compartilhado |
| `app/journey.py` | níveis de experiência, onboarding, recomendações, ordem das trilhas |
| `app/skills.py` | eixos técnicos e matriz de habilidades |
| `app/reviews.py` | debrief técnico derivado do manifesto |
| `app/static/css/v2.css` | camada visual 2.0 |
| `app/templates/desafios.html`, `trilhas.html`, `aprendizagem.html`, `conquistas.html`, `perfil.html`, `ambientes.html`, `onboarding.html` | telas novas |
| `app/templates/partials/debrief.html` | componente de debrief |
| `tests/test_v2_platform.py` | 14 testes das funcionalidades 2.0 |
| `docs/REDVAULT_2.0_AUDIT.md`, `docs/REDVAULT_2.0_CHANGELOG.md` | auditoria e este registro |

## 15. Arquivos modificados (principais)

`app/main.py`, `app/web.py`, `app/api.py`, `app/deps.py`, `app/config.py`,
`app/content.py`, `app/models.py`, `app/database.py`, `app/lp_models.py`,
`app/lp_seed.py`, `app/lp_schema.py`, `app/lp_web.py`, `app/lab_manager.py`,
`app/services/progress.py`, `app/static/js/app.js`, `app/templates/base.html`,
`lab_base.html`, `dashboard.html`, `challenge_detail.html`, `machines.html`,
`learning_paths.html`, `learning_path_detail.html`, `settings.html`, `404.html`,
`macros.html`, `content/paths.json` (formatação), `content/learning_paths/01`,
`02`, `03` (nível por atividade), `labs/*/manifest.json` (97 codinomes e
subtítulos), testes de plataforma ajustados ao novo layout.

## 16. Arquivos removidos

Nenhum. Telas que mudaram de endereço continuam acessíveis por redirecionamento
permanente; nenhum laboratório foi removido ou renomeado no banco.