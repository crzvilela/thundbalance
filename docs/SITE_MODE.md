# Modo sitio (só landing / site completo)

Durante cerca de 3 meses o site mostra **apenas a landing pública**. Nada é apagado: clientes, entrenadores, sessões, packs e e-mails continuam na base de dados. Voltar ao site completo é só mudar o interruptor (sem migrações).

## O interruptor

| Valor | O que o visitante recebe |
|---|---|
| `landing` | Só as páginas públicas (início, serviços, preços, entrenadores/sobre, opiniões, mapa, contacto, rodapé e textos legais). |
| `full` | Tudo, como antes. |

Quem decide (por ordem):

1. Variável de ambiente **`SITE_MODE`** no Render (`landing` ou `full`). É o interruptor de emergência: ganha sobre o painel e o painel avisa que não pode mudar.
2. O valor guardado no painel: **Estado do sistema → Modo del sitio** (pede confirmação; fica registado em `admin_audit_log`, ação `site_mode`, com `antes->depois`, sem dados pessoais).
3. Se nada estiver definido, o modo é **`landing`**.

> Atenção: ao fazer deploy sem `SITE_MODE` e sem valor guardado, o site passa a `landing` imediatamente. Confirme antes que a entrada do administrador funciona (`docs/ADMIN_ACCESS.md`).

`GET /site-mode` é público, com cache curta (10 s), e responde só `{"mode": "landing"|"full"}`.

## Backend em modo `landing`

A decisão é tomada num único sítio (`backend/site_mode.py`, função `allowed()`, aplicada pelo middleware de `main.py`). O que não estiver na lista responde **o mesmo 404 genérico** que uma rota inexistente, **com ou sem token** (incluindo `POST /users`, `/client/*`, `/trainer/*`, etc.).

Lista final do que passa:

- `/` , `/health`, `/health/ready`, `/site-mode`, `/route-check`, `/admin-entry/login`, `/challenge`, `/client-errors/report`
- `POST /contact-messages` (formulário de contacto, com consentimento e anti-robô)
- `/landing-page/*` (conteúdo publicado e editor), `/pricing`, `/features`, `/trainers`, `/legal`, `/training-videos` e `/training-videos/*`, `/uploads/*`
- `/me/roles`
- `/admin/*` (o painel; o seu próprio escudo responde 404 a quem não é administrador)
- Ligações com token já enviadas por e-mail: `/trial-sessions/confirmation/*` e `/reschedule-response/*`
- Só com o token do administrador: `/available-trainers`, `/pack-availability`, `/schedule*`, `/trainer/*` (o painel usa estas rotas públicas do modo completo)

### Tarefas em segundo plano

Em `landing` ficam em pausa: reconciliação com Google Calendar (`calendar_reconcile`) e retenção de dados (`data_retention`). Continuam a funcionar o keep-alive e a monitorização. Ao voltar a `full` retomam sozinhas (cada tarefa é idempotente).

## Frontend em modo `landing`

- Barra de navegação, menu móvel, rodapé, páginas legais e 404 sem Login, Registo, «Mi área» nem ligações às áreas de cliente/entrenador. Sem navegação inferior do cliente.
- `/login`, `/register`, `/admin`, `/wp-admin`, `/dashboard`, `/my-sessions`, `/messages`, `/profile`, `/training-tips`, `/trial-session`, `/training-request`, `/trainer` mostram o 404 público (`noindex`). O endereço secreto do painel continua a funcionar (docs/ADMIN_ACCESS.md).
- O visitante **não descarrega o código do Firebase**. Ele só arranca para quem já entrou antes neste navegador (pista `tb_auth_hint`), no endereço secreto do painel e quando o site volta a `full`.
- O navegador guarda o último modo (`tb_site_mode`, localStorage) para a primeira pintura; sem informação assume `landing`.
- Sem o modo iniciado (editor, testes) tudo funciona como em `full`.

### Botão «Start now»

Em `landing` o botão do hero e **todos** os botões dos planos de preços passam a ser «Start now» / «Empieza ahora» / «Comença ara» e abrem a página de agendamento do Google Calendar numa nova aba (`target="_blank"`, `rel="noopener noreferrer"`).

- Editável no editor da landing: selecione o botão do hero → **Enlace de reserva** (`content.booking.url`) e **Texto del botón de reserva** por idioma (`content.booking.label`).
- Só `https://`, até 300 caracteres, sem espaços (validado no editor e no servidor, `landing_pricing.validate_booking`). **Vazio = nenhum botão.**
- Valor inicial: a página de agendamento do Google Calendar de ThundBalance (`src/content/defaultContent.js` e `backend/landing_page_default.py`).
- Em `full` os botões voltam ao comportamento anterior.

## SEO

