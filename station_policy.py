"""Station-wide publication rules shared by the desk and playout services.

The published knob is how a double-candidate (flex) order treats a candidate
that an ordinary order had occupied before that ordinary was withdrawn
unplayed.

``permanent`` (default): once an ordinary order has taken a candidate, the
candidate stays disqualified for the flex order for good, even after that
ordinary order is confirmed withdrawn unplayed.

``restore``: a candidate comes back once every ordinary order that blocked it
is confirmed withdrawn unplayed - but only while the candidate has not yet
been passed and the flex order has not been locked onto a beat.
"""
import os

POLICIES = frozenset({'permanent', 'restore'})
DEFAULT_POLICY = 'permanent'
ENV_VAR = 'HB_FLEX_YIELD_POLICY'


def yield_policy():
    value = os.environ.get(ENV_VAR, '').strip().lower()
    return value if value in POLICIES else DEFAULT_POLICY
