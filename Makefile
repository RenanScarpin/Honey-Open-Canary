.PHONY: deploy logs

deploy:
	docker compose up -d --build --remove-orphans

logs:
	docker compose logs -f --tail=100
