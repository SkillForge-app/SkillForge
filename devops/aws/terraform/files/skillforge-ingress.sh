#!/usr/bin/env bash
# The staging host's ingress (devops/aws/README.md, "Ingress"), installed as /usr/local/sbin/skillforge-ingress and
# run as root every minute by skillforge-ingress.timer. It reads MODE, WEB_HOST and FILES_HOST from Parameter Store
# (Terraform writes them from var.ingress_mode) and makes the host match:
#
#   sslip   write /etc/caddy/Caddyfile for WEB_HOST and FILES_HOST, run Caddy on :443, stop cloudflared
#   tunnel  stop Caddy, run cloudflared (skillforge-cloudflared.service; it waits for the TUNNEL_TOKEN parameter)
#
# Caddy serves only two names on 443: WEB_HOST -> the web app on 127.0.0.1:3000 (the API is reached through the web
# app's same-origin /api), and FILES_HOST -> GET/HEAD of /skillforge-packages/* on the object store (127.0.0.1:9000,
# presigned downloads); anything else on FILES_HOST is 404. Certificates: Let's Encrypt first, then ZeroSSL if Let's
# Encrypt can't issue (sslip.io shares one Let's Encrypt rate limit with all its users). Both use the TLS-ALPN-01
# challenge on 443 (HTTP-01 off, port 80 closed). ZeroSSL's ACME needs EAB credentials, which Caddy gets from ZeroSSL
# with ACME_EMAIL, so no key is stored anywhere. Certificates are kept in /var/lib/caddy across restarts.
# When Parameter Store can't be read, nothing changes. Values are host names and an email address, checked below;
# nothing secret is read.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
: "${SKILLFORGE_REGION:?}" "${SKILLFORGE_INGRESS_PATH:?}"
export SKILLFORGE_REGION

CADDYFILE="${SKILLFORGE_CADDYFILE:-/etc/caddy/Caddyfile}"
HOST_RE='^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'
EMAIL_RE='^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$'
ZEROSSL_DIR=https://acme.zerossl.com/v2/DV90

say() { printf 'ingress: %s\n' "$*"; }
die() { printf 'ingress: ERROR: %s\n' "$*" >&2; exit 1; }

settings="$(skillforge-aws env "${SKILLFORGE_INGRESS_PATH}")" \
  || die "can't read ${SKILLFORGE_INGRESS_PATH}; nothing changed"
MODE="" WEB_HOST="" FILES_HOST="" ACME_EMAIL=""
while IFS='=' read -r name value; do
  case "${name}" in
    MODE) MODE="${value}" ;;
    WEB_HOST) WEB_HOST="${value}" ;;
    FILES_HOST) FILES_HOST="${value}" ;;
    ACME_EMAIL) ACME_EMAIL="${value}" ;;
  esac
done <<< "${settings}"

# stop_unit / start_unit: only when needed, so a quiet minute logs nothing.
stop_unit() {
  if systemctl is-enabled --quiet "$1" 2> /dev/null || systemctl is-active --quiet "$1"; then
    systemctl disable --now --quiet "$1"
    say "$1 stopped (mode ${MODE})"
  fi
}
start_unit() {
  systemctl is-enabled --quiet "$1" 2> /dev/null || systemctl enable --quiet "$1"
  if ! systemctl is-active --quiet "$1"; then
    systemctl start "$1"
    say "$1 started (mode ${MODE})"
    return 1 # just started: no reload needed
  fi
}

case "${MODE}" in
  sslip)
    [[ "${WEB_HOST}" =~ ${HOST_RE} ]] || die "WEB_HOST '${WEB_HOST}' is not a host name"
    [[ "${FILES_HOST}" =~ ${HOST_RE} ]] || die "FILES_HOST '${FILES_HOST}' is not a host name"
    # The issuers, tried in this order for each name. Without ACME_EMAIL (Terraform requires it in sslip mode),
    # Let's Encrypt alone: HTTPS still works, without the fallback.
    note=""
    issuers="	cert_issuer acme {
		disable_http_challenge
	}"
    if [ -n "${ACME_EMAIL}" ]; then
      [[ "${ACME_EMAIL}" =~ ${EMAIL_RE} ]] || die "ACME_EMAIL is not an email address; nothing changed"
      issuers="${issuers}
	cert_issuer acme ${ZEROSSL_DIR} {
		email ${ACME_EMAIL}
		disable_http_challenge
	}"
    else
      note=" (WARNING: no ACME_EMAIL, so Let's Encrypt only, no ZeroSSL fallback)"
    fi
    new="$(mktemp)"
    trap 'rm -f "${new}"' EXIT
    cat > "${new}" << EOF
# Written by /usr/local/sbin/skillforge-ingress from Parameter Store (devops/aws/README.md). Don't edit: rewritten.
{
	# Port 80 is closed: no HTTP-to-HTTPS redirect listener.
	auto_https disable_redirects
	# Let's Encrypt, then ZeroSSL (TLS-ALPN-01 on 443 for both).
${issuers}
}

https://${WEB_HOST} {
	reverse_proxy 127.0.0.1:3000
}

https://${FILES_HOST} {
	@download {
		method GET HEAD
		path /skillforge-packages/*
	}
	handle @download {
		reverse_proxy 127.0.0.1:9000
	}
	handle {
		respond 404
	}
}
EOF
    changed=0
    if ! cmp -s "${new}" "${CADDYFILE}"; then
      caddy validate --adapter caddyfile --config "${new}" > /dev/null 2>&1 \
        || die "the new Caddyfile does not validate; the old one stays"
      install -m 0644 "${new}" "${CADDYFILE}"
      changed=1
      say "Caddyfile written for ${WEB_HOST} and ${FILES_HOST}${note}"
    fi
    stop_unit skillforge-cloudflared.service
    if start_unit caddy.service && [ "${changed}" = 1 ]; then
      systemctl reload caddy.service
      say "caddy reloaded"
    fi
    ;;
  tunnel)
    stop_unit caddy.service
    start_unit skillforge-cloudflared.service || true
    ;;
  *)
    die "MODE '${MODE}' is not sslip or tunnel; nothing changed"
    ;;
esac
