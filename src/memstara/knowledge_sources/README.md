# Using research sources with Memstara

The research input has two independent parts. The dataset supplies predictor columns and a binary outcome. The knowledge source supplies evidence for predictor concepts. Registering a new study selects both through its research configuration.

| Research material | Configuration |
|---|---|
| A folder of ordinary UTF-8 documents, including plain text, Markdown, CSV and serialized records | Set `knowledge_path` to the folder. New research registrations default to `text_files` when a folder is provided. File names and extensions are unrestricted. The agent lists the documents, opens excerpts and cites their file name, character offset and quoted text. |
| An Open Knowledge Format bundle | Set `knowledge_mode` to `okf` and select the bundle. Its reader interprets graph paths, literature and predicted edges. |
| A study without external research material | Set `knowledge_mode` to `llm_only`. |

For a new tabular study, set `dataset_path`, the target column and its two labels in the research configuration. Use the installation's source allowlist if configured. Files are inventoried at registration and copied into the frozen run inputs. The hypothesis stage registers concepts, the matcher ranks the current dataset's eligible columns, and the subsequent stages consume those selections and their recorded evidence.

A format with additional reading semantics can register an installed reader using the Python package entry point group `memstara.knowledge_sources`. Its entry point name becomes the value of `knowledge_mode`. The reader owns its tools, inventory, registration validation and citation projection. The shared pipeline and database use the same contracts for each reader.

A research configuration may provide a `column_dictionary` with a separator, typed prefixes and named fields. Registration validates it, freezes it alongside the dataset, and includes its contents in the matcher cache identity. Without one, the matcher uses the column names. An optional `skill_profile` suggests menu defaults. The selected reader determines access to evidence independently of the assigned hypothesis skill.

For CLI runs without a registered study, the installation default reader is declared in `readers.json`. Set `--knowledge-mode` to choose another reader.
