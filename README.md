# Anonymous Survey Auth

Servizo mínimo en **Python + FastAPI** para limitar enquisas anónimas a persoas que controlan un correo dun dominio autorizado (por exemplo `@edu.xunta.gal`) sen gardar a relación entre correo e respostas.

Está pensado para funcionar diante de **Google Forms** ou calquera outro sistema de enquisas que permita pedir un código de participación.

## Como funciona

1. A persoa escolle unha enquisa e introduce o seu correo corporativo.
2. O servizo comproba que o dominio está permitido.
3. Garda en SQLite **só un HMAC do correo específico desa enquisa**, para impedir emitir dous códigos á mesma conta.
4. Xera un identificador aleatorio e asínao con **Ed25519** usando a clave privada da enquisa.
5. Envía o token por SMTP e **non o garda**.
6. A persoa pega o token na primeira pregunta de Google Forms.
7. Ao pechar a enquisa, os tokens poden verificarse coa **clave pública**, sen consultar o servidor de autenticación.

Formato:

```text
v1.<id-enquisa>.<aleatorio>.<sinatura-ed25519>
```

O identificador da enquisa tamén está asinado, polo que un token dunha enquisa non serve noutra.

## Privacidade

SQLite contén unicamente:

```text
survey_id | email_hmac
```

O servizo non persiste:

- o correo en claro;
- o token emitido;
- unha relación correo ↔ token;
- IP ou user-agent;
- timestamp de emisión.

Ademais, o HMAC inclúe o ID da enquisa: o mesmo correo produce identificadores diferentes en enquisas diferentes.

> O proveedor SMTP necesita coñecer o destinatario para entregar a mensaxe. É recomendable non activar logs/eventos detallados innecesarios e non usar unha conta de correo que conserve copias dos tokens en «Enviados».

## Estrutura do repositorio

```text
app/                              aplicación FastAPI
tests/                            probas automatizadas
config/surveys.example.yml        configuración de exemplo
Dockerfile                        imaxe do servizo
docker-compose.yml                desenvolvemento/local
docker-compose.portainer.yml      despregamento desde GHCR en Portainer
.github/workflows/ci.yml          probas en push/PR
.github/workflows/publish.yml     construción e publicación da imaxe
PORTAINER.md                      guía de Portainer
```

Os datos reais quedan fóra de Git:

```text
config/surveys.yml
data/auth.db
keys/*-private.pem
keys/*-public.pem
.env
```

`.gitignore` e `.dockerignore` xa están preparados para non incluílos accidentalmente.

---

# GitHub + GHCR

O proxecto está listo para publicarse directamente en GitHub.

## 1. Crear o repositorio

Desde esta carpeta:

```bash
git init
git add .
git commit -m "Initial version"
git branch -M main
git remote add origin git@github.com:USUARIO/REPOSITORIO.git
git push -u origin main
```

Non hai que configurar ningún segredo de GitHub para construír a imaxe: o workflow utiliza o `GITHUB_TOKEN` automático para publicar en **GitHub Container Registry (GHCR)**.

## 2. Que fai GitHub Actions

En cada `push` ou pull request, **Tests** executa:

```bash
pytest -q
```

En cada `push` a `main`, **Build and publish Docker image** volve executar as probas e, se pasan, publica:

```text
ghcr.io/usuario-ou-organizacion/repositorio:latest
ghcr.io/usuario-ou-organizacion/repositorio:main
ghcr.io/usuario-ou-organizacion/repositorio:sha-...
```

O nome convértese automaticamente a minúsculas para cumprir os requisitos de GHCR.

## 3. Crear unha versión estable

Para produción recoméndase non usar `latest` durante unha enquisa activa.

```bash
git tag v1.0.0
git push origin v1.0.0
```

O workflow publicará tamén:

```text
:1.0.0
:1.0
```

Así Portainer pode quedar fixado en `:1.0.0` durante toda a enquisa.

## 4. Visibilidade da imaxe

Se fas público o paquete de GHCR, Portainer poderá descargalo sen autenticación. Se o mantés privado, configura GHCR como registry en Portainer cun token de GitHub con permiso `read:packages`.

A guía completa está en **[PORTAINER.md](PORTAINER.md)**.

---

# Configuración

## 1. Preparar ficheiros locais

Para desenvolvemento ou uso con `docker compose`:

```bash
cp config/surveys.example.yml config/surveys.yml
cp .env.example .env
mkdir -p data keys
```

