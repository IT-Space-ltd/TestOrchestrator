"""Durable artifact storage (M9).

Produce → stage (workspace Reports/) → store durably → verify →
expose → cleanup-when-eligible. The workspace file is a STAGING
copy; `Artifact.storage_state` records the lifecycle:

    staged → uploading → stored | failed          (store confirmed)
    stored → expired                              (staging removed)

Backends:
- ``local``   — filesystem root inside the administrator-approved
  roots list (service-accessible storage, NOT the browser's
  machine, NOT worker temp).
- ``mounted`` — same mechanics, but the root must sit under a
  separately approved mounted-share list (administrator-mounted
  SMB/NFS; direct share management is out of scope).
- ``s3``      — boto3-gated: reports unavailable until the
  dependency is approved+installed (separately gated — §2). Two
  provider modes: ``amazon`` (default AWS endpoints) and ``manual``
  (explicit S3-compatible endpoint + addressing options).
- ``gcs``     — Google Cloud Storage via its documented XML-API
  interoperability mode: the boto3 machinery of ``s3`` pinned to
  https://storage.googleapis.com with path-style addressing and
  HMAC credentials (``access_key:secret_key`` refs). Not the JSON
  API — that mode would need a separately-approved SDK.
- ``azure``   — Azure Blob Storage via its REST API (Shared Key or
  SAS authentication) over stdlib+requests — no SDK dependency.
  Azure has NO native S3 protocol; routing it through endpoint
  substitution is not supported.

Every write is idempotent: the key is
``<project_id>/<execution_id>/<attempt>/<rel_path>`` — re-storing
the same execution overwrites identical content, never duplicates.
Verification = size + sha256 after write; failure → ``failed``
state, staging preserved, retry is a re-run of the same transfer.
"""
import concurrent.futures
import hashlib
import os
import secrets
from pathlib import Path

from flask import current_app

WRITE_READ_DELETE_VERIFIED = 'write/read/delete verified'
DESTINATION_REACHABLE = 'destination reachable'
READ_BACK_CHECKSUM = 'read-back + checksum'
TEMPORARY_DELETE = 'temporary delete'
TEMPORARY_WRITE = 'temporary write'
INSECURE_HTTP_SCHEME = 'http://'


class StoreError(Exception):
    pass


# Bounded I/O pool for request-path storage operations. A mounted
# share (NFS 'hard' mount is the common default) can block a syscall
# uninterruptibly — the kernel thread stays in D-state until the
# server returns and NOTHING in-process can preempt it, not even
# cancellation signals. Without a bound, such an op would occupy a
# request-handling thread indefinitely. This pool (2 workers) caps
# kernel-blocked leakage while the request itself returns a timeout
# error promptly. Mount options are NOT touched — hard+sync data
# integrity semantics are preserved; the bound is purely
# application-side request-capacity protection (§storage-4).
_STORE_IO_POOL = concurrent.futures.ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="store-io")
STORE_IO_TIMEOUT_S = 20


def run_bounded(fn, timeout=STORE_IO_TIMEOUT_S):
    """Run a storage I/O op off the calling thread with a timeout.
    Returns fn() result or raises StoreError on timeout — the
    blocked worker may stay parked on the dead share (bounded at
    pool size) but request capacity is never occupied indefinitely.
    """
    fut = _STORE_IO_POOL.submit(fn)
    try:
        return fut.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        raise StoreError(
            "storage operation timed out — destination unresponsive "
            "(possible share outage); retry when it recovers") \
            from None


def portable_object_key(key: str) -> str:
    """Canonical logical object-key form.

    Storage keys are portable identifiers, not host-native filesystem paths:
    slash is the separator in databases, backups, object stores and migration
    reports on every operating system. Accepting a legacy Windows backslash
    spelling at the backend boundary keeps objects written before this
    normalization readable after the data directory moves across platforms.
    """
    return str(key or "").replace("\\", "/")


