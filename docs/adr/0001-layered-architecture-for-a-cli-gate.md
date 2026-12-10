# Layered architecture for a CLI-only gate

The detector runs as a command inside CI, so it is a layered Python package with no web service. `cli/` parses commands, calls one use case and maps its result to output and an exit code. `services/` holds the use cases: evaluate a Variant, gate a Candidate run, promote it, detect drift. `domain/` holds the gate's rules and does no I/O. `clients/` and `repositories/` are the only code that talks to LLM providers, Slack, the database and the suite files. `composition.py`, the composition root, sits between `cli/` and `services/`: it is the one place that turns settings into clients and hands them to the use cases. `exceptions` sits at the bottom beside `domain/`, so a service can handle the errors its clients raise, for example by reporting an alert that wasn't delivered instead of failing the gate. import-linter enforces the direction in CI: `domain/` imports nothing from the project, and `cli/` reaches the rest only through `services/`, the composition root, settings and exceptions.

## Considered Options

- **Flat modules**, the first layout. It got the gate working, but the CLI's `_evaluate` ended up loading files, calling the LLM, applying the gate policy, rendering reports and choosing the exit code in one function, and the policy lived next to environment reading in `config.py`.
- **Strict hexagonal**, with `ports/` and `adapters/` folders. The dependency direction is the same, with a folder per port and adapter: more ceremony than a package with a handful of external dependencies needs.
- **A FastAPI service** with run-history endpoints. The gate's only consumer is a CI job; a service adds deployment and state without changing a single gate decision.
- **The `make_*` factories inside `cli/`**, as the spec's first layer table had them. The factories import the clients and the domain, so the CLI would import them too, and no contract could stop a command from calling a client directly. As its own layer, the composition root keeps that boundary enforceable.
- **Services build their own clients** from settings. Every use case would then import settings, which stay out of `services/` so a test can hand a use case whatever clients it needs.

## Consequences

The gate's rules are tested without mocks or network. A new LLM provider or notifier is a new module in `clients/` and a factory in `composition.py`. The end-to-end tests hand a scripted HTTP transport to the CLI, and the composition root puts it under every client. A web API, if one is ever needed, is a second entry point beside `cli/` that reuses the composition root and `services/`.
