# Contributing

Thanks for helping improve the Nostr integration for Home Assistant!

## Reporting bugs and requesting features

Use the [issue templates](https://github.com/mroxso/ha-nostr/issues/new/choose). For bugs, please attach the integration's **diagnostics** (integration page → ⋮ → *Download diagnostics*) and debug logs:

```yaml
logger:
  logs:
    custom_components.nostr: debug
```

## Development setup

You need [uv](https://docs.astral.sh/uv/) and Python 3.14.

```bash
git clone https://github.com/mroxso/ha-nostr.git
cd ha-nostr
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

To try your changes in a real Home Assistant, copy or symlink `custom_components/nostr` into the `custom_components` folder of a development instance and restart it.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep changes focused. Add or update tests for any behaviour change.
3. Make sure `ruff check`, `ruff format --check` and `pytest` pass. CI runs them along with `hassfest` and the HACS validation.
4. Update `README.md` when you add or change sensors or options.
5. Explain in the PR description what changed and why.

Architecture notes and conventions are in [AGENTS.md](AGENTS.md).

## Code of conduct

Be kind and respectful. Harassment or abusive behaviour is not tolerated.
