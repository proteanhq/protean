# `protean server`

The `server` command runs an asynchronous background server for your Protean application. This server initializes your domain and prepares it to handle requests, running the Protean Engine with the specified configuration.

## Usage

```
protean server [OPTIONS]
```

## Options

| Option                            | Description                                                                                                               | Default |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | ------- |
| `--domain`                        | Sets the domain context for the server.                                                                                   | `.`     |
| `--test-mode`                     | Runs the server in test mode.                                                                                             | `False` |
| `--workers`                       | Number of worker processes to spawn.                                                                                      | `1`     |
| `--reload`                        | Auto-reload on file changes (development only; cannot combine with `--workers > 1`).                                      | `False` |
| `--allow-event-store-multiworker` | Allow `--workers > 1` even with event-store subscriptions (see below). Also accepted as `--acknowledge-event-store-risk`. | `False` |
| `--help`                          | Shows the help message and exits.                                                                                         |         |

### Multiple workers and the event-store single-writer boundary

`--workers N` spawns `N` independent worker processes. Stream subscriptions distribute messages across workers via Redis consumer groups, so they scale horizontally.

Event-store subscriptions are single-writer: they read directly from the event store with no cluster-wide ownership, so every worker would process the same events. When any handler resolves to an event-store subscription, `protean server --workers N` (with `N > 1`) refuses to start and names the offending handlers. Resolve it by running a single worker, switching those handlers to stream subscriptions (`subscription_type = "stream"`), or passing `--allow-event-store-multiworker` to override (accepting that events will be double-processed). Switch a command handler that runs asynchronous commands only in a domain whose `default_subscription_type` is `"stream"`. In any other domain, a stream subscription never receives those commands.

This check is **per-process**: it only sees the workers within a single `protean server` invocation. It cannot detect a second `protean server` (another container, host, or Kubernetes replica) running against the same event store, so multiple single-worker processes still double-process event-store subscriptions. A domain with any event-store subscription must therefore run as exactly one process cluster-wide until database-backed cluster ownership is available. To scale event handlers, projectors and process managers horizontally, use stream subscriptions.

## Starting the Server

To launch the async server with default settings:

```
protean server
```

### Specifying a Domain

To run the server within a specific domain context, use the `--domain` option followed by the domain path:

```
protean server --domain auth
```

This command starts the server in the context of the `auth` domain. Read [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for options to specify the domain.

### Test Mode

To run the server in test mode, which may change some behaviors to make testing easier:

```
protean server --test-mode
```

In test mode the engine stops when it has no work left. Each subscription, broker subscription and outbox processor must run an empty tick after the last tick that found work. The engine waits at most 10 milliseconds between ticks.

The engine stops after about 1 second when a loop keeps finding work or cannot report that it is idle. A partitioned stream subscription does not report that it is idle, so a run that has one takes the full second. The engine waits up to 5 seconds for a subscription whose `start()` is still running.

With recovery on, a failed position of an event-store subscription counts as work while it waits for its retry.

### Verbose Logging

To raise the log verbosity, pass the global `--log-level DEBUG` flag before the subcommand:

```
protean --log-level DEBUG server
```

At `DEBUG`, the server also logs subscription registration, configuration resolution, message processing and position updates.

You can combine it with other options as needed:

```
protean --log-level DEBUG server --domain auth
```

Once the domain loads, the server applies the domain's `[logging]` section from `domain.toml`. `--log-level` and `--log-format` override its level and format; the rest of the section still applies. `--log-config` and `PROTEAN_NO_AUTO_LOGGING` skip the section. In multi-worker (`--workers N`) and `--reload` runs, every worker process gets `--log-level`, `--log-format` and `--log-config` and applies them the same way. The workers do not read `PROTEAN_NO_AUTO_LOGGING`: without `--log-config`, each worker applies `[logging]`. See [Logging](https://docs.proteanhq.com/dev/reference/logging/#cli-flags) for the precedence rules.

## Exit codes

| Exit code | Meaning                                                                                                                                                                                                                                                                  |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `0`       | The server stopped on a signal, or finished its `--test-mode` run, or the domain has no handler to run. With `--workers` above 1, no worker failed before shutdown started.                                                                                              |
| `1`       | The server did not start, such as when no domain is found, when `--workers` is below 1, or when `--reload` is given with several workers. An unhandled error stopped the engine. With `--workers` above 1, a worker exited with a non-zero code before shutdown started. |
| `2`       | The command line has an unknown option or a value that the option does not accept, or the `--log-config` file cannot be read or holds invalid JSON.                                                                                                                      |

A handler that fails does not change the exit code. Its message follows the [subscription error flow](https://docs.proteanhq.com/dev/guides/server/error-handling/#subscription-error-flows).
