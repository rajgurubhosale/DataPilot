# DataPilot: Autonomous Multi-Agent Data Analyst

[![Python 3.12](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.146+-009688.svg)](https://fastapi.tiangolo.com)
[![Docker](https://img.shields.io/badge/Docker-Sandbox%20Isolated-2496ED.svg)](https://www.docker.com/)
[![Streamlit](https://img.shields.io/badge/Streamlit-Interactive%20UI-FF4B4B.svg)](https://streamlit.io/)
[![Plotly](https://img.shields.io/badge/Plotly-Interactive%20Charts-3F4F75.svg)](https://plotly.com/)

**DataPilot** is an autonomous data analytics platform that transforms raw tabular data into executive business intelligence. It pairs a multi-agent orchestration pipeline with an isolated Docker sandbox to safely plan, code, execute, self-heal, and synthesize verified statistical findings into an interactive dashboard.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    A[(CSV dataset)] --> B[Planner agent]
    B --> C[Analyst workers]
    C -->|run code| D[Docker sandbox]
    D -->|error / retry| C
    D -->|facts + Plotly charts| E[Synthesizer agent]
    E --> F[Streamlit dashboard]
```

---

## ⚡ Core Features

- **📁 25MB CSV Dataset Upload**: Upload tabular datasets up to 25 MB with automatic schema inspection and optional target column selection.
- **⚡ Parallel Multi-Worker Sub-Agents**: Dispatches analyst sub-agents concurrently across a sliding-window ThreadPool to write and test analytical code in parallel.
- **🐳 Isolated Docker Sandbox**: Safely runs generated Python scripts inside locked-down, ephemeral containers with non-root access and resource limits.
- **🔄 Autonomous Self-Healing**: Automatically catches runtime tracebacks or errors, prompting sub-agents to correct their code on the fly.
- **🎯 Actionable Executive Insights**: Synthesizes verified numerical findings into a clean business brief—delivering an overall Verdict, top drivers, and next steps without hallucinations.
- **📊 Native Plotly Visualizations**: Serializes interactive Plotly figures directly to the dashboard with zero-rerun client tabs.

---


## 🚀 Quickstart

### 1. Prerequisites
- **Python 3.12+** (via [`uv`](https://github.com/astral-sh/uv) or `pip`)
- **Docker Desktop** running locally
- **Groq** API key (or OpenAI API key)

### 2. Setup
```bash
# Clone the repository
git clone https://github.com/rajgurubhosale/DataPilot.git
cd DataPilot

# Install dependencies
uv sync

# Build the execution sandbox container
docker build -t sandbox:latest src/dataanalyst_agent/sandbox
```

### 3. Environment Variables
Add your API key to `.env`:
```env
GROQ_API_KEY=your_groq_api_key_here
```

### 4. Run the Platform
Start the backend and frontend in separate terminals:

```bash
# Terminal 1: FastAPI Backend
uv run python -m dataanalyst_agent.backend.main

# Terminal 2: Streamlit Dashboard
uv run streamlit run src/dataanalyst_agent/frontend/app.py
```

Open `http://localhost:8501`, upload your dataset (CSV up to 25 MB), and view your automated executive analysis.

---

## 🗺️ Future Scope: Interactive BI Dashboard Upgrade

### Planned Views

| Tab | Purpose | Key Features |
| :--- | :--- | :--- |
| **1. Executive Dashboard** | Power BI-Style View | • **Top Bar:** Global filters (Date range, Category dropdowns) + Aggregation toggle (`Sum`, `Avg`, `Count`, `Median`).<br>• **KPI Strip:** 4–5 metric cards (e.g., Total Revenue, Avg Order Value, % Growth).<br>• **2x2 Chart Grid:** 4 interactive Plotly charts with click-to-cross-filter. |
| **2. Business Insights** | High-Impact Questions | • 5–8 auto-generated questions focused on revenue, cost, or churn.<br>• Structured cards: **Question → Chart → Key Finding → 1 Actionable Recommendation**. |
| **3. Ask DataPilot** | Sandboxed Q&A | • Custom Q&A chat running in isolated Docker sandboxes.<br>• Optional custom prompt/questions at upload to guide initial analysis.<br>• **"Pin to Dashboard"** button to save any custom chart directly into Tab 1. |
