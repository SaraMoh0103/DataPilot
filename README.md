# DataPilot

DataPilot is a web app that takes a messy spreadsheet or CSV and carries it through one workflow: profile the columns, score data quality, suggest fixes you approve or reject, then analyse the cleaned data with statistics, a dashboard and a plain-language chatbot.

## The problem

Routine business analysis usually means moving one file through several disconnected tools. A spreadsheet for cleaning, a script or a BI tool for the numbers, another tool for charts, and a person who knows how to read all of it. Every handoff costs time, and the person who needs the answer often cannot do the steps themselves.

DataPilot keeps those steps in one place. Nothing in the data changes until the user approves the specific fix, and every number on screen is calculated from the file they uploaded.

## Value proposition

### Cost reduction

Reduces dependence on expensive external analytical services for routine analysis.

### Time efficiency

Reduces the time spent preparing and investigating data.

### Accessibility

Makes data analysis more approachable for non-technical users.

### Better decision-making

Helps managers understand business performance using evidence.

### Core positioning

An end-to-end AI-powered data intelligence platform that transforms raw business data into actionable insights through one connected workflow.

### Customer problems

- Difficulty translating business data into useful insights.
- Delayed business decisions due to lengthy analysis.
- Fragmented workflows involving multiple tools.
- Limited access to affordable analytical expertise.

### Value delivered

- Faster access to business insights.
- Reduced manual analytical effort.
- More accessible data analysis.
- Better-informed business decisions.

### Differentiation hypothesis

Integrating data preparation, analysis, and insight generation into one workflow, rather than requiring users to coordinate multiple disconnected tools.

## Customer segments

### Primary segment, initial target: startups and small business owners and managers

People responsible for business decisions who have access to data but lack sufficient time, budget, or analytical expertise.

Their main needs:

- Understand business performance.
- Identify why revenue, sales or other KPIs change.
- Avoid expensive analytical resources for routine analysis.
- Make informed decisions quickly.

### Secondary segment: freelance data analysts and independent professionals

People who want to automate repetitive data preparation and analysis tasks.

Their main needs:

- Reduce repetitive work.
- Prepare datasets faster.
- Generate initial analysis and visualisations.
- Spend more time interpreting results and serving clients.

## How DataPilot helps each segment

### Startups and small business owners and managers

- The quality report names the problems in the file instead of leaving them to be found by hand: missing values, duplicate rows, mixed spellings, dates or numbers stored as text, placeholders such as “N/A”, outliers, negative quantities.
- Each fix is a choice, not a command. Fill the gaps with the median or the most common value, remove the column, remove the duplicate rows, and so on, with a reason and a risk note attached. No code and no analyst needed for the routine part.
- The Dashboard step builds itself from the cleaned file: the total of the main measure, the number of records, the average per order, the top value of each category, with charts and filters for date range and category values.
- The Explore step answers “what is in this data” with descriptive statistics, distributions, correlations, trends by week or month, and a short list of automatic findings written as sentences.
- The chatbot answers questions in plain language, for example why revenue dropped in March, and shows the table, the chart and the SQL behind the answer so the manager can check it.
- Results leave the app as a cleaned CSV or Excel file, or as a workbook with quality before and after, the cleaning record and the analysis.

### Freelance data analysts and independent professionals

- One upload gives a column-by-column profile (type, missing share, distinct values) and a 20-row preview, so the first look at a client’s file takes seconds instead of a script.
- Recommendations come with the recommended action, the alternatives, a reason and a risk note, so routine preparation becomes review and adjustment instead of writing the cleaning code again for every client.
- The cleaning run is recorded per dataset with before and after metrics (score, rows, empty cells, issue count) and the list of steps applied, which is the part a client asks to see.
- Every dataset stays in the sidebar with its quality score, so several client files can sit in one workspace and be reopened without re-uploading.

## Features

### Upload and dataset library

- Upload a `.csv` or `.xlsx` file, up to 20 MB, up to 200,000 rows, at least 2 columns.
- CSV files are decoded with an encoding fallback (UTF-8, cp1256, Latin-1) and the separator is detected (comma, semicolon, tab).
- Each dataset is stored as a Parquet working copy next to the original file, and listed in the sidebar with its quality score.
- Reopen or delete a dataset from the sidebar; the preview of the first 20 rows and the column profile load with it.
- Summary cards for the uploaded file: rows, columns, empty cells, columns with gaps.

### Quality

- One quality score out of 100 built from three sub-scores (completeness, uniqueness, validity), with a rating of Excellent, Good, Fair or Needs attention.
- Issue list with severity, affected rows, share of rows and example values for: missing values, duplicate rows, duplicate keys, negative values in columns that should not have them, extreme outliers, inconsistent spellings of the same value, dates or numbers stored as text, and placeholders such as “N/A” or “-”.
- Checks run in Great Expectations, with a pandas fallback when the library fails.
- Missing values summarised per column.
- Optional AI pass that reads column names, types and summary statistics (never cell values) to decide which columns are identifiers, keys or must not be negative. The answer is saved with the report and reused for that dataset, and can be refreshed on demand.

