# Share a canvas

## One address, several readers

Add to `pipeops.yml` who may see how much. The most exact entry counts, everyone else is refused:

```yaml
readers:
  audience: /projects/123/global/backendServices/456
  who: {"@shop.example": internal, ada@shop.example: secret}
```

`uv run --extra readers pipeops live --serve 0.0.0.0:8000 …` then needs a sign-in in front of it. The usual one is Google's
Identity-Aware Proxy. For another, such as Cloudflare Access, also set `header`, `keys` (its JWKS address) and `issuer`.

Everyone gets files of their own level, also when they guess addresses. A change of `who` counts at once.
`pipeops log` shows who opened the canvas.

A dashboard without a label is as strict as the strictest table behind it, so one secret table hides it. Declare
it as an exposure in dbt with the label `confidential` to show its name and owner.

## Messages

`--tell https://…` (or `$PIPEOPS_TELL`) posts `{"text": …}` to a webhook, as Slack, Mattermost and Google Chat take
it, when a problem starts and when it is over. `--link` is the address of the canvas in it. Messages are written
for `internal` readers, unless `--tell-audience` says otherwise.

Nobody hears it when `pipeops live` itself stops: let what runs it watch that.
