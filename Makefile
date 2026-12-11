# Ops Copilot: every step is one command.
# Shortcut commands: for example, 'make data' runs the right Python command for you.
# (Windows users without make can run the commands shown after each target directly.)
PY ?= .venv/bin/python
PIP ?= .venv/bin/pip

.PHONY: help setup data mas index serve ui demo test eval eval-retrieval ask clean

help:
	@echo "make setup           create .venv and install (with dev extras)"
	@echo "make data            generate the synthetic SQLite data set (data/ops.db)"
	@echo "make mas             download the public MAS guidance PDFs into data/mas/"
	@echo "make index           chunk the docs and upsert them to the Pinecone integrated index"
	@echo "make serve           run the API on http://localhost:8000 (docs at /docs)"
	@echo "make ui              run the chat page on http://localhost:8501 (start make serve first)"
	@echo "make demo            start the API and the chat page together, open the browser"
	@echo "make test            run pytest (Claude is mocked: costs nothing)"
	@echo "make eval            run the 25-question eval and print the results table"
	@echo "make eval-retrieval  recall@5 only, no Claude calls"
	@echo 'make ask Q="..."     ask one question from the terminal'

setup:
	python3 -m venv .venv
	$(PIP) install -q --upgrade pip
	$(PIP) install -q -e ".[dev,ui]"
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example: add your API keys")

data:
	$(PY) -m ops_copilot.generate_data

mas:
	$(PY) -m ops_copilot.fetch_mas

index:
	$(PY) -m ops_copilot.ingest --reset

serve:
	$(PY) -m uvicorn ops_copilot.api:app --host 0.0.0.0 --port 8000 --reload

ui:
	$(PY) -m streamlit run ui/app.py

# One command for the whole demo: API + chat page, Ctrl+C stops both.
demo:
	$(PY) -m ops_copilot.demo

test:
	$(PY) -m pytest -q

eval:
	$(PY) eval/run_eval.py

eval-retrieval:
	$(PY) eval/run_eval.py --retrieval-only

ask:
	$(PY) -m ops_copilot.cli "$(Q)"

clean:
	rm -rf data/ops.db logs eval/results .pytest_cache
