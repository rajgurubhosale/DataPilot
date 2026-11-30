from .schemas import SubAgentOutput, PipelineOutput, AnalysisCode

__all__ = [
    "AnalystDashboardPipeline",
    "SubAgentOutput",
    "PipelineOutput",
    "AnalysisCode",
]


def __getattr__(name: str):
    if name == "AnalystDashboardPipeline":
        from .pipeline import AnalystDashboardPipeline

        return AnalystDashboardPipeline
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
