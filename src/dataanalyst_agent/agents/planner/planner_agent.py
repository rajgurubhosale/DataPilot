from pydantic import BaseModel, Field
from typing import Literal
import io
from .planner_prompt import PLANNER_PROMPT
import pandas as pd
from dataanalyst_agent.models import get_model
from dotenv import load_dotenv

load_dotenv()

ChartHint = Literal["bar", "line", "scatter", "box", "histogram", "heatmap", "pareto"]


class Question(BaseModel):
    question: str
    required_cols: list[str]
    why_it_matters: str
    chart_hint: ChartHint = "bar"
    analysis_hint: str = Field(
        default="",
        description="Compute + plot + report instruction: exact calculation, chart/filter rule, and key numbers for facts",
    )


class Plan(BaseModel):
    questions: list[Question]


def read_feature_info(df: pd.DataFrame) -> dict:
    """Get dataset overview: sample rows, column types, missing-value % and
    unique counts per feature. Features flagged unreliable must not be analysed."""
    nan_limit = 10

    buf = io.StringIO()
    df.info(buf=buf)

    nan_pct = (df.isna().mean() * 100).round(1)
    unreliable = nan_pct[nan_pct > nan_limit].index.tolist()

    sample_values = {
        col: df[col].dropna().unique().tolist()[:15]
        for col in df.columns
        if df[col].nunique(dropna=True) <= 15
    }
    num_df = df.select_dtypes(include="number")
    numeric_summary = (
        num_df.agg(["min", "median", "max"]).round(2).to_dict()
        if not num_df.empty
        else {}
    )

    return {
        "sample_head": df.head(5).to_string(max_colwidth=30),
        "features_info": buf.getvalue(),
        "unique_counts": df.nunique().to_dict(),
        "sample_values": sample_values,
        "numeric_summary": numeric_summary,
        "unreliable_features": unreliable,
        "duplicate_rows": int(df.duplicated().sum()),
        "nan_pct": nan_pct.to_dict(),
    }


class PlannerAgent:
    """Generates a schema-validated set of analytical questions for a dataset."""

    def __init__(self, model=None):
        self.model = model or get_model()
        self.structured_model = self.model.with_structured_output(Plan)

    def plan(self, df: pd.DataFrame, target: str) -> Plan:
        """Profile the dataframe and return questions with valid schema columns."""
        profile = read_feature_info(df)
        prompt = PLANNER_PROMPT.format(
            description=profile,
            target_variable=target,
        )
        result = self.structured_model.invoke(prompt)

        valid_cols = set(df.columns)
        for q in result.questions:
            q.required_cols = [c for c in q.required_cols if c in valid_cols]
        result.questions = [q for q in result.questions if q.required_cols]

        return result


if __name__ == "__main__":
    sample_df = pd.read_csv(r"D:\DataAnalyst Agent\data\churn-bigml-80.csv")
    planner = PlannerAgent()
    plan = planner.plan(sample_df, target="Churn")

    for q in plan.questions:
        print(q.question)
        print(q.required_cols)
