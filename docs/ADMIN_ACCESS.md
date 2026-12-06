# Acesso escondido ao painel do admin

O painel do admin já não vive num endereço fixo e conhecido. Vive num **caminho secreto** gerado pelo servidor, que só o admin autenticado conhece. É uma camada **adicional** de ocultação: a segurança real continua a ser o login e a verificação de admin no servidor (`require_admin` em todas as rotas do painel). Nada disto a substitui.

As páginas públicas (início, privacidade, termos, aviso legal, cookies, login, registo) e a área do cliente **não mudam de endereço**.

> Nesta documentação nunca há valores reais: o caminho secreto não está escrito em código, no repositório, em variáveis de ambiente, em logs, em testes nem em respostas a quem não é admin.

## Como funciona

1. **Onde vive o valor.** Tabela `site_settings (key, value, updated_at)` (`backend/admin_access.py`). A chave `admin_path` guarda 14 caracteres aleatórios (`a-z` e `0-9`, módulo `secrets`). Cria-se **uma vez** (ao arrancar o servidor ou na primeira utilização) e não muda entre arranques; só muda se o admin pedir um novo. A criação é idempotente (`INSERT … ON CONFLICT DO NOTHING`).
2. **Quem o recebe.** Só o admin autenticado: vem na resposta de `GET /me/roles` (campo `admin_path`, ausente para qualquer outra pessoa) e em `GET …/access-path` (só admin). Um cliente, um treinador ou um visitante nunca o recebem.
3. **O router.** As rotas do painel já não estão no router estático nem no pacote público. A rota "qualquer outro endereço" (`src/routes/UnknownOrAdmin.jsx`) decide:
   - o primeiro segmento é o caminho secreto **e** o servidor confirmou que a pessoa é admin → monta o painel (`src/admin/AdminApp.jsx`, um chunk à parte que só se descarrega neste momento);
   - o primeiro segmento tem o formato do caminho (14 caracteres) e **não há sessão** → pergunta ao servidor (`POST /route-check`) se é o caminho certo; se for, mostra o login nesse mesmo endereço e, depois de entrar, o admin volta para lá; se não for, é a 404 normal;
   - o endereço antigo de administração (e variantes) → 404 normal para toda a gente; um **admin autenticado** é redirecionado para o endereço novo (links e favoritos antigos);
   - qualquer outro endereço → a 404 normal do site (mesmo componente, mesmo texto, sem redirecionar, sem pistas).
4. **Links do painel.** Tudo o que no painel é um link, um redirecionamento ou uma navegação usa `adminUrl('/clientes…')` (`src/admin/adminUrl.js`), que lê o caminho que o `AdminApp` acabou de receber. Não há endereços fixos no código (há um teste que o garante: `src/admin/adminUrl.test.js`).
5. **Emails à equipa.** Os links ao painel (pedidos de sessão de teste, mensagens de contacto, mudanças de data) usam `admin_url()` (`backend/admin_access.py`), que lê o caminho da base de dados. Se a base de dados falhar, o email sai na mesma com o link do site (o admin entra pelo login).
6. **Motores de busca.** `robots.txt`, `sitemap.xml`, `vercel.json` e `index.html` não mencionam o painel. As páginas do painel levam `noindex, nofollow`.

## A API do painel não revela que existe

Para qualquer pedido às rotas do painel **sem token, com token inválido ou de uma conta que não é admin**, a resposta é **idêntica à de uma rota inexistente** (mesmo estado 404, mesmo corpo, mesmos cabeçalhos), seja qual for o método ou o corpo: nada de 401, 403, 405 ou 422 que diga "aqui há alguma coisa". Faz-se num middleware (`admin_shield_and_scan_guard` em `backend/main.py`) que reescreve o caminho para um que não existe antes do roteamento. `require_admin` continua em cada rota como defesa em profundidade.

