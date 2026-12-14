"""Optional local presence checks. A camera match is never a workspace credential."""

import base64
import hashlib
import hmac
from functools import lru_cache
from threading import Lock

from .keys import consume
from .state import AccessDenied

WEIGHTS = {
    "yunet.onnx": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    "sface.onnx": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}
MIN_COSINE = 0.50


def key(secret, account):
    subject = b"Nex face template v1\0" + account.encode()
    return base64.urlsafe_b64encode(hmac.digest(secret.encode(), subject, "sha256"))


def directory(store):
    return getattr(store, "model_assets", store.root / "assets") / "faces"


@lru_cache(maxsize=2)
def engine(root):
    for name, expected in WEIGHTS.items():
        with (root / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("The private presence weights could not be verified.")
    import cv2
    try:
        detector = cv2.FaceDetectorYN.create(str(root / "yunet.onnx"), "", (320, 320), 0.8)
        recognizer = cv2.FaceRecognizerSF.create(str(root / "sface.onnx"), "")
        return cv2, detector, recognizer, Lock()
    except cv2.error:
        raise ValueError("The private presence models could not be loaded.") from None


def available(store):
    try:
        from cryptography.fernet import Fernet  # noqa: F401 - optional runtime capability
        engine(directory(store))
        return True
    except (ImportError, OSError, ValueError):
        return False


def bounded_jpeg(raw):
    # Parse only supported, self-contained baseline or progressive JPEG headers
    # before allocating decoded pixels.
    if not 32 <= len(raw) <= 256_000 or not raw.startswith(b"\xff\xd8"):
        return False
    i = 2
    while i + 10 < len(raw) and raw[i] == 0xff:
        marker = raw[i + 1]
        size = int.from_bytes(raw[i+2:i+4])
        if size < 2 or i + 2 + size > len(raw):
            return False
        if marker in (0xc0, 0xc2):
            return all(64 <= int.from_bytes(raw[pos:pos+2]) <= 768 for pos in (i+5, i+7))
        if marker not in (0xc4, 0xdb, 0xdd, 0xfe) and not 0xe0 <= marker <= 0xef:
            return False
        i += 2 + size
    return False


def extract(store, jpeg, *, identify):
    if not bounded_jpeg(jpeg):
        raise ValueError("Use a small JPEG from the active camera.")
    try:
        import numpy as np
        cv2, detector, recognizer, lock = engine(directory(store))
    except (ImportError, OSError) as error:
        raise ValueError("Install the private presence models and OpenCV.") from error
    try:
        with lock:
            frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise ValueError("The camera frame could not be decoded.")
            detector.setInputSize((frame.shape[1], frame.shape[0]))
            _, faces = detector.detect(frame)
            count = 0 if faces is None else len(faces)
            if not identify or count != 1:
                return count, None
            aligned = recognizer.alignCrop(frame, faces[0])
            vector = np.ravel(recognizer.feature(aligned)).astype("<f4")
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or norm < 1e-6:
                return count, None
            return count, vector / norm
    except cv2.error:
        raise ValueError("The camera presence check failed.") from None


def status(store):
    with store.privacy.transaction() as db:
        enrolled = db.execute("SELECT 1 FROM owner_face").fetchone() is not None
    return {"enrolled": enrolled, "available": available(store)}


def update(store, client, body):
    delete = body.get("action") == "delete"
    if delete:
        subject = "delete"
    else:
        try:
            from cryptography.fernet import Fernet
        except ImportError as error:
            raise ValueError("Install the private presence dependencies.") from error
        from ..vision.storage import require_encrypted
        require_encrypted(store)
        if body.get("action") != "enroll" or not isinstance(body.get("jpeg"), str):
            raise ValueError("Choose an enrollment action.")
        jpeg = base64.b64decode(body["jpeg"], validate=True)
        subject = "enroll-" + hashlib.sha256(jpeg).hexdigest()
    with store.privacy.transaction(write=True) as db:
        consume(db, client, "face", subject, body)
        if delete:
            db.execute("DELETE FROM owner_face")
        else:
            count, vector = extract(store, jpeg, identify=True)
            if count != 1 or vector is None:
                raise ValueError("Enroll one clearly visible face at a time.")
            encrypted = Fernet(store.face_key).encrypt(vector.tobytes())
            db.execute("INSERT OR REPLACE INTO owner_face VALUES(1,?)", (encrypted,))
        db.execute("DELETE FROM private_voice_grants")
    return status(store)


def check(store, jpeg, *, identify):
    count, candidate = extract(store, jpeg, identify=identify)
    match = False
    if candidate is not None:
        import numpy as np
        try:
            from cryptography.fernet import Fernet, InvalidToken
        except ImportError as error:
            raise ValueError("Install the private presence dependencies.") from error
        with store.privacy.transaction() as db:
            row = db.execute("SELECT template FROM owner_face").fetchone()
        if row:
            try:
                known = np.frombuffer(Fernet(store.face_key).decrypt(row[0]), dtype="<f4")
                match = known.shape == candidate.shape and float(known @ candidate) >= MIN_COSINE
            except InvalidToken as error:
                raise AccessDenied("Re-enroll your face on this server.") from error
    return {"count": count, "recognized": match}


def observe(store, source, jpeg):
    """Only opt-in owner enrollment enables ambient matching. Never track others."""
    with store.privacy.transaction() as db:
        if db.execute("SELECT 1 FROM owner_face").fetchone() is None:
            return None
    try:
        return check(store, jpeg, identify=True)
    except (AccessDenied, ValueError):
        return None
