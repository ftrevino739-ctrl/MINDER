#!/bin/sh
# Reproducible MINDER install for Fedora. Does not download local models.
set -eu
cd "$(dirname "$0")/.."
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python setup.py
echo "Listo. Arranca con: .venv/bin/python main.py"
