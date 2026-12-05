import os
from pathlib import Path

from protean import Domain

Path(__file__).with_suffix(".env").write_text(os.environ.get("PROTEAN_ENV", "<unset>"))

domain = Domain(name="EnvRecording")
