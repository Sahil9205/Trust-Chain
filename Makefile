# Thin wrapper. All task logic is in scripts/tasks.py so that make, tasks.ps1 and a direct
# `python scripts/tasks.py <task>` run exactly the same commands on every OS.

ifeq ($(OS),Windows_NT)
PYTHON ?= python
else
PYTHON ?= python3
endif

.PHONY: install dev test seed experiment demo

# Options for seed, experiment and demo go in ARGS: make experiment ARGS="--fast --reset"
install dev test seed experiment demo:
	$(PYTHON) scripts/tasks.py $@ $(ARGS)
