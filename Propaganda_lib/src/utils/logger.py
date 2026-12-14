import logging
import logging.handlers
import sys
from pathlib import Path

from .config_loader import config


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    level_name = config.get("logging.level", "INFO")
    logger.setLevel(getattr(logging, level_name, logging.INFO))

    formatter = logging.Formatter(
        fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    if config.get("logging.file.enabled", False):
        file_path = config.get("logging.file.path", "logs")
        Path(file_path).mkdir(parents=True, exist_ok=True)
        safe_name = name.replace(".", "_")
        file_handler = logging.handlers.RotatingFileHandler(
            filename=Path(file_path) / f"{safe_name}.log",
            maxBytes=config.get("logging.file.max_bytes", 10485760),
            backupCount=config.get("logging.file.backup_count", 5),
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger
