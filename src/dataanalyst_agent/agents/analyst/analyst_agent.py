import re
from dotenv import load_dotenv
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from dataanalyst_agent.models import get_model
import pandas as pd
from .prompt import SYSTEM_PROMPT
from dataanalyst_agent.sandbox.docker_sandbox import SandBox
import json
from dataanalyst_agent.pipeline.schemas import SubAgentOutput, AnalysisCode, BatchAnalysisCode
from .guardrails import validate_result
load_dotenv()


FOOTER = """
import json

if "fig" in globals() and fig is not None:
    fig.layout.template = None
    fig_json = json.loads(fig.to_json())
else:
    fig_json = None

__res__ = {
    "figure": fig_json,
    "facts": facts if "facts" in globals() else {}
}
print("__RESULT__" + json.dumps(__res__))
"""

BATCH_RUNNER = """
import json, traceback
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

_BASE_DF = pd.read_csv("/data/data.csv")
_ORIG_READ = pd.read_csv

def _cached_read(path, *args, **kwargs):
    if str(path) != "/data/data.csv":
        return _ORIG_READ(path, *args, **kwargs)
    df = _BASE_DF[list(kwargs["usecols"])] if kwargs.get("usecols") else _BASE_DF
    return (df.head(kwargs["nrows"]) if kwargs.get("nrows") else df).copy()

pd.read_csv = _cached_read

for _qid, _code in __SCRIPTS_JSON__.items():
    _ns = {"pd": pd, "np": np, "px": px, "go": go}
    try:
        exec(_code, _ns)
        _fig = _ns.get("fig")
        if _fig is not None:
            _fig.layout.template = None
            _fig_json = json.loads(_fig.to_json())
        else:
            _fig_json = None
        _res = {"figure": _fig_json, "facts": _ns.get("facts") or {}}
        Path(f"/out/{_qid}.json").write_text(json.dumps(_res), encoding="utf-8")
    except Exception:
        Path(f"/out/{_qid}_err.json").write_text(json.dumps({"error": traceback.format_exc()[-2000:]}), encoding="utf-8")
"""


