# Repository guidance

Verify is a Python 3.11+ MCP server. FastMCP owns the MCP/STDIO surface, `verify_app/domain/review_input.py` validates domain input, `verify_app/jobs/store.py` manages in-memory asynchronous jobs and deduplication, and `verify_app/workflow/graph.py` runs the parallel critique and synthesis workflow with LangGraph. The composition root is `verify_app/application.py`. Provider adapters live in `verify_app/providers/`, prompts in `prompts/`, and IO in `verify_app/infrastructure/`.

BDD requirements live in `features/`; Python executable behavior coverage lives in `tests_py/` and `tests/`. Run `pytest` after implementation changes. Tests must use injected fake provider callables and must not make paid API calls. Keep modules focused and small. Do not place credentials in source control.
