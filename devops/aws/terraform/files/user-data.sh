# shellcheck shell=bash
# shellcheck disable=SC2154 # the SKILLFORGE_* values are assigned in the lines instance.tf puts before this file
# First boot of the SkillForge staging host (devops/aws/README.md). cloud-init runs it once, as root, after the
# assignments and the skillforge-aws helper that instance.tf puts before it. Log: /var/log/skillforge-user-data.log.
# It ends by writing /var/lib/skillforge/bootstrap-done; the deploy command refuses to run before that file exists.
#
# Installs: a swap file, Docker Engine + Compose (Docker's apt repository, key checked by fingerprint), cloudflared
# (a pinned .deb checked by sha256) as a service that reads its token from Parameter Store, and the users
# skillforge (runs the stack; in the docker group) and cloudflared (runs the tunnel; nothing else). No SSH key is
# installed and none is needed: the security group has no inbound rule.
set -euo pipefail
exec > >(tee -a /var/log/skillforge-user-data.log) 2>&1
export HOME=/root DEBIAN_FRONTEND=noninteractive
echo "skillforge user-data: start $(date -u +%FT%TZ)"

DOCKER_KEY_FPR=9DC858229FC7DD38854AE2D88D81803C0EBFCD88

# ---------------------------------------------------------------- swap: the stack fits in 2 GiB, but not every peak
if ! swapon --show=NAME --noheadings | grep -qx /swapfile; then
  fallocate -l "${SKILLFORGE_SWAP_GB}G" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile > /dev/null
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
printf 'vm.swappiness=10\n' > /etc/sysctl.d/90-skillforge.conf
sysctl --quiet -p /etc/sysctl.d/90-skillforge.conf

# ---------------------------------------------------------------- packages
apt-get update -q
apt-get install -y -q ca-certificates curl gnupg git python3 python3-boto3

install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /tmp/docker.asc
fpr="$(gpg --show-keys --with-colons /tmp/docker.asc | awk -F: '$1 == "fpr" { print $10; exit }')"
if [ "${fpr}" != "${DOCKER_KEY_FPR}" ]; then
  echo "skillforge user-data: Docker's apt key has fingerprint '${fpr}', expected ${DOCKER_KEY_FPR}" >&2
  exit 1
fi
install -m 0644 /tmp/docker.asc /etc/apt/keyrings/docker.asc
# shellcheck disable=SC1091 # the host's own file
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update -q
apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

install -m 0755 -d /etc/docker
cat > /etc/docker/daemon.json << 'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" },
  "live-restore": true
}
EOF
systemctl enable docker > /dev/null
systemctl restart docker

curl -fsSL -o /tmp/cloudflared.deb \
  "https://github.com/cloudflare/cloudflared/releases/download/${SKILLFORGE_CLOUDFLARED_VERSION}/cloudflared-linux-amd64.deb"
echo "${SKILLFORGE_CLOUDFLARED_SHA256}  /tmp/cloudflared.deb" | sha256sum -c -
apt-get install -y -q /tmp/cloudflared.deb
rm -f /tmp/cloudflared.deb /tmp/docker.asc

# ---------------------------------------------------------------- users
id skillforge > /dev/null 2>&1 || useradd --create-home --shell /bin/bash skillforge
usermod -aG docker skillforge
id cloudflared > /dev/null 2>&1 \
  || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin cloudflared

# ---------------------------------------------------------------- Cloudflare Tunnel
# The tunnel is "remotely managed": its public hostnames are set in Cloudflare's dashboard (README.md), and this host
# only needs the token. The token stays in the cloudflared process's environment and is never written to disk.
# Until the parameter exists, the service fails and retries every 30 s.
cat > /usr/local/sbin/skillforge-cloudflared << 'EOF'
#!/bin/bash
set -euo pipefail
TUNNEL_TOKEN="$(/usr/local/sbin/skillforge-aws param "${SKILLFORGE_TUNNEL_TOKEN_PARAM}")"
export TUNNEL_TOKEN
exec /usr/bin/cloudflared --no-autoupdate tunnel run
EOF
chmod 0755 /usr/local/sbin/skillforge-cloudflared

cat > /etc/systemd/system/skillforge-cloudflared.service << EOF
[Unit]
Description=Cloudflare Tunnel for SkillForge staging (devops/aws/README.md)
Wants=network-online.target
After=network-online.target

[Service]
User=cloudflared
Environment=SKILLFORGE_REGION=${SKILLFORGE_REGION}
Environment=SKILLFORGE_TUNNEL_TOKEN_PARAM=${SKILLFORGE_TUNNEL_TOKEN_PARAM}
ExecStart=/usr/local/sbin/skillforge-cloudflared
Restart=always
RestartSec=30
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now skillforge-cloudflared.service

# ---------------------------------------------------------------- done
install -d -m 0755 /var/lib/skillforge
date -u +%FT%TZ > /var/lib/skillforge/bootstrap-done
echo "skillforge user-data: done $(date -u +%FT%TZ)"
