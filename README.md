# fatcontroller

A modular framework for performing with a changing collection of music
hardware: controllers, trackers, synths, audio, and a robot DJ.

Devices are plugins. Connections between them are readable text files made of
**routes** (this fader controls that parameter), **scenes** (named layers of
routes) and **cues** (when scenes change). They are meant to be easy to write
with an LLM, and easy to check and follow on stage without one.

**Status:** early experiments. There is nothing to perform with yet.

- [Design](docs/design.md)
- [Experiments and results](docs/experiments/)

## Running the experiments

These need Python 3.11.

```sh
python3.11 -m venv .venv
.venv/bin/pip install -r experiments/requirements.txt
.venv/bin/python experiments/clock_test.py --help
```

## License

[GPL-3.0](LICENSE)
