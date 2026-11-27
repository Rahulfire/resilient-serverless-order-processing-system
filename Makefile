# -----------------------------------------------------------------------
# Makefile — root-level helpers
# Run all targets from the repository root.
# -----------------------------------------------------------------------

REGION      ?= us-east-1
ENVIRONMENT ?= dev

# BEFORE
BEFORE_STACK   = order-processing-before-dev
BEFORE_TEMPLATE = 01_before/infrastructure/template.yaml
BEFORE_EVENT    = 01_before/events/create_order.json

# AFTER
AFTER_STACK    = order-processing-after-dev
AFTER_TEMPLATE  = 02_after/infrastructure/template.yaml
AFTER_EVENT     = 02_after/events/create_order.json

.PHONY: install test test-before test-after \
        build-before build-after \
        deploy-before deploy-after \
        delete-before delete-after clean

## Install runtime + test dependencies
install:
	pip install -r requirements-dev.txt

## Run ALL tests (before then after, each with its own src on PYTHONPATH)
test: test-before test-after

## Run BEFORE tests only
test-before:
	PYTHONPATH=01_before/src pytest 01_before/tests/ -v --tb=short

## Run AFTER tests only
test-after:
	PYTHONPATH=02_after/src pytest 02_after/tests/ -v --tb=short

## Build BEFORE SAM application
build-before:
	sam build --template $(BEFORE_TEMPLATE)

## Build AFTER SAM application
build-after:
	sam build --template $(AFTER_TEMPLATE)

## Deploy BEFORE to AWS
deploy-before:
	sam deploy \
		--template $(BEFORE_TEMPLATE) \
		--stack-name $(BEFORE_STACK) \
		--region $(REGION) \
		--capabilities CAPABILITY_IAM \
		--parameter-overrides Environment=$(ENVIRONMENT)

## Deploy AFTER to AWS
deploy-after:
	sam deploy \
		--template $(AFTER_TEMPLATE) \
		--stack-name $(AFTER_STACK) \
		--region $(REGION) \
		--capabilities CAPABILITY_IAM \
		--parameter-overrides Environment=$(ENVIRONMENT)

## Delete BEFORE stack
delete-before:
	sam delete --stack-name $(BEFORE_STACK) --region $(REGION) --no-prompts

## Delete AFTER stack
delete-after:
	sam delete --stack-name $(AFTER_STACK) --region $(REGION) --no-prompts

## Remove build artefacts
clean:
	rm -rf .aws-sam htmlcov .coverage .pytest_cache
	find . -type d -name __pycache__ -exec rm -rf {} +
