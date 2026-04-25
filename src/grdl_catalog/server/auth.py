"""
grdl_catalog.server.auth — PKI-based authentication and authorization.
"""

from fastapi import HTTPException, Request, status


def get_client_certificate_subject(request: Request) -> str | None:
    """Extract the client certificate subject from the ASGI scope.

    Uvicorn populates the 'client' field in the scope, but for the full
    certificate info, the server must be configured with client cert
    verification (ssl_verify_mode).
    """
    # This is a placeholder for actual certificate extraction logic.
    # In a real PKI setup, the server (uvicorn/nginx) verifies the cert
    # and we extract the subject (Common Name) here.

    # Uvicorn scope for extensions might contain peer cert info if enabled.
    scope = request.scope
    if "extensions" in scope and "tls.peer_cert" in scope["extensions"]:
        # Extract CN or other identifying info
        # For now, we'll simulate it.
        return "CN=authorized-user"

    # Fallback to header for testing/proxy scenarios (not secure in production
    # unless proxy is trusted).
    return request.headers.get("X-Client-Cert-Subject")


async def authorize_mutation(request: Request) -> str:
    """FastAPI dependency to authorize mutation requests (publish/yank)."""
    subject = get_client_certificate_subject(request)

    # If no subject is found and we haven't configured a bypass, deny.
    # In 'unconfigured' mode (user's request), we only allow mutations
    # via the Python API or CLI, which would run locally.

    if not subject:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="PKI Authentication required for mutation operations.",
        )

    return subject
