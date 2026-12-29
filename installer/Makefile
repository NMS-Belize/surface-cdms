PYTHON ?= python
export PYTHON
.PHONY: clean install editable dev check-build artifact test package release

clean:
	rm -rf build/ dist/ src/*.egg-info

editable:
	$(PYTHON) -m pip install -e .

install:
	$(PYTHON) -m pip install .

dev:
	$(PYTHON) -m pip install -r requirements_dev.txt

check-build:
	$(PYTHON) scripts/check_build.py

artifact:
	bash ../scripts/build_surface_artifact.sh

test:
	$(PYTHON) scripts/smoke.py

# Package an already prepared app, including from a standalone installer.
package: check-build
	$(MAKE) test
	$(PYTHON) scripts/release.py

# Both entry points follow this order. Avoid parallel test/build races.
release: check-build
	@if [ -f ../scripts/build_surface_artifact.sh ]; then $(MAKE) artifact; \
	elif [ -d ../surface ] || [ -f ../VERSION ]; then echo "Missing root artifact builder"; exit 1; \
	else echo "Standalone installer. Verifying the bundled app."; fi
	$(MAKE) package
