"""The inference engine: readable models over moves and outcomes.

Everything here finds patterns (correlations). A pattern becomes a claim only
after a fork confirms it: same member, same luck, one thing changed.
Floats are allowed here. They never flow back into the kernel.
"""

from .stats import (mean, variance, mean_ci, paired_diff, bootstrap_ci, wilson, diff_props, pct)
from .logit import logit_fit, price_equivalents, flip_point
from .features import move_features, FeatureSpace
from .cluster import kmeans
from .svm import LinearSVM
from .rules import segment_table, decision_list, variance_split
from .causal import effect_tree, policy_tree, policy_value, holdout_trial, members_needed, pairs_needed

__all__ = ["mean", "variance", "mean_ci", "paired_diff", "bootstrap_ci", "wilson", "diff_props", "pct",
           "logit_fit", "price_equivalents", "flip_point", "move_features", "FeatureSpace", "kmeans",
           "LinearSVM", "segment_table", "decision_list", "variance_split", "effect_tree", "policy_tree",
           "policy_value", "holdout_trial", "members_needed", "pairs_needed"]