### Cleaning

- One recommendation per issue, with a recommended action, alternatives, a reason and a risk note.
- Actions available: fill gaps with the mean, the median, the most common value or “Unknown”; replace with a specific value; remove the column; remove duplicate rows; standardise the spelling; convert to the right type; treat placeholders as empty; limit values to the normal range; remove rows; make values empty; flag for review; leave as is.
- Approve or reject each recommendation, or switch it to another action from a dropdown, then run the cleaning.
- The original file is kept. Cleaning writes a separate cleaned copy, one step at a time, and each approved action reports how many rows it affected.
- Before and after comparison of score, rows, empty cells and issue count, a list of what was changed, any approved fix that did not run, what is still flagged, and what was deliberately left as is.
- AI rewording of the reason text only. It cannot change the action or a number.

### Explore

- Descriptive statistics per numeric column and the most frequent values per category.
- Trend analysis by week or month with sum, mean or median, plus a seasonality note when at least two full years of monthly data exist.
- Distribution analysis: histogram and box plot, with the count of values beyond the whiskers.
- Correlation analysis between numeric columns, described in words (strength and direction).
- Automatic insights written as sentences from calculated patterns: trends, concentration, correlations, skew, outliers, missing data.

### Dashboard

- KPI cards for the main measure, the record count, the average per record, the entity count and the top value of each dimension.
- Charts chosen from the shape of the data: line trend, donut and bar by dimension, value counts, histogram, scatter.
- Controls for metric, aggregation, date column, date range and filters on category values; changing any of them recalculates the view.
- Save the current dashboard as a standalone HTML file with the charts embedded.

### Chatbot

- Ask a question about the cleaned dataset in plain language. The app builds a plan, validates the SQL as read-only, runs it in DuckDB and answers with the result.
- One automatic repair attempt when the first query fails.
- Evidence panel per answer: result table, chart, the SQL used, how the answer was produced, and related findings from the Explore analysis.
- Root-cause questions (why a measure changed between two periods) return the change broken down by period with the largest contributing product and region pairs.
- Chats are saved per dataset, with a conversation list, new chat and retry.
- A privacy switch that keeps column values out of the model prompt, sending only column names and types.

## How it works

The app is six steps, and the later steps unlock as the earlier ones produce something to work with.

1. **Upload.** The file is checked (extension, size, row count, column count), the original is saved, the data is read with Polars (encoding and separator detection for CSV, first sheet for Excel) and a Parquet working copy is written. The screen shows summary cards, the first 20 rows and what was found in each column.
2. **Quality.** The backend decides what each column is (identifier, key, date, never negative) from the data and, when the AI pass is on, from a hint call that sees names and statistics only. It runs the expectation checks, detects duplicates, outliers, spelling variants, type problems and placeholders, and turns them into issues with a severity and a score. The report is saved with the dataset.
3. **Clean.** Each issue gets a recommendation. The user approves, rejects or switches the action, then runs the cleaning. Only approved actions are applied, in order; a new cleaned Parquet file is written, the quality checks run again on the result, and a before and after summary is stored. The original file is never modified.
4. **Explore.** Statistics, distributions, correlations and trends are calculated on the cleaned file, with findings written as sentences from those calculations. Explore, Dashboard and Chatbot stay locked until the dataset has been cleaned.
5. **Dashboard.** The backend picks a measure, a date column, the dimensions worth breaking it down by and an entity column, then builds KPI cards and charts by querying the cleaned Parquet through DuckDB. Changing a control re-runs those queries.
6. **Ask.** A question becomes a plan: a read-only SQL query, a root-cause comparison, or a refusal when the question cannot be answered from the data. The SQL is validated, run in DuckDB, charted and explained in a sentence, and the table, SQL and method are kept as evidence.

## Tech stack

**Backend:** FastAPI and Uvicorn, Polars and Pandas, Great Expectations, DuckDB, SQLAlchemy with SQLite, Parquet through PyArrow, python-dotenv, openpyxl and XlsxWriter for Excel.

**AI:** Google Gemini through the `google-genai` SDK and Groq through its SDK, behind one small interface with an optional fallback provider, a timeout and structured logging of which provider answered.

**Frontend:** React 19 with Vite 8, Ant Design 6, Plotly, axios and dayjs.

**Tests:** pytest, four modules covering the chat route, root cause analysis, the SQL guard and report grounding. They replace the model calls with a stub and never reach a provider.

## Getting started

### Prerequisites

