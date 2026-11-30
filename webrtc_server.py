import asyncio
import json
import os
import hmac
import hashlib
from datetime import datetime
import websockets

HOST = "127.0.0.1"
PORT = 8766

INVITATIONS_FILE = os.path.expanduser(
    "~/dantez_data/invitations.json"
)
PASSWORD_FILE = os.path.expanduser(
    "~/.dantez_admin_password"
)

OPERATOR_SESSIONS_FILE = os.path.expanduser(
    "~/dantez_data/webrtc/operator_sessions.json"
)

def check_operator_token(token):
    if not isinstance(token, str) or len(token) < 32:
        return False

    digest = hashlib.sha256(token.encode()).hexdigest()

    try:
        with open(OPERATOR_SESSIONS_FILE, encoding="utf-8") as f:
            stored = json.load(f)

        expiry = stored.get(digest)
        return bool(expiry) and datetime.now() < datetime.fromisoformat(expiry)
    except (OSError, ValueError, TypeError):
        return False

sessions = {}

def load_invitation(token):
    try:
        with open(INVITATIONS_FILE, encoding="utf-8") as f:
            invitations = json.load(f)

        item = invitations.get(token)
        if not item or item.get("kind") != "remote":
            return None

        expiry = datetime.fromisoformat(item["expires_at"])
        if datetime.now() >= expiry:
            return None

        if not item.get("screen_consent_at"):
            return None

        return item
    except (OSError, ValueError, KeyError, TypeError):
        return None

def check_admin(password):
    try:
        with open(PASSWORD_FILE, encoding="utf-8") as f:
            expected = f.read().strip()
        return bool(expected) and hmac.compare_digest(
            password, expected
        )
    except OSError:
        return False

async def handler(ws):
    token = None
    role = None

    try:
        first = json.loads(
            await asyncio.wait_for(ws.recv(), timeout=15)
        )

        token = first.get("session")
        role = first.get("role")

        if not isinstance(token, str) or len(token) != 32:
            await ws.close(code=1008, reason="Invalid invitation")
            return

        if not load_invitation(token):
            await ws.close(code=1008, reason="Consent required")
            return

        if role == "operator":
            if not check_operator_token(first.get("operator_token")):
                await ws.close(code=1008, reason="Unauthorized")
                return
        elif role != "guest":
            await ws.close(code=1008, reason="Invalid role")
            return

        room = sessions.setdefault(token, {})

        if role in room:
            await ws.close(code=1008, reason="Already connected")
            return

        room[role] = ws

        await ws.send(json.dumps({
            "type": "connected",
            "role": role
        }))
        peer_role = "guest" if role == "operator" else "operator"
        peer = room.get(peer_role)
        if peer:
            notice = json.dumps({"type": "peer_connected"})
            await ws.send(notice)
            await peer.send(notice)

        async for raw in ws:
            if len(raw) > 16384:
                continue

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            if not load_invitation(token):
                await ws.close(code=1008, reason="Session expired")
                break

            if msg.get("type") not in (
                "offer", "answer", "ice", "hangup"
            ):
                continue

            peer_role = (
                "guest" if role == "operator" else "operator"
            )
            peer = room.get(peer_role)

            if peer:
                await peer.send(json.dumps({
                    "type": msg["type"],
                    "data": msg.get("data")
                }))

    except (asyncio.TimeoutError, websockets.ConnectionClosed):
        pass
    except Exception as exc:
        print("Session error:", type(exc).__name__, flush=True)
    finally:
        if token in sessions and role:
            sessions[token].pop(role, None)

            peer_role = (
                "guest" if role == "operator" else "operator"
            )
            peer = sessions[token].get(peer_role)

            if peer:
                try:
                    await peer.send(
                        json.dumps({"type": "peer_disconnected"})
                    )
                except Exception:
                    pass

            if not sessions[token]:
                sessions.pop(token, None)

async def main():
    async with websockets.serve(
        handler,
        HOST,
        PORT,
        max_size=16384
    ):
        print(
            "DANTEZ WebRTC signaling готов: "
            "127.0.0.1:8766",
            flush=True
        )
        await asyncio.Future()

if __name__ == "__main__":
    asyncio.run(main())