Xera `HMAC_SECRET`:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
```

E introdúceo en `.env`, xunto coas credenciais SMTP:

```text
HMAC_SECRET=...
SMTP_USERNAME=...
SMTP_PASSWORD=...
```

## 2. Definir as enquisas

Toda a configuración está en `config/surveys.yml`.

Exemplo:

```yaml
surveys:
  docentes-2026:
    enabled: true
    title: "Enquisa ao profesorado galego 2026"
    description: "Enquisa anónima para persoal con correo corporativo."
    allowed_domains:
      - "edu.xunta.gal"
    form_url: "https://docs.google.com/forms/..."
    private_key: "/keys/docentes-2026-private.pem"
    public_key: "/keys/docentes-2026-public.pem"
    email_subject: "Código de participación"
    email_body: |
      Ola,

      O teu código único de participación é:

      {token}

      Enquisa:
      {form_url}
```

Podes ter tantas enquisas como queiras no mesmo YAML. Cada unha debe ter un ID distinto e a súa propia parella de claves.

## 3. SMTP

O exemplo está preparado para Amazon SES mediante STARTTLS no porto 587:

```yaml
smtp:
  host: "email-smtp.eu-west-1.amazonaws.com"
  port: 587
  security: "starttls"
```

Pódese usar calquera relay SMTP cambiando o bloque `smtp:`.

---

# Uso local con Docker Compose

Construír:

```bash
docker compose build
```

Xerar as claves das enquisas configuradas:

```bash
docker compose run --rm tools init-keys
```

Arrancar:

```bash
docker compose up -d
```

O compose publica o servizo só en:

```text
127.0.0.1:8000
```

Comprobación:

```bash
curl http://127.0.0.1:8000/health
```

En produción debe poñerse detrás dun reverse proxy con HTTPS.

## Engadir unha nova enquisa

Engade o novo bloque ao YAML e executa:

```bash
docker compose run --rm tools init-keys --survey enquisa-2027
docker compose restart auth
```

---

# Ferramentas de validación

## Verificar un token

Só se necesita a clave pública:

```bash
docker compose run --rm tools verify \
  --survey docentes-2026 \
  'v1.docentes-2026....'
```

Resultado:

```text
VALID
```

ou:

```text
INVALID
```

## Filtrar o CSV de Google Forms

```bash
docker compose run --rm -v "$PWD:/work" tools filter-csv \
  --survey docentes-2026 \
  --input /work/respostas.csv \
  --output /work/respostas-validadas.csv \
  --token-column 'Código de participación'
```

O comando:

- comproba a sinatura coa clave pública;
- rexeita tokens falsos ou manipulados;
- rexeita **todas** as respostas dun token que apareza máis dunha vez;
- elimina a columna do token no ficheiro de saída;
- mostra unicamente un resumo de cantidades.

`respostas-validadas.csv` é o ficheiro recomendable para compartir e analizar.

---

# Caso excepcional: correo non entregado

O deseño reserva primeiro o HMAC e despois chama ao SMTP para evitar que dúas peticións simultáneas creen dúas credenciais. Se o SMTP devolve un erro, esa reserva elimínase automaticamente.

Se o proceso morrese xusto entre ambas operacións, a conta podería quedar bloqueada. Se se confirma ese caso, existe o comando:

```bash
docker compose run --rm tools reset-email \
  --survey docentes-2026 persoa@edu.xunta.gal
```

Só debe usarse cando se sabe que a entrega anterior fallou; se o token si chegou, permitiría obter unha segunda credencial.

---

# Limitación do modelo de anonimato

Este deseño evita **persistir** a relación correo → token, pero non utiliza firmas cegas. No instante de enviar o correo, o proceso ten na memoria o destinatario e o token ao mesmo tempo. O código proporcionado non almacena esa relación, pero unha persoa con capacidade de modificar o servidor podería alterar o software para rexistrala.

Tamén convén reducir posibles correlacións temporais:

- non habilitar access logs no reverse proxy ou anonimízalos;
- non activar logs SMTP detallados innecesarios;
- restrinxir o acceso á folla bruta de Google Forms;
- facer a análise sobre unha copia xa validada e sen a columna do token.

## Copias de seguridade

Durante unha enquisa activa conserva copia segura de:

- `data/auth.db`;
- as claves de `keys/`;
- `config/surveys.yml`;
- `HMAC_SECRET`.

A clave privada permite seguir emitindo códigos. A clave pública é suficiente para verificar todos os códigos xa emitidos.
