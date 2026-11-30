from langchain_core.output_parsers import PydanticOutputParser
import re
from dotenv import load_dotenv
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from dataanalyst_agent.models import get_model
import pandas as pd
from .prompt import SYSTEM_PROMPT
from dataanalyst_agent.sandbox.docker_sandbox import SandBox
import json
from dataanalyst_agent.pipeline.schemas import SubAgentOutput, AnalysisCode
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


class AnalystAgent:
    """
    Agent that generates Python analysis code, runs it in a Docker sandbox,
    and iteratively self-corrects based on errors.
    """
    def __init__(self, model=None, sandbox: SandBox | None = None):

        self.model = model or get_model()
        self.parser = PydanticOutputParser(pydantic_object=AnalysisCode)
        self.structured_model = self.model.with_structured_output(AnalysisCode)

        self.sandbox = sandbox or SandBox()
        
        self.prompt = ChatPromptTemplate.from_messages([
            SystemMessage(content=SYSTEM_PROMPT),
            ("human", "{schema}\n\n## Your question\n{question}\nSuggested chart: {chart_hint}\nUse columns: {columns}\n\n{format_instructions}"),
        ])

        self.footer = FOOTER    
        
    def clean_code(self, code: str) -> str:
        m = re.search(r"```(?:python)?\s*(.*?)```", code, re.DOTALL)
        return (m.group(1) if m else code).strip()

    def parse_result(self, stdout: str) -> dict:
        for line in stdout.splitlines():
            if line.startswith("__RESULT__"):
                data = json.loads(line.replace("__RESULT__", "", 1))

                if data.get("figure") is None:
                    raise ValueError("`fig` was not defined. Build a Plotly figure named `fig`.")

                # Ensure layout.template is clean (Streamlit applies its own theme)
                if isinstance(data["figure"], dict) and "layout" in data["figure"]:
                    data["figure"]["layout"].pop("template", None)

                facts = data.get("facts")
                if not isinstance(facts, dict) or not facts.get("answer"):
                    raise ValueError("`facts` must be a dict with a non-empty 'answer'.")

                # Guardrail: check figure traces, size, and facts quality
                val_error = validate_result(data["figure"], facts)
                if val_error:
                    raise ValueError(val_error)

                return data
        raise ValueError("No __RESULT__ line found in sandbox output")


    def analysis_worker(self, plan: dict, csv_path: str, max_attempts: int = 3) -> SubAgentOutput:

        question_text = plan.get("question") or plan.get("query") or ""
        chart_hint = plan.get("chart_hint")
        raw_columns = plan.get("required_cols") or []

        sample_df = pd.read_csv(csv_path, nrows=2)
        columns = [c for c in raw_columns if c in sample_df.columns]
        if not columns:
            return SubAgentOutput(
                question=question_text,
                columns=raw_columns,
                success=False,
                code=None,
                attempts=0,
                figure=None,
                facts=None,
                error=f"None of the planned columns exist in CSV: {raw_columns}",
                chart_hint=chart_hint,
            )

        schema = sample_df[columns].dtypes.to_string()

        messages = self.prompt.format_messages(
            schema=schema,
            question=question_text,
            columns=columns,
            chart_hint=chart_hint or "Pick the best fit chart according to question",
            format_instructions=self.parser.get_format_instructions()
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
                    return SubAgentOutput(
                        question=plan.get("question") or plan.get("query"),
                        columns=columns,
                        success=True,
                        code=code,
                        figure=data["figure"],
                        facts=data["facts"],
                        attempts=attempt,
                        error=None,
                        chart_hint=chart_hint,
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

        
        return SubAgentOutput(
            question=question_text,
            columns=columns,
            success=False,
            code=code,
            attempts=max_attempts,
            figure=None,   
            facts=None,  
            error=last_error or "Max attempts exceeded",
            chart_hint=chart_hint,
        )
