# `protean observatory`

The `observatory` command runs the Protean Observatory, a dedicated observability dashboard for real-time monitoring of the Protean event pipeline. It runs on its own port (default 9000), separate from your application API server.

The Observatory provides:

- An embedded HTML dashboard at the root URL
- Server-Sent Events (SSE) for real-time trace streaming
- REST API endpoints for health, outbox status, stream info, and throughput stats
- A Prometheus-compatible metrics endpoint

## Usage

```
protean observatory [OPTIONS]
```

## Options

| Option     | Description                                                                 | Default               |
| ---------- | --------------------------------------------------------------------------- | --------------------- |
| `--domain` | Domain module path(s) to monitor. Repeatable for multi-domain setups.       | *(required)*          |
| `--host`   | Host to bind the server to. Loopback by default; see [Security](#security). | `127.0.0.1`           |
| `--port`   | Port to bind the server to.                                                 | `9000`                |
| `--title`  | Title shown in the dashboard.                                               | `Protean Observatory` |
| `--help`   | Shows the help message and exits.                                           |                       |

## Starting the Observatory

### Single domain

To launch the observatory for a single domain:

```
protean observatory --domain auth
```

This will start the dashboard on `http://127.0.0.1:9000` (loopback only). Read [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for options to specify the domain.

### Multiple domains

To monitor several domains at once (e.g. in a multi-domain application):

```
protean observatory --domain identity --domain catalogue
```

Each `--domain` value is resolved and initialized independently. The dashboard shows combined data from all monitored domains.

### Custom host and port

To reach the Observatory from another machine you must bind a non-loopback address explicitly. Do this only on a trusted network; see [Security](#security).

```
protean observatory --domain auth --host 0.0.0.0 --port 8080
```

### Custom title

```
protean observatory --domain auth --title "My App Observatory"
```

### Verbose logging

To raise the log verbosity, pass the global `--log-level DEBUG` flag before the subcommand:

```
protean --log-level DEBUG observatory --domain auth
```

You can combine options as needed:

```
protean --log-level DEBUG observatory --domain identity --domain catalogue --host 127.0.0.1 --port 3000 --title "ShopStream Observatory"
```

The Observatory applies the `[logging]` section of the first `--domain`'s `domain.toml` to the whole process. See [CLI flags](https://docs.proteanhq.com/dev/reference/logging/#cli-flags) for how the global logging flags change that section.

## Endpoints

The [Observability reference](https://docs.proteanhq.com/dev/reference/server/observability/#endpoints) lists every page, API endpoint, stream and metric the Observatory serves. [Explore your domain in the Observatory](https://docs.proteanhq.com/dev/guides/observability/exploring-your-domain/index.md) shows how to use the pages.

## Security

The Observatory has **no authentication**. It exposes the domain's internal structure (aggregates, events, handlers, process managers), the full event stream and correlation chains, and Dead Letter Queue management endpoints that can **retry or delete messages**. Treat it as a privileged operations console.

- It binds to loopback (`127.0.0.1`) by default, so it is reachable only from the local machine.
- To reach it from elsewhere, bind a non-loopback address explicitly (`--host 0.0.0.0`). The Observatory logs a warning when it does so.
- Expose it only on a trusted network, and only behind an authenticating reverse proxy (or an SSH tunnel / `kubectl port-forward`). Never expose it directly to the public internet.
