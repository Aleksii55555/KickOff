# KickOff website in a container.
# Ollama (for the rules search) stays on the host computer, see docker-compose.yml.
FROM python:3.12-slim

WORKDIR /app

# Print logs immediately and in UTF-8 (Cyrillic field names).
ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8

# Dependencies first: this layer is cached, so changing the code does not
# reinstall everything.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8501

# Create the test data on the first start (when there is no database yet),
# then start the website.
CMD ["sh", "-c", "[ -f data/kickoff.db ] || python seed.py; exec streamlit run app.py --server.address=0.0.0.0 --server.port=8501 --server.headless=true"]
