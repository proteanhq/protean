"""Start the recorder in every Python process of a test map run.

The run puts this folder on `PYTHONPATH`, so Python imports this file as each
process starts, including each process that a test starts.
"""

import protean_map_recorder

protean_map_recorder.start_from_environment()
