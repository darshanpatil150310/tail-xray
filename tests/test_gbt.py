import numpy as np
import pytest

from xray.gbt import GBTClassifier


def test_learns_threshold_rule():
    rng = np.random.default_rng(0)
    X = rng.uniform(0, 4, size=(4000, 3))
    y = (X[:, 1] > 2.0).astype(int)
    m = GBTClassifier(n_iter=60).fit(X, y)
    p = m.predict_proba(np.array([[1, 3.0, 1], [1, 1.0, 1]]))[:, 1]
    assert p[0] > 0.9 and p[1] < 0.1
    assert int(np.argmax(m.feature_importances_)) == 1


def test_probabilities_roughly_calibrated():
    rng = np.random.default_rng(1)
    X = rng.uniform(0, 1, size=(20000, 2))
    y = (rng.uniform(size=20000) < np.where(X[:, 0] > 0.5, 0.3, 0.05)).astype(int)
    m = GBTClassifier(n_iter=80).fit(X, y)
    p = m.predict_proba(np.array([[0.8, 0.5], [0.2, 0.5]]))[:, 1]
    assert p[0] == pytest.approx(0.3, abs=0.05)
    assert p[1] == pytest.approx(0.05, abs=0.03)


def test_shape_and_range():
    X = np.random.default_rng(2).normal(size=(500, 4))
    y = (X[:, 0] + X[:, 2] > 0).astype(int)
    proba = GBTClassifier(n_iter=20).fit(X, y).predict_proba(X)
    assert proba.shape == (500, 2)
    assert np.all((proba >= 0) & (proba <= 1))
    assert np.allclose(proba.sum(axis=1), 1)
