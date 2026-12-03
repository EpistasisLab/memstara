# Developer Guide to the Memstara Repository Folders

Start in [src/memstara/README.md](src/memstara/README.md) to trace the five agent roles through the Python implementation. Start in [viewer/README.md](viewer/README.md) for the browser workspace and its API. This guide covers the top-level directories in the development checkout, including local directories that can be absent from a fresh clone.

## Source, tests and deployment

| Folder | What developers will find here |
|---|---|
| [src/](src/) | The Memstara Python package. Follow [pipeline/board.py](src/memstara/pipeline/board.py) for stage order, [agent_guidance/](src/memstara/agent_guidance/) for model instructions and skills, and [mcp_servers/](src/memstara/mcp_servers/) for tool handlers. |
| [viewer/](viewer/) | The web workspace. Open [web/src/](viewer/web/src/) to change a screen or its navigation and [api/](viewer/api/) to trace how recorded results reach the browser. |
| [tests/](tests/) | Python tests for the pipeline, tools and APIs. [integration/](tests/integration/) includes tests that exercise real PostgreSQL. Browser tests live in [viewer/web/tests/](viewer/web/tests/). |
| [deployment/](deployment/) | Container build files, installation settings and operational scripts. Look here when a change concerns what gets installed or how a service is deployed. |
| [scripts/](scripts/) | Developer and maintenance commands for tasks such as auditing saved runs, building the code index and generating documentation. |
| [.github/](.github/) | GitHub project automation, including CI workflows. |
| [.vscode/](.vscode/) | Shared VS Code workspace settings and launch configurations. |

## Documentation, inputs and research material

| Folder | What developers will find here |
|---|---|
| [docs/](docs/) | Project documentation, including English flowcharts for hypothesis generation, data preparation and ML evaluation. |
| [examples/](examples/) | Bundled examples such as the Heart Failure demo and synthetic research inputs. Start here to reproduce an example from a clone. |
| [resources/](resources/README.md) | The repository-local layout for study datasets, knowledge corpora and manifests. The README documents which materials must be supplied locally. |
| [research/](research/) | Research collections. The hypothesis-generation collection includes papers, a bibliography, reading guides and collection scripts. |
| [review/](review/) | Engineering review records, including the backend function inventory, findings and decisions. |
| [photos/](photos/) | Project image assets and reference images. |
| [licenses/](licenses/) | Third-party license text distributed with the project. |

## Local work and generated output

These directory names describe this checkout. Their contents depend on the installation and the experiments run here.

| Folder | Purpose |
|---|---|
| `outputs/` | Generated experiment artifacts. Start here to inspect the saved configuration, traces and reports for a particular run. |
| `user-inputs/` | Local study inputs and application selection files. Consult the saved run configuration to identify the inputs a particular experiment actually used. |
| `kg/` | Local knowledge graph material organized by source, including AddictionKB and AlzKB. |
| `papers/` | Locally collected reference papers and reading indexes. |
| `private_docs/` | Private working documents, prompt snapshots and draft explanations. |
| `spec/` | Local requirements specifications, component notes and archived versions. |
| `daily_log/` | Dated meeting notes, design discussions and supporting material. |
| `dist/` | Built Python distributions, including wheel and source archives. |
| `.memstara/` | Local installation state, including installation identity and web authentication configuration. |
| `.private-tmp/` | Local working files for development, diagnostics and verification. |
| `.venv-test/` | Local Python test environment. |
| `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.import_linter_cache/` | Local caches used by pytest, mypy, Ruff and import-linter respectively. |
| `__pycache__/` | Python bytecode cache. |
| `.git/` | Git objects, references and local repository metadata. |
| `.agents/`, `.codex/`, `.aws/` | Local agent, Codex and AWS tooling configuration directories. |
| `-/`, `•private-tmp/` | Empty directories observed in this checkout. Their purpose is unconfirmed. |
