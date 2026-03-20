import logging
import sys
from datetime import datetime
from pathlib import Path
from io import StringIO

_buffer = StringIO()
_log_dir = None

def setup_logger(log_dir="logs", level="INFO"):
    global _log_dir
    _log_dir = Path(log_dir)
    _log_dir.mkdir(exist_ok=True)

    logger = logging.getLogger("quickapply")
    logger.setLevel(getattr(logging, level.upper()))
    logger.handlers.clear()

    fmt = logging.Formatter(
        "[%(asctime)s] %(levelname)-8s %(name)s | %(message)s",
        datefmt="%H:%M:%S"
    )

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    logger.addHandler(console)

    buffer_handler = logging.StreamHandler(_buffer)
    buffer_handler.setFormatter(fmt)
    logger.addHandler(buffer_handler)

    return logger

def dump_logs():
    if _log_dir is None:
        return
    date_str = datetime.now().strftime("%Y-%m-%d")
    log_file = _log_dir / f"{date_str}.log"
    contents = _buffer.getvalue()
    if not contents.strip():
        return
    with open(log_file, "a") as f:
        f.write(contents)
    logging.getLogger("quickapply").info(f"Logs written to {log_file}")

def get_logger(name=None):
    base = "quickapply"
    if name:
        base = f"quickapply.{name}"
    return logging.getLogger(base)