- Os 404 legítimos do painel ("cliente não encontrado") mantêm o seu texto próprio, diferente do 404 genérico (`{"detail":{"code":"not_found",…}}`), para o frontend os distinguir.
- No frontend (`src/api/admin.js`): se um pedido do painel recebe o 404 genérico com sessão ativa, renova o token (`getIdToken(true)`) e repete **uma vez**; se falhar outra vez, termina a sessão e vai para o login. Sem ciclos.
- Os pedidos de cliente e as rotas públicas não mudaram.

## Deteção de varrimento

Mais de **30** respostas "não encontrado" (rotas inexistentes e o 404 genérico do painel) ao mesmo endereço em **5 minutos** dão **429** durante **15 minutos** (limitador partilhado em base de dados, `web_safety.SharedRateLimit`, e `get_client_ip`). Não contam os 404 legítimos de recursos do próprio utilizador autenticado nem os ficheiros em falta de `/uploads/`. Só se guardam contagens: o endereço guarda-se com hash e nunca vai para os logs.

## `POST /route-check`

Corpo `{"segment": "…"}`; resposta **sempre** 200 com `{"match": true|false}` (um segmento errado, um corpo estragado ou um endereço que excedeu o limite: o mesmo `{"match": false}`). Compara em tempo constante (`hmac.compare_digest`), lê sempre a base de dados e tem limite estrito (10 por minuto por endereço). Serve só para o favorito do admin mostrar o login antes de haver sessão.

## Como acede o David

1. Entra por **/login** como qualquer pessoa. Depois de autenticado e confirmado como admin, o site leva-o ao painel.
2. Pode guardar o endereço do painel como favorito (aparece em **Estado del sistema → Ruta de acceso al panel**, com o botão "Copiar"). Se abrir o favorito sem sessão, vê o login nesse endereço e, depois de entrar, volta à página do favorito.
3. **Se perder o favorito**: basta entrar por /login. Não há nenhum passo manual.
4. **Ou só com a palavra-passe do painel**: no endereço secreto aparece o ecrã «Acceso» (ver a secção seguinte).

## Regenerar o caminho

Em **Estado del sistema → Ruta de acceso al panel → Regenerar la ruta** (pede confirmação e avisa de que os favoritos e links antigos deixam de funcionar). O servidor gera um valor novo e invalida o anterior no momento. A ação fica no `admin_audit_log` (só a ação e o uid abreviado, **nunca o valor**) e o painel passa logo ao endereço novo.

## Onde está o código

| O quê | Onde |
|---|---|
| Valor, rota de verificação, rotação, travão ao varrimento | `backend/admin_access.py` |
| Middleware (404 idêntico + travão) | `backend/main.py` (`admin_shield_and_scan_guard`) |
| `admin_path` nos papéis | `backend/trainer_area.py` (`/me/roles`) |
| Links dos emails | `backend/emails/*` (`admin_url()`) |
| Router, painel, login com regresso | `src/routes/UnknownOrAdmin.jsx`, `src/admin/AdminApp.jsx`, `src/roles/afterLogin.js` |
| Helper de links | `src/admin/adminUrl.js` |
| Repetição do pedido | `src/api/admin.js` |
| Bloco nas definições | `src/admin/AccessPath.jsx` |
| Testes | `backend/test_admin_access.py`, `src/admin/adminUrl.test.js`, `src/routes/adminAccess.spec.jsx`, `src/api/admin.spec.jsx`, `tests/admin-chunks.mjs` |

## Verificar que ninguém descarrega o painel

`tests/admin-chunks.mjs` abre num Chromium real as páginas de um visitante e de um cliente, e falha se alguma pedir um chunk do painel. Só imprime PASS/FAIL (o caminho secreto não se imprime). Corre-se à mão com a build de auditoria (`tests/a11y/vite.config.mjs`), o servidor `tests/csp-server.mjs` e o backend de auditoria `tests/a11y/backend_server.py`; pode acrescentar-se ao CI como passo opcional.

## Limites

