"""Operator-only features: cache settings and the pipeline playground (/eval).

Visitors to a hosted server must not clear shared caches or run the playground on the
server's resources. The operator unlocks them in a browser with ADMIN_TOKEN, which the
browser keeps with its API keys and sends as the X-Key-ADMIN-TOKEN header.
"""

import hmac
import os
from fastapi.responses import JSONResponse
from backend import owners

HEADER = "x-key-admin-token"
# Prefix match: any new route under these paths is closed too.
_PATHS = ("/api/settings/cache", "/api/playground")
LOCKED = "Operator access is required: enter the operator token in Settings → Cache."


# The operator is whoever sends ADMIN_TOKEN; with no token configured, nobody is.
def allowed(request):
    # A local, one-person install has no visitors to protect against.
    if owners.single_user():
        return True
    expected = os.environ.get("ADMIN_TOKEN", "")
    given = request.headers.get(HEADER, "")
    # Constant-time comparison, so response timing doesn't reveal the token.
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


# Runs before every request: refuse operator-only paths to everyone else.
async def middleware(request, call_next):
    if request.url.path.startswith(_PATHS) and not allowed(request):
        return JSONResponse({"detail": LOCKED}, 403)
    return await call_next(request)
