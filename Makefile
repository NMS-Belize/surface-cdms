# Run from the checkout root with an active Python virtual environment.
PYTHON ?= python
export PYTHON
.PHONY: help dev artifact test package release check-build verify version version-set clean
help:
	@echo 'make dev          Install editable CLI and development tools'
	@echo 'make artifact     Embed application snapshot for local use'
	@echo 'make test         Run isolated smoke tests'
	@echo 'make package      Package the existing application snapshot'
	@echo 'make release      Rebuild application and distributions locally'
	@echo 'make verify       Verify the current snapshot and distribution checksums'
	@echo 'make version      Display repository, package and tag versions'
	@echo 'make version-set VERSION=1.1.0-beta.2'
	@echo 'make clean        Remove installer build outputs only'

dev artifact test package release check-build clean:
	$(MAKE) -C installer $@

version:
	$(PYTHON) scripts/version.py

version-set:
	$(PYTHON) scripts/version.py --set "$$VERSION"

verify: version
	$(PYTHON) scripts/verify_release.py
