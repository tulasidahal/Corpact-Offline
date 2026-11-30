"""Live SQL access intentionally unavailable."""
class TimedSources:
    def __init__(self,*a,**kw): raise RuntimeError("Use replay.py; database access disabled")
