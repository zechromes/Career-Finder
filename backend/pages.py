"""Pages operations, separate from HTTP route declarations."""

import base64
import hashlib
import re
from fastapi.responses import FileResponse, JSONResponse
from backend.paths import DIST_DIR

# Strict page policy: the browser keeps API keys, so injected or third-party scripts must
# not run. Company logos may come from any HTTPS site; fonts come from Google Fonts.
_POLICY = (
    "default-src 'self'; script-src 'self' {inline}; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


# Allow only the page's own inline scripts (the theme script), by their exact hash.
def _content_security_policy(html):
    hashes = [
        "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
        for body in re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    ]
    return _POLICY.format(inline=" ".join(hashes))


# Serve the built application entry point when a frontend build is available.
async def index():
    index_file = DIST_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse(
            status_code=503,
            content={
                "message": "Vue frontend is not built. Run `npm install` and `npm run build` in frontend/."
            },
        )
    policy = _content_security_policy(index_file.read_text(encoding="utf-8"))
    return FileResponse(index_file, headers={"Content-Security-Policy": policy})


# Return the frontend entry point for supported client-side navigation.
async def spa_route():
    return await index()
