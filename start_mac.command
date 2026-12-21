#!/bin/bash
set -e
cd "$(dirname "$0")"
export PATH="/Library/Frameworks/Python.framework/Versions/3.11/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

py=".venv-macos/bin/python"
if [ ! -x "$py" ]; then
    for cmd in python3.11 python3.12 python3.13 python3; do
        if "$cmd" -c 'import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 13)))' 2>/dev/null; then
            "$cmd" -m venv .venv-macos
            break
        fi
    done
    if [ ! -x "$py" ]; then
        echo "Установите Python 3.11 с https://www.python.org/downloads/macos/ и повторите запуск."
        exit 1
    fi
fi

if ! "$py" -c 'import streamlit, psycopg, plotly, pandas, jinja2' 2>/dev/null; then
    echo "Устанавливаю библиотеки. Нужен доступ к интернету."
    "$py" -m pip install -r requirements.txt
fi

echo "Если браузер не открылся, перейдите на http://127.0.0.1:8501"
exec "$py" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless false --browser.gatherUsageStats false
