# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""PyInstaller entry point / run-from-source launcher."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from serial_bridge.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