- O caminho esconde, não protege: quem tiver o endereço ainda precisa do login de admin.
- O limitador do varrimento conta por endereço; atrás de uma rede partilhada (um escritório, um operador móvel) um varrimento de outra pessoa pode abrandar quem partilha o endereço durante 15 minutos.
- Na documentação antiga de outros módulos (`docs/*.md`) aparecem os nomes das rotas da API do painel; isso descreve a API (que não responde a quem não é admin), não o endereço do painel no navegador.

## Entrada com a palavra-passe do painel (sem email)

É uma **segunda** porta para o painel, **ao lado** do login atual (email / Google), que não muda. No endereço secreto, sem sessão, aparece o ecrã **«Acceso»**: só um campo de palavra-passe (e um link «Entrar con correo electrónico» que abre o login de sempre, no mesmo endereço).

### Como funciona

1. **O caminho.** É o mesmo do resto deste documento (`site_settings`, 14 caracteres `a-z0-9`). Se a variável **`ADMIN_ENTRY_PATH`** estiver definida no servidor (14 caracteres `a-z0-9`), **tem prioridade**: o painel passa a viver nesse endereço e o botão «Regenerar» fica desativado (muda-se na variável). Um valor com formato errado é ignorado, com um aviso no log que não mostra o valor.
2. **O ecrã.** Um endereço desconhecido com o formato do caminho → `POST /route-check` (sempre 200, mesma forma, tempo constante, 10/min por endereço, nunca devolve o caminho) → se for o certo, «Acceso»; senão, a 404 normal. O ecrã tem `noindex`, rótulos visíveis, erro anunciado (`role="alert"`), botão mostrar/ocultar. O código do ecrã e o SDK do Firebase só se descarregam aí; o painel só depois de o servidor confirmar que é o admin. O caminho nunca está no bundle.
3. **A palavra-passe.** Guarda-se **só como hash Argon2id** (`argon2-cffi`, 19 MiB, 2 passagens) na tabela `admin_credentials` (uma linha, criada de forma idempotente). Regras: **mínimo 16 caracteres**, máximo 128, recusa palavras-passe comuns / sequências / poucos caracteres diferentes e qualquer uma que contenha o `ADMIN_EMAIL` (ou a parte antes do `@`).
4. **`POST /admin-entry/login`** `{segment, password, challenge?}`:
   - resposta **igual** para caminho errado e palavra-passe errada (401 `invalid_credentials`, mesma mensagem e tamanho); o hash é sempre verificado (mesmo sem caminho certo ou sem palavra-passe definida), comparação em tempo constante;
   - pausa fixa curta (1 s) depois de cada falha;
   - **5 falhas por endereço em 15 min** → 429 com `Retry-After`;
   - **10 falhas no total em 15 min** → a entrada fecha **para toda a gente** durante 15 min (429 + `Retry-After`; fica no registo como «Bloqueo para todos»);
   - a partir da 2.ª tentativa depois de uma falha é exigido o **desafio anti-robô** (`backend/challenge.py`, o mesmo dos formulários);
   - com sucesso: um **custom token** do Firebase para o uid do admin (procurado a partir do `ADMIN_EMAIL` com o Admin SDK, com a claim `tb_entry`); o navegador faz `signInWithCustomToken` (sessão só deste separador).
5. **No servidor.** `require_admin` (e o escudo do `/admin`, e o `is_admin` de `/me/roles`) só aceitam um login do tipo `custom` se o uid for **o do admin** e o token trouxer a claim `tb_entry`; o email tem de ser o `ADMIN_EMAIL` verificado e a revogação continua a ser verificada, como no login normal.
6. **Inatividade.** Uma sessão aberta com a palavra-passe termina ao fim de **60 minutos sem atividade** no painel (`src/admin/idleLogout.js`). O login normal não é afetado.

### `ADMIN_BOOTSTRAP_PASSWORD` (arranque e recuperação)

