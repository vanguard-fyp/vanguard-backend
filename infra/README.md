# Infrastructure

Terraform creates the AWS resources. Two small scripts handle what Terraform shouldn't: building the worker, passing secrets, and configuring the server.

```
infra/
├── terraform/
│   ├── bootstrap/          one-time: S3 bucket for remote state (local state, run once)
│   ├── modules/vanguard/   everything one environment needs (reusable)
│   │   ├── server.tf            Lightsail server, static IP, firewall
│   │   ├── queue.tf             SQS push queue + dead-letter queue
│   │   ├── secrets.tf           SSM SecureString parameters (write-only values)
│   │   ├── backend_identity.tf  send-only IAM user for the backend
│   │   ├── worker.tf            push worker Lambda, SQS trigger, 5-min sweep, logs
│   │   └── budget.tf            monthly cost alert
│   ├── envs/prod/          the production root module (backend, provider, tfvars)
│   └── .tflint.hcl
├── tf.sh                   Terraform wrapper: builds the worker zip, passes secrets
└── server.sh               backend key, CI key, server bootstrap, env upload, status
```

## Practices used

- **Remote state** in a versioned, encrypted, TLS-only S3 bucket with S3-native locking (`use_lockfile`). There's no DynamoDB table and no state file on a laptop.
- **No secrets in state.**
  - The worker's Supabase and Firebase keys go to SSM through write-only arguments (`value_wo`) fed by ephemeral variables. Terraform sends them but never records them.
  - The backend's IAM access key is created outside Terraform (`server.sh backend-key`).
  - Secrets live in `.env.production` and the Firebase JSON, both outside git.
- **Least privilege.**
  - The backend user may only `sqs:SendMessage` to one queue.
  - The Lambda role may only consume that queue, read its two parameters and write its own log group.
- **Environments as roots.** `envs/<env>` calls the shared module with its own state key. A dev environment is a copy of `envs/prod` with different tfvars and `key = "dev/terraform.tfstate"`.
- **Pinned versions.** Terraform `>= 1.11`, AWS provider `~> 6.0`, and `.terraform.lock.hcl` (with Linux, Windows and macOS hashes) are committed.
- **Default tags** on every resource: Project, Environment, ManagedBy, Repository.
- **Reproducible worker builds.** The Lambda zip is byte-identical for the same code, so a plan only shows a change when the code changed.
- **CI checks.** `.github/workflows/terraform.yml` runs `fmt -check`, `validate` and `tflint` on every change under `infra/terraform`. Plans and applies stay manual, from your machine.

## First-time use

From `vanguard-backend/` in Git Bash, logged in with `aws login --profile fyp-dev`:

```bash
# 1. State bucket (once)
terraform -chdir=infra/terraform/bootstrap init
terraform -chdir=infra/terraform/bootstrap apply -var aws_profile=fyp-dev

# 2. Configure prod
cp infra/terraform/envs/prod/backend.hcl.example infra/terraform/envs/prod/backend.hcl          # set the bucket name
cp infra/terraform/envs/prod/terraform.tfvars.example infra/terraform/envs/prod/terraform.tfvars  # set domain, email, key paths
cp .env.example.production .env.production                                                      # fill in

# 3. Create everything
bash infra/tf.sh init
bash infra/tf.sh plan
bash infra/tf.sh apply
```

Then follow `doc/deployment-guide.md` for DNS, `server.sh`, GitHub and Vercel.

## Changes later

| Change | Do |
|---|---|
| Worker code (`cloud/push_worker`) | `bash infra/tf.sh apply` (rebuilds the zip; Lambda updates only if it changed) |
| Worker secrets | Update `.env.production` / the Firebase JSON, bump `secrets_version` in `terraform.tfvars`, then `bash infra/tf.sh apply` |
| Server size | Change `instance_bundle_id` and apply. Lightsail replaces the instance, so re-run `server.sh bootstrap` and redeploy. |
| Tear down | `bash infra/tf.sh destroy`. The state bucket has `prevent_destroy`; remove that line first if you really want it gone. |
