"""Version 2, behind `ENABLE_ACCOUNTS`: accounts, own bet slips and the assistant chat.

Nothing in here is imported while the flag is off. Lastgoals24 offers no bets: users
only file slips they already have and see how they stand.

* `database.py`: SQLite, the only place with SQL.
* `auth.py`, `mail.py`: magic-link login, sessions, rate limit.
* `slips.py`: slip models and what the browser and the assistant see of a slip.
* `evaluate.py`, `matching.py`: pure functions, tips -> status and tips -> fixtures.
* `fixtures.py`: match states for slips, including days the live list does not hold.
* `images.py`, `ai.py`: photo -> small JPEG in memory -> Claude; the chat.
* `routes.py`: the HTTP API and wiring.
"""
