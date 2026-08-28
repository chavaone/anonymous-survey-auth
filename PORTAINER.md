# Despregamento en Portainer usando GHCR

A imaxe Docker publícase automaticamente en GitHub Container Registry (GHCR) mediante GitHub Actions.
Portainer non necesita o código fonte nin facer `docker build`.

## 1. Publicar o repositorio en GitHub

Sube este proxecto a un repositorio. Ao facer `push` a `main`, o workflow **Build and publish Docker image** crea:

```text
ghcr.io/USUARIO_O_ORGANIZACION/NOME_REPOSITORIO:latest
```

Ao crear un tag, por exemplo:

```bash
git tag v1.0.0
git push origin v1.0.0
```

créanse tamén etiquetas como:

```text
:1.0.0
:1.0
:sha-...
```

Para unha enquisa en produción recoméndase fixar unha versión (`:1.0.0`) en vez de `:latest`.

## 2. Visibilidade de GHCR

Se a imaxe é pública, Portainer pode descargala sen credenciais.
Se é privada, engade GHCR como registry en Portainer usando un GitHub Personal Access Token con permiso `read:packages`.

## 3. Preparar directorios no host Docker

Por SSH no servidor:

```bash
sudo mkdir -p /opt/anonymous-survey-auth/{config,data,keys}
sudo chown -R 1000:1000 /opt/anonymous-survey-auth
```

Copia e adapta o exemplo de configuración:

```bash
cp config/surveys.example.yml /opt/anonymous-survey-auth/config/surveys.yml
```

As claves e a base de datos **non** se gardan en GitHub.

## 4. Crear o stack en Portainer

En **Stacks → Add stack → Web editor**, pega o contido de `docker-compose.portainer.yml`.

Engade estas variables de ambiente no stack:

```text
IMAGE=ghcr.io/usuario-ou-organizacion/repositorio:1.0.0
APP_DIR=/opt/anonymous-survey-auth
PUID=1000
PGID=1000
PORT=8000
HMAC_SECRET=<segredo aleatorio longo>
SMTP_USERNAME=<usuario SMTP>
SMTP_PASSWORD=<contrasinal SMTP>
```

Podes crear `HMAC_SECRET` con:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
```

## 5. Xerar as claves da enquisa

A imaxe inclúe tamén a ferramenta de consola. Desde SSH no host, usando exactamente a mesma imaxe que o stack:

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v /opt/anonymous-survey-auth/config:/config:ro \
  -v /opt/anonymous-survey-auth/keys:/keys \
  --entrypoint python \
  ghcr.io/usuario-ou-organizacion/repositorio:1.0.0 \
  -m app.cli --config /config/surveys.yml init-keys
```

Logo desprega ou reinicia o stack.

## 6. Actualizar

Para pasar de `1.0.0` a `1.0.1`, cambia só:

```text
IMAGE=ghcr.io/.../repositorio:1.0.1
```

e usa **Update the stack** / **Pull latest image** en Portainer.

Durante unha enquisa activa é mellor manter unha versión fixa e actualizar só despois de probala.
