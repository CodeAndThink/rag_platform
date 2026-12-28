"""Daily limit for questions asked without signing in."""
from app.storage import Repository


def take_guest_question(repo: Repository, limit: int) -> bool:
    """Count one question for today, or return False when the day is used up.

    A single statement, so questions arriving together cannot pass the limit. The day follows Vietnam time.
    """
    with repo.connect() as conn:
        return conn.execute(
            """INSERT INTO guest_usage (day, questions)
               SELECT (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date, 1 WHERE %(limit)s::int > 0
               ON CONFLICT (day) DO UPDATE SET questions = guest_usage.questions + 1
               WHERE guest_usage.questions < %(limit)s::int
               RETURNING questions""", {"limit": limit}).fetchone() is not None
