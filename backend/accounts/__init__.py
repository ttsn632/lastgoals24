"""API for the Lastgoals24 app, behind `ENABLE_ACCOUNTS`: accounts, own bet slips, assistant.

The website shows live scores only and uses nothing of this. Nothing in here is imported
while the flag is off. Lastgoals24 offers no bets: users
only file slips they already have and see how they stand.

* `database.py`: SQLite, the only place with SQL.
* `auth.py`, `mail.py`: magic-link login, sessions, rate limit.
* `app_links.py`: the login link that opens the app, and the page shown without it.
* `bookmakers.py`: one spelling per betting company.
* `slips.py`: slip models and what the app and the assistant see of a slip.
* `evaluate.py`, `matching.py`: pure functions, tips -> status and tips -> fixtures.
* `rules.py`, `settle.py`: pure functions for all other bets: what a rule may say, and how a
  bet with a rule stands. `recognition.py` has Claude read each bet's text once.
* `fixtures.py`: match states for slips, including days the live list does not hold, and
  events and statistics of finished matches.
* `images.py`, `page_text.py`, `ai.py`: photo -> small JPEG in memory, or page text without
  customer data -> Claude; the chat.
* `routes.py`: the HTTP API and wiring.
"""