`public/sitemap.xml` só lista a landing e os textos legais. `public/robots.txt` não menciona o painel. O 404 e o ecrã de entrada do painel levam `noindex`.

## Voltar ao site completo

Painel → Estado do sistema → Modo del sitio → «Pasar al sitio completo», ou `SITE_MODE=full` no Render. Efeito em até ~10 s no servidor e na próxima visita (ou imediato, se o navegador consultar `/site-mode`) no navegador. Não há migrações.

## Testes

- Backend: `backend/test_site_mode.py` (padrão `landing`, variável ganha ao painel, lista de rotas bloqueadas com 404 idêntico com/sem token, rotas permitidas, ligações com token, `full` restaura, auditoria, tarefas em pausa/retoma, validação do enlace de reserva).
- Frontend: `src/siteMode.spec.jsx` (sem Login/Registo/links de cliente, 404 público das rotas, «Start now» com URL/rel/target, enlace vazio ou não-https sem botão, Firebase não carregado, volta a `full`, axe sem violações graves).
- Os restantes testes de backend correm com `SITE_MODE=full` (ver `.github/workflows/ci.yml` e `docs/TESTING_AND_CI.md`).

## Variáveis no Render

| Variável | Para quê |
|---|---|
| `SITE_MODE` | Opcional. `landing` ou `full` (emergência; ganha ao painel). |
| `ADMIN_EMAIL` | Obrigatória: administrador principal. |
| `ADMIN_EMAILS` | Administradores adicionais (lista separada por vírgulas). |
| `ADMIN_ENTRY_PATH`, `ADMIN_BOOTSTRAP_PASSWORD` | Endereço secreto e palavra-passe inicial do painel. |
| Credenciais de administração do Firebase | Necessárias para a entrada com palavra-passe. |

## Limpieza de cuentas de prueba (apagar as contas de teste)

Painel → Estado do sistema → **Limpiar cuentas de prueba** (só administrador, ES/EN). Apaga as contas de clientes que eram só de teste, uma a uma, com o **mesmo apagamento completo** de «Eliminar cliente» (eventos do Google Calendar das sessões e trials dessa conta, base de dados, fotos, conta do Firebase e perfil). Não envia nenhum e-mail (os eventos do Calendar saem em silêncio).

1. **Passo 1, cópia:** «Descargar la copia» gera um zip com a exportação (página legível + JSON técnico, uma pasta `cliente-N` por conta) de todas as contas apagáveis. Marque «He descargado la copia» e continue (o servidor só aceita a confirmação depois de ter gerado a cópia; vale 24 h; gerar outra cópia obriga a confirmar de novo).
2. **Passo 2, simulação:** lista as contas (nome e e-mail abreviados, nº de packs, sessões e eventos do Calendar, intervalo de datas), o que fica e uma caixa por conta para **desmarcar** as que quiser manter.
3. **Passo 3, execução:** escreva **BORRAR**. O servidor apaga em segundo plano; o ecrã mostra o progresso e o relatório final (apagadas, falhadas e em que passo parou cada falha). Se falhar a meio (Firebase, Calendar), o estado fica consistente (o perfil é a última coisa que sai) e «Reintentar las fallidas» continua o mesmo trabalho; correr outra vez não faz nada nem dá erro.

Segurança: a conta do administrador (qualquer endereço de `ADMIN_EMAIL`/`ADMIN_EMAILS` e o uid Firebase do administrador principal) nunca é apagável: fica fora da lista e é recusada de novo antes de cada apagamento, mesmo numa chamada direta à API. Se `ADMIN_EMAIL` não estiver definido ou o uid não se resolver, a ferramenta recusa listar, copiar e executar (409). A execução sem cópia confirmada ou sem a palavra exata `BORRAR` é recusada. Em `admin_audit_log` fica só a ação (`account_cleanup_backup`, `_start`, `_end`), contagens e o uid abreviado (6 caracteres); o apagamento de cada conta regista, como sempre, apenas o número do cliente.

**O que fica:** o administrador, treinadores, o catálogo de packs, horários, configurações, o conteúdo da landing, o `admin_audit_log` e as mensagens de contacto cujo e-mail não é o de uma conta apagada. **Atenção:** como no apagamento normal, os packs **vendidos** às contas apagadas ficam **anonimizados** (sem nome, e-mail nem ligação à conta) por serem contabilidade; as mensagens de contacto, os pedidos de sessão de prova e os registos de e-mail com o e-mail da conta apagada **são apagados**.

Código: `backend/account_cleanup.py` (testes: `backend/test_account_cleanup.py`), ecrã `src/admin/AccountCleanup.jsx` (testes: `src/admin/accountCleanup.spec.jsx`). Tabelas (criadas de forma idempotente): `account_cleanup_state`, `account_cleanup_runs`, `account_cleanup_items` (só números e estados).
