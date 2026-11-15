# Vanguard push worker

Sends citizen push notifications. The API only queues a row in `push_jobs`
(announcement published, strong AI prediction, or an officer's manual push).
This worker loads the matching device tokens, sends through FCM in batches of
500, retires dead tokens and writes the counts back to the job.

```
API (FastAPI) ──queue──▶ push_jobs ◀──read/write── push worker (AWS Lambda) ──▶ FCM ──▶ phones
      └── {"job_id"} ──▶ SQS vanguard-prod-push─────────────▲
                         EventBridge every 5 min ── {"sweep": true}
```

| File | Purpose |
|---|---|
| `main.py` | The worker: `process(job_id)`, `sweep()`, and `push_http` for local runs |
| `lambda_function.py` | Lambda entry point (`lambda_function.handler`): SQS batches and the sweep |
| `requirements.txt` | Local run (adds `functions-framework`) |
| `requirements-lambda.txt` | What goes into the Lambda zip |
| `build_lambda.py` | Builds `dist/push-worker.zip` (Linux wheels, works from Windows) |

It has its own requirements. Do not install them into the backend `.venv`.

## 0. Set up Firebase Cloud Messaging (FCM)

FCM is free on Firebase's Spark plan, so no billing is needed. Firebase still runs on a Google Cloud project, but the worker runs on AWS.

1. **Create the project** at <https://console.firebase.google.com>.
2. **Add the Android app.** Package name `com.example.vanguard_mobile` (from `vanguard_mobile/android/app/build.gradle.kts`). Download `google-services.json` into `vanguard_mobile/android/app/`.
3. **Turn on the Google Services Gradle plugin.** This is already done in `settings.gradle.kts` and `app/build.gradle.kts`.
4. **Check the FCM API is on.** Project settings → *Cloud Messaging* → "Firebase Cloud Messaging API (V1)" should be *Enabled*.
5. **Get the service-account key.** Project settings → *Service accounts* → *Generate new private key*. Save it **outside the repo**, e.g. `FYP - Source Code/keys/`. The worker needs it both locally and on Lambda; Terraform stores it in SSM (`firebase_service_account_file` in `terraform.tfvars`).
6. **Run the app on a real phone** and allow notifications (Android 13+) and location.
7. **Send a test (optional).** Firebase console → *Messaging* → *Send test message* to a token from `device_tokens.token`.

iOS later: an Apple developer account, an APNs key (.p8) under Cloud Messaging, and `GoogleService-Info.plist`.

## 1. Run it on your PC

```bash
cd vanguard-backend/cloud/push_worker
uv venv .venv --python 3.12
uv pip install --python .venv -r requirements.txt
```

PowerShell, in the same folder:

```powershell
$env:SUPABASE_URL = "https://<project>.supabase.co"
$env:SUPABASE_SERVICE_ROLE_KEY = "<service role key>"
$env:PUSH_WORKER_SECRET = "<any long random string>"
$env:GOOGLE_APPLICATION_CREDENTIALS = "C:\path\to\firebase-adminsdk.json"
.venv\Scripts\functions-framework --target push_http --port 8090
```

Backend `.env.development`:

```
PUSH_DISPATCH_MODE=http
PUSH_DISPATCH_URL=http://localhost:8090
PUSH_DISPATCH_SECRET=<same string as PUSH_WORKER_SECRET>
```

To test end to end, publish a broadcast with *Send push notification* ticked. To send everything still queued, `POST http://localhost:8090` with `{"sweep": true}`.

## 2. Deploy on AWS (Lambda + SQS)

Terraform manages the worker (`infra/terraform/modules/vanguard/worker.tf`). From `vanguard-backend/`:

```bash
bash infra/tf.sh apply   # rebuilds dist/push-worker.zip; Lambda updates only if the code changed
```

How it's wired (names are for `prod`):

- **SQS `vanguard-prod-push`.** The backend (`PUSH_DISPATCH_MODE=sqs`) sends `{"job_id"}` to it. Visibility timeout is 15 min. After 3 failed receives a message moves to `vanguard-prod-push-dlq`, which keeps it for 14 days.
- **Lambda `vanguard-prod-push`** (python3.12, 512 MB, 300 s): batch size 1, at most 2 running at once. A record that raises is retried on its own (`ReportBatchItemFailures`). Jobs are claimed before sending, so a retry never sends twice.
- **EventBridge rule `vanguard-prod-push-sweep`.** Every 5 minutes it invokes the Lambda with `{"sweep": true}` to send anything left pending.
- **Secrets.** Read at cold start from SSM: `/vanguard/prod/supabase-service-role` and `/vanguard/prod/firebase-service-account`. Terraform writes them as write-only values, so they never appear in state. The Lambda role may only read those two parameters, use that one queue and write its own logs.
- **Cost.** SQS, Lambda and EventBridge stay inside the AWS free tier at this volume. Logs are kept 14 days.

Useful commands:

```bash
MSYS_NO_PATHCONV=1 aws logs tail /aws/lambda/vanguard-prod-push --follow
aws lambda invoke --function-name vanguard-prod-push --cli-binary-format raw-in-base64-out   --payload '{"sweep": true}' /dev/stdout
bash infra/server.sh status          # queue depth and dead-letter count
```

## Job status

| status | meaning |
|---|---|
| `queued` | waiting for the worker (dispatch `off`, or not sent yet) |
| `dispatched` / `dispatch_failed` | handed to the queue / could not reach it (the sweep retries) |
| `sending` | the worker claimed it |
| `sent` / `partial` / `failed` | all / some / none delivered (`last_error` shows why) |
| `no_recipients` | no active device in that area |
| `expired` | not sent: past `expires_at` |
| `cancelled` | an officer cancelled it before sending |
