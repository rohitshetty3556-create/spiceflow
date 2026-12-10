#!/bin/bash
cd "$HOME/SpiceFlow" || exit 1
source venv/bin/activate
streamlit run app.py
