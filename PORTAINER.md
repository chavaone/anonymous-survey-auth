# Despregamento en Portainer usando GHCR

A imaxe publícase en GHCR mediante GitHub Actions. O stack usa dous volumes Docker persistentes:

- `survey_auth_config`: contén `/config/config.yml` con SMTP, HMAC e claves Ed25519.
- `survey_auth_data`: contén `/data/auth.db`.

O Docker Compose non contén ningún segredo.

## 1. Crear os volumes

No host Docker:

```bash
docker volume create survey_auth_config
docker volume create survey_auth_data
```

## 2. Crear o primeiro `config.yml`

Usa a mesma imaxe que vas despregar:

```bash
docker run --rm \
  -v survey_auth_config:/config \
  --entrypoint python \
  ghcr.io/USUARIO/REPOSITORIO:1.0.0 \
  -m app.cli --config /config/config.yml init-config
```

`init-config` copia o exemplo incluído na imaxe e xera automaticamente un `hmac_secret` aleatorio.

Edita despois `/config/config.yml`. Por exemplo, temporalmente cun contedor Alpine:

```bash
docker run --rm -it \
  -v survey_auth_config:/config \
  alpine:3.22 vi /config/config.yml
```

Configura como mínimo SMTP, remitente, URL de Google Forms, dominios admitidos e textos.

> `config.yml` é o ficheiro sensible: contén credenciais SMTP, HMAC e, despois do seguinte paso, as claves privadas. Non debe subirse a Git.

## 3. Xerar as claves Ed25519

Coas enquisas xa definidas:

```bash
docker run --rm \
  -v survey_auth_config:/config \
  --entrypoint python \
  ghcr.io/USUARIO/REPOSITORIO:1.0.0 \
  -m app.cli --config /config/config.yml init-keys
```

Isto introduce `signing.private_key` e `signing.public_key` dentro de cada enquisa do propio `config.yml`. Non existe xa un volume `/keys` separado.

Se engades unha nova enquisa no futuro deixando as claves baleiras, podes executar de novo `init-keys`: só xerará as que falten.

## 4. Crear o stack

En **Stacks → Add stack → Web editor**, pega `docker-compose.portainer.yml`.

A única variable obrigatoria do stack é a imaxe:

```text
IMAGE=ghcr.io/usuario/repositorio:1.0.0
```

Opcionalmente:

```text
PORT=8000
```

Non introduzas HMAC nin credenciais SMTP en Portainer: xa están en `config.yml`.

## 5. Actualizar

Para pasar de `1.0.0` a `1.0.1`, cambia só `IMAGE` e actualiza o stack. Os volumes de configuración e datos non cambian.

Durante unha enquisa activa é preferible manter unha versión fixa e non usar `latest`.

## Copia de seguridade

Fai copia de ambos volumes, especialmente `survey_auth_config`: perder o HMAC ou a clave privada dunha enquisa activa impediría manter correctamente o estado e verificar/emitir tokens co mesmo material criptográfico.
