# Vanguard push worker

Sends citizen push notifications. The API only queues a row in `push_jobs`
(announcement published, strong AI prediction, or an officer's manual push).
This worker loads the matching device tokens, sends through FCM in batches of
500, retires dead tokens and writes the counts back to the job.

```
API (FastAPI) ──queue──▶ push_jobs ◀──read/write── push worker ──▶ FCM ──▶ phones
      └──── job_id (http or Pub/Sub) ─────────────────▲
```

It has its own `requirements.txt`. Do not install it into the backend `.venv`.

## 0. Set up Firebase Cloud Messaging (FCM)

**Do I need a Firebase project, or just GCP?** FCM is a Firebase product, so
Firebase must be turned on. But a Firebase project *is* a Google Cloud
project with Firebase added, so you do not need a second project. Use one
project for everything: Firebase (FCM, the app config) and GCP (the worker,
Pub/Sub, the VM). There is no way to get the Android app config
(`google-services.json`) without the Firebase console.

The Firebase Spark (free) plan is enough for FCM, and FCM itself has no
charge. Billing is needed only later, for Cloud Run functions (your GCP
credits cover it).

1. **Create the project.** If you already made the GCP project, go to
   <https://console.firebase.google.com> → *Create a project* → pick that
   existing Google Cloud project. Otherwise create a new one; it is a GCP
   project too, and you can link billing to it next month.
2. **Add the Android app.** Project overview → *Add app* → Android.
   - Package name: `com.example.vanguard_mobile` (from
     `vanguard_mobile/android/app/build.gradle.kts`). If you want to rename
     the package, do it before this step: Firebase is tied to the name.
   - Download `google-services.json` and put it in `vanguard_mobile/android/app/`.
3. **Turn on the Google Services Gradle plugin** (only after step 2, or
   the Android build fails without the JSON):
   - `vanguard_mobile/android/settings.gradle.kts`, inside `plugins { }`:
     `id("com.google.gms.google-services") version "4.4.2" apply false`
   - `vanguard_mobile/android/app/build.gradle.kts`, inside `plugins { }`:
     `id("com.google.gms.google-services")`
4. **Check the FCM API is on.** Project settings → *Cloud Messaging* →
   "Firebase Cloud Messaging API (V1)" should be *Enabled* (the legacy API
   is not used).
5. **Get a key for local testing only.** Project settings → *Service accounts* →
   *Generate new private key*. Save it outside the repo (for example
   `C:\keys\vanguard-firebase-adminsdk.json`); key files are git-ignored.
   On GCP you will not need it: delete it after deploying.
6. **Run the app on a real phone or a Play Store emulator image.** On first
   launch it asks for notification permission (Android 13+). Allow location
   too: the app then sends its position with the token, and the backend
   stores the district so area alerts reach it.
7. **Send a test from the Firebase console (optional).** *Messaging* →
   *New campaign* → *Notifications* → *Send test message*. Paste the device
   token from `device_tokens.token` in Supabase. This checks the phone side
   before the worker is involved.

iOS later: an Apple developer account, an APNs auth key (.p8) uploaded under
Project settings → Cloud Messaging, and `GoogleService-Info.plist` in the
iOS app.

## 1. Run it on your PC (before GCP)

You need the service-account key from step 0.5.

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
$env:GOOGLE_APPLICATION_CREDENTIALS = "C:\keys\vanguard-firebase-adminsdk.json"
.venv\Scripts\functions-framework --target push_http --port 8090
```

Backend `.env.development`:

```
PUSH_DISPATCH_MODE=http
PUSH_DISPATCH_URL=http://localhost:8090
PUSH_DISPATCH_SECRET=<same string as PUSH_WORKER_SECRET>
```

Test it end to end: on the web console, publish a broadcast to your phone's
district with *Send push notification* ticked; the phone should ring within
seconds. Or call `POST /api/v1/notifications/push-jobs` (an officer token), then
`GET /api/v1/notifications/push-jobs` to see `recipients` / `success_count`.
Send everything still queued: `POST http://localhost:8090` with body `{"sweep": true}`.

## 2. Deploy on GCP (Cloud Run functions, Pub/Sub trigger)

Use the same GCP project as Firebase. Then the function's service account can
send FCM without any key file. Region `asia-southeast1` (Singapore) is the
closest to Malaysia. Run these from `vanguard-backend/cloud/push_worker`.

```bash
gcloud config set project <project-id>
gcloud services enable cloudfunctions.googleapis.com run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com pubsub.googleapis.com eventarc.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com fcm.googleapis.com

# Identity the worker runs as
gcloud iam service-accounts create push-worker
gcloud projects add-iam-policy-binding <project-id> \
  --member=serviceAccount:push-worker@<project-id>.iam.gserviceaccount.com \
  --role=roles/firebasecloudmessaging.admin

# Supabase key as a secret
printf "%s" "<service role key>" | gcloud secrets create supabase-service-role --data-file=-
gcloud secrets add-iam-policy-binding supabase-service-role \
  --member=serviceAccount:push-worker@<project-id>.iam.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor

gcloud pubsub topics create vanguard-push

gcloud functions deploy vanguard-push --gen2 --runtime=python312 --region=asia-southeast1 \
  --source=. --entry-point=push_pubsub --trigger-topic=vanguard-push \
  --service-account=push-worker@<project-id>.iam.gserviceaccount.com \
  --set-env-vars=SUPABASE_URL=https://<project>.supabase.co \
  --set-secrets=SUPABASE_SERVICE_ROLE_KEY=supabase-service-role:latest \
  --memory=512Mi --timeout=300s --max-instances=10
```

Backend `.env` (on the VM):

```
PUSH_DISPATCH_MODE=pubsub
PUSH_PUBSUB_TOPIC=projects/<project-id>/topics/vanguard-push
```

The VM's service account needs `roles/pubsub.publisher` on the topic:

```bash
gcloud pubsub topics add-iam-policy-binding vanguard-push \
  --member=serviceAccount:<vm-service-account> --role=roles/pubsub.publisher
```

### Optional: sweep for jobs left behind

Deploy the HTTP entry point too, and call it every 5 minutes. This sends jobs
that were queued while dispatch was `off` or failed to reach Pub/Sub.

```bash
gcloud functions deploy vanguard-push-sweep --gen2 --runtime=python312 --region=asia-southeast1 \
  --source=. --entry-point=push_http --trigger-http --no-allow-unauthenticated \
  --service-account=push-worker@<project-id>.iam.gserviceaccount.com \
  --set-env-vars=SUPABASE_URL=https://<project>.supabase.co \
  --set-secrets=SUPABASE_SERVICE_ROLE_KEY=supabase-service-role:latest

gcloud functions add-invoker-policy-binding vanguard-push-sweep --region=asia-southeast1 \
  --member=serviceAccount:push-worker@<project-id>.iam.gserviceaccount.com

gcloud scheduler jobs create http vanguard-push-sweep --location=asia-southeast1 \
  --schedule="*/5 * * * *" --http-method=POST \
  --uri="$(gcloud functions describe vanguard-push-sweep --gen2 --region=asia-southeast1 --format='value(serviceConfig.uri)')" \
  --headers=Content-Type=application/json --message-body='{"sweep": true}' \
  --oidc-service-account-email=push-worker@<project-id>.iam.gserviceaccount.com
```

(To use HTTP instead of Pub/Sub from the backend: `PUSH_DISPATCH_MODE=http`,
`PUSH_DISPATCH_URL=<function URL>`, `PUSH_DISPATCH_USE_ID_TOKEN=true`, and give
the VM's service account `roles/run.invoker` on that function.)

## Job status

| status | meaning |
|---|---|
| `queued` | waiting for the worker (dispatch `off`, or not sent yet) |
| `dispatched` / `dispatch_failed` | handed to the worker / could not reach it (retry from the API) |
| `sending` | the worker claimed it |
| `sent` / `partial` / `failed` | all / some / none delivered (`last_error` shows why) |
| `no_recipients` | no active device in that area |
| `expired` | not sent: past `expires_at` |
| `cancelled` | an officer cancelled it before sending |

The worker claims a job before sending, so calling it twice does not send twice.
A `failed` job that is retried is sent again to the whole area.
