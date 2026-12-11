"""Ids shared by the API and the worker without importing PatternLab."""

# The journey id the API uses for a dashboard-started PatternLab scenario run. The
# worker builds that journey for the run's scenario instead of reading a file.
SCENARIO_JOURNEY_ID = "pl-dev-scenario"
