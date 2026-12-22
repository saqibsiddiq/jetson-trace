# Trace · NVIDIA Marketplace

A Jetson selection demo for Rapidflare. A customer can ask about a module, compare alternatives or describe an installation. Every result leads back to the supplied catalog. Change a design limit to see which products drop out and why.

[Open the live demo](https://jetson-trace.vercel.app) · [Sales Demo Pack (PDF)](docs/demo_pack/NVIDIA_Marketplace_Demo_Pack.pdf) · [Download Excel](https://raw.githubusercontent.com/saqibsiddiq/jetson-trace/main/output/Rapidflare_NVIDIA_Marketplace_Catalog.xlsx) · [Run manifest](output/run_manifest.json)

![Trace assistant with the five NVIDIA Marketplace examples](docs/assistant.png)

## What's in this repository

| Folder | What it holds |
|---|---|
| [`trace_ingest/`](trace_ingest) | The pipeline: PDFs in, one Excel catalog out. No AI. |
| [`output/`](output) | The finished [Excel catalog](output/Rapidflare_NVIDIA_Marketplace_Catalog.xlsx) and a record of the run |
| [`config/`](config) | Other vendors' label wording, mapped to the catalog's fields |
| [`agent/`](agent) | The chat, its catalog tools and its saved test answers |
| [`docs/demo_pack/`](docs/demo_pack) | The Sales Demo Pack |
| [`tests/`](tests) | Automated tests and the hand-checked reference values |
| [`scripts/`](scripts) | Browser check, sample datasheets and the Demo Pack PDF builder |
| [`api/`](api) | Entry point for the hosted demo |

## Run the demo

Use Python 3.11+ in a checkout of this repository. Commands below use a POSIX shell. The included workbook supports a local demo without credentials or PDFs.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m agent.server
```

Open [Trace](http://127.0.0.1:8765). Click **Help me choose** to get a recommendation, compare two options, inspect a source or change priorities inside the conversation. These choices run locally without a model. They use the selected priority and the listed specifications, so confirm actual workload and integration requirements before ordering.

For live questions, configure Claude. Ask a follow-up to change a requirement. The assistant checks the new constraints in the background and explains the outcome in the conversation. **New chat** clears the current context.

Model-sizing questions ("can I run a 27B LLM?") use a deterministic `estimate_model_memory` tool: parameters × bytes per weight at FP16 / INT8 / 4-bit, compared with each product's stated memory, plus a memory-bandwidth ceiling on tokens/s. These are labelled as estimates, never datasheet values.

### Enable live questions

The question box uses Claude ([`agent/assistant.py`](agent/assistant.py)): an exported `ANTHROPIC_API_KEY`, otherwise the signed-in `claude` CLI (run `claude auth login` once). The CLI runs with its built-in tools disabled and only the catalog tools exposed over MCP. A deterministic check flags unfamiliar citations, unsupported quantities and certain mismatches between values and references. It cannot verify every sentence. The selection order below applies to `agent.cli` and the evaluation runner: an exported `ANTHROPIC_API_KEY`, an installed and signed-in `claude` CLI, then an exported `GEMINI_API_KEY`. Set `TRACE_LLM_PROVIDER` to `anthropic`, `claude` or `gemini` to choose explicitly. `TRACE_LLM_MODEL` overrides the model. The server checks configuration at startup. Test a real call to verify authentication and capacity.

```bash
python -m agent.cli "What is the maximum AI performance of the Jetson Orin NX 16GB?"
```

Live calls may cost money. The provider receives the question, recent context, catalog index, available fields and requirement types. The CLI runs with tools disabled. The [prompt](agent/system_prompt.md) asks for one JSON action. [Local Python](agent/answers.py) validates it, applies the [selection rules](agent/tools.py) and renders the answer. The workbook supplies all product values. Product, field, mode, value and unit must agree with the referenced evidence. These checks cannot tell whether a model interpreted every phrase correctly. Review the displayed criteria before relying on the result.

Keep the full AI and staff version on localhost. It has no user authentication or production rate limits. Use `--workbook PATH` on the server or CLI for another Trace export. Restart after replacing a workbook or adding PDFs.

## Build the catalog in one run

Unzip the supplied `fde-datasheets.zip` separately. Place the 20 original PDFs directly inside `datasheets/` at the repository root. Keep the original filenames. Run from the root with the same environment.

```bash
python -m trace_ingest --input datasheets --output output
```

This produces [one workbook](output/Rapidflare_NVIDIA_Marketplace_Catalog.xlsx) and a JSON audit manifest. The PDFs stay local. The evidence panel provides a direct page link when a local file matches its recorded SHA-256. Excerpts, filenames and page numbers remain usable without those files.

```mermaid
flowchart TD
    A["PDFs · one product per file"] --> B["pdfplumber · text and ruled tables"]
    B --> C["Map labels, parse units and separate modes"]
    C --> D["Attach sources, qualifiers and product links"]
    D --> E["Validate facts and check candidate workbook"]
    R["Static QA reference"] -. compare only .-> E
    E -->|blocking error| F["Reject candidate and preserve previous catalog"]
    E -->|pass| G["Publish Excel and manifest"]
    G --> H["Load local catalog tools"]
    I["Question"] --> J["Claude chooses catalog tools"]
    J <--> K["Deterministic tools: specs, compare, PASS/FAIL/UNKNOWN, model sizing"]
    H --> K
    J --> M["Answer with source links"]
    M --> N["Check cited sources, units and numeric claims"]
```

**The PDF-to-Excel path makes no network, AI or model calls.** The [reader](trace_ingest/reader.py) locates the first-page title and summary, then extracts tables headed *Spec type / Attribute / Value*. [Label rules](trace_ingest/schema.py) and [unit parsers](trace_ingest/normalize.py) map each row. A range can yield two numbers. [Summary rules](trace_ingest/summary_rules.py) add qualified facts, including precision when the figure matches. [Extraction](trace_ingest/extract.py) links unique module variants and records disagreements.

[Validation](trace_ingest/validate.py) checks ranges, conflicts and product-level invariants. [Workbook verification](trace_ingest/verify.py) reopens the candidate and compares the two product views with keyed evidence, page bounds, units and citations. Empty batches and blocking catalog or reference errors exit nonzero. Unsupported documents can be skipped or quarantined while usable documents proceed. Review the Documents and Quality Review sheets for exclusions and parsing warnings. Failed candidates go to `rejected.xlsx` and `rejected.json` when built. A successful run replaces the published workbook. Unknown labels remain visible for review. Timestamps and Excel packaging can change across runs. The agent snapshot depends on catalog content.

## Why these sheets and fields?

Start on **README** in Excel. Click a worksheet or column link to navigate. On **Catalog** and **Configurations**, hover over a sourced specification to see a note with the filename, page, original value and evidence ID. In viewers without notes, filter **Evidence** by product, attribute and mode. Amber cells in the product views flag values for review.

A rep needs a searchable row per product. An engineer needs the operating mode, source and conditions behind each number. The workbook keeps those views separate.

| Sheet | What to use it for |
|---|---|
| Catalog | Filter 20 products across 95 columns. The 24 columns a buyer filters on come first. The rest sit in five colour-coded blocks, with 61 rarely filled or detailed columns folded behind the **+** buttons (click **2** at the top left to show all). There are 12 modules, two developer kits, a board kit and five inferred partner systems. |
| Configurations | Compare 25 product and mode combinations. Keep performance, precision, bandwidth and module power in the same mode. |
| Evidence | Follow a product ID, attribute ID and mode to the original label, raw value, excerpt, one-based PDF page, filename, qualifier and review status. Supporting IDs connect derived facts to their inputs. |
| Data Dictionary | Look up 86 canonical attributes, meanings, units, applicability, normalization and selection rationale. |
| Coverage Matrix | Inspect coverage of 27 priority fields. Distinguish missing, inapplicable, optional and reviewable values. |
| Quality Review | Review extraction counts, warnings and the issue register before promising a design. |
| Documents | Identify the source revision by hash, check page count and processing outcome. |
| README | Interpret blanks, modes and evidence keys in Excel. |

Memory and storage determine whether a workload can fit. Interface type and count distinguish GMSL cameras from Ethernet or MIPI. Input voltage, power draw and thermal limits answer different installation questions. Lifecycle and certifications affect whether a system can be shortlisted for a new design. Manufacturer comes from the printed Manufacturer row. The NVIDIA sheets have none, so it is filled only when the PDF Title metadata, the file name and a printed row ("Compute Platforms: NVIDIA Jetson") all name the same maker; the Evidence sheet marks these 15 as `document_metadata`. A file name alone is never used. The **Check before quoting** column, next to the product's identity, says in plain words which values need a look, for example "AI TOPS: sparsity not stated" or "Product category: inferred from the specs, not printed". A blank means no structured value in that context. Check the source before treating it as zero or absence.

## Results and review

The [supplied run](output/run_manifest.json) read **20 PDFs, 25 pages and 466 table rows**. All 466 rows mapped. The 581 populated facts comprise 501 table values, 20 titles, 20 full summaries, 17 summary-derived values, five category inferences, three product links and 15 manufacturers confirmed from document metadata. All 581 have a file and page. There are **zero blocking errors, six warnings, seven informational issues and 49 facts flagged for review**.

Claude independently transcribed [234 reference entries](tests/fixtures/reference_values.json) from page images outside ingestion. All 234 match on value and page. The optional fixture compares outputs only. By default, overlap with a fixture filename triggers the full set check, so missing documents in this batch are detected. Use `--reference PATH` for another reviewed set. A separate Poppler test found all 581 raw values on their cited pages after whitespace normalization. Text presence cannot establish the right interpretation. **347 facts lack a reference comparison**, and the fixture itself warrants human review.

| What surfaced in review | How the demo handles it |
|---|---|
| Orin NX 16GB has 100 Base and 157 Super TOPS. Pairing the latter with a 25 W ceiling mixes modes. | Separate basis columns and per-mode evaluation. Of 20 TOPS figures, two have table bases, six gain precision from matching prose and 12 lack a stated basis. FP4 TFLOPS stay separate. |
| NRU-120S lists 22 dense INT8 TOPS while the related AGX Xavier 32GB lists 32 TOPS. Vecow names a family only. | Preserve system and module figures independently. Never inherit an exact SKU or RAM from a family match. |
| Seeed lists PoE as present and calls it optional in prose. Its fanless system requires airflow. | Surface the option alongside port counts. Conditional temperature and optional equipment need confirmation. |
| A part number can describe a related product. A summary includes a historical price. | Flag uncertain attribution. Keep price in raw evidence only and refer commercial questions to Sales. |
| A previous rail answer overlooked cable reach and sealed cooling. The export could retain an earlier verdict. | Evaluate both requirements separately. Edits hide the old decision and disable export until recalculation. The UI and document use the same result. |

## Limits and a path to more catalogs

- **Extraction.** These sheets share a text layer and ruled three-column layout. The reader also accepts some alternative headers and simple label/value lines. Scans, complex borderless tables and merged variants still need new readers. Title size and summary phrasing are heuristics. A moved footnote may escape detection. I would group documents by layout, add fixtures for each family, and route unfamiliar files to review. An LLM could propose label synonyms or interpret footnotes for a reviewer outside ingestion. Approved changes would become deterministic rules and tests.
- **Catalog.** A 95-column sheet is sparse and the current product ID depends on naming. One file per product breaks down for ordering matrices or multiple revisions. I would store products, orderable variants, revisions, configurations and fact-level provenance in related tables, then generate Excel as a review view. I would separate deployment readiness from the inferred system class and model conditions as structured predicates.
- **Agent.** A valid plan can omit a customer constraint. The action set also limits open-ended troubleshooting. I would add a requirement-by-requirement confirmation step for complex decisions, test paraphrases against engineer-labeled plans and route unresolved requests to an engineer with the export. A product listing alone cannot validate workload performance.
- **Operations.** For each company, isolate source files and permissions. Watch for changed hashes, queue only changed documents, detect layout drift and compare new facts with the previous revision. Block publication on lost sources, critical conflicts or regression failures. Have a named reviewer approve high-impact changes, publish a versioned snapshot and retain rollback. Track correction rate on audited facts, false verified matches, correct escalations and time to a usable answer. Add new failures to the regression set.

## Adding more catalogs (no new development)

Start the server with `--allow-uploads` (catalog changes are refused without it), open the app once with `?review=1` (staff mode; customers never see this), click **Add datasheets**, drop PDFs, and the catalog rebuilds in a few seconds. The assistant
answers about the new products immediately — no restart, no code, and **no AI in the conversion**: uploads
go through the same deterministic pipeline (`trace_ingest`) as the original 20 datasheets.

What the pipeline reads without any changes:

| Datasheet layout | How it's read |
|---|---|
| Ruled table `Spec type \| Attribute \| Value` (original format) | as before |
| Ruled table with headers such as `Parameter \| Value`, `Specification \| Details`, `Item \| Value \| Unit` | header words |
| Headerless two-column tables, tables continuing on later pages, section-heading rows | column rules |
| No table, just `Label: Value` lines | text fallback (`method = text_line`) |
| Scanned / image-only PDFs | **not supported** (no OCR by design) — rejected with the reason shown |

What happens to each spec:

- **Known labels** (case, spacing and a trailing colon don't matter) are normalised into standard fields with
  units, so filters, comparisons and the decision record use them.
- **Other vendors' wording** — map it once in [`config/label_aliases.json`](config/label_aliases.json)
  (e.g. `"Max Power Draw": "system_max_power_w"`, `"Operating Temperature": "range:operating_temp_min_c,operating_temp_max_c"`).
  This is configuration, not code. ~45 common aliases are included.
- **Unrecognised labels** (MTBF, warranty, codecs…) are kept verbatim as *additional specs* with their page,
  listed in the Data Dictionary, and found by the assistant's `search_specs` tool. They aren't used in numeric
  filters until mapped.
- **Messy data never blocks the catalog**: an unparseable value is kept as printed and flagged; an unreadable
  PDF is left out with its reason; a document with an integrity error is quarantined. The previous catalog
  stays live if a rebuild fails a catalog-level check.

Other entry points: `POST /api/catalog/upload` (raw PDF, `X-Filename` header), `POST /api/catalog/rebuild`,
`GET /api/catalog/documents`, `POST /api/catalog/remove` (moves the file to `datasheets/.removed/`). Or just
copy PDFs into `datasheets/` and run `python -m trace_ingest --input datasheets --output output`.
Fictional test datasheets in four layouts: `python scripts/make_sample_datasheets.py samples/new_vendor_datasheets`.

Limits: new *layouts* beyond those above (e.g. specs spread through prose paragraphs, multi-product tables)
still need a reader rule; the upload endpoint has no login, so put it behind authentication before exposing
the app beyond a trusted network.

## Five recorded customer questions

Each link contains the full prompt, answer, sources, model and snapshot. Adjacent JSON files retain the plan and result. There are also [seven challenge cases](agent/evaluations/results/adversarial), including an absent variant, optional PoE and incompatible performance units.

| Question | Result |
|---|---|
| [1 · Orin NX peak performance](agent/evaluations/results/demo/Q1.md) | 157 INT8 TOPS in Super mode, 10–40 W. Sparsity is unspecified. |
| [2 · AGX Orin 64GB or Industrial](agent/evaluations/results/demo/Q2.md) | Compare 60 vs 75 W upper limits and 80 vs 85 °C plate limits. Ambient ratings require separate evidence. |
| [3 · Filter for memory, PoE, CAN, temperature and lifecycle](agent/evaluations/results/demo/Q3.md) | Aetina and Vecow need confirmation. 18 excluded. |
| [4 · Rail retrofit](agent/evaluations/results/demo/Q4.md) | Vecow leads at 60 °C with three unknowns. At 70 °C it fails. Neither run verifies a product. |
| [5 · Four simultaneous YOLOv8 streams](agent/evaluations/results/demo/Q5.md) | Request a hardware benchmark. The supplied sheets cannot establish sustained FPS. |

Each requirement gets a pass, fail or unknown in one mode. Any failure excludes that mode. A product needs at least one mode passing every selected requirement for a verified match. Missing evidence leaves a candidate to confirm. A pass on a listed standard establishes the listing only. Obtain the applicable certificate before approval.

## Finding answer problems

There are two ways to find weak answers. Neither changes an answer; they only flag answers for a person to read.

**1. Hidden Report button.** Open the app once with `?review=1` (for example `http://127.0.0.1:8765/?review=1`). That browser then shows a **Report** button under every answer and a "Review mode" tag in the sidebar. Customers never see either. `?review=0` switches it off.

A report saves the conversation up to that answer, the chosen reasons and an optional note to `feedback/reports.jsonl`. That folder is git-ignored because it holds real conversations. The button is hidden, not locked: anyone who knows `?review=1` can file a report, and reports only append to that local file.

**2. Automatic conversation check.** [`agent/evaluations/conversations.json`](agent/evaluations/conversations.json) holds 35 multi-turn conversations. They cover casual openers, requirements given over several messages, pronouns, off-topic messages, price questions, competitors, true/false and prompt injection. The checker replays each one through the live assistant, so every turn sees the earlier ones. It then applies the rules in [`answer_lint.py`](agent/evaluations/answer_lint.py), which are plain code with no model calls:

- **Errors:** the figure check failed, a price appears, or the follow-up marker leaked into the answer.
- **Warnings:**
  - the answer is longer than its question type allows;
  - a table appears in a one-line answer;
  - a True/False opener on a question that wasn't a statement;
  - a yes/no question without a direct yes or no;
  - internal field names or product IDs shown to the customer;
  - the same point made twice;
  - a module recommended without the carrier-board note;
  - "Next step" on a one-line fact;
  - follow-up questions the catalog can't answer.

```bash
python -m agent.evaluations.conversation_check                 # all conversations (a few minutes)
python -m agent.evaluations.conversation_check --only rail,vague
python -m agent.evaluations.conversation_check --feedback      # check reported answers, no model calls
python -m agent.evaluations.conversation_check --feedback --replay   # re-ask reported conversations now
```

The checker writes `agent/evaluations/results/conversation_check.md`, which lists each flagged answer with its findings and the answer text. It exits with code 1 when any answer has an error-level finding, so you can run it after every change to the assistant's instructions.

When a report shows a new kind of problem, add the conversation to `conversations.json`. If code can detect it, add a rule to `answer_lint.py` with a test in `tests/test_answer_lint.py`.

## Public demo

[The hosted app](https://jetson-trace.vercel.app) runs the Python catalog tools on Vercel. Try **Help me choose → Robotics → Prototype → Low power → Compare options**. The demo supports catalog search, guided follow-ups, model sizing and the five example questions. The examples reuse snapshot-matched plans and recalculate their answers from the workbook.

This deployment runs without live AI, upload access or report storage. Citations show extracted values, excerpts and page numbers. The original PDFs stay local. To use open-ended AI chat and open the source PDFs, run the app locally with the provider and source files configured.

## Reproduce the checks and Sales pack

```bash
python -m pytest -q
python -m agent.evaluations.recheck
python -m pip install -r requirements-dev.txt
# If Chromium or Google Chrome is absent
python -m playwright install chromium
python -m scripts.browser_smoke
python -m scripts.md_to_pdf
```

The full local run includes Poppler’s `pdftotext`. Without the source folder, PDF-dependent tests skip. Synthetic PDF tests, the included workbook, saved answer checks and browser demo still work. The browser test starts a temporary loopback server and covers the five suggestions, evidence, search, comparison, filtering, editing, export and a phone viewport. The pack renderer checks page fit.

To capture fresh model responses, run the following with a configured provider. They overwrite the corresponding recordings. Check the results against the [Sales pack source](docs/demo_pack/NVIDIA_Marketplace_Demo_Pack.md) and restart the server afterward.

```bash
python -m agent.evaluations.run_demo
python -m agent.evaluations.run_demo --file agent/evaluations/adversarial_queries.json --out-name adversarial
```

The UI bundles [Inter](agent/static/INTER-LICENSE.txt) and [Lucide](agent/static/LUCIDE-LICENSE.txt) locally.
