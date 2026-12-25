# Trace · NVIDIA Marketplace

Customers keep asking NVIDIA Marketplace's engineers which Jetson product fits, how two compare and where a value comes from. Trace turns the 20 supplied datasheets into one Excel catalog, then answers those questions from it with a source for each figure.

- **No AI in the pipeline.** PDFs go in and one Excel file comes out, with no network or model calls.
- **Every value has a source.** All 581 populated values carry a filename and page.
- **Checked against the PDFs.** Claude separately transcribed 234 reference values from page images, outside the pipeline, and all 234 match on value and page. The other 347 have no such comparison.
- **It keeps conditions with the number.** Orin NX 16GB reaches 157 TOPS only in Super mode, up to 40 W. With a 25 W limit, the figure is 100.
- **It says when it doesn't know.** If the datasheets can't answer, it says so and suggests what to test.

[Excel catalog](https://raw.githubusercontent.com/saqibsiddiq/jetson-trace/main/output/Rapidflare_NVIDIA_Marketplace_Catalog.xlsx) · [Sales Demo Pack (PDF)](docs/demo_pack/NVIDIA_Marketplace_Demo_Pack.pdf) · [Product demo video](https://youtu.be/qZZT0kAyraU) · [Hosted preview](https://jetson-trace.vercel.app) · [Full reference](docs/REFERENCE.md)

> **The hosted preview has no live AI.** Its example questions, catalog search and **Help me choose** work, but it can't answer open-ended questions. To see live answers, watch the video or [run it locally](#run-the-assistant).

![Trace assistant with the five NVIDIA Marketplace examples](docs/assistant.png)

## How it works

```mermaid
flowchart TD
    subgraph P["Pipeline · no AI"]
        A["Datasheet PDFs"] --> B["Read text and tables"]
        B --> C["Map labels, parse units, separate modes"]
        C --> D["Attach source page and conditions"]
        D --> E["Validate"]
        E -->|blocking error| F["Reject and keep the previous catalog"]
        E -->|pass| G["Excel catalog"]
    end
    subgraph Q["Assistant · uses Claude"]
        I["Customer question"] --> J["Claude picks catalog tools"]
        J <--> K["Python tools: look up, compare, filter, size a model"]
        J --> M["Answer with source links"]
        M --> N["Python checks cited sources and figures"]
    end
    G --> K
```

The pipeline finds each sheet's title, summary and ruled table, then maps every row with [label rules](trace_ingest/schema.py) and [unit parsers](trace_ingest/normalize.py). Before publishing, it reopens the new workbook and checks it against the recorded evidence.

## Set up

You need Git and Python 3.11 or newer.

**Mac or Linux**

```bash
git clone https://github.com/saqibsiddiq/jetson-trace.git
cd jetson-trace
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

If a Mac's `python3 --version` shows something older than 3.11, install a newer one from [python.org](https://www.python.org/downloads/) first.

**Windows (PowerShell)**

```powershell
git clone https://github.com/saqibsiddiq/jetson-trace.git
cd jetson-trace
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
$env:PYTHONUTF8 = "1"
python -m pip install -r requirements.txt
```

In each new PowerShell window, activate the environment and set `PYTHONUTF8` again. Without it, Python may misread symbols such as °C. If PowerShell blocks the activation script, use Command Prompt with `.venv\Scripts\activate.bat` and `set PYTHONUTF8=1`.

After setup, the commands below are the same on every system. They were tested on Linux, but not yet on a Mac or Windows computer.

### Build the catalog

Put the 20 supplied PDFs directly inside `datasheets/`, keeping their filenames. They aren't included in this repository.

```bash
python -m trace_ingest --input datasheets --output output
```

Close the catalog in Excel first if you have it open. This writes the [Excel catalog](output/Rapidflare_NVIDIA_Marketplace_Catalog.xlsx) and a [record of the run](output/run_manifest.json).

### Run the assistant

The included catalog is enough, so you don't need the PDFs.

```bash
python -m agent.server
```

Open <http://127.0.0.1:8765>. **Help me choose** works straight away. Live questions need Claude, and may cost money. Use one of these before starting the server:

- **API key.** Mac or Linux: `export ANTHROPIC_API_KEY="your-key"`. Windows PowerShell: `$env:ANTHROPIC_API_KEY = "your-key"`.
- **Claude CLI.** Install it and run `claude auth login`. On Windows, prefer the API key, because long conversations can exceed the command-line length limit.

Keep this version on your own machine: it has no login or production rate limits.

### Run the tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests that need the original PDFs skip when the files are missing.

## The Excel catalog, and why it looks this way

A rep needs one searchable row per product. An engineer needs the mode, conditions and source behind each number. Putting both in one sheet would hide the conditions, so they're separate.

| Sheet | Use it to |
|---|---|
| README | Learn how to read blanks, modes and sources |
| Catalog | Filter 20 products. The 24 columns buyers use most come first, and 61 detailed ones are folded away. |
| Configurations | Compare 25 product and mode combinations without mixing their figures |
| Evidence | Trace any value to its original wording, file and page |
| Data Dictionary | Look up what each of 86 attributes means and why it's there |
| Coverage Matrix | See which of 27 priority fields each datasheet leaves out |
| Quality Review | Read the warnings before quoting a product |
| Documents | Confirm which files were read, and the outcome for each |

The fields follow the buying decision: memory decides whether a model fits, camera and network ports decide what connects, and power and temperature decide where it can be installed. A blank means the datasheet gave no structured value, not zero or "no". **Check before quoting** says in plain words which values need a second look.

## What I found reviewing the catalog

The run read 20 PDFs and mapped all 466 table rows, with no blocking errors. It left six warnings and 49 values flagged for review.

| Finding | What I did |
|---|---|
| Orin NX 16GB lists 100 TOPS in Base mode and 157 in Super. Pairing 157 with the 25 W limit would be wrong. | Kept each mode's performance and power together |
| 12 of the 20 TOPS figures don't say how they were measured | Flagged them, so they aren't compared as equals |
| NRU-120S lists 22 TOPS, but its related module lists 32 | Kept both, and never copied module values to a system |
| Seeed lists PoE as present in one place and optional in another | Marked it as something to confirm |
| Vecow names only a module family, not the exact module | Left the exact module and its memory unassigned |

## Limits, and what I'd do next

- **Other layouts.** These 20 sheets share one layout. The reader also handles some other table headers and simple `Label: value` lines. Scans, complex borderless tables and sheets covering several products need new readers.
- **Where an LLM would help.** It could suggest matches for unfamiliar labels or explain footnotes, for a person to approve. Approved changes would become fixed rules with tests, so the pipeline itself stays AI-free.
- **Catalog design.** One wide sheet won't scale to thousands of products. I'd store products, variants, revisions and sources in related tables, and generate Excel from them.
- **The assistant.** It can still miss a requirement. The checks catch unfamiliar sources and unsupported figures, but not every wrong sentence. Next I'd have it confirm each requirement on complex projects.
- **Automation.** Watch for changed files, process only those, compare with the last version, and block publishing if sources disappear or tests fail. A named person approves important changes.

## Example answers

These are recorded answers with their sources. There are also [seven harder cases](agent/evaluations/results/adversarial).

| Question | Answer in short |
|---|---|
| [Orin NX peak performance](agent/evaluations/results/demo/Q1.md) | 157 INT8 TOPS in Super mode, at 10–40 W |
| [AGX Orin 64GB or Industrial](agent/evaluations/results/demo/Q2.md) | 64GB for lower power, Industrial for heat |
| [Filter by memory, PoE, CAN and temperature](agent/evaluations/results/demo/Q3.md) | Two products to confirm, 18 ruled out |
| [Rail project](agent/evaluations/results/demo/Q4.md) | Vecow EAC-2100 leads at 60 °C, and fails at 70 °C |
| [Four YOLOv8 streams](agent/evaluations/results/demo/Q5.md) | The datasheets can't say, so test it |

## Repository

| Folder | Contents |
|---|---|
| [`trace_ingest/`](trace_ingest) | The PDF-to-Excel pipeline |
| [`output/`](output) | The Excel catalog and run record |
| [`config/`](config) | Other vendors' label wording, mapped to catalog fields |
| [`agent/`](agent) | The assistant, its tools and recorded answers |
| [`docs/`](docs) | Demo Pack and [full reference](docs/REFERENCE.md) |
| [`tests/`](tests) | Automated tests and reference values |
| [`scripts/`](scripts) | Browser check, sample datasheets and the PDF builder |
| [`api/`](api) | Entry point for the hosted preview |

The [full reference](docs/REFERENCE.md) covers adding other catalogs, model settings, answer checks and every validation rule.
