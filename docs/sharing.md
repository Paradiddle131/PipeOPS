# Share a canvas

## One address, several readers

1. Say in `pipeops.yml` who may see how much. The most exact entry counts, everyone else is refused:

   ```yaml
   readers:
     audience: /projects/123/global/backendServices/456
     who: {"@shop.example": internal, ada@shop.example: secret}
   ```

2. Put a sign-in in front. The settings above are for Google's Identity-Aware Proxy. For oauth2-proxy with any OpenID service, add:

   ```yaml
     header: authorization
     keys: https://login.example/keys # jwks_uri in /.well-known/openid-configuration
     issuer: https://login.example
     sign_out: /oauth2/sign_out
   ```

   `audience` is then its client id. Start it with `--pass-authorization-header`, and `--cookie-refresh` or
   `--cookie-expire` shorter than an id token lives.

3. `uv run --extra readers pipeops live --serve 0.0.0.0:8000 …`

A change of `who` counts at once. `pipeops log` shows who opened the canvas.

One secret table hides every dashboard behind it that has no label. An exposure in dbt labelled `confidential`
shows its name and owner.

## Messages

`--tell https://…` posts `{"text": …}` to a webhook of Slack, Mattermost or Google Chat when a problem starts and
when it is over, written for `internal` readers. `--link` is the address of the canvas in it.

Let something restart `pipeops live` when it stops.

## In Airflow

[This plugin](../examples/airflow/pipeops_link.py) adds PipeOPS to pipelines, runs and tasks.
