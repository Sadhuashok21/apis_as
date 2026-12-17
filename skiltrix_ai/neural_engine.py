import os
from dataclasses import dataclass
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class HardwareProfile:
    device: str
    cuda_available: bool
    gpu_name: str
    vram_total_mb: int
    vram_allocated_mb: int
    recommended_batch_size: int


def detect_hardware() -> HardwareProfile:
    requested = os.getenv("SKILTRIX_AI_DEVICE", "auto").strip().lower()
    cuda_ok = torch.cuda.is_available() and requested != "cpu"

    if cuda_ok:
        max_frac = float(os.getenv("SKILTRIX_AI_MAX_VRAM_FRACTION", "0.75"))
        try:
            torch.cuda.set_per_process_memory_fraction(min(0.95, max(0.1, max_frac)), device=0)
        except Exception:
            pass
        props = torch.cuda.get_device_properties(0)
        vram_total = int(props.total_memory // (1024 * 1024))
        vram_alloc = int(torch.cuda.memory_allocated(0) // (1024 * 1024))
        batch_size = int(os.getenv("SKILTRIX_AI_BATCH_SIZE_GPU", "16"))
        return HardwareProfile(
            device="cuda",
            cuda_available=True,
            gpu_name=props.name,
            vram_total_mb=vram_total,
            vram_allocated_mb=vram_alloc,
            recommended_batch_size=batch_size,
        )

    return HardwareProfile(
        device="cpu",
        cuda_available=False,
        gpu_name="CPU",
        vram_total_mb=0,
        vram_allocated_mb=0,
        recommended_batch_size=int(os.getenv("SKILTRIX_AI_BATCH_SIZE_CPU", "4")),
    )


class SNKERetrievalProjection(nn.Module):
    """
    Lightweight PyTorch projection & confidence head for SkilTrix Neural Knowledge Engine (SNKE).
    Fine-tunes query/passage embeddings on SkilTrix Q&A pairs without external APIs.
    """

    def __init__(self, embed_dim: int, hidden_dim: int = 256):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(embed_dim, hidden_dim),
            nn.GELU(),
            nn.LayerNorm(hidden_dim),
            nn.Linear(hidden_dim, embed_dim),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        projected = x + self.net(x)
        return F.normalize(projected, p=2, dim=-1)


def get_checkpoint_path(version: str = "snke_v1.pt") -> Path:
    base = Path(os.getenv("SKILTRIX_CHECKPOINT_DIR", "./skiltrix_checkpoints"))
    base.mkdir(parents=True, exist_ok=True)
    return base / version