Opcional. Ao arrancar, se o valor for **novo**, passa a ser a palavra-passe do painel. «Novo» compara-se com um **hash Argon2id do valor** (nunca se guarda em claro). O mesmo valor noutro arranque não faz nada (idempotente), por isso a palavra-passe mudada no painel mantém-se. No log fica só o evento («the panel password was set from ADMIN_BOOTSTRAP_PASSWORD»), nunca o valor. Um valor que não cumpre as regras é recusado (aviso no log com o motivo, sem o valor).

**Recuperar o acesso:** pôr um valor **novo** em `ADMIN_BOOTSTRAP_PASSWORD` no Render e reiniciar. Depois de entrar, mudar a palavra-passe no painel (pode-se então apagar a variável ou deixá-la: com o mesmo valor não volta a mexer).

### No painel: Estado del sistema → «Acceso al panel» (ES/EN)

- Resumo: palavra-passe definida ou não, entrada bloqueada (se estiver), última entrada com palavra-passe, falhas nas últimas 24 h.
- Endereço completo com **Copiar** e **Regenerar** (com confirmação; desativado quando vem de `ADMIN_ENTRY_PATH`).
- **Mudar a palavra-passe:** atual + nova duas vezes, com indicador de força. Ao guardar, o hash é substituído e todas as sessões do admin são revogadas (`revoke_refresh_tokens`): volta-se a entrar.
- **Últimos 20 acessos** com palavra-passe (data, resultado, um hash curto do endereço com chave do servidor). Nunca palavras-passe, nunca endereços IP. Vêm do `admin_audit_log`.

### Configuração no Render

| Variável | Obrigatória | Para quê |
|---|---|---|
| `ADMIN_EMAIL` | sim | o admin (já existia) |
| Credenciais do Firebase Admin (as que já existem) | sim | sem elas não há custom token: a entrada responde 503 e o login normal continua a funcionar |
| `ADMIN_ENTRY_PATH` | não | fixa o caminho (14 caracteres `a-z0-9`); sem ela usa-se o da base de dados |
| `ADMIN_BOOTSTRAP_PASSWORD` | não | primeira palavra-passe / recuperação (mín. 16 caracteres) |

### Onde está o código

| O quê | Onde |
|---|---|
| Hash, regras, arranque, login, limites, auditoria | `backend/admin_entry.py` |
| `ADMIN_ENTRY_PATH` com prioridade | `backend/admin_access.py` |
| Custom token, revogar sessões | `backend/firebase_accounts.py` (`custom_token`, `revoke_logins`) |
| Ecrã «Acceso» | `src/pages/AdminEntry.jsx`, `src/routes/UnknownOrAdmin.jsx` |
| Definições | `src/admin/AccessPath.jsx`, `src/admin/passwordStrength.js` |
| Inatividade | `src/admin/idleLogout.js` |
| Testes (valores falsos) | `backend/test_admin_entry.py`, `src/admin/passwordStrength.test.js`, `src/routes/adminAccess.spec.jsx` |

## Mais de um administrador (`ADMIN_EMAILS`)

- `ADMIN_EMAIL` continua a ser o **administrador principal**: é o dono da entrada com palavra-passe do painel e o endereço que nunca recebe mensagens gerais da caixa de entrada.
- `ADMIN_EMAILS` (opcional) acrescenta mais administradores, **separados por vírgulas** (`primeiro@exemplo.com,segundo@exemplo.com`). Nenhum email está no código.
- Os administradores extra entram pelo **login normal** (`/login`, com o email **verificado** ou com Google) e têm os mesmos direitos no painel. O ecrã «Acceso» com palavra-passe é só do principal: a sessão que o servidor cria nesse caso só é aceite para o uid da conta do `ADMIN_EMAIL`.
- Sem `ADMIN_EMAIL` ninguém é administrador, mesmo que `ADMIN_EMAILS` exista.
- Nenhuma conta de administrador pode ser apagada pelo painel nem pelo pedido de eliminação (`protected_account`). A regra de palavra-passe «não conter o email do admin» vale para todos os endereços.
- Código: `backend/admin_emails.py`; testes: `backend/test_admin_emails.py`.
