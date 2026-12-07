"""
ragleap-rag — Drop-in Flask web API.

A minimal, copy-paste-ready web server exposing /ingest and /ask
endpoints — the fastest way to turn ragleap-rag into a working web
service. For an async/production setup, the same RagLeap object works
identically inside FastAPI (just swap Flask's request handling for
FastAPI's, the rag.* calls don't change at all).

Setup:
    pip install ragleap-rag flask

Run:
    python 04_flask_web_api.py
    # then, in another terminal:
    curl -X POST http://localhost:5000/ingest -F "file=@yourdoc.txt"
    curl -X POST "http://localhost:5000/ask?question=your+question+here"
"""
from flask import Flask, request, jsonify
from ragleap import RagLeap, ProviderConfig, EmbeddingConfig

GEMINI_API_KEY = "your-gemini-api-key-here"
DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/postgres"

app = Flask(__name__)

rag = RagLeap(
    database_url=DATABASE_URL,
    embedder=EmbeddingConfig(provider="gemini", model="models/gemini-embedding-001", api_key=GEMINI_API_KEY),
    primary=ProviderConfig(provider="gemini", model="gemini-3.6-flash", api_key=GEMINI_API_KEY),
)
rag.init_schema()


@app.route("/ingest", methods=["POST"])
def ingest():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "No file provided"}), 400
    try:
        result = rag.ingest(file.filename, file.read())
        return jsonify({"document_id": result.document_id, "chunks_stored": result.chunks_stored})
    except Exception:
        # Log the real error on the server; never send exception text back to the caller.
        app.logger.exception("ingest failed")
        return jsonify({"error": "Ingest failed. See the server log."}), 500


@app.route("/ask", methods=["POST"])
def ask():
    question = request.args.get("question", "")
    if not question.strip():
        return jsonify({"error": "Question cannot be empty"}), 400
    try:
        answer = rag.ask(question)
        return jsonify(answer)
    except Exception:
        app.logger.exception("ask failed")
        return jsonify({"error": "Question failed. See the server log."}), 500


if __name__ == "__main__":
    # Do not turn on Flask's debug mode here: its debugger lets anyone who can reach the port run code.
    # For production use a WSGI server such as gunicorn instead of app.run().
    app.run(port=5000)
