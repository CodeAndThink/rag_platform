"""Daily limits for questions asked without signing in."""
import hashlib
import hmac
from ipaddress import ip_address

from app.errors import ApiError
from app.storage import Repository

TODAY = "(now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date"


def address_key(address: str, secret: str) -> str:
    """Code stored in place of a network address. Without the secret it cannot be turned back into one."""
    try:
        ip = ip_address(address)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        # One connection usually has a whole /64 of IPv6 addresses, so count them as one guest.
        address = str(ip) if ip.version == 4 else ip.packed[:8].hex()
    except ValueError:
        pass
    return hmac.new(secret.encode(), f"guest-address:{address}".encode(), hashlib.sha256).hexdigest()


def take_guest_question(repo: Repository, limit: int, address: str | None = None,
                        address_limit: int | None = None) -> None:
    """Count one question for today, or raise when the day is used up for this address or for all guests.

    Single statements, so questions arriving together cannot pass a limit. The day follows Vietnam time.
    An error undoes both counts: a question refused by one limit does not use up the other.
    """
    with repo.connect() as conn:
        if address_limit is not None and conn.execute(
                f"""INSERT INTO guest_address_usage (day, address, questions) VALUES ({TODAY}, %(address)s, 1)
                    ON CONFLICT (day, address) DO UPDATE SET questions = guest_address_usage.questions + 1
                    WHERE guest_address_usage.questions < %(limit)s::int
                    RETURNING questions""", {"address": address, "limit": address_limit}).fetchone() is None:
            raise ApiError("GUEST_ADDRESS_LIMIT_REACHED")
        total = conn.execute(
            f"""INSERT INTO guest_usage (day, questions)
                SELECT {TODAY}, 1 WHERE %(limit)s::int > 0
                ON CONFLICT (day) DO UPDATE SET questions = guest_usage.questions + 1
                WHERE guest_usage.questions < %(limit)s::int
                RETURNING questions""", {"limit": limit}).fetchone()
        if total is None:
            raise ApiError("GUEST_LIMIT_REACHED")
        if address_limit is not None and total["questions"] == 1:
            # The first question of a day clears the codes of the days before.
            conn.execute(f"DELETE FROM guest_address_usage WHERE day < {TODAY}")
