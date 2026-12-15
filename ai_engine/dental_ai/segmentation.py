"""SegmentationModel / DilatedToothSegNet.segment(): the notebook's probs(), B = 1, seeded."""
from typing import Protocol

import numpy as np
import torch
import trimesh

from . import _vendor  # noqa: F401
from dataset.mesh_dataset import process_mesh       # vendored, unchanged
from dataset.preprocessing import PreTransform      # vendored, unchanged
from .checkpoint import LoadedModel
from . import fast_cpu

NC = 17
DEFAULT_SEED = 0


class SegmentationModel(Protocol):
    def segment(self, V: np.ndarray, F: np.ndarray) -> np.ndarray: ...


class DilatedToothSegNet:
    def __init__(self, model: LoadedModel, seed: int = DEFAULT_SEED, mode: str = "reference"):
        """mode: "reference" (default, notebook-identical computation) or "fast" (CPU speed-ups in fast_cpu.py;
        applied to this model's network in place, so load a separate checkpoint copy for each mode)."""
        if mode not in fast_cpu.MODES:
            raise ValueError(f"SEGMENTATION_MODE must be one of {fast_cpu.MODES}, got {mode!r}")
        self.model = model
        self.seed = seed
        self.mode = mode
        self.fast_info = fast_cpu.apply_fast_mode(model.net) if mode == "fast" else None
        self.pre = PreTransform(classes=NC)
        self.forward_passes = 0
        self.on_pass = None  # optional callback(forward_passes) for progress reporting; does not touch outputs

    @classmethod
    def load_checkpoint(cls, checkpoint_path: str, device: str | None = None, **kw) -> "DilatedToothSegNet":
        """DilatedToothSegNet.loadCheckpoint of the class diagram: checkpoint.load_checkpoint (epoch 35 / step
        21104 / SHA-256 verified) wrapped in the segmenter. kw: expected_sha256, seed, mode."""
        from .checkpoint import load_checkpoint
        sha = {"expected_sha256": kw.pop("expected_sha256")} if "expected_sha256" in kw else {}
        return cls(load_checkpoint(checkpoint_path, device=device, **sha), **kw)

    @property
    def device(self) -> str:
        return self.model.device

    @property
    def version(self) -> str:
        return self.model.version

    @torch.no_grad()
    def segment(self, V, F):
        """(n_faces, 17) softmax probabilities. Same preprocessing as training (notebook probs()).

        x (24 features) and pos (= x[:, 9:12]) are passed as two tensors; pos is never appended to x.
        One scan per call (BatchNorm uses batch statistics). Seeded because the FPS fallback is random.
        """
        dev = self.model.device
        mesh = trimesh.Trimesh(V - V.mean(0), F, process=False)
        pos, x, _ = self.pre(process_mesh(mesh, torch.zeros(len(F)).long()))
        assert x.shape[1] == 24 and pos.shape[1] == 3
        torch.manual_seed(self.seed)
        if dev == "cuda":
            torch.cuda.manual_seed_all(self.seed)
        if self.mode == "fast":
            with fast_cpu.flush_denormals(), torch.autocast(device_type="cuda", enabled=(dev == "cuda")):
                out = self.model.net(x[None].float().to(dev), pos[None].float().to(dev))
        else:
            with torch.autocast(device_type="cuda", enabled=(dev == "cuda")):
                out = self.model.net(x[None].float().to(dev), pos[None].float().to(dev))
        self.forward_passes += 1
        if self.on_pass:
            self.on_pass(self.forward_passes)
        return torch.softmax(out.float(), -1)[0].cpu().numpy()
