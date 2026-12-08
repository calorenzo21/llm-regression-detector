# Layered architecture for a CLI-only gate

The detector runs as a command inside CI, so it is a layered Python package with no web service. `cli/` parses commands and builds the objects. `services/` holds the use cases: evaluate a Variant, gate a Candidate run, promote it, detect drift. `domain/` holds the gate's rules and does no I/O. `clients/` and `repositories/` are the only code that talks to LLM providers, Slack, the database and the suite files. import-linter enforces the direction in CI: `domain/` imports nothing from the project, and `cli/` reaches the rest only through `services/`.

## Considered Options

- **Flat modules**, the first layout. It got the gate working, but the CLI's `_evaluate` ended up loading files, calling the LLM, applying the gate policy, rendering reports and choosing the exit code in one function, and the policy lived next to environment reading in `config.py`.
- **Strict hexagonal**, with `ports/` and `adapters/` folders. The dependency direction is the same, with a folder per port and adapter: more ceremony than a package with a handful of external dependencies needs.
- **A FastAPI service** with run-history endpoints. The gate's only consumer is a CI job; a service adds deployment and state without changing a single gate decision.

## Consequences

The gate's rules are tested without mocks or network. A new LLM provider or notifier is a new module in `clients/`. A web API, if one is ever needed, is a second entry point beside `cli/` that reuses `services/`.
