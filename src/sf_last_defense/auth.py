"""Salesforce authentication via JWT Bearer Token flow."""

import logging
import time
from pathlib import Path

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from simple_salesforce import Salesforce

from .config import AppConfig

logger = logging.getLogger(__name__)


def _build_jwt_assertion(config: AppConfig) -> str:
    """Build a signed JWT assertion for the OAuth 2.0 JWT Bearer flow."""
    import base64
    import json

    key_path = Path(config.salesforce.private_key_path)
    if not key_path.exists():
        raise FileNotFoundError(f"Private key not found: {key_path}")

    private_key = serialization.load_pem_private_key(
        key_path.read_bytes(), password=None
    )

    now = int(time.time())
    payload = {
        "iss": config.salesforce.consumer_key,
        "sub": config.salesforce.username,
        "aud": config.salesforce.login_url,
        "exp": now + 300,  # 5 minute expiry
    }

    # Build JWT manually: header.payload.signature
    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "RS256", "typ": "JWT"}).encode()
    ).rstrip(b"=")

    claims = base64.urlsafe_b64encode(
        json.dumps(payload).encode()
    ).rstrip(b"=")

    signing_input = header + b"." + claims

    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    encoded_sig = base64.urlsafe_b64encode(signature).rstrip(b"=")

    return (signing_input + b"." + encoded_sig).decode()


def authenticate(config: AppConfig) -> Salesforce:
    """Authenticate to Salesforce using JWT Bearer Token flow.

    Returns an authenticated simple_salesforce.Salesforce instance.
    """
    assertion = _build_jwt_assertion(config)

    token_url = f"{config.salesforce.login_url}/services/oauth2/token"
    resp = requests.post(token_url, data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion,
    }, timeout=30)

    if resp.status_code != 200:
        raise RuntimeError(
            f"JWT authentication failed ({resp.status_code}): {resp.text}"
        )

    token_data = resp.json()
    instance_url = token_data["instance_url"]
    access_token = token_data["access_token"]

    logger.info("Authenticated to %s as %s", instance_url, config.salesforce.username)

    return Salesforce(
        instance_url=instance_url,
        session_id=access_token,
        version=config.salesforce.api_version,
    )
