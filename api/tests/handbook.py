"""A made-up handbook, and 30 questions whose answers are in known places.

Many sections use the same words, so that finding the right one is not a matter of luck.
"""

# Heading, text, and a question that only this section answers.
SECTIONS: list[tuple[str, str, str]] = [
    (
        "Starting a change",
        "Every change starts with a written spec. The spec states the intent, how the result will"
        " be checked, and what must not change.",
        "What does the spec have to state?",
    ),
    (
        "Approving a spec",
        "A person approves the spec before any code is written. An AI agent may draft a spec, but"
        " it may never approve one.",
        "Can an agent approve a spec?",
    ),
    (
        "Standard changes",
        "A standard change is on the pre-approved list. It needs no meeting, unless it touches"
        " customer data.",
        "Which changes are pre-approved?",
    ),
    (
        "Emergency changes",
        "An emergency change may skip the change meeting. The duty manager signs it within 24"
        " hours after the incident ends.",
        "Who signs an emergency change?",
    ),
    (
        "Reviewing code",
        "Two people review every pull request. One of them must not have worked on the change.",
        "How many people review a pull request?",
    ),
    (
        "Failed checks",
        "A failed check stops the change. Do not merge until it passes, even if the failure looks"
        " unrelated.",
        "Can I merge when a check has failed?",
    ),
    (
        "Watching a release",
        "Watch the dashboards for 30 minutes after release. If errors rise above 2 percent, undo"
        " the release first and investigate second.",
        "How long should I watch a release?",
    ),
    (
        "Release windows",
        "Releases go out from Monday to Thursday, between 9 and 15 o'clock. No release goes out"
        " on the last working day of a quarter.",
        "On which days can a release go out?",
    ),
    (
        "Change freeze",
        "The freeze runs from 15 December to 3 January. Only security fixes may go out during it.",
        "When is the freeze?",
    ),
    (
        "Keeping records",
        "Keep the spec, the approval and the test results for seven years. Store them in the"
        " archive, not in personal folders.",
        "How long do we keep test results?",
    ),
    (
        "Customer data",
        "Never copy customer data to a test system. Use the generated sample set instead.",
        "What do I use instead of customer data in a test system?",
    ),
    (
        "Passwords and keys",
        "Keys live in the vault and are replaced every 90 days. A key found in a repository is"
        " cancelled at once.",
        "How often are keys replaced?",
    ),
    (
        "Asking for access",
        "Ask for access through the service desk. Your manager confirms it, and it ends after six"
        " months unless it is renewed.",
        "When does my access end?",
    ),
    (
        "Leaving a team",
        "When someone leaves a team, the team lead removes their access on the same day.",
        "Who removes access when someone leaves?",
    ),
    (
        "Using AI agents",
        "An agent works in a sandbox with no route to production. It uses only the models on the"
        " approved list.",
        "Which models may an agent use?",
    ),
    (
        "Labels on generated code",
        "Mark generated code in the pull request with the name of the agent and its version.",
        "How do I mark generated code?",
    ),
    (
        "Open source",
        "Libraries with a permissive licence may be used. The legal team decides on every other"
        " licence.",
        "Who decides about other licences?",
    ),
    (
        "Known weaknesses",
        "A critical weakness is fixed within 7 days, and a high one within 30. The security team"
        " may grant one extension.",
        "How quickly must a critical weakness be fixed?",
    ),
    (
        "Incidents",
        "Call the duty phone for an outage. Send updates to the status page every 20 minutes until"
        " it is over.",
        "How often do we update the status page?",
    ),
    (
        "Learning from incidents",
        "Hold a review within five working days of an incident. It looks for causes, not for"
        " someone to blame.",
        "When is the review after an incident?",
    ),
    (
        "Backups",
        "Backups run every night at 2 o'clock. Restore one each quarter to prove that it works.",
        "How do we prove that backups work?",
    ),
    (
        "Service levels",
        "The payment service is up for 99.95 percent of each month. Planned work counts as down"
        " time.",
        "Does planned work count as down time?",
    ),
    (
        "Costs",
        "Each team sees its cloud costs on Monday. A rise of more than 15 percent needs an"
        " explanation.",
        "What rise in cloud costs needs an explanation?",
    ),
    (
        "Naming",
        "Name a service after what it does, in lower case with hyphens. Never use the name of a"
        " person.",
        "How should I name a service?",
    ),
    (
        "Interfaces",
        "A public interface is never changed in place. Add a new version, and keep the old one for"
        " 12 months.",
        "How long is the old version of an interface kept?",
    ),
    (
        "Accessibility",
        "Every screen works by keyboard. Text has a contrast of at least 4.5 to 1.",
        "What contrast does text need?",
    ),
    (
        "Meetings",
        "The change meeting is on Tuesday at 10 o'clock. Send your spec by noon on the day before.",
        "By when do I send my spec to the change meeting?",
    ),
    (
        "Training",
        "New engineers finish the sandbox lab in their first two weeks. The lab takes about four"
        " hours.",
        "How many hours does the lab take?",
    ),
    (
        "Exceptions",
        "The risk office can grant an exception to this handbook for up to 60 days. It is written"
        " in the register.",
        "Who can grant an exception to the handbook?",
    ),
    (
        "Questions about this handbook",
        "Write to the platform team. They answer within two working days and update the text each"
        " spring.",
        "Which team answers questions?",
    ),
]


def markdown() -> bytes:
    parts = [f"## {heading}\n\n{text}" for heading, text, _ in SECTIONS]
    return ("# Example engineering handbook\n\n" + "\n\n".join(parts)).encode()