class AnalystAgent:
    """
    Agent that generates Python analysis code, runs it in a Docker sandbox,
    and iteratively self-corrects based on errors.
    """
    def __init__(self, model=None, sandbox: SandBox | None = None):

        self.model = model or get_model()
        self.structured_model = self.model.with_structured_output(AnalysisCode)
        self.batch_structured_model = self.model.with_structured_output(BatchAnalysisCode)

        self.sandbox = sandbox or SandBox()

        self.prompt = ChatPromptTemplate.from_messages([
            SystemMessage(content=SYSTEM_PROMPT),
            ("human", "{schema}\n\n## Your question\n{question}\nSuggested chart: {chart_hint}\nUse columns: {columns}\nHint: {hint}"),
        ])
        self.batch_prompt = ChatPromptTemplate.from_messages([
            SystemMessage(content=SYSTEM_PROMPT),
            (
                "human",
                "{schema}\n\nYou MUST return EXACTLY {count} items in `items`—one for EACH qid: {qids}. "
                "Do NOT skip or omit any question. Every script must define both `fig` and `facts` cleanly.\n{questions_block}",
            ),
        ])

        self.footer = FOOTER

    def clean_code(self, code: str) -> str:
        m = re.search(r"```(?:python)?\s*(.*?)```", code, re.DOTALL)
        return (m.group(1) if m else code).strip()

    def _validate_payload(self, data: dict) -> dict:
        if data.get("figure") is None:
            raise ValueError("`fig` was not defined. Build a Plotly figure named `fig`.")

        if isinstance(data["figure"], dict) and "layout" in data["figure"]:
            data["figure"]["layout"].pop("template", None)

        facts = data.get("facts")
        if not isinstance(facts, dict) or not facts.get("answer"):
            raise ValueError("`facts` must be a dict with a non-empty 'answer'.")

        val_error = validate_result(data["figure"], facts)
        if val_error:
            raise ValueError(val_error)

        return data

    def parse_result(self, stdout: str) -> dict:
        for line in stdout.splitlines():
            if line.startswith("__RESULT__"):
                return self._validate_payload(json.loads(line.replace("__RESULT__", "", 1)))
        raise ValueError("No __RESULT__ line found in sandbox output")

    def make_output(self, item: dict, **overrides) -> SubAgentOutput:
        data = {
            "question": item.get("question") or item.get("query") or "",
            "columns": item.get("required_cols") or [],
            "success": False,
            "code": None,
            "figure": None,
            "facts": None,
            "attempts": 1,
            "error": None,
            "chart_hint": item.get("chart_hint"),
        }
        data.update(overrides)
        return SubAgentOutput(**data)

    def _run_batch_item(self, qid: str, item: dict, code: str | None, out_files: dict, stderr: str) -> SubAgentOutput:
        if not code:
            return self.make_output(item, error="Missing script in batch response")
        payload = out_files.get(f"{qid}.json")
        if payload is None:
            err = (out_files.get(f"{qid}_err.json") or {}).get("error") or stderr[-1000:] or "No output file produced"
            return self.make_output(item, code=code, error=err)
        try:
            data = self._validate_payload(payload)
            return self.make_output(item, success=True, code=code, figure=data["figure"], facts=data["facts"])
        except Exception as e:
            return self.make_output(item, code=code, error=f"Output problem: {e}")

    def analysis_batch_worker(
        self,
        batch_items: list[tuple[str, dict]],
        csv_path: str,
        full_schema: str,
    ) -> dict[str, SubAgentOutput]:
        """Generate and run scripts for a batch of questions inside one Docker container."""
        q_lines = [
            f"- qid={qid} | question={item.get('question') or item.get('query') or ''} "
            f"| columns={item.get('required_cols') or []} | chart_hint={item.get('chart_hint') or 'auto'} "
            f"| hint={item.get('analysis_hint') or 'None'}"
            for qid, item in batch_items
        ]
        qids_str = ", ".join(qid for qid, _ in batch_items)
        messages = self.batch_prompt.format_messages(
            schema=full_schema,
            count=len(batch_items),
            qids=qids_str,
            questions_block="\n".join(q_lines),
        )

        try:
            reply = self.batch_structured_model.invoke(messages)
        except Exception as e:
            return {qid: self.make_output(item, error=f"Batch LLM/parsing error: {e}") for qid, item in batch_items}

        raw_codes = [c for s in reply.items if (c := self.clean_code(s.code))]
        scripts = {s.qid.strip().lower(): c for s in reply.items if (c := self.clean_code(s.code))}
        expected_qids = [qid.lower() for qid, _ in batch_items]
        if any(q not in scripts for q in expected_qids) and len(raw_codes) == len(batch_items):
            scripts = dict(zip(expected_qids, raw_codes))
        if not scripts:
            return {qid: self.make_output(item, error="Batch returned no scripts") for qid, item in batch_items}

        runner_code = BATCH_RUNNER.replace("__SCRIPTS_JSON__", json.dumps(scripts))
        res = self.sandbox.run_code_in_sandbox(
            code=runner_code, footer="", csv_path=csv_path, timeout=60, collect_out_files=True
        )
        out_files = res.get("out_files") or {}
        stderr = res.get("stderr", "")
        return {qid: self._run_batch_item(qid.lower(), item, scripts.get(qid.lower()), out_files, stderr) for qid, item in batch_items}


    def analysis_worker(
        self,
        plan: dict,
        csv_path: str,
        max_attempts: int = 3,
        full_schema: str | None = None,
    ) -> SubAgentOutput:

        question_text = plan.get("question") or plan.get("query") or ""
        chart_hint = plan.get("chart_hint")
        raw_columns = plan.get("required_cols") or []

        sample_df = pd.read_csv(csv_path, nrows=2)
        columns = [c for c in raw_columns if c in sample_df.columns]
        if not columns:
            return self.make_output(plan, attempts=0, error=f"None of the planned columns exist in CSV: {raw_columns}")

        schema = full_schema if full_schema is not None else sample_df[columns].dtypes.to_string()

        messages = self.prompt.format_messages(
            schema=schema,
            question=question_text,
            columns=columns,
            chart_hint=chart_hint or "Pick the best fit chart according to question",
            hint=plan.get("analysis_hint") or "None",
        )

        last_error = ""
        code = None

        for attempt in range(1, max_attempts + 1):
            try:
                reply = self.structured_model.invoke(messages)
            except Exception as e:
                last_error = f"LLM generation/parsing error: {e}"
                messages.append(
                    HumanMessage(
                        f"Your previous response could not be parsed ({e}). "
                        "Return valid structured output with a complete Python script in `code`."
                    )
                )
                continue
            code = self.clean_code(reply.code)
            if not code:
                last_error = "empty code"
                messages += [HumanMessage("Return the full script in the `code` field as plain Python.")]
                continue

            res = self.sandbox.run_code_in_sandbox(
                code=code,
                footer=self.footer,
                csv_path=csv_path,
                timeout=30,
            )

            if res["exit_code"] == 0:
                try:
                    data = self.parse_result(res["stdout"])
                    return self.make_output(
                        plan,
                        columns=columns,
                        success=True,
                        code=code,
                        figure=data["figure"],
                        facts=data["facts"],
                        attempts=attempt,
                    )
                except Exception as e:
                    last_error = f"Output problem: {e}"
            else:
                last_error = res["stderr"][-2000:]

            if res["exit_code"] == 137:
                hint = "It was killed for exceeding the memory limit. Aggregate before plotting and avoid huge merges or copies." 
            else:
                hint =  "" 

            messages += [
                    AIMessage(content=f"```python\n{code}\n```"),
                    HumanMessage(f"{last_error}{hint}\nReturn the full corrected script in the `code` field."),
                ]

        
        return self.make_output(
            plan,
            columns=columns,
            code=code,
            attempts=max_attempts,
            error=last_error or "Max attempts exceeded",
        )
