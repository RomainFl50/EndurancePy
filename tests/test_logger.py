"""Log level names."""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest

from endurancepy import logger


@pytest.fixture(autouse=True)
def _restore() -> Iterator[None]:
    level, handlers = logger.LOGGER.level, list(logger.LOGGER.handlers)
    handler = logger._console_handler
    yield
    logger.LOGGER.setLevel(level)
    logger.LOGGER.handlers[:] = handlers
    logger._console_handler = handler


@pytest.mark.parametrize("level", ["info", "INFO", " Info ", logging.INFO])
def test_level_names_in_any_case(level: int | str) -> None:
    logger.set_log_level(level)
    assert logger.LOGGER.level == logging.INFO


def test_unknown_level_is_an_error() -> None:
    with pytest.raises(ValueError, match="Unknown level"):
        logger.set_log_level("loud")
