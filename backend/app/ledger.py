"""
PranaMesh 2070 — Blockchain Merkle-Tree Ledger & Web3 Attestation Engine.

Implements:
  - Authentic Ed25519 asymmetric cryptographic block signing (via `cryptography`,
    with graceful SHA-256 HMAC fallback if cryptography isn't installed in a host venv).
  - Binary Merkle-tree root over every block's telemetry + decision leaves.
  - Full chain-integrity verifier detecting any tampered hash, link, or signature.
  - EIP-712–structured Web3 Green Compute Attestation Certificates ready for
    browser wallet (MetaMask / EIP-1193) co-signing and on-chain anchoring.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

    HAS_ED25519 = True
except Exception:  # pragma: no cover
    HAS_ED25519 = False


def sha256_hex(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def compute_merkle_root(leaves: List[str]) -> str:
    """Computes a canonical binary SHA-256 Merkle root over a list of strings."""
    if not leaves:
        return sha256_hex("empty-merkle-root")
    level = [sha256_hex(leaf) for leaf in leaves]
    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        next_level: List[str] = []
        for i in range(0, len(level), 2):
            next_level.append(sha256_hex(level[i] + level[i + 1]))
        level = next_level
    return level[0]


class BlockchainLedger:
    def __init__(self) -> None:
        self.chain_id = os.getenv("WEB3_CHAIN_ID", "eip155:11155111")  # Sepolia testnet spec
        self._hmac_secret = os.getenv("LEDGER_HMAC_SECRET", "pranamesh-2070-genesis-key").encode("utf-8")
        if HAS_ED25519:
            # Load persistent Ed25519 private key from env (base64 raw 32 bytes) if provided
            key_b64 = os.getenv("LEDGER_ED25519_PRIVATE_KEY_B64", "").strip()
            if key_b64:
                raw_seed = base64.b64decode(key_b64.encode("ascii"))
                self._private_key = Ed25519PrivateKey.from_private_bytes(raw_seed)
            else:
                self._private_key = Ed25519PrivateKey.generate()
            self._public_key = self._private_key.public_key()
            pub_bytes = self._public_key.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )
            self.pubkey_b64 = base64.b64encode(pub_bytes).decode("ascii")
            self.signature_scheme = "Ed25519"
        else:
            self._private_key = None
            self._public_key = None
            self.pubkey_b64 = sha256_hex(self._hmac_secret)[:44]
            self.signature_scheme = "HMAC-SHA256"

    def sign(self, message: str) -> str:
        raw = message.encode("utf-8")
        if HAS_ED25519 and self._private_key is not None:
            sig = self._private_key.sign(raw)
            return base64.b64encode(sig).decode("ascii")
        return hmac.new(self._hmac_secret, raw, hashlib.sha256).hexdigest()

    def verify_signature(self, message: str, signature: str, pubkey_b64: Optional[str] = None) -> bool:
        raw = message.encode("utf-8")
        if HAS_ED25519 and pubkey_b64:
            try:
                pub_bytes = base64.b64decode(pubkey_b64.encode("ascii"))
                pub = Ed25519PublicKey.from_public_bytes(pub_bytes)
                sig_bytes = base64.b64decode(signature.encode("ascii"))
                pub.verify(sig_bytes, raw)
                return True
            except Exception:
                return False
        expected = hmac.new(self._hmac_secret, raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    def build_block(
        self,
        *,
        prev_block_hash: str,
        audit_id: str,
        action: str,
        source_node: str,
        target_node: str,
        carbon_saved_gco2: float,
        sci_score: float,
        leaves: List[str],
        metadata: Dict[str, Any],
    ) -> Dict[str, Any]:
        merkle_root = compute_merkle_root(leaves)
        created_at = datetime.now(timezone.utc)
        header = {
            "prev_block_hash": prev_block_hash,
            "merkle_root": merkle_root,
            "audit_id": audit_id,
            "action": action,
            "source_node": source_node,
            "target_node": target_node,
            "carbon_saved_gco2": round(carbon_saved_gco2, 3),
            "sci_score": round(sci_score, 4),
            "timestamp": created_at.isoformat(),
        }
        canonical_header = json.dumps(header, sort_keys=True, separators=(",", ":"))
        block_hash = sha256_hex(canonical_header)
        signature = self.sign(block_hash)
        return {
            "block_hash": block_hash,
            "prev_block_hash": prev_block_hash,
            "merkle_root": merkle_root,
            "audit_id": audit_id,
            "action": action,
            "source_node": source_node,
            "target_node": target_node,
            "carbon_saved_gco2": round(carbon_saved_gco2, 3),
            "sci_score": round(sci_score, 4),
            "signer_pubkey": self.pubkey_b64,
            "ed25519_signature": signature,
            "signature_scheme": self.signature_scheme,
            "payload_json": {**header, "metadata": metadata, "leaves_count": len(leaves)},
            "created_at": created_at,
        }

    def verify_chain(self, blocks: List[Dict[str, Any]]) -> Tuple[bool, Dict[str, Any]]:
        """Verifies link continuity, block hashes, and Ed25519/HMAC signatures in ascending order."""
        if not blocks:
            return True, {"verified_blocks": 0, "valid": True, "errors": [], "scheme": self.signature_scheme}

        errors: List[str] = []
        expected_prev = "0" * 64
        for idx, b in enumerate(blocks):
            if str(b["prev_block_hash"]).strip() != expected_prev:
                errors.append(f"Block #{b.get('block_index', idx)}: broken prev_block_hash link")
            payload = b["payload_json"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            header = {
                k: payload[k]
                for k in (
                    "prev_block_hash",
                    "merkle_root",
                    "audit_id",
                    "action",
                    "source_node",
                    "target_node",
                    "carbon_saved_gco2",
                    "sci_score",
                    "timestamp",
                )
                if k in payload
            }
            if header:
                recomputed = sha256_hex(json.dumps(header, sort_keys=True, separators=(",", ":")))
                if recomputed != str(b["block_hash"]).strip():
                    errors.append(f"Block #{b.get('block_index', idx)}: block_hash mismatch (tampered)")
            # Always verify every block's signature against its own stored public key
            stored_pubkey = str(b.get("signer_pubkey", "")).strip()
            if not self.verify_signature(
                str(b["block_hash"]).strip(),
                str(b["ed25519_signature"]),
                stored_pubkey or None,
            ):
                errors.append(f"Block #{b.get('block_index', idx)}: invalid cryptographic signature")
            expected_prev = str(b["block_hash"]).strip()

        return len(errors) == 0, {
            "verified_blocks": len(blocks),
            "valid": len(errors) == 0,
            "errors": errors,
            "head_hash": expected_prev,
            "scheme": self.signature_scheme,
        }

    def build_eip712_attestation(
        self,
        *,
        block_index: int,
        block_hash: str,
        carbon_saved_gco2: float,
        sci_score: float,
        wallet_address: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Constructs an EIP-712 typed data payload for Web3 Green Compute Credit attestations."""
        created_iso = datetime.now(timezone.utc).isoformat()
        eip712_data = {
            "domain": {
                "name": "PranaMesh2070 Green Compute Ledger",
                "version": "1",
                "chainId": int(self.chain_id.split(":")[-1]) if ":" in self.chain_id else 11155111,
            },
            "types": {
                "GreenComputeAttestation": [
                    {"name": "blockIndex", "type": "uint256"},
                    {"name": "blockHash", "type": "string"},
                    {"name": "carbonSavedGrams", "type": "uint256"},
                    {"name": "sciMilliGrams", "type": "uint256"},
                    {"name": "operator", "type": "string"},
                    {"name": "issuedAt", "type": "string"},
                ]
            },
            "primaryType": "GreenComputeAttestation",
            "message": {
                "blockIndex": int(block_index),
                "blockHash": block_hash,
                "carbonSavedGrams": max(0, int(round(carbon_saved_gco2))),
                "sciMilliGrams": max(0, int(round(sci_score * 1000))),
                "operator": wallet_address or "autonomous-orchestrator",
                "issuedAt": created_iso,
            },
        }
        cert_hash = sha256_hex(json.dumps(eip712_data, sort_keys=True, separators=(",", ":")))
        return {
            "block_index": block_index,
            "block_hash": block_hash,
            "wallet_address": wallet_address,
            "chain_id": self.chain_id,
            "carbon_saved_gco2": round(carbon_saved_gco2, 3),
            "sci_gco2_per_1k_iters": round(sci_score, 4),
            "certificate_hash": cert_hash,
            "eip712_payload": eip712_data,
        }


ledger = BlockchainLedger()
