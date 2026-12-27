.PHONY: check claims decisions test test-haskell test-python

check:
	python3 scripts/check.py

# Number, status and title of each decision record; Q='stems tempo' narrows it.
decisions:
	@python3 scripts/decisions.py $(Q)

# Lists claims about the present for a person to recheck; never fails.
claims:
	python3 scripts/check.py --claims

# PYTHON must have world/requirements-test.txt and enrich/requirements.txt
# installed; the enrich suite also needs ffmpeg and ffprobe on PATH, and the
# relay's renderer tests rubberband (ARCHIVE_REQUIRE_RUBBERBAND=1 fails
# rather than skips without it).
# ENRICH_PYTHON runs the enrich and capture suites: CPython 3.14 with
# enrich/requirements-match.txt (ADR 0071), or `nix build .#enrich-python`.
# Set ARCHIVE_REQUIRE_ESSENTIA=1 to fail rather than skip without Essentia.
PYTHON ?= python3
ENRICH_PYTHON ?= $(PYTHON)

test: test-haskell test-python

test-haskell:
	cabal test all

# The Python suites run the real Door and Archive built by cabal, and fail
# rather than skip when they cannot (ARCHIVE_REQUIRE_INTEGRATION).
test-python:
	cabal build exe:door exe:archive
	env ARCHIVE_TEST_DOOR="$$(cabal list-bin door)" ARCHIVE_TEST_ARCHIVE="$$(cabal list-bin archive)" \
	  ARCHIVE_GIT_EXECUTABLE="$$(command -v git)" ARCHIVE_GIT_ANNEX_EXECUTABLE="$$(command -v git-annex)" \
	  archive_datadir="$(CURDIR)" ARCHIVE_REQUIRE_INTEGRATION=1 sh -c '\
	  $(PYTHON) -m unittest discover -s world/tests && \
	  $(PYTHON) -m unittest discover -s relay/tests && \
	  $(PYTHON) -m unittest discover -s enrich/tests && \
	  $(PYTHON) -m unittest discover -s shadow -p "test_*.py" && \
	  $(PYTHON) -m unittest discover -s migration -p "test_*.py" && \
	  $(PYTHON) -m unittest discover -s fixture -p "test_*.py" && \
	  $(ENRICH_PYTHON) -m unittest discover -s enrich -p "test_*.py" && \
	  $(ENRICH_PYTHON) -m unittest discover -s capture -p "test_*.py"'
