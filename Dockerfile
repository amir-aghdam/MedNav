# MedNav: API server and interface, with the public demo graph.
#   docker build -t mednav .
# Your own model server (vLLM, Ollama, ...):
#   docker run -p 8000:8000 -e MODEL=openai/gpt-oss-120b -e BASE_URL=http://host.docker.internal:8001/v1 mednav
# A hosted API with the server's key (PROVIDER: openai, gemini, openrouter, anthropic; key in its usual variable):
#   docker run -p 8000:8000 -e PROVIDER=anthropic -e MODEL=claude-opus-5-5 -e BASE_URL= -e ANTHROPIC_API_KEY=... mednav
# A public demo where visitors bring their own key (nothing is stored); serve it over HTTPS:
#   docker run -p 8000:8000 -e MODEL= -e BASE_URL= -e USER_MODELS=openai,anthropic,gemini,openrouter mednav
#   open http://localhost:8000
# To serve your own graph, build it with `mednav build-kb --graph <folder>` and set MEDNAV_KB_BUILD.
FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN npx -y pnpm@10.12.1 install --frozen-lockfile
COPY frontend ./
RUN npx -y pnpm@10.12.1 build

FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml README.md ./
COPY src ./src
COPY kb/demo ./kb/demo
RUN uv pip install --system --no-cache -e . && mednav build-kb --out /app/kb/build
COPY --from=ui /ui/dist /app/ui
ENV MEDNAV_KB_BUILD=/app/kb/build PROVIDER=compatible MODEL=openai/gpt-oss-120b \
    BASE_URL=http://host.docker.internal:8001/v1 USER_MODELS=
EXPOSE 8000
USER nobody
CMD ["sh", "-c", "exec mednav serve --provider \"$PROVIDER\" ${MODEL:+--model \"$MODEL\"} ${BASE_URL:+--base-url \"$BASE_URL\"} ${USER_MODELS:+--user-models \"$USER_MODELS\"} --host 0.0.0.0 --port 8000 --ui /app/ui --audit-dir /tmp/audit"]
