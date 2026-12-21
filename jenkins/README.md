# Jenkins (Local Docker Setup)

Jenkins runs locally in Docker via the root `docker-compose.yml`, bound strictly to `127.0.0.1:8081` (so it stays localhost-only and does not collide with `sample-app` on port `8080`).

## Start Jenkins

```powershell
docker compose up -d jenkins
```

Wait ~20–40 seconds for initialization, then retrieve the initial admin password:

```powershell
docker exec cda-jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```

Open `http://127.0.0.1:8081` in your browser and paste that password to finish the setup wizard.

## Required Plugins

Install these plugins during setup (or under **Manage Jenkins → Plugins**):
- **Pipeline** (`workflow-aggregator`)
- **Git** (`git`)
- **Credentials Binding** (`credentials-binding`)

## Credentials (Never Commit to Repo)

Add secrets **only** inside **Manage Jenkins → Credentials → System → Global credentials**:
- Private target (only if you later connect a real Proxmox VE or libvirt/KVM server):
  - `proxmox-api-token` (Secret text — scoped API token for one resource pool)
  - `vm-ssh-private-key` (SSH Username with private key)
- AWS target (Phase 5):
  - `aws-access-key-id` / `aws-secret-access-key` (least-privilege IAM user)
- Optional: Git access token only if your source repository is private.

## Stop Jenkins

```powershell
docker compose stop jenkins
```

Persistent configuration lives in the Docker volume `cda_jenkins_home`.
