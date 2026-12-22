# Security considerations

Read this before you run Protean in production. It covers what the framework does about security, what it leaves to you, and the settings that affect it.

The project's `SECURITY.md` covers how to report a vulnerability and which release lines get security patches.

Protean applies a few safe defaults. It validates the structure of every field value, and the bundled adapters build queries without concatenating your field values into the query text. It does not handle authentication, transport security, or output escaping. The sections below say where each responsibility sits.

## Input handling

Protean validates every field value through Pydantic v2: types, `choices`, length and range constraints, and required or empty checks. This is structural validation. It keeps malformed or wrongly typed data out of your aggregates.

Structural validation is not an injection boundary. A value that passes validation is still just a string. It may end up in HTML, in a shell command, or in a SQL string you built by hand. You escape the value at the output or sink where your code uses it.

## Field sanitization

`String` and `Text` fields do not sanitize their input by default. The stored value is the raw input you gave them. Protean leaves sanitization off on purpose, because sanitizing at input mangles data that was never meant for HTML. For an HTML sink, the real fix is to encode the output where your code renders it.

You can opt in when a field's value is HTML that your code renders without output encoding. There are two ways:

- Per field, pass `sanitize=True` on the `String` or `Text` field.
- Across the domain, set `sanitize = true` under `[field_defaults]` in `domain.toml`. Individual fields can still override it.

One exception is enforced. A field with `choices` is never sanitized, not by `sanitize=True` and not by the domain default. The stored value has to match a declared choice exactly, and escaping it would break that match.

Precedence runs field keyword argument, then domain default, then the framework default of off. When sanitization is on for a field, Protean runs the value through `bleach.clean()`. This keeps a small set of safe tags and escapes the rest, so markup like `<script>` becomes inert text instead of active HTML.

Sanitization is a convenience for text you render as HTML. It does not make untrusted input safe to use everywhere, and turning it on domain-wide does not change that.

## Persistence

The bundled SQLAlchemy adapter builds queries through SQLAlchemy with bound parameters. The Elasticsearch adapter builds structured query objects. Neither adapter assembles a query by concatenating your field values into a query string. As a result, ordinary repository use, such as saving an aggregate or filtering a query, does not send your field values to the database as raw query text.

Raw queries are the exception. A provider's `raw()` method runs a query string you supply. On the SQLAlchemy provider, `raw(query, data)` binds the values in `data` to named placeholders in the query, so pass user input through `data` rather than formatting it into the query string. The repository's raw query path, `QuerySet.raw(query, data)`, binds a `data` mapping the same way on the SQLAlchemy adapter. The memory adapter's query has no placeholders, so its DAO raises `NotSupportedError` when `data` is not empty. A DAO that cannot bind `data` raises the same error. On either raw query path, when you paste user input into the query string, you are responsible for preventing injection.

## Secrets in configuration

Protean reads broker URLs, database credentials, and similar values from your domain configuration and the environment. It does not encrypt them, store them in a vault, or rotate them. You decide where they are stored.

Keep secrets out of source control. Supply them through the environment or a secret manager and let the configuration read them from there.

For logs specifically, Protean's logging can mask the values of named keys in log output. The default redact list covers keys such as `password`, `token`, `secret`, and `authorization`, and you can add to it. See [Redaction](https://docs.proteanhq.com/dev/reference/logging/#redaction) for the list and how it works. Redaction acts on log output only. It does not protect a secret you place under an unrecognized key, and it does not cover secrets that reach an error message or a traceback. You control what your code logs and what your error output exposes.

## Left to the operator

Protean leaves the following to you and the platform you run on. None of it ships in the framework:

- **Transport security.** TLS to brokers and databases is configured in the connection settings you provide. Protean does not add or require it.
- **Authentication and authorization.** Protean ships no auth primitive. Your application decides who may call a command or read a projection, before the request reaches the domain.
- **Rate limiting and denial-of-service protection.** These belong at your API gateway, proxy, or framework layer.
- **Output escaping.** Escaping a value for HTML, SQL, shell, or any other sink happens where the value is used, not where it is stored.

## Network services Protean ships

Four services can listen on a port. None of them authenticates the caller. The first three bind to loopback (`127.0.0.1`) by default. The docs preview binds every interface.

- **The engine health server.** It runs with the server and is on by default (`[server.health] enabled = true`, port 8080). It answers `GET /healthz`, `GET /livez`, and `GET /readyz`. It also accepts `POST /drainz`, which switches the engine to draining so it stops taking new work. That request changes state, and anyone who can reach the port can send it. See [Server hardening](https://docs.proteanhq.com/dev/reference/server/hardening/index.md).
- **The Observatory.** `protean observatory` runs a FastAPI server that exposes domain internals and dead-letter-queue management endpoints. See [`protean observatory`](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md).
- **The MCP server over HTTP.** `protean mcp --http` serves the framework's agent tools over streamable HTTP on port 8000. The default stdio transport (`protean mcp`) opens no port. See [`protean mcp`](https://docs.proteanhq.com/dev/reference/cli/runtime/mcp/index.md).
- **The docs preview.** `protean docs preview` runs `mkdocs serve` on port 8000 and binds every interface (`0.0.0.0`), not loopback. It has no host option, so anyone who can reach the port sees whatever your docs tree holds. Keep it to a trusted network. For a loopback preview, call mkdocs yourself: `mkdocs serve --dev-addr=127.0.0.1:8000`. See [`protean docs preview`](https://docs.proteanhq.com/dev/reference/cli/project/docs/#protean-docs-preview).

If one of these services listens on anything wider than loopback, put it behind an authenticating reverse proxy on a trusted network.

## Verifying a release

Each GitHub release attaches a Sigstore bundle (`<file>.sigstore.json`) for its wheel and source archive. The release workflow signs them with its GitHub identity. Releases before v0.19.0 carry no bundle.

To verify a downloaded file, keep its bundle in the same directory and run:

```
pip install sigstore
sigstore verify github protean-<version>-py3-none-any.whl \
  --cert-identity https://github.com/proteanhq/protean/.github/workflows/publish.yml@refs/tags/v<version>
```
