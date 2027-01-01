# fatcontroller

A modular framework for performing with a changing collection of music
hardware: controllers, trackers, synths, audio, and a robot DJ.

Devices are plugins. Connections between them are readable text files made of
**routes** (this fader controls that parameter), **scenes** (named layers of
routes) and **cues** (when scenes change). They are meant to be easy to write
with an LLM, and easy to check and follow on stage without one.

**Status:** early. Patches can be written, checked and printed as cue sheets, but
nothing is connected to real hardware yet.

- [Design](docs/design.md)
- [Writing patches](docs/patches.md)
- [Experiments and results](docs/experiments/)

## Trying it

It needs Python 3.11.

```sh
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/fatcontroller show examples/squeeze.yaml
.venv/bin/python -m pytest
```

## Running the experiments

```sh
.venv/bin/pip install -r experiments/requirements.txt
.venv/bin/python experiments/clock_test.py --help
```

## License

[GPL-3.0](LICENSE)
