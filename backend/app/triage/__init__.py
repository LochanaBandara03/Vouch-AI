"""Triage: a fixed-weight risk score, per-finding features, reason text, a reviewer prior, the
queue order, and an optional trained model (train.py, model.py) that only reorders the queue once an
admin activates it. Nothing here creates, changes, hides or decides a finding. It orders the review queue
and says why; every pending finding still needs a human decision."""
