from __future__ import annotations

import sys
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from .common import ENTITY_TYPES, one_hot, stable_hash


DEFAULT_TAU = (2, 4, 8, 16, 32, 64, 128, 256)
GRAD_CLIP_NORM = np.float32(5.0)
CONTEXT_RMS_EPS = np.float32(1e-6)


def normalize_vector(x: np.ndarray, eps: float = 1e-8) -> np.ndarray:
    """Return an L2-normalized float32 vector, preserving zero vectors."""
    vector = np.asarray(x, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    if norm <= float(eps):
        return np.zeros_like(vector, dtype=np.float32)
    return (vector / np.float32(norm)).astype(np.float32, copy=False)


@dataclass
class SSPMLowRankConfig:
    """Configuration for the slim SSPM low-rank residual predictor."""

    latent_dim: int = 32
    rank: int = 8
    batch_size: int = 1024
    learning_rate: float = 0.005
    l2: float = 1e-4
    lambda_mse: float = 0.25
    epochs: int = 1
    early_stop_min_delta: float = 1e-4
    early_stop_patience: int = 5
    seed: int = 17
    context_mode: str = "with_action"
    action_count: int = 11
    global_context_mode: str = "with_global"
    state_memory_mode: str = "unbounded"
    max_exact_states: int = 0
    min_inactive_events: int = 1_000_000
    prototype_count: int = 512
    prototype_update_alpha: float = 0.05


class SSPMLowRankModel:
    """Streaming SSPM low-rank residual model with compact array node state."""

    def __init__(self, config: SSPMLowRankConfig | None = None) -> None:
        self.config = config if config is not None else SSPMLowRankConfig()
        self._validate_config()
        self.latent_dim = int(self.config.latent_dim)
        self.rank = int(self.config.rank)
        if str(self.config.context_mode) == "with_action":
            action_dim = int(self.config.action_count)
        else:
            action_dim = 0
        global_dim = self.latent_dim if str(self.config.global_context_mode) == "with_global" else 0
        self.context_dim = global_dim + 2 * self.latent_dim + action_dim + 2 * len(ENTITY_TYPES)
        tau = np.resize(np.asarray(DEFAULT_TAU, dtype=np.float32), self.latent_dim)
        self.a = np.exp(np.float32(-1.0) / tau).astype(np.float32)
        self.g = (np.float32(1.0) - self.a).astype(np.float32)
        rng = np.random.default_rng(int(self.config.seed))
        scale1 = 1.0 / np.sqrt(max(self.context_dim, 1))
        scale2 = 1.0 / np.sqrt(max(self.rank, 1))
        self.c1 = rng.normal(0.0, scale1, size=(self.context_dim, self.rank)).astype(np.float32)
        self.c2 = rng.normal(0.0, scale2, size=(self.rank, self.latent_dim)).astype(np.float32)
        self.bias = np.zeros((self.latent_dim,), dtype=np.float32)
        self.node_to_slot: dict[int, int] = {}
        self._state_size = 0
        self._state_array = np.zeros((0, self.latent_dim), dtype=np.float32)
        self._slot_node_ids = np.zeros((0,), dtype=np.int64)
        self._slot_role_ids = np.zeros((0,), dtype=np.int32)
        self._slot_last_touch = np.zeros((0,), dtype=np.int64)
        self._slot_touch_count = np.zeros((0,), dtype=np.int32)
        self._slot_risk = np.zeros((0,), dtype=np.uint8)
        self._clock = 0
        self._prototype_states = np.zeros(
            (max(int(self.config.prototype_count), 1), self.latent_dim),
            dtype=np.float32,
        )
        self._prototype_counts = np.zeros(
            (max(int(self.config.prototype_count), 1),),
            dtype=np.int32,
        )
        self._eviction_count = 0
        self._prototype_hit_count = 0
        self._overflow_count = 0
        self.global_state = np.zeros((self.latent_dim,), dtype=np.float32)

    @property
    def state_array(self) -> np.ndarray:
        """Return the active compact node-state slice."""
        return self._state_array[: self._state_size]

    @property
    def state_slots(self) -> int:
        """Return the number of allocated compact node-state slots."""
        return int(self._state_size)

    @property
    def state_array_mb(self) -> float:
        """Return allocated compact online state array size in MiB."""
        return float(self._state_array.nbytes / (1024.0 * 1024.0))

    def reset_state(self) -> None:
        """Clear online state without changing learned low-rank parameters."""
        self.node_to_slot = {}
        self._state_size = 0
        self._state_array = np.zeros((0, self.latent_dim), dtype=np.float32)
        self._slot_node_ids = np.zeros((0,), dtype=np.int64)
        self._slot_role_ids = np.zeros((0,), dtype=np.int32)
        self._slot_last_touch = np.zeros((0,), dtype=np.int64)
        self._slot_touch_count = np.zeros((0,), dtype=np.int32)
        self._slot_risk = np.zeros((0,), dtype=np.uint8)
        self._clock = 0
        self._prototype_states = np.zeros(
            (max(int(self.config.prototype_count), 1), self.latent_dim),
            dtype=np.float32,
        )
        self._prototype_counts = np.zeros(
            (max(int(self.config.prototype_count), 1),),
            dtype=np.int32,
        )
        self._eviction_count = 0
        self._prototype_hit_count = 0
        self._overflow_count = 0
        self.global_state = np.zeros((self.latent_dim,), dtype=np.float32)

    def get_state(self, node_id: int) -> np.ndarray:
        """Return a copy of a node state, or a zero vector for unseen nodes."""
        slot = self.node_to_slot.get(int(node_id))
        if slot is None:
            return np.zeros((self.latent_dim,), dtype=np.float32)
        return self._state_array[int(slot)].astype(np.float32, copy=True)

    def get_context_state(self, node_id: int, role: str | int | None = None) -> np.ndarray:
        """Return exact or prototype node state for pre-update context construction."""
        slot = self.node_to_slot.get(int(node_id))
        if slot is not None:
            return self._state_array[int(slot)].astype(np.float32, copy=True)
        if str(self.config.state_memory_mode) != "bounded":
            return np.zeros((self.latent_dim,), dtype=np.float32)
        role_id = self._role_id(role)
        if int(self._prototype_counts[role_id]) <= 0:
            return np.zeros((self.latent_dim,), dtype=np.float32)
        self._prototype_hit_count += 1
        return self._prototype_states[role_id].astype(np.float32, copy=True)

    def make_context(self, row: dict[str, Any]) -> np.ndarray:
        """Build the causal pre-update context from global, src/dst, action, and types."""
        src_state = self.get_context_state(int(row["info_src"]), row.get("src_role"))
        dst_state = self.get_context_state(int(row["info_dst"]), row.get("dst_role"))
        parts = []
        if str(self.config.global_context_mode) == "with_global":
            parts.append(self.global_state.astype(np.float32, copy=False))
        parts.extend([src_state, dst_state])
        if str(self.config.context_mode) == "with_action":
            action_id = int(row.get("action_id", row.get("relation_id", 0)))
            parts.append(one_hot(action_id, int(self.config.action_count)))
        parts.extend(
            [
                one_hot(int(row["info_src_type"]), len(ENTITY_TYPES)),
                one_hot(int(row["info_dst_type"]), len(ENTITY_TYPES)),
            ],
        )
        context = np.concatenate(parts, axis=0)
        return context.astype(np.float32, copy=False)

    def predict_from_context(self, context: np.ndarray) -> np.ndarray:
        """Predict the normalized latent direction from a slim context vector."""
        ctx = np.asarray(context, dtype=np.float32)
        if ctx.shape != (self.context_dim,):
            raise ValueError(f"context must have shape ({self.context_dim},)")
        pred = (ctx @ self.c1) @ self.c2 + self.bias
        return pred.astype(np.float32, copy=False)

    def predict(self, row: dict[str, Any]) -> np.ndarray:
        """Predict the current event latent vector from pre-update online state."""
        return self.predict_from_context(self.make_context(row))

    def residual_score(self, pred: np.ndarray, z: np.ndarray) -> float:
        """Return normalized cosine residual plus a small normalized MSE term."""
        pred_vec = self._checked_vector(pred, "pred")
        z_vec = self._checked_vector(z, "z")
        pred_norm = normalize_vector(pred_vec)
        z_norm = normalize_vector(z_vec)
        cosine = float(1.0 - np.dot(pred_norm, z_norm))
        mse = float(np.mean((pred_norm - z_norm) ** 2))
        score = cosine + float(self.config.lambda_mse) * mse
        return float(max(score, 0.0))

    def update_states(self, row: dict[str, Any], z: np.ndarray) -> None:
        """Update compact node and global states after caller-side event scoring."""
        self._clock += 1
        src = int(row["info_src"])
        dst = int(row["info_dst"])
        z_vec = self._checked_vector(z, "z")
        if src == dst:
            slot = self._ensure_slot(src, row.get("src_role", row.get("dst_role")))
            h_old = self._state_array[slot].copy()
            message = normalize_vector(z_vec + h_old)
            self._state_array[slot] = (self.a * h_old + self.g * message).astype(
                np.float32,
                copy=False,
            )
            self._touch_slot(slot)
        else:
            src_slot = self._ensure_slot(src, row.get("src_role"))
            dst_slot = self._ensure_slot(dst, row.get("dst_role"))
            h_src_old = self._state_array[src_slot].copy()
            h_dst_old = self._state_array[dst_slot].copy()
            u_src = z_vec
            u_dst = normalize_vector(z_vec + h_src_old)
            self._state_array[src_slot] = (self.a * h_src_old + self.g * u_src).astype(
                np.float32,
                copy=False,
            )
            self._state_array[dst_slot] = (self.a * h_dst_old + self.g * u_dst).astype(
                np.float32,
                copy=False,
            )
            self._touch_slot(src_slot)
            self._touch_slot(dst_slot)
        self.global_state = (self.a * self.global_state + self.g * z_vec).astype(
            np.float32,
            copy=False,
        )

    def mark_risk_node(self, node_id: int) -> None:
        """Mark a model-alerted node as protected from normal bounded eviction."""
        slot = self.node_to_slot.get(int(node_id))
        if slot is not None:
            self._slot_risk[int(slot)] = np.uint8(1)

    def state_memory_stats(self) -> dict[str, int | float | str]:
        """Return label-free online state memory diagnostics."""
        metadata_bytes = (
            self._slot_node_ids.nbytes
            + self._slot_role_ids.nbytes
            + self._slot_last_touch.nbytes
            + self._slot_touch_count.nbytes
            + self._slot_risk.nbytes
        )
        return {
            "state_memory_mode": str(self.config.state_memory_mode),
            "global_context_mode": str(self.config.global_context_mode),
            "state_slots": int(self.state_slots),
            "state_array_mb": float(self.state_array_mb),
            "state_metadata_mb": float(metadata_bytes / (1024.0 * 1024.0)),
            "prototype_count": int(self._prototype_states.shape[0]),
            "prototype_active_count": int(np.count_nonzero(self._prototype_counts)),
            "eviction_count": int(self._eviction_count),
            "prototype_hit_count": int(self._prototype_hit_count),
            "overflow_count": int(self._overflow_count),
            "risk_slot_count": int(np.count_nonzero(self._slot_risk[: self._state_size])),
        }

    def train_batch(
        self,
        contexts: np.ndarray,
        targets: np.ndarray,
        log_prefix: str = "",
    ) -> dict[str, Any]:
        """Run deterministic mini-batch SGD on normalized cosine and MSE surrogate loss."""
        x = np.asarray(contexts, dtype=np.float32)
        y = np.asarray(targets, dtype=np.float32)
        if x.ndim != 2 or x.shape[1] != self.context_dim:
            raise ValueError(f"contexts must have shape (n, {self.context_dim})")
        if y.ndim != 2 or y.shape[1] != self.latent_dim or y.shape[0] != x.shape[0]:
            raise ValueError(f"targets must have shape ({x.shape[0]}, {self.latent_dim})")
        if not bool(np.all(np.isfinite(x))):
            raise ValueError("contexts must contain only finite values")
        if not bool(np.all(np.isfinite(y))):
            raise ValueError("targets must contain only finite values")
        if x.shape[0] == 0:
            return {
                "loss": 0.0,
                "final_loss": 0.0,
                "loss_by_epoch": [],
                "epochs": 0,
                "batches": 0.0,
                "batches_per_epoch": 0,
                "stopped_early": False,
                "stop_reason": "",
            }
        context_rms = np.sqrt(np.mean(x * x, axis=1, keepdims=True)).astype(np.float32)
        x = (x / np.maximum(context_rms, CONTEXT_RMS_EPS)).astype(np.float32, copy=False)
        batch_size = max(int(self.config.batch_size), 1)
        learning_rate = float(self.config.learning_rate)
        l2 = float(self.config.l2)
        epochs = max(int(self.config.epochs), 1)
        total_loss = 0.0
        loss_by_epoch: list[float] = []
        batches = 0
        stopped_early = False
        stop_reason = ""
        best_loss = float("inf")
        plateau_epochs = 0
        min_delta = float(self.config.early_stop_min_delta)
        patience = int(self.config.early_stop_patience)
        for epoch in range(epochs):
            epoch_loss = 0.0
            epoch_batches = 0
            for start in range(0, x.shape[0], batch_size):
                xb = x[start : start + batch_size]
                yb = np.stack([normalize_vector(row) for row in y[start : start + batch_size]])
                hidden = xb @ self.c1
                pred = hidden @ self.c2 + self.bias
                pred_norm = np.stack([normalize_vector(row) for row in pred])
                diff = pred_norm - yb
                loss = float(np.mean(1.0 - np.sum(pred_norm * yb, axis=1)))
                loss += float(self.config.lambda_mse) * float(np.mean(diff ** 2))
                if not np.isfinite(loss):
                    stopped_early = True
                    stop_reason = "non_finite_loss"
                    break
                total_loss += loss
                epoch_loss += loss
                grad_pred = (
                    (-yb + 2.0 * float(self.config.lambda_mse) * diff / self.latent_dim)
                    / float(max(xb.shape[0], 1))
                ).astype(np.float32, copy=False)
                grad_c2 = hidden.T @ grad_pred + np.float32(l2) * self.c2
                grad_hidden = grad_pred @ self.c2.T
                grad_c1 = xb.T @ grad_hidden + np.float32(l2) * self.c1
                grad_bias = np.sum(grad_pred, axis=0)
                if not self._clip_gradients(grad_c1, grad_c2, grad_bias):
                    stopped_early = True
                    stop_reason = "non_finite_gradient"
                    break
                old_c1 = self.c1.copy()
                old_c2 = self.c2.copy()
                old_bias = self.bias.copy()
                self.c1 = (self.c1 - np.float32(learning_rate) * grad_c1).astype(np.float32)
                self.c2 = (self.c2 - np.float32(learning_rate) * grad_c2).astype(np.float32)
                self.bias = (self.bias - np.float32(learning_rate) * grad_bias).astype(
                    np.float32,
                )
                if not self._parameters_are_finite():
                    self.c1 = old_c1
                    self.c2 = old_c2
                    self.bias = old_bias
                    stopped_early = True
                    stop_reason = "non_finite_parameter_update"
                    break
                batches += 1
                epoch_batches += 1
            mean_epoch_loss = float(epoch_loss / max(epoch_batches, 1))
            loss_by_epoch.append(mean_epoch_loss)
            if log_prefix:
                print(
                    f"{log_prefix} epoch={epoch + 1}/{epochs} loss={mean_epoch_loss:.6f}",
                    file=sys.stderr,
                    flush=True,
                )
            if stopped_early:
                break
            if best_loss - mean_epoch_loss > min_delta:
                best_loss = mean_epoch_loss
                plateau_epochs = 0
            else:
                plateau_epochs += 1
                if patience > 0 and plateau_epochs >= patience:
                    stopped_early = True
                    stop_reason = "loss_plateau"
                    break
        final_loss = float(loss_by_epoch[-1]) if loss_by_epoch else 0.0
        return {
            "loss": float(total_loss / max(batches, 1)),
            "final_loss": final_loss,
            "loss_by_epoch": loss_by_epoch,
            "epochs": int(epochs),
            "epochs_completed": len(loss_by_epoch),
            "batches": float(batches),
            "batches_per_epoch": int(np.ceil(x.shape[0] / batch_size)),
            "stopped_early": bool(stopped_early),
            "stop_reason": str(stop_reason),
            "gradient_clip_norm": float(GRAD_CLIP_NORM),
            "context_rms_normalized": True,
            "early_stop_min_delta": float(min_delta),
            "early_stop_patience": int(patience),
        }

    def state_dict(self) -> dict[str, Any]:
        """Return persistent config and learned parameters without online state."""
        return {
            "config": asdict(self.config),
            "c1": self.c1.astype(np.float32, copy=True),
            "c2": self.c2.astype(np.float32, copy=True),
            "bias": self.bias.astype(np.float32, copy=True),
        }

    @classmethod
    def from_state_dict(cls, state: dict[str, Any]) -> "SSPMLowRankModel":
        """Restore a model from persistent config and low-rank parameters only."""
        config = SSPMLowRankConfig(**dict(state["config"]))
        model = cls(config)
        c1 = np.asarray(state["c1"], dtype=np.float32)
        c2 = np.asarray(state["c2"], dtype=np.float32)
        bias = np.asarray(state["bias"], dtype=np.float32)
        if c1.shape != (model.context_dim, model.rank):
            raise ValueError("c1 shape does not match config")
        if c2.shape != (model.rank, model.latent_dim):
            raise ValueError("c2 shape does not match config")
        if bias.shape != (model.latent_dim,):
            raise ValueError("bias shape does not match config")
        model.c1 = c1.astype(np.float32, copy=True)
        model.c2 = c2.astype(np.float32, copy=True)
        model.bias = bias.astype(np.float32, copy=True)
        model.reset_state()
        return model

    def _ensure_slot(self, node_id: int, role: str | int | None = None) -> int:
        slot = self.node_to_slot.get(int(node_id))
        if slot is not None:
            return int(slot)
        slot = self._slot_for_new_node()
        self._ensure_capacity(slot + 1)
        self.node_to_slot[int(node_id)] = slot
        role_id = self._role_id(role)
        self._slot_node_ids[slot] = int(node_id)
        self._slot_role_ids[slot] = int(role_id)
        self._slot_last_touch[slot] = int(self._clock)
        self._slot_touch_count[slot] = 0
        self._slot_risk[slot] = np.uint8(0)
        if int(self._prototype_counts[role_id]) > 0:
            self._state_array[slot] = self._prototype_states[role_id]
            self._prototype_hit_count += 1
        else:
            self._state_array[slot].fill(0.0)
        if slot == int(self._state_size):
            self._state_size += 1
        return slot

    def _ensure_capacity(self, required: int) -> None:
        if required <= int(self._state_array.shape[0]):
            return
        current = int(self._state_array.shape[0])
        new_capacity = max(required, max(16, current * 2))
        new_array = np.zeros((new_capacity, self.latent_dim), dtype=np.float32)
        if self._state_size:
            new_array[: self._state_size] = self._state_array[: self._state_size]
        self._state_array = new_array
        self._slot_node_ids = self._grow_1d_array(self._slot_node_ids, new_capacity, np.int64)
        self._slot_role_ids = self._grow_1d_array(self._slot_role_ids, new_capacity, np.int32)
        self._slot_last_touch = self._grow_1d_array(self._slot_last_touch, new_capacity, np.int64)
        self._slot_touch_count = self._grow_1d_array(
            self._slot_touch_count,
            new_capacity,
            np.int32,
        )
        self._slot_risk = self._grow_1d_array(self._slot_risk, new_capacity, np.uint8)

    def _slot_for_new_node(self) -> int:
        if str(self.config.state_memory_mode) != "bounded":
            return int(self._state_size)
        max_exact = int(self.config.max_exact_states)
        if max_exact <= 0 or int(self._state_size) < max_exact:
            return int(self._state_size)
        evict_slot = self._find_evictable_slot()
        if evict_slot is None:
            self._overflow_count += 1
            return int(self._state_size)
        self._evict_slot(int(evict_slot))
        return int(self._state_size)

    def _find_evictable_slot(self) -> int | None:
        if self._state_size <= 0:
            return None
        ages = int(self._clock) - self._slot_last_touch[: self._state_size]
        eligible = np.where(
            (self._slot_risk[: self._state_size] == 0)
            & (ages >= int(self.config.min_inactive_events)),
        )[0]
        if eligible.size == 0:
            return None
        touches = self._slot_touch_count[eligible]
        oldest = self._slot_last_touch[eligible]
        order = np.lexsort((oldest, touches))
        return int(eligible[int(order[0])])

    def _evict_slot(self, slot: int) -> None:
        self._update_prototype_from_slot(slot)
        old_node = int(self._slot_node_ids[slot])
        self.node_to_slot.pop(old_node, None)
        last_slot = int(self._state_size) - 1
        if slot != last_slot:
            moved_node = int(self._slot_node_ids[last_slot])
            self._state_array[slot] = self._state_array[last_slot]
            self._slot_node_ids[slot] = self._slot_node_ids[last_slot]
            self._slot_role_ids[slot] = self._slot_role_ids[last_slot]
            self._slot_last_touch[slot] = self._slot_last_touch[last_slot]
            self._slot_touch_count[slot] = self._slot_touch_count[last_slot]
            self._slot_risk[slot] = self._slot_risk[last_slot]
            self.node_to_slot[moved_node] = slot
        self._state_array[last_slot].fill(0.0)
        self._slot_node_ids[last_slot] = 0
        self._slot_role_ids[last_slot] = 0
        self._slot_last_touch[last_slot] = 0
        self._slot_touch_count[last_slot] = 0
        self._slot_risk[last_slot] = np.uint8(0)
        self._state_size -= 1
        self._eviction_count += 1

    def _update_prototype_from_slot(self, slot: int) -> None:
        role_id = int(self._slot_role_ids[slot])
        alpha = np.float32(float(self.config.prototype_update_alpha))
        count = int(self._prototype_counts[role_id])
        if count <= 0:
            self._prototype_states[role_id] = self._state_array[slot]
        else:
            self._prototype_states[role_id] = (
                (np.float32(1.0) - alpha) * self._prototype_states[role_id]
                + alpha * self._state_array[slot]
            ).astype(np.float32, copy=False)
        self._prototype_counts[role_id] = np.int32(min(count + 1, np.iinfo(np.int32).max))

    def _touch_slot(self, slot: int) -> None:
        self._slot_last_touch[int(slot)] = int(self._clock)
        current = int(self._slot_touch_count[int(slot)])
        self._slot_touch_count[int(slot)] = np.int32(min(current + 1, np.iinfo(np.int32).max))

    def _role_id(self, role: str | int | None) -> int:
        count = max(int(self.config.prototype_count), 1)
        if role is None:
            return 0
        return int(stable_hash(str(role), seed=29) % count)

    @staticmethod
    def _grow_1d_array(array: np.ndarray, new_capacity: int, dtype: Any) -> np.ndarray:
        grown = np.zeros((new_capacity,), dtype=dtype)
        if array.size:
            grown[: array.size] = array
        return grown

    def _checked_vector(self, value: np.ndarray, name: str) -> np.ndarray:
        vector = np.asarray(value, dtype=np.float32)
        if vector.shape != (self.latent_dim,):
            raise ValueError(f"{name} must have shape ({self.latent_dim},)")
        if not bool(np.all(np.isfinite(vector))):
            raise ValueError(f"{name} must contain only finite values")
        return vector.astype(np.float32, copy=False)

    def _clip_gradients(
        self,
        grad_c1: np.ndarray,
        grad_c2: np.ndarray,
        grad_bias: np.ndarray,
    ) -> bool:
        if not (
            bool(np.all(np.isfinite(grad_c1)))
            and bool(np.all(np.isfinite(grad_c2)))
            and bool(np.all(np.isfinite(grad_bias)))
        ):
            return False
        norm_sq = (
            float(np.sum(grad_c1.astype(np.float64) ** 2))
            + float(np.sum(grad_c2.astype(np.float64) ** 2))
            + float(np.sum(grad_bias.astype(np.float64) ** 2))
        )
        grad_norm = float(np.sqrt(max(norm_sq, 0.0)))
        clip_norm = float(GRAD_CLIP_NORM)
        if grad_norm > clip_norm:
            scale = np.float32(clip_norm / max(grad_norm, 1e-12))
            grad_c1 *= scale
            grad_c2 *= scale
            grad_bias *= scale
        return True

    def _parameters_are_finite(self) -> bool:
        return (
            bool(np.all(np.isfinite(self.c1)))
            and bool(np.all(np.isfinite(self.c2)))
            and bool(np.all(np.isfinite(self.bias)))
        )

    def _validate_config(self) -> None:
        if int(self.config.latent_dim) <= 0:
            raise ValueError("latent_dim must be positive")
        if int(self.config.rank) <= 0:
            raise ValueError("rank must be positive")
        if int(self.config.batch_size) <= 0:
            raise ValueError("batch_size must be positive")
        if float(self.config.learning_rate) <= 0.0:
            raise ValueError("learning_rate must be positive")
        if float(self.config.l2) < 0.0:
            raise ValueError("l2 must be non-negative")
        if float(self.config.lambda_mse) < 0.0:
            raise ValueError("lambda_mse must be non-negative")
        if int(self.config.epochs) <= 0:
            raise ValueError("epochs must be positive")
        if float(self.config.early_stop_min_delta) < 0.0:
            raise ValueError("early_stop_min_delta must be non-negative")
        if int(self.config.early_stop_patience) < 0:
            raise ValueError("early_stop_patience must be non-negative")
        if str(self.config.context_mode) not in {"with_action", "no_action"}:
            raise ValueError("context_mode must be with_action or no_action")
        if int(self.config.action_count) <= 0:
            raise ValueError("action_count must be positive")
        if str(self.config.global_context_mode) not in {"with_global", "no_global"}:
            raise ValueError("global_context_mode must be with_global or no_global")
        if str(self.config.state_memory_mode) not in {"unbounded", "bounded"}:
            raise ValueError("state_memory_mode must be unbounded or bounded")
        if int(self.config.max_exact_states) < 0:
            raise ValueError("max_exact_states must be non-negative")
        if int(self.config.min_inactive_events) < 0:
            raise ValueError("min_inactive_events must be non-negative")
        if int(self.config.prototype_count) <= 0:
            raise ValueError("prototype_count must be positive")
        if not 0.0 < float(self.config.prototype_update_alpha) <= 1.0:
            raise ValueError("prototype_update_alpha must be in (0, 1]")
        int(self.config.seed)
