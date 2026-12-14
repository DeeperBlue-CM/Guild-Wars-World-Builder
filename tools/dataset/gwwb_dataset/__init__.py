"""GWWB session datasets, milestone D1: offline, deterministic episode and window extraction.

Reads gwwb-session v1 sessions through the session reader only. No game, host,
recorder or network dependency. Standard library only.
"""

EXTRACTOR = "gwwb-dataset/0.1.0"
DATASET_FORMAT = "gwwb-dataset"
DATASET_VERSION = 1


class DatasetError(ValueError):
    """A source or a derived record failed validation. Messages never echo source content."""
