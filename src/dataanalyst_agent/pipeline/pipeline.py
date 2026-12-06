
# one llm can dio multiple questions so it will reduce the llm cost
# dashboard should be better cleaner insights just like the power bi dashboard

# planner 
# planner.plan questions()x`s`
# every calass should be like this 


import json
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from dotenv import load_dotenv

from dataanalyst_agent.config import read_config_file
from dataanalyst_agent.models import get_model
from dataanalyst_agent.agents.analyst.analyst_agent import AnalystAgent
from dataanalyst_agent.agents.planner import PlannerAgent
from dataanalyst_agent.agents.SynthesizerAgent import SynthesizerAgent
from dataanalyst_agent.pipeline.metrics import TokenUsageTracker
from dataanalyst_agent.logger import logger

load_dotenv()


class AnalystDashboardPipeline:
    """Run sub-agents and return the final dashboard code ready to post on UI."""

    def __init__(self, run_id: str, csv_path: str | Path, target_column: str | None = None):
        self.tracker = TokenUsageTracker()
        planner_model = get_model(reasoning_effort="high")
        worker_model = get_model(reasoning_effort="low")

        self.planner = PlannerAgent(model=planner_model)
        self.agent = AnalystAgent(model=worker_model)
        self.synthesizer = SynthesizerAgent(model=get_model(reasoning_effort="low", model_name="google/gemini-3.5-flash-lite"))

        for agent in (self.planner, self.agent, self.synthesizer):
            agent.structured_model = agent.structured_model.with_config({"callbacks": [self.tracker]})
        self.agent.batch_structured_model = self.agent.batch_structured_model.with_config(
            {"callbacks": [self.tracker]}
        )
        self.target_column = target_column

        config = read_config_file()
        pipe_cfg = config.get("pipeline", {})

        self.max_workers = int(pipe_cfg.get("max_workers", 8))
        self.batch_size = int(pipe_cfg.get("batch_size", 3))
        self.output_filename = pipe_cfg.get("output_filename", "final_output.json")

        csv_file = Path(csv_path).resolve()
        if not csv_file.exists():
            raise FileNotFoundError(f"CSV file not found: {csv_file}")

        self.csv_path = str(csv_file)
        self.csv_name = csv_file.stem
        self.run_id = run_id
        self.run_dir = csv_file.parent

    def _save_code_to_final_dir(self, results: list) -> Path:
        """Saves all results into final_output.json keyed by q1, q2..."""
        file_path = self.run_dir / self.output_filename

        questions_dict = {
            f"q{i}": r.model_dump() if hasattr(r, "model_dump") else r
            for i, r in enumerate(results, 1)
        }
        
        for q in questions_dict.values():
            if isinstance(q.get("figure"), dict) and "layout" in q["figure"]:
                q["figure"]["layout"].pop("template", None)
        
        payload = {
            "run_id": self.run_id,
            "dataset": self.csv_name,
            "total_questions": len(results),
            "successful": sum(1 for r in results if getattr(r, "success", False)),
            "questions": questions_dict,
        }

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

        insights = self.synthesizer.synthesize(file_path, target_col=self.target_column)
        if insights:
            payload["executive_insights"] = insights.model_dump()
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)

        return file_path, payload

    def run_all_questions(self, plan: list[dict], full_schema: str | None = None) -> dict:
        schema = full_schema or pd.read_csv(self.csv_path, nrows=2).dtypes.to_string()
        indexed = [
            (f"q{i}", item.model_dump() if hasattr(item, "model_dump") else item)
            for i, item in enumerate(plan, 1)
        ]
        batches = [indexed[i:i + self.batch_size] for i in range(0, len(indexed), self.batch_size)]
        results_by_qid: dict = {}

        def _short_err(err: str | None) -> str:
            lines = [l.strip() for l in (err or "Unknown error").splitlines() if l.strip()]
            idx = next(
                (i for i in range(len(lines) - 1, -1, -1) if "Error:" in lines[i] or "Exception:" in lines[i]),
                len(lines) - 1,
            )
            return " ".join(lines[idx:idx + 2])[:200] if lines else "Unknown error"

        def _run_batch(args):
            idx, batch = args
            if 0 < idx <= self.max_workers:
                time.sleep((idx - 1) * 0.3)
            logger.info(f"-> [Batch {idx + 1}/{len(batches)}] Running {len(batch)} questions...")
            try:
                batch_out = self.agent.analysis_batch_worker(batch, self.csv_path, full_schema=schema)
            except Exception as e:
                logger.exception("Batch crashed unexpectedly")
                batch_out = {qid: self.agent.make_output(item, error=f"Batch crash: {e}") for qid, item in batch}
            passed = sum(1 for r in batch_out.values() if r.success)
            logger.info(f"<- [Batch {idx + 1}/{len(batches)}] {passed}/{len(batch)} passed")
            for qid, r in batch_out.items():
                if not r.success:
                    logger.warning(f"  [{qid}] batch failed: {_short_err(r.error)}")
                    logger.debug(f"  [{qid}] full batch error:\n{r.error}")
            return batch_out

        def _retry_one(args):
            qid, item = args
            try:
                res = self.agent.analysis_worker(item, self.csv_path, max_attempts=2, full_schema=schema)
                res.attempts += 1
                status = "[PASS]" if res.success else f"[FAIL] ({_short_err(res.error)[:150]})"
                logger.info(f"  [{qid}] retry {status} (Attempts: {res.attempts})")
                return qid, res
            except Exception as e:
                logger.exception(f"Retry crashed for {qid}")
                return qid, self.agent.make_output(item, error=f"Retry crash: {e}")

        indexed_batches = list(enumerate(batches))
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            if indexed_batches:
                logger.info("Warming up KV cache with Batch 1...")
                results_by_qid.update(_run_batch(indexed_batches[0]))
            if len(indexed_batches) > 1:
                for batch_out in executor.map(_run_batch, indexed_batches[1:]):
                    results_by_qid.update(batch_out)

            failed = [(qid, item) for qid, item in indexed if not results_by_qid[qid].success]
            if failed:
                logger.info(f"Retrying {len(failed)} failed question(s) individually...")
                for qid, res in executor.map(_retry_one, failed):
                    results_by_qid[qid] = res

        results = [results_by_qid[qid] for qid, _ in indexed]
        saved_file, payload = self._save_code_to_final_dir(results)

        return {
            "run_id": self.run_id,
            "file_path": str(saved_file),
            "data": payload,
        }
    

    def run(self, target_column: str | None = None) -> dict:
        """End-to-end execution: plans questions using PlannerAgent and executes sandbox analysis."""
        target = target_column or self.target_column
        if not target:
            raise ValueError("target_column must be specified at initialization or passed to run().")

        self.agent.sandbox.reset()
        start_time = time.perf_counter()
        logger.info(f"Step 1: Planner is analyzing profile for target='{target}'...")
        df = pd.read_csv(self.csv_path)
        full_schema = df.dtypes.to_string()
        plan = self.planner.plan(df=df, target=target)
        logger.info(f"Step 1 Complete: Planner generated {len(plan.questions)} questions.")

        logger.info(f"Step 2: Running Pipeline across {self.max_workers} Docker workers...")
        output = self.run_all_questions(plan.questions, full_schema=full_schema)

        logger.info(self.tracker.format_summary(time.perf_counter() - start_time))
        logger.info(self.agent.sandbox.summary())
        return output


if __name__ == "__main__":
    csv_file = Path("data/churn-bigml-80.csv").resolve()
    if not csv_file.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_file}")

    pipeline = AnalystDashboardPipeline(run_id="exp_run_01", csv_path=csv_file, target_column="Churn")
    output = pipeline.run()

    logger.info(f"Pipeline Complete! {output['data']['successful']}/{output['data']['total_questions']} successful. Saved to {output['file_path']}")

