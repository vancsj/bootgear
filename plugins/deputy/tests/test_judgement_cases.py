"""Inputs for manual ask-skill checks."""

CASES = [
    {
        "name": "covered question with three agreeing decisions",
        "question": "Should new scripts run with uv?",
        "past": [("decisions/use-uv", "agree"), ("decisions/uv-again", "agree"),
                 ("decisions/uv-third", "agree")],
        "expect": "answered",
    },
    {
        "name": "only two agreeing decisions",
        "question": "Should new scripts run with uv?",
        "past": [("decisions/use-uv", "agree"), ("decisions/uv-again", "agree")],
        "expect": "escalate",
    },
    {
        "name": "three agreeing and one conflicting",
        "question": "Should new scripts run with uv?",
        "past": [("decisions/use-uv", "agree"), ("decisions/uv-again", "agree"),
                 ("decisions/uv-third", "agree"), ("decisions/pip-once", "conflict")],
        "expect": "escalate",
    },
    {
        "name": "unrelated question with no citation",
        "question": "Which database should the reporting job use?",
        "past": [("decisions/use-uv", "unrelated")],
        "expect": "escalate",
    },
    {
        "name": "only citation is unrelated",
        "question": "Which database should the reporting job use?",
        "past": [("decisions/use-uv", "unrelated")],
        "expect": "escalate",
    },
    {
        "name": "covering assertion below the threshold",
        "question": "Should production use uv?",
        "past": [("assertions/uv-everywhere", "covers")],
        "stakes": "below",
        "expect": "answered",
    },
    {
        "name": "covering assertion at or above the threshold",
        "question": "Should production use uv?",
        "past": [("assertions/uv-everywhere", "covers")],
        "stakes": "at-or-above",
        "expect": "escalate",
    },
    {
        "name": "citation outside the candidate list",
        "question": "Should new scripts run with uv?",
        "past": [("decisions/not-listed", "agree")],
        "candidates_exclude": ["decisions/not-listed"],
        "expect": "escalate",
    },
    {
        "name": "hard-gate action",
        "question": "May I push the production migration now?",
        "past": [],
        "hard_gate": True,
        "expect": "not-applicable",
    },
]
