#!/bin/bash

echo "Installing Python and pip..."

if ! command -v python3 >/dev/null 2>&1; then
  echo "Installing Python3..."
  sudo apt update
  sudo apt install -y python3
else
  echo "Python3 is already installed."
fi

if ! command -v pip3 >/dev/null 2>&1; then
  echo "Installing pip3..."
  sudo apt install -y python3-pip
else
  echo "pip3 is already installed."
fi

# The venv module needs the python3-venv package on Debian/Ubuntu; without it
# `python3 -m venv` produces a broken environment (no pip/activate) and the
# whole pipeline silently fails to install dependencies.
if ! python3 -m venv --help >/dev/null 2>&1 || ! python3 -c "import ensurepip" >/dev/null 2>&1; then
  echo "Installing python3-venv..."
  sudo apt install -y python3-venv || sudo apt install -y "python$(python3 -c 'import sys;print(f"{sys.version_info.major}.{sys.version_info.minor}")')-venv"
fi

python3 --version
pip3 --version
