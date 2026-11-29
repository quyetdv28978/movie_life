"""srt2speech: synthesize a timestamp-synced speech track from subtitles."""

import warnings
from importlib.metadata import PackageNotFoundError, version

# pydub (unmaintained) ships non-raw regex strings that emit SyntaxWarning on
# Python 3.12+ when its modules are compiled at import time. Filter them here,
# before any submodule pulls pydub in.
warnings.filterwarnings("ignore", category=SyntaxWarning, message="invalid escape sequence")

try:
    __version__ = version("srt2speech")
except PackageNotFoundError:  # running from a source tree without an install
    __version__ = "0+unknown"
