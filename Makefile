.PHONY: dev backend frontend docker-up docker-down clean

dev:
	@echo "Starting Manganese Intelligence in dev mode..."
	@make -j2 backend frontend

backend:
	cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm install && npm run dev

docker-up:
	docker-compose up --build -d

docker-down:
	docker-compose down

clean:
	rm -rf backend/data backend/uploads backend/__pycache__
	rm -rf frontend/node_modules frontend/dist
