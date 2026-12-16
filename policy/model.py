"""OpenPI inference shared by the offline parity test and Dora runner."""

import time
from collections import deque

import numpy as np

from _core.contract import ROOT, check_frame, identity


class ChunkPolicy:
    def __init__(self, variant, model=None):
        self.info = identity(variant)
        if model is None:
            from training.infer import load

            model = load("franka", variant, ROOT / "models" / variant)
        self.model = model
        self.clear()

    def clear(self):
        self.queue = deque()
        self.steps = self.decisions = 0
        self.last_seconds = self.seconds = 0.0
        self.seed = None

    def reset(self, seed):
        import jax

        self.clear()
        self.model._rng = jax.random.key(seed)
        self.seed = seed

    def act(self, frame):
        if self.seed is None:
            raise RuntimeError("reset_scene required")
        check_frame(frame)
        self.last_seconds = 0.0
        if not self.queue:
            start = time.monotonic()
            values = np.asarray(self.model.infer(frame)["actions"], dtype=np.float32)
            if values.shape != (10, 12) or not np.isfinite(values).all():
                raise ValueError(f"Invalid action chunk {values.shape}")
            self.queue.extend(values)
            self.last_seconds = time.monotonic() - start
            self.seconds += self.last_seconds
            self.decisions += 1
        self.steps += 1
        return self.queue.popleft()
