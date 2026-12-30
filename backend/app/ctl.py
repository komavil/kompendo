# SPDX-License-Identifier: AGPL-3.0-or-later
"""kompendo-ctl (installé dans l'image : /usr/local/bin/kompendo-ctl) : secours du compte administrateur.

    docker exec kompendo kompendo-ctl enroll-code [--new]
    docker exec kompendo kompendo-ctl reset-admin
    docker exec kompendo kompendo-ctl version
"""
import sys
from pathlib import Path

from ksocle.admin.ctl import secours

# app.main n'est jamais importé ici : il ouvrirait et migrerait les bases, dans une commande au délai court
if __name__ == "__main__":
    sys.exit(secours("kompendo", str(Path(__file__).with_name("main.py"))))
