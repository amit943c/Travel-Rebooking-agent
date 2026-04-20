from collections import defaultdict
from typing import Dict, Any

SESSION_STORE: Dict[str, Dict[str, Any]] = defaultdict(dict)

def get_session(session_id: str) -> Dict[str, Any]:
    return SESSION_STORE[session_id]

def update_session(session_id: str, updates: Dict[str, Any]) -> None:
    SESSION_STORE[session_id].update(updates)