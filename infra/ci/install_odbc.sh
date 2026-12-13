#!/usr/bin/env bash
# Install Microsoft ODBC Driver 18 for SQL Server on a GitHub ubuntu runner (owner: DE Manager, #160).
# tests/integration connect to the Fabric SQL analytics endpoint with pyodbc; ubuntu-latest does not ship the driver
# (Test gate of release #158 failed: "Can't open lib 'ODBC Driver 18 for SQL Server'", run 49033785797).
# Adds the Microsoft package repo only if the runner does not have it yet (a second entry makes apt fail on Signed-By).
set -euo pipefail

if ! grep -rqs "packages.microsoft.com/ubuntu" /etc/apt/sources.list /etc/apt/sources.list.d/; then
  curl -fsSL -o /tmp/ms-prod.deb "https://packages.microsoft.com/config/ubuntu/$(lsb_release -rs)/packages-microsoft-prod.deb"
  sudo dpkg -i /tmp/ms-prod.deb
fi
sudo apt-get update -q
sudo ACCEPT_EULA=Y apt-get install -y -q msodbcsql18 unixodbc-dev
odbcinst -q -d -n "ODBC Driver 18 for SQL Server"
