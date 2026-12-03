"""CheckoutLens extractors (Phase 4): pure functions from captured snapshots to
prices, bill lines, controls, timers, offer/decline pairs and a per-device
timeline. When evidence is missing or ambiguous they return "not evaluated"
with a warning; they never guess an amount."""