def _approved_roots(key: str):
    """Administrator-approved filesystem roots — config list, not a
    user-supplied arbitrary path."""
    raw = current_app.config.get(key) or []
    if isinstance(raw, str):
        raw = [r for r in raw.split(os.pathsep) if r]
    return [Path(r).resolve() for r in raw]


def approved_local_roots():
    roots = _approved_roots("TO_ARTIFACT_ROOTS")
    if not roots:
        from flask import current_app as _app
        roots = [Path(_app.instance_path).resolve() / "artifacts"]
    return roots


def approved_mount_roots():
    return _approved_roots("TO_MOUNTED_ROOTS")


def _under(path: Path, roots) -> bool:
    rp = path.resolve()
    return any(rp == r or r in rp.parents for r in roots)


class _FSStore:
    """Shared mechanics for local/mounted backends: writes go
    tmp-file → fsync → atomic rename inside the approved root;
    verification re-hashes the durable copy."""

    def __init__(self, root: Path, subdir: str = ""):
        self.root = root / (subdir or "")

    def _dst(self, key: str) -> Path:
        dst = (self.root / portable_object_key(key)).resolve()
        if not _under(dst, [self.root]):
            raise StoreError("key escapes store root")
        return dst

    def put(self, src: Path, key: str) -> str:
        dst = self._dst(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.parent / (".to-" + secrets.token_hex(6))
        h = hashlib.sha256()
        with open(src, "rb") as f, open(tmp, "wb") as o:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
                o.write(chunk)
            o.flush()
            os.fsync(o.fileno())
        os.replace(tmp, dst)
        # Re-resolve AFTER the rename: a swapped parent (symlink
        # substitution between the key check and the rename) lands
        # outside the root — detect and refuse rather than trusting
        # the check-to-use window.
        if not _under(dst, [self.root]):
            try:
                dst.unlink()
            except OSError:
                pass
            raise StoreError("post-rename containment check failed")
        from .results import sha256_file
        if sha256_file(dst) != h.hexdigest() or \
                dst.stat().st_size != src.stat().st_size:
            raise StoreError("post-write verification failed")
        return dst.relative_to(self.root).as_posix()

    def path(self, ref: str) -> Path:
        return self._dst(ref)

    def open(self, ref: str):
        return open(self._dst(ref), "rb")

    def copy(self, ref: str, key: str) -> str:
        """Independent server-side copy inside the filesystem store.

        copyfile creates a separate inode/content copy (never a hard link),
        then the copied bytes are size/hash verified against the source.
        """
        import shutil
        src = self._dst(ref)
        dst = self._dst(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.parent / (".to-copy-" + secrets.token_hex(6))
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        from .results import sha256_file
        if sha256_file(src) != sha256_file(dst) or \
                src.stat().st_size != dst.stat().st_size:
            raise StoreError("post-copy verification failed")
        return dst.relative_to(self.root).as_posix()

    def list_keys(self, prefix: str = "") -> list[str]:
        root = self.root.resolve()
        prefix = portable_object_key(prefix)
        if not root.is_dir():
            return []
        out = []
        for path in root.rglob("*"):
            if not path.is_file() or path.name.startswith(".to-"):
                continue
            ref = path.relative_to(root).as_posix()
            if not prefix or ref.startswith(prefix):
                out.append(ref)
        return sorted(out)

    def delete(self, ref: str) -> bool:
        p = self._dst(ref)
        if p.is_file():
            p.unlink()
            return True
        return False

    def probe_steps(self):
        """Granular destination checks — reachable → temp write →
        read-back/checksum → temp delete. Returns a list of
        (label, ok, detail) rows; stops at the first hard failure
        since later steps depend on earlier ones."""
        steps = []
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            steps.append((DESTINATION_REACHABLE, True,
                          str(self.root)))
        except OSError as exc:
            steps.append((DESTINATION_REACHABLE, False, str(exc)))
            return steps
        probe = self.root / f".to-probe-{secrets.token_hex(4)}"
        try:
            probe.write_text("probe")
            steps.append((TEMPORARY_WRITE, True, ""))
        except OSError as exc:
            steps.append((TEMPORARY_WRITE, False, str(exc)))
            return steps
        try:
            ok = probe.read_text() == "probe"
            steps.append((READ_BACK_CHECKSUM, ok,
                          "" if ok else "content mismatch"))
            if not ok:
                return steps
        except OSError as exc:
            steps.append((READ_BACK_CHECKSUM, False, str(exc)))
            return steps
        try:
            probe.unlink()
            steps.append((TEMPORARY_DELETE, True, ""))
        except OSError as exc:
            steps.append((TEMPORARY_DELETE, False,
                          f"{exc} — leftover {probe.name}"))
        return steps

    def probe(self) -> tuple:
        steps = self.probe_steps()
        bad = next((s for s in steps if not s[1]), None)
        if bad is None:
            return True, WRITE_READ_DELETE_VERIFIED
        return False, f"{bad[0]}: {bad[2]}"


def _s3_credential(credential_ref):
    if not credential_ref:
        return ""
    from .secrets_store import SecretError, read_secret
    try:
        return read_secret(current_app._get_current_object(), credential_ref)
    except SecretError as exc:
        raise StoreError(f"credential {credential_ref!r}: {exc}") from exc


def _s3_verify_option(cfg):
    # Custom CA: a PEM bundle path, constrained to the administrator-
    # approved roots (same boundary as artifact roots — user-supplied
    # paths never probe arbitrary files). TLS verification is always on;
    # there is no config that disables it.
    ca = (cfg.get("ca_bundle") or "").strip()
    if not ca:
        return True
    ca_path = Path(ca)
    if not _under(ca_path, approved_local_roots()):
        raise StoreError(
            f"CA bundle {ca_path} is outside the approved local roots")
    if not ca_path.is_file():
        raise StoreError(f"CA bundle {ca_path} not found")
    return str(ca_path)


class _S3Store:
    """boto3-backed S3/S3-compatible store — capability-gated: the
    dependency is separately approved, so absence is an honest
    readiness failure, not a silent fallback."""

    def __init__(self, cfg: dict, credential_ref: str = ""):
        self.cfg = cfg
        # TLS is the default — a non-TLS endpoint is only accepted
        # behind an explicit test-only config flag (§2); it must
        # never become a production default. Checked before the
        # dependency gate so the policy holds regardless of boto3.
        ep = (cfg.get("endpoint_url") or "")
        if ep.startswith(INSECURE_HTTP_SCHEME) and not current_app.config.get(
                "TO_S3_ALLOW_INSECURE_ENDPOINTS"):
            raise StoreError(
                "non-TLS S3 endpoint refused — set TLS or mark the "
                "endpoint test-only in config")
        try:
            import boto3                               # gated dep
        except ImportError as exc:
            raise StoreError(
                "S3 storage requires boto3 — pending dependency "
                "approval; local/mounted stores work now") from exc
        # The ref is a SecretRef NAME — resolve through the secrets
        # store; credentials are never stored in config, URLs, or
        # logs. Expected format 'access_key:secret_key'.
        credential = _s3_credential(credential_ref)
        verify = _s3_verify_option(cfg)
        from botocore.config import Config
        self._client = boto3.client(
            "s3",
            region_name=cfg.get("region") or None,
            endpoint_url=cfg.get("endpoint_url") or None,
            aws_access_key_id=credential.split(":", 1)[0] if credential
            else None,
            aws_secret_access_key=(credential.split(":", 1)[1]
                                   if ":" in credential else None),
            verify=verify,
            config=Config(s3={"addressing_style": "path"}
                          if cfg.get("path_style") else {}))
        self.bucket = cfg["bucket"]
        self.prefix = (cfg.get("prefix") or "").strip("/")

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def put(self, src: Path, key: str) -> str:
        k = self._key(key)
        self._client.upload_file(str(src), self.bucket, k)
        head = self._client.head_object(Bucket=self.bucket, Key=k)
        if head.get("ContentLength") != src.stat().st_size:
            raise StoreError("s3 size verification failed")
        return k

    def open(self, ref: str):
        body = self._client.get_object(Bucket=self.bucket,
                                       Key=ref)["Body"]
        return body

    def copy(self, ref: str, key: str) -> str:
        """Server-side object copy inside the same bucket/prefix — the
        bytes do not travel through the application server."""
        target = self._key(key)
        self._client.copy_object(
            Bucket=self.bucket, Key=target,
            CopySource={"Bucket": self.bucket, "Key": ref})
        source_head = self._client.head_object(Bucket=self.bucket, Key=ref)
        target_head = self._client.head_object(Bucket=self.bucket, Key=target)
        if source_head.get("ContentLength") != target_head.get("ContentLength"):
            raise StoreError("s3 copy size verification failed")
        return target

    def list_keys(self, prefix: str = "") -> list[str]:
        out = []
        token = None
        while True:
            kwargs = {"Bucket": self.bucket, "Prefix": self._key(prefix)}
            if token:
                kwargs["ContinuationToken"] = token
            page = self._client.list_objects_v2(**kwargs)
            out.extend(obj["Key"] for obj in page.get("Contents", []))
            if not page.get("IsTruncated"):
                break
            token = page.get("NextContinuationToken")
        return sorted(out)

    def delete(self, ref: str) -> bool:
        self._client.delete_object(Bucket=self.bucket, Key=ref)
        return True

    def probe_steps(self):
        steps = [(DESTINATION_REACHABLE, True,
                  f"bucket {self.bucket}"), ]
        k = self._key(f".to-probe-{secrets.token_hex(4)}")
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except Exception as exc:
            steps[0] = (DESTINATION_REACHABLE, False, str(exc))
            return steps
        steps.append(("authentication", True, ""))
        try:
            self._client.put_object(Bucket=self.bucket, Key=k,
                                    Body=b"probe")
            steps.append((TEMPORARY_WRITE, True, ""))
        except Exception as exc:
            steps.append((TEMPORARY_WRITE, False, str(exc)))
            return steps
        try:
            got = self._client.get_object(
                Bucket=self.bucket, Key=k)["Body"].read()
            ok = got == b"probe"
            steps.append((READ_BACK_CHECKSUM, ok,
                          "" if ok else "content mismatch"))
            if not ok:
                return steps
        except Exception as exc:
            steps.append((READ_BACK_CHECKSUM, False, str(exc)))
            return steps
        try:
            self._client.delete_object(Bucket=self.bucket, Key=k)
            steps.append((TEMPORARY_DELETE, True, ""))
        except Exception as exc:
            steps.append((TEMPORARY_DELETE, False,
                          f"{exc} — leftover key {k}"))
        return steps

    def probe(self) -> tuple:
        steps = self.probe_steps()
        bad = next((s for s in steps if not s[1]), None)
        if bad is None:
            return True, WRITE_READ_DELETE_VERIFIED
        return False, f"{bad[0]}: {bad[2]}"


class _GCSStore(_S3Store):
    """Google Cloud Storage via its documented XML-API
    interoperability mode — boto3 machinery pinned to the GCS XML
    endpoint, path-style addressing, HMAC credentials in the
    'access_key:secret_key' ref format, region 'auto'. The native
    JSON API (service-account OAuth) would require the
    separately-approved google-cloud-storage SDK — not bundled."""

    def __init__(self, cfg: dict, credential_ref: str = ""):
        cfg = dict(cfg)
        cfg["endpoint_url"] = "https://storage.googleapis.com"
        cfg["path_style"] = True
        cfg["region"] = "auto"     # GCS V4-interop accepts 'auto'
        super().__init__(cfg, credential_ref)


class _AzureStore:
    """Azure Blob Storage REST adapter (Shared Key or SAS).

    Azure has no native S3 protocol — this implements the
    documented Blob REST API directly over `requests`, with
    Shared-Key HMAC signing per
    https://learn.microsoft.com/rest/api/storageservices/authorize-with-shared-key

    Config: account_url (e.g. https://acct.blob.core.windows.net or
    an emulator endpoint), container, prefix, auth_mode
    (account_key|sas). credential_ref holds the account key
    (base64) or the SAS token (without the leading '?')."""

    API_VERSION = "2020-10-02"

    def __init__(self, cfg: dict, credential_ref: str = ""):
        import requests  # pinned runtime dep
        self._requests = requests
        self.cfg = cfg
        self.base = self._validated_account_url(cfg)
        self.container = (cfg.get("container") or "").strip()
        if not self.container:
            raise StoreError("Azure store requires a container")
        self.prefix = (cfg.get("prefix") or "").strip("/")
        self.auth_mode = (cfg.get("auth_mode") or "account_key")
        if self.auth_mode not in ("account_key", "sas"):
            raise StoreError(
                f"unknown Azure auth mode {self.auth_mode!r}")
        from urllib.parse import urlparse
        self.account = urlparse(self.base).hostname.split(".")[0] \
            if urlparse(self.base).hostname else ""
        credential = self._read_credential(credential_ref)
        self._key = ""
        self._sas = ""
        if self.auth_mode == "account_key":
            self._configure_account_key(credential)
        else:
            self._configure_sas(credential)

    @staticmethod
    def _validated_account_url(cfg: dict) -> str:
        url = (cfg.get("account_url") or "").strip().rstrip("/")
        if url.startswith(INSECURE_HTTP_SCHEME) and not current_app.config.get(
                "TO_S3_ALLOW_INSECURE_ENDPOINTS"):
            raise StoreError(
                "non-TLS Azure endpoint refused — set TLS or mark "
                "the endpoint test-only in config")
        if not url.startswith("https://") and not (
                url.startswith(INSECURE_HTTP_SCHEME)
                and current_app.config.get(
                    "TO_S3_ALLOW_INSECURE_ENDPOINTS")):
            raise StoreError(
                "Azure store requires a service endpoint URL "
                "(https://<account>.blob.core.windows.net)")
        return url

    @staticmethod
    def _read_credential(credential_ref: str) -> str:
        if not credential_ref:
            return ""
        from .secrets_store import SecretError, read_secret
        try:
            return read_secret(
                current_app._get_current_object(), credential_ref)
        except SecretError as exc:
            raise StoreError(
                f"credential {credential_ref!r}: {exc}") from exc

    def _configure_account_key(self, credential: str) -> None:
        # Accept 'key' or 'account:key' forms.
        if ":" in credential:
            acct, _, k = credential.partition(":")
            if acct and "=" not in acct and "/" not in acct:
                self.account = acct
                credential = k
        self._key = credential.strip()
        if not self._key:
            raise StoreError(
                "Azure account-key authentication requires a "
                "credential reference holding the account key")

    def _configure_sas(self, credential: str) -> None:
        self._sas = credential.strip().lstrip("?")
        if not self._sas:
            raise StoreError(
                "Azure SAS authentication requires a credential "
                "reference holding a SAS token")

    # ---- Shared Key signing ----

    @staticmethod
    def _string_to_sign(account: str, method: str, url: str,
                        headers: dict) -> str:
        """The documented string-to-sign for Shared Key auth —
        separated from signing so the exact construction is unit
        testable against Microsoft's published example."""
        from urllib.parse import parse_qsl, urlparse
        content_length = headers.get("Content-Length", "")
        if content_length in (None, "0"):
            content_length = ""
        std = "\n".join([
            method.upper(),
            headers.get("Content-Encoding", ""),
            headers.get("Content-Language", ""),
            content_length,
            headers.get("Content-MD5", ""),
            headers.get("Content-Type", ""),
            "",                                   # Date (x-ms-date)
            headers.get("If-Modified-Since", ""),
            headers.get("If-Match", ""),
            headers.get("If-None-Match", ""),
            headers.get("If-Unmodified-Since", ""),
            headers.get("Range", ""),
        ])
        ms = sorted(
            (k.lower(), " ".join(str(v).split()))
            for k, v in headers.items()
            if k.lower().startswith("x-ms-"))
        canon_headers = "".join(f"{k}:{v}\n" for k, v in ms)
        parts = urlparse(url)
        qmap: dict = {}
        for k, v in parse_qsl(parts.query, keep_blank_values=True):
            qmap.setdefault(k.lower(), []).append(v)
        canon_res = f"/{account}{parts.path}"
        for k in sorted(qmap):
            canon_res += f"\n{k}:{','.join(sorted(qmap[k]))}"
        return std + "\n" + canon_headers + canon_res

    @classmethod
    def _sign(cls, account: str, key_b64: str, method: str,
              url: str, headers: dict) -> str:
        import base64
        import hmac as _hmac
        sts = cls._string_to_sign(account, method, url, headers)
        digest = _hmac.new(base64.b64decode(key_b64),
                           sts.encode("utf-8"),
                           hashlib.sha256).digest()
        return base64.b64encode(digest).decode()

    def _call(self, method: str, url: str, data=None,
              headers=None, stream=False):
        headers = dict(headers or {})
        if self._sas:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{self._sas}"
        else:
            from email.utils import formatdate
            headers["x-ms-date"] = formatdate(usegmt=True)
            headers["x-ms-version"] = self.API_VERSION
            if data is not None:
                headers["Content-Length"] = str(len(data))
            sig = self._sign(self.account, self._key, method,
                             url, headers)
            headers["Authorization"] = \
                f"SharedKey {self.account}:{sig}"
        resp = self._requests.request(
            method, url, data=data, headers=headers,
            stream=stream, timeout=20)
        return resp

    def _blob_url(self, key: str) -> str:
        return f"{self.base}/{self.container}/{key}"

    def _key_name(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def put(self, src: Path, key: str) -> str:
        k = self._key_name(key)
        resp = self._call(
            "PUT", self._blob_url(k), data=src.read_bytes(),
            headers={"x-ms-blob-type": "BlockBlob"})
        if resp.status_code not in (200, 201):
            raise StoreError(
                f"azure put failed ({resp.status_code}): "
                f"{resp.text[:200]}")
        head = self._call("HEAD", self._blob_url(k))
        if head.status_code == 200 and \
                head.headers.get("Content-Length") != \
                str(src.stat().st_size):
            raise StoreError("azure size verification failed")
        return k

    def open(self, ref: str):
        resp = self._call("GET", self._blob_url(ref), stream=True)
        if resp.status_code != 200:
            raise StoreError(
                f"azure get failed ({resp.status_code}): "
                f"{resp.text[:200]}")
        return resp.raw

    def delete(self, ref: str) -> bool:
        resp = self._call("DELETE", self._blob_url(ref))
        if resp.status_code not in (200, 202, 404):
            raise StoreError(
                f"azure delete failed ({resp.status_code}): "
                f"{resp.text[:200]}")
        return True

    def probe_steps(self):
        steps = [(DESTINATION_REACHABLE, True,
                  f"container {self.container}")]
        url = f"{self.base}/{self.container}?restype=container"
        try:
            resp = self._call("GET", url)
            if resp.status_code != 200:
                steps[0] = (DESTINATION_REACHABLE, False,
                            f"{resp.status_code}: "
                            f"{resp.text[:200]}")
                return steps
        except Exception as exc:
            steps[0] = (DESTINATION_REACHABLE, False, str(exc))
            return steps
        steps.append(("authentication", True,
                      f"{self.auth_mode}"))
        k = self._key_name(f".to-probe-{secrets.token_hex(4)}")
        try:
            resp = self._call("PUT", self._blob_url(k),
                              data=b"probe",
                              headers={"x-ms-blob-type": "BlockBlob"})
            ok = resp.status_code in (200, 201)
            steps.append((TEMPORARY_WRITE, ok,
                          "" if ok else f"{resp.status_code}: "
                                        f"{resp.text[:200]}"))
            if not ok:
                return steps
        except Exception as exc:
            steps.append((TEMPORARY_WRITE, False, str(exc)))
            return steps
        try:
            resp = self._call("GET", self._blob_url(k))
            ok = resp.status_code == 200 and resp.content == b"probe"
            steps.append((READ_BACK_CHECKSUM, ok,
                          "" if ok else f"{resp.status_code}"))
            if not ok:
                return steps
        except Exception as exc:
            steps.append((READ_BACK_CHECKSUM, False, str(exc)))
            return steps
        try:
            resp = self._call("DELETE", self._blob_url(k))
            ok = resp.status_code in (200, 202)
            steps.append((TEMPORARY_DELETE, ok,
                          "" if ok else f"{resp.status_code} — "
                                        f"leftover blob {k}"))
        except Exception as exc:
            steps.append((TEMPORARY_DELETE, False,
                          f"{exc} — leftover blob {k}"))
        return steps

    def probe(self) -> tuple:
        steps = self.probe_steps()
        bad = next((s for s in steps if not s[1]), None)
        if bad is None:
            return True, WRITE_READ_DELETE_VERIFIED
        return False, f"{bad[0]}: {bad[2]}"


def _filesystem_backend(store, cfg):
    root = Path(cfg.get("root") or "")
    roots = (approved_local_roots() if store.kind == "local"
             else approved_mount_roots())
    if not roots:
        raise StoreError(
            f"no approved {store.kind} roots configured — administrator "
            "must set the root list first")
    if not _under(root, roots):
        raise StoreError(
            f"root {root} is outside the approved {store.kind} roots")
    # Share-absence guard (§storage-4): a mounted destination whose mount
    # is gone must NOT silently write into the underlying mount-point
    # directory and report network storage. The configured root must be
    # the mount point itself — additional layout lives in `subdir`.
    if store.kind == "mounted" and not os.path.ismount(root):
        raise StoreError(
            f"mounted store root {root} is not a mount point — the "
            "configured share appears absent; refusing to write to the "
            "underlying directory")
    return _FSStore(root, cfg.get("subdir") or "")


def backend_for(store) -> object:
    """Materialize the backend for an ArtifactStore row. Roots are
    checked against the administrator-approved lists on EVERY use —
    a saved config cannot wander outside policy."""
    cfg = store.config()
    if store.kind in ("local", "mounted"):
        return _filesystem_backend(store, cfg)
    if store.kind == "s3":
        if not cfg.get("bucket"):
            raise StoreError("s3 store requires a bucket")
        return _S3Store(cfg, store.credential_ref)
    if store.kind == "gcs":
        if not cfg.get("bucket"):
            raise StoreError("gcs store requires a bucket")
        return _GCSStore(cfg, store.credential_ref)
    if store.kind == "azure":
        return _AzureStore(cfg, store.credential_ref)
    raise StoreError(f"unknown store kind {store.kind!r}")


def artifact_key(project_id: str, exec_id: str, attempt: int,
                 rel_path: str) -> str:
    """Execution/attempt-scoped durable key — idempotent (same
    execution → same key → overwrite, never duplicate)."""
    safe = rel_path.replace("\\", "/").lstrip("/")
    return f"{project_id}/{exec_id}/{int(attempt or 1)}/{safe}"


def _prepare_artifact_transfers(ex, report_dir):
    """Collect primitive transfer work while applying source-state rows in
    the caller's ORM session. Worker threads receive only paths/keys, never
    the request-scoped session."""
    from .execution import Artifact, ArtifactStore
    store = ArtifactStore.query.filter_by(
        project_id=ex.project_id, active=True).first()
    counts = {"stored": 0, "failed": 0, "skipped": 0}
    if store is None:
        return None, None, [], counts
    try:
        backend = backend_for(store)
    except StoreError as exc:
        store.last_error = str(exc)
        return store, None, [], counts
    snap = ex.snapshot()
    attempt = len(snap.get("bb_attempts") or []) or 1
    rows = Artifact.query.filter_by(execution_id=ex.id).all()
    root = Path(report_dir).resolve()
    transfers = []
    for a in rows:
        src = (root / a.rel_path).resolve()
        # Source containment: a rel_path must never reach outside the
        # report dir — a registered artifact is evidence, not an
        # arbitrary-read primitive.
        if src != root and root not in src.parents:
            a.storage_state = "failed"
            store.last_error = f"containment: {a.rel_path}"[:512]
            counts["failed"] += 1
            continue
        if not src.is_file():
            # Actionable state (§storage-6): the staged source is
            # gone — retry cannot recover it, only a re-run can.
            a.storage_state = "missing"
            counts["skipped"] += 1
            continue
        a.storage_state = "uploading"
        transfers.append({
            "artifact_id": a.id, "source": str(src), "attempt": attempt,
            "key": artifact_key(ex.project_id, ex.id, attempt, a.rel_path),
        })
    return store, backend, transfers, counts


def _transfer_artifact_files(backend, transfers):
    results = {}
    for item in transfers:
        try:
            results[item["artifact_id"]] = (
                True, backend.put(Path(item["source"]), item["key"]), "")
        except Exception as exc:                    # noqa: BLE001
            results[item["artifact_id"]] = (False, "", str(exc)[:512])
    return results


def _finish_artifact_transfers(store, transfers, results, counts,
                               *, commit=True):
    from .extensions import db
    from .execution import Artifact, utcnow
    rows = {row.id: row for row in Artifact.query.filter(
        Artifact.id.in_([item["artifact_id"] for item in transfers] or [""]))}
    for item in transfers:
        row = rows.get(item["artifact_id"])
        if row is None:
            continue
        ok, ref, error = results.get(
            item["artifact_id"], (False, "", "transfer result missing"))
        if ok:
            row.store_id = store.id
            row.storage_ref = ref
            row.storage_state = "stored"
            row.attempt = item["attempt"]
            row.stored_at = utcnow()
            counts["stored"] += 1
        else:
            row.storage_state = "failed"
            store.last_error = error[:512]
            counts["failed"] += 1
    if commit:
        db.session.commit()
    return counts


def store_execution_artifacts(ex, report_dir, *, commit: bool = True) -> dict:
    """Transfer registered artifacts to the project's ACTIVE store.
    Executions without a configured store stay `staged` — local
    workspace is the default historical behavior and stays valid.
    Returns {"stored": n, "failed": n, "skipped": n}."""
    from .extensions import db
    store, backend, transfers, counts = _prepare_artifact_transfers(
        ex, report_dir)
    if store is None:
        return counts
    if backend is None:
        if commit:
            db.session.commit()
        return counts
    results = _transfer_artifact_files(backend, transfers)
    return _finish_artifact_transfers(
        store, transfers, results, counts, commit=commit)


def store_execution_artifacts_bounded(ex, report_dir,
                                      timeout=STORE_IO_TIMEOUT_S,
                                      *, commit: bool = True) -> dict:
    """Bounded variant whose worker performs byte I/O only. All ORM state
    changes are applied back in the caller's session/transaction."""
    from .extensions import db
    store, backend, transfers, counts = _prepare_artifact_transfers(
        ex, report_dir)
    if store is None:
        return counts
    if backend is None:
        if commit:
            db.session.commit()
        return counts
    results = run_bounded(
        lambda: _transfer_artifact_files(backend, transfers), timeout=timeout)
    return _finish_artifact_transfers(
        store, transfers, results, counts, commit=commit)
