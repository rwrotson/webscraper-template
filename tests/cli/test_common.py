import os
import signal
import sys

import pytest
import typer

from scraper.cli.common import EXIT_TERMINATED, sigterm_unwinds

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is POSIX only")


def test_sigterm_ends_the_block_with_exit_143_and_restores_the_handler() -> None:
    before = signal.getsignal(signal.SIGTERM)

    with pytest.raises(typer.Exit) as error, sigterm_unwinds():
        os.kill(os.getpid(), signal.SIGTERM)

    assert error.value.exit_code == EXIT_TERMINATED
    assert signal.getsignal(signal.SIGTERM) is before
