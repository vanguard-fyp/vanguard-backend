"""AWS Lambda entry point for the push worker (handler: ``lambda_function.handler``).

Two kinds of events reach it:

* SQS batch — the API sends ``{"job_id": "..."}`` to the push
  queue (``vanguard-<env>-push``). Each record is processed on its own; a record that raises is reported
  back as a batch item failure so SQS retries only that one (then moves it to
  the dead-letter queue after a few attempts). ``main.process`` claims a job
  before sending, so a retry never sends twice.
* ``{"sweep": true}`` — an EventBridge schedule every 5 minutes, which sends
  anything still pending (queued while dispatch was off, or never delivered).

Secrets are read once per cold start from SSM Parameter Store (SecureString),
named by these environment variables:

* ``SSM_SUPABASE_SERVICE_ROLE_KEY`` → ``SUPABASE_SERVICE_ROLE_KEY``
* ``SSM_FIREBASE_SERVICE_ACCOUNT``  → ``FIREBASE_SERVICE_ACCOUNT_JSON``
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger()
log.setLevel(logging.INFO)

_SECRETS = {
    "SUPABASE_SERVICE_ROLE_KEY": "SSM_SUPABASE_SERVICE_ROLE_KEY",
    "FIREBASE_SERVICE_ACCOUNT_JSON": "SSM_FIREBASE_SERVICE_ACCOUNT",
}


def _load_secrets() -> None:
    wanted = {env: os.environ[param] for env, param in _SECRETS.items()
              if not os.environ.get(env) and os.environ.get(param)}
    if not wanted:
        return
    import boto3  # bundled in the Lambda Python runtime

    ssm = boto3.client("ssm")
    for env, name in wanted.items():
        os.environ[env] = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


_load_secrets()

import main as worker  # noqa: E402 — needs the secrets in the environment first


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    if event.get("sweep"):
        result = worker.sweep()
        log.info("sweep: %d job(s)", len(result["processed"]))
        return result

    failures: list[dict[str, str]] = []
    for record in event.get("Records", []):
        try:
            job_id = str(json.loads(record["body"])["job_id"])
            outcome = worker.process(job_id)
            log.info("job %s: %s", job_id, outcome.get("status") or outcome.get("skipped"))
        except Exception:  # noqa: BLE001 — retry just this record
            log.exception("push job failed for message %s", record.get("messageId"))
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
