"""Source ingestion and analysis for ScoreFlow."""

from .analyzer import SourceAnalysisError, SourceAnalyzerConfig, analyze_source
from .models import PageAnalysis, SourceAnalysis, SourceFormat, StaffGroupCandidate

__all__ = [
    "PageAnalysis",
    "SourceAnalysis",
    "SourceAnalysisError",
    "SourceAnalyzerConfig",
    "SourceFormat",
    "StaffGroupCandidate",
    "analyze_source",
]
