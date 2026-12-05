.PHONY: dev run htmx

htmx:
	curl -sL https://unpkg.com/htmx.org@2.0.3/dist/htmx.min.js \
	     -o app/static/htmx.min.js

dev:
	uvicorn main:app --reload --port 8100

run:
	uvicorn main:app --host 0.0.0.0 --port 8100