# ProjectPulse-AI

A planned agentic retrieval-augmented generation system for answering project questions with traceable evidence from live GitHub activity and project documents.

The local demo ranks passages from three fictional Project Beacon documents using MiniLM and cosine similarity.

## Local setup on Windows

From the repository root in PowerShell, use Python 3.12.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -c "import numpy, sentence_transformers; print(numpy.__version__, sentence_transformers.__version__)"
~~~

The import check requires no model download or credentials. See [progress](PROGRESS.md) and [architecture decisions](ARCHITECTURE.md).

## Run retrieval

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m backend.demo_retrieval
~~~

The first demo run needs access to sentence-transformers/all-MiniLM-L6-v2 or a cached copy. For offline use with cached weights, set $env:HF_HUB_OFFLINE="1" in PowerShell.

## Ask Project Beacon with Gemini

Run the setup above, then use PowerShell from the repository root. If you have no .env yet, copy .env.example to .env. Set GEMINI_API_KEY and GEMINI_MODEL privately in that file or in your environment. Environment variables take precedence. Use a Gemini model ID available to your account. Never commit .env.

~~~powershell
# Build the index once if it is empty
.\.venv\Scripts\python.exe -m backend.demo_vector_store
# Start the interactive session
.\.venv\Scripts\python.exe -m backend.demo_rag
~~~

Ask "When is the code freeze?" and type exit to quit. Each question sends the question and up to three retrieved passages to Gemini and may consume quota. Only use documents you can share. The CLI maps citations such as [S1] to source chunks. Check the cited text for accuracy.

Run .\.venv\Scripts\python.exe -m unittest discover -s tests for offline tests. Gemini responses are mocked.
