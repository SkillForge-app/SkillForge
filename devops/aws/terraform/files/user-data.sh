# shellcheck shell=bash
# shellcheck disable=SC2154 # the SKILLFORGE_* values are assigned in the lines instance.tf puts before this file
# First boot of the SkillForge staging host (devops/aws/README.md). cloud-init runs it once, as root, after the
# assignments and the skillforge-aws helper that instance.tf puts before it. Log: /var/log/skillforge-user-data.log.
# It ends by writing /var/lib/skillforge/bootstrap-done; the deploy command refuses to run before that file exists.
#
# Installs: a swap file, Docker Engine + Compose (Docker's apt repository, key checked by fingerprint), Caddy and
# cloudflared (pinned .debs checked by sha256), and the users skillforge (runs the stack; in the docker group) and
# cloudflared (runs the tunnel; nothing else). Neither Caddy nor cloudflared is started here: skillforge-ingress
# (a timer, every minute) starts the one Parameter Store's MODE asks for, so a mode change needs no new instance.
# No SSH key is installed and none is needed: SSH's port is never open.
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
# A mirror hiccup on the first boot should not end it.
echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-skillforge-retries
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

# Caddy (sslip mode). Its package starts it with a placeholder site on :80, which no security group rule reaches;
# it is stopped at once, and skillforge-ingress decides.
curl -fsSL -o /tmp/caddy.deb \
  "https://github.com/caddyserver/caddy/releases/download/v${SKILLFORGE_CADDY_VERSION}/caddy_${SKILLFORGE_CADDY_VERSION}_linux_amd64.deb"
echo "${SKILLFORGE_CADDY_SHA256}  /tmp/caddy.deb" | sha256sum -c -
apt-get install -y -q /tmp/caddy.deb
systemctl disable --now caddy.service
: > /etc/caddy/Caddyfile
rm -f /tmp/cloudflared.deb /tmp/caddy.deb /tmp/docker.asc

# ---------------------------------------------------------------- users
id skillforge > /dev/null 2>&1 || useradd --create-home --shell /bin/bash skillforge
usermod -aG docker skillforge
id cloudflared > /dev/null 2>&1 \
  || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin cloudflared

# ---------------------------------------------------------------- Cloudflare Tunnel
# Tunnel mode. The tunnel is "remotely managed": its public hostnames are set in Cloudflare's dashboard (README.md),
# and this host only needs the token. The token stays in the cloudflared process's environment and is never written
# to disk. Until the parameter exists, the service fails and retries every 30 s. skillforge-ingress starts it.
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
# ---------------------------------------------------------------- ingress: Caddy or cloudflared, from MODE
cat > /etc/systemd/system/skillforge-ingress.service << EOF
[Unit]
Description=SkillForge staging ingress: Caddy (sslip) or cloudflared (tunnel), from Parameter Store
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
Environment=SKILLFORGE_REGION=${SKILLFORGE_REGION}
Environment=SKILLFORGE_INGRESS_PATH=${SKILLFORGE_INGRESS_PATH}
ExecStart=/usr/local/sbin/skillforge-ingress
EOF
cat > /etc/systemd/system/skillforge-ingress.timer << 'EOF'
[Unit]
Description=Run skillforge-ingress every minute (devops/aws/README.md, Ingress)

[Timer]
OnBootSec=20s
OnUnitActiveSec=60s
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now skillforge-ingress.timer

# ---------------------------------------------------------------- done
install -d -m 0755 /var/lib/skillforge
date -u +%FT%TZ > /var/lib/skillforge/bootstrap-done
echo "skillforge user-data: done $(date -u +%FT%TZ)"
