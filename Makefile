# Local checks: the same steps CI runs before it touches the tenant.
# Needs terraform, python3 and shellcheck.

.PHONY: check fmt validate test lint policylint

check: fmt validate test lint ## Run everything

fmt: ## Format Terraform
	terraform -chdir=terraform fmt -recursive

validate: ## Validate Terraform (no backend, no credentials)
	terraform -chdir=terraform init -backend=false -input=false >/dev/null
	terraform -chdir=terraform validate

test: validate ## Terraform tests (mocked provider) and policylint unit tests
	terraform -chdir=terraform test
	python3 -m pytest -q tools/policylint

lint: policylint ## Static checks
	shellcheck scripts/*.sh

policylint: ## Policy guardrails (compared against origin/main when it exists)
	PYTHONPATH=tools/policylint python3 -m policylint \
		$$(git rev-parse -q --verify origin/main >/dev/null && echo --base-ref origin/main)
