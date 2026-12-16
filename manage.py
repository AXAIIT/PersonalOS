import os
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "personalos.settings")
    with ExitStack() as stack:
        if sys.argv[1:2] == ["test"]:
            # Settings create profile files; the finance registry snapshots rosters
            # during import. A per-test override of DATA_ROOT alone is too late.
            root = Path(stack.enter_context(TemporaryDirectory(prefix="personalos-tests-")))
            os.environ.update(PERSONALOS_PROFILE="test", PERSONALOS_HTTPS_HOST="", PERSONALOS_NO_KEYRING="1",
                              PERSONALOS_CHECKOUT_ROOT=str(root), PERSONALOS_DATA_ROOT=str(root / "profiles"))
            # Running tests from the deployment terminal must not reuse its live data keys.
            for name in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "ALPACA_HK_LIVE",
                         "TWELVE_DATA_API_KEY", "KOREA_DATA_SERVICE_KEY", "KOREA_ETF_DATA_SERVICE_KEY"):
                os.environ.pop(name, None)
        from django.core.management import execute_from_command_line

        execute_from_command_line(sys.argv)
