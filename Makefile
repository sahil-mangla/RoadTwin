.PHONY: demo seed test

demo:      ## infra + migrations + simulated history + API + frontend + worker
	./scripts/demo.sh

seed:      ## (re)seed the simulated city district only
	.venv/bin/python -m backend.scripts.seed_demo

test:
	.venv/bin/python -m pytest backend/tests -q
