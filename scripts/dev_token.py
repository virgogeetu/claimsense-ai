"""Print a dev-only user token for the local stack.

Usage: python scripts/dev_token.py adj-001 [ADJUSTER|SUPERVISOR]
Signed with CLAIMSENSE_JWT_SECRET (the compose default). Cognito replaces this in AWS.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from claimsense.config import get_settings  # noqa: E402
from claimsense.security import issue_user_token  # noqa: E402

if __name__ == "__main__":
    user = sys.argv[1] if len(sys.argv) > 1 else "adj-001"
    role = sys.argv[2] if len(sys.argv) > 2 else ("SUPERVISOR" if user.startswith("sup") else "ADJUSTER")
    print(issue_user_token(get_settings().jwt_secret, user, role))
