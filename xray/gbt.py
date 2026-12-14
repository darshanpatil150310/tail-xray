"""Small gradient-boosted decision trees for binary classification (log-loss), in numpy only.

Written because this laptop's Windows Application Control policy blocks scikit-learn's compiled
extensions. Same algorithm family as sklearn's HistGradientBoostingClassifier: features are binned
into quantile histograms, each tree is fitted to the log-loss gradient with Newton leaf values.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class _Node:
    feature: int = -1
    threshold: float = 0.0  # go left if x <= threshold
    left: "_Node | None" = None
    right: "_Node | None" = None
    value: float = 0.0  # leaf output (log-odds increment)


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


class GBTClassifier:
    def __init__(self, n_iter: int = 150, learning_rate: float = 0.1, max_depth: int = 3,
                 min_samples_leaf: int = 20, l2: float = 1.0, max_bins: int = 32):
        self.n_iter, self.lr, self.max_depth = n_iter, learning_rate, max_depth
        self.min_leaf, self.l2, self.max_bins = min_samples_leaf, l2, max_bins

    # --- fitting -----------------------------------------------------------------------------------
    def fit(self, X, y) -> "GBTClassifier":
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        n, d = X.shape
        self.edges_ = []
        Xb = np.empty((n, d), dtype=np.int32)
        for j in range(d):
            qs = np.unique(np.quantile(X[:, j], np.linspace(0, 1, self.max_bins + 1)[1:-1]))
            self.edges_.append(qs)
            Xb[:, j] = np.searchsorted(qs, X[:, j], side="left")
        p0 = float(np.clip(y.mean(), 1e-6, 1 - 1e-6))
        self.base_ = np.log(p0 / (1 - p0))
        self.trees_: list[_Node] = []
        self.feature_importances_ = np.zeros(d)
        F = np.full(n, self.base_)
        for _ in range(self.n_iter):
            p = _sigmoid(F)
            g, h = p - y, np.maximum(p * (1 - p), 1e-12)
            tree = self._build(Xb, g, h, np.arange(n), 0)
            self.trees_.append(tree)
            F += self.lr * self._predict_tree(tree, X)
        total = self.feature_importances_.sum()
        if total > 0:
            self.feature_importances_ /= total
        return self

    def _leaf(self, g, h) -> _Node:
        return _Node(value=-g.sum() / (h.sum() + self.l2))

    def _build(self, Xb, g, h, idx, depth) -> _Node:
        gi, hi = g[idx], h[idx]
        if depth >= self.max_depth or len(idx) < 2 * self.min_leaf:
            return self._leaf(gi, hi)
        G, H = gi.sum(), hi.sum()
        parent = G * G / (H + self.l2)
        best = (0.0, -1, -1)
        for j in range(Xb.shape[1]):
            nb = len(self.edges_[j]) + 1
            b = Xb[idx, j]
            cnt = np.bincount(b, minlength=nb)
            gl = np.cumsum(np.bincount(b, weights=gi, minlength=nb))[:-1]
            hl = np.cumsum(np.bincount(b, weights=hi, minlength=nb))[:-1]
            cl = np.cumsum(cnt)[:-1]
            ok = (cl >= self.min_leaf) & (len(idx) - cl >= self.min_leaf)
            if not ok.any():
                continue
            gain = gl**2 / (hl + self.l2) + (G - gl) ** 2 / (H - hl + self.l2) - parent
            gain = np.where(ok, gain, -np.inf)
            k = int(np.argmax(gain))
            if gain[k] > best[0]:
                best = (float(gain[k]), j, k)
        gain, j, k = best
        if j < 0:
            return self._leaf(gi, hi)
        self.feature_importances_[j] += gain
        left = idx[Xb[idx, j] <= k]
        right = idx[Xb[idx, j] > k]
        return _Node(feature=j, threshold=float(self.edges_[j][k]),
                     left=self._build(Xb, g, h, left, depth + 1),
                     right=self._build(Xb, g, h, right, depth + 1))

    # --- prediction --------------------------------------------------------------------------------
    def _predict_tree(self, node: _Node, X: np.ndarray) -> np.ndarray:
        out = np.empty(len(X))
        stack = [(node, np.arange(len(X)))]
        while stack:
            nd, ix = stack.pop()
            if nd.left is None:
                out[ix] = nd.value
                continue
            go_left = X[ix, nd.feature] <= nd.threshold
            stack.append((nd.left, ix[go_left]))
            stack.append((nd.right, ix[~go_left]))
        return out

    def decision_function(self, X) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        F = np.full(len(X), self.base_)
        for t in self.trees_:
            F += self.lr * self._predict_tree(t, X)
        return F

    def predict_proba(self, X) -> np.ndarray:
        p = _sigmoid(self.decision_function(X))
        return np.column_stack([1 - p, p])