- Python 3.10 or newer
- Node.js 20.19+ or 22.12+ (required by Vite 8)
- A Gemini API key, and optionally a Groq key for the fallback provider

### Backend setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

If pip rejects `requirements.txt`, the file is UTF-16 with CRLF line endings. Convert it first:

```bash
iconv -f UTF-16 -t UTF-8 requirements.txt > req.txt && mv req.txt requirements.txt
```

Create `backend/.env`:

```
GEMINI_API_KEY=your-gemini-key
GEMINI_MODEL=your-gemini-model-name
LLM_PROVIDER=gemini

GROQ_API_KEY=
GROQ_MODEL=
LLM_FALLBACK_ENABLED=false
LLM_FALLBACK_PROVIDER=groq
LLM_TIMEOUT_SECONDS=30

DATABASE_URL=sqlite:///./datapilot.db

QUALITY_USE_LLM=true
RECOMMENDATIONS_USE_LLM=true
DASHBOARD_USE_LLM=true
ASSISTANT_PRIVACY_MODE=false
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Gemini key. Required when the provider is `gemini`. |
| `GEMINI_MODEL` | none | Gemini model name. The repo does not pin one. |
| `GROQ_API_KEY` | none | Groq key, used only when Groq is the provider or the fallback. |
| `GROQ_MODEL` | none | Groq model name. |
| `LLM_PROVIDER` | `gemini` | Primary provider: `gemini` or `groq`. |
| `LLM_FALLBACK_ENABLED` | `false` | Try a second provider when the primary fails. |
| `LLM_FALLBACK_PROVIDER` | none | The second provider. Must differ from the primary. |
| `LLM_TIMEOUT_SECONDS` | `30` | Timeout per model call. |
| `DATABASE_URL` | `sqlite:///./datapilot.db` | Where datasets, reports, recommendations and chats are stored. |
| `QUALITY_USE_LLM` | `true` | Ask the model for column hints in the quality step. |
| `RECOMMENDATIONS_USE_LLM` | `true` | Let the model reword the recommendation reasons. |
| `DASHBOARD_USE_LLM` | `true` | Ask the model which columns a dashboard should use when the rules cannot tell. |
| `ASSISTANT_PRIVACY_MODE` | `false` | Keep cell values out of the chatbot prompt. |

Run the backend from inside `backend/`, because the modules import each other by top-level name:

```bash
uvicorn main:app --reload
```

The API is on `http://localhost:8000`, with a health check at `/health` and interactive documentation at `/docs`.

Without a model key the app still starts and the rule-based parts work: upload, profiling, quality scoring, cleaning recommendations (without the AI wording), Explore and the Dashboard. The chatbot needs a working provider and returns an error without one. Setting the three `*_USE_LLM` flags to `false` skips the AI calls deliberately.

### Frontend setup

```bash
cd frontend
npm install
npm run dev
```

The app opens on `http://localhost:5173`. Requests go to `http://localhost:8000` unless `VITE_API_URL` is set in `frontend/.env`:

```
VITE_API_URL=http://localhost:8000
```

### Tests

```bash
cd backend
pytest tests
```

## Project structure

```
DataPilot/
├── backend/
│   ├── main.py                  FastAPI app, router registration, CORS
│   ├── database.py              SQLAlchemy engine and session, small column migrations
│   ├── models.py                datasets, quality reports, recommendations, cleaning steps, chat messages
│   ├── storage.py               paths for the original, raw and cleaned files (backend/data/)
│   ├── ingestion/               upload validation, CSV and Excel reading, dataset list and delete
│   ├── profiling/               column profile, column roles, quality checks and score
│   ├── cleaning/                recommendations, transformations, executor, before and after summary
│   ├── analytics/               statistics, distributions, correlations, trends, insights
│   ├── dashboards/              role detection, AI hints, KPI and chart builder
│   ├── ai_assistant/            question parsing, SQL generation and guard, DuckDB runner, root cause
│   ├── reports/                 cleaned CSV and Excel export, report workbook
│   ├── llm/                     Gemini and Groq adapters, fallback chain, settings
│   ├── verification/            standalone verification scripts
│   ├── verify_*.py              manual check scripts for cleaning, dashboards, recommendations
│   └── tests/                   pytest suite
├── frontend/
│   └── src/
│       ├── App.jsx              step navigation, dataset state, which steps are unlocked
│       ├── stepsConfig.jsx      the six step titles and subtitles
│       ├── steps/               Upload, Quality, Clean, Explore, Dashboard, Chat
│       ├── components/          sidebar, dataset list, recommendation card, dashboard parts
│       └── api.js               every backend call in one place
└── data_generator/
    ├── generate_sales_demo.py   builds the demo file and the answer key
    ├── sales_demo.csv           the demo dataset
    └── planted_issues.json      the answer key
```
