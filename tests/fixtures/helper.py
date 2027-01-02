"""Helper module used by notebook tests: a fetch() call outside a notebook."""

import nma_data

DATA = nma_data.fetch("cn/w1d2/example_spikes.npz")
