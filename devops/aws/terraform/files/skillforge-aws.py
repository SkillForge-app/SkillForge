#!/usr/bin/python3
"""The staging host's few AWS calls (devops/aws/README.md), installed as /usr/local/sbin/skillforge-aws.

Credentials come from the instance role through IMDSv2; boto3 is Ubuntu's own package (python3-boto3).

  skillforge-aws param NAME          the decrypted value of one parameter (for cloudflared's token)
  skillforge-aws env PATH            NAME=VALUE lines for every parameter directly under PATH (production.env)
  skillforge-aws ecr-password        a 12-hour ECR password for `docker login --username AWS --password-stdin`

Values go to stdout only, for the caller to redirect; nothing is logged. Region: SKILLFORGE_REGION.
"""
import base64
import os
import re
import sys

import boto3

NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
# Characters a compose env file reads literally without quotes. Anything else is single-quoted.
PLAIN = re.compile(r"^[A-Za-z0-9_./:@+=,%-]*$")


def env_lines(ssm, path):
    lines = []
    for page in ssm.get_paginator("get_parameters_by_path").paginate(
        Path=path, Recursive=False, WithDecryption=True
    ):
        for param in page["Parameters"]:
            name = param["Name"].rsplit("/", 1)[-1]
            value = param["Value"]
            if not NAME.match(name):
                sys.exit(f"skillforge-aws: parameter {param['Name']}: not an environment variable name")
            if any(c in value for c in "\r\n\0'"):
                sys.exit(f"skillforge-aws: parameter {param['Name']}: newlines and single quotes are not allowed")
            lines.append(f"{name}={value}" if PLAIN.match(value) else f"{name}='{value}'")
    if not lines:
        sys.exit(f"skillforge-aws: no parameters under {path}")
    return sorted(lines)


def main(argv):
    region = os.environ.get("SKILLFORGE_REGION") or sys.exit("skillforge-aws: SKILLFORGE_REGION is not set")
    if len(argv) == 3 and argv[1] == "param":
        ssm = boto3.client("ssm", region_name=region)
        print(ssm.get_parameter(Name=argv[2], WithDecryption=True)["Parameter"]["Value"])
    elif len(argv) == 3 and argv[1] == "env":
        ssm = boto3.client("ssm", region_name=region)
        print("\n".join(env_lines(ssm, argv[2])))
    elif len(argv) == 2 and argv[1] == "ecr-password":
        ecr = boto3.client("ecr", region_name=region)
        token = ecr.get_authorization_token()["authorizationData"][0]["authorizationToken"]
        print(base64.b64decode(token).decode().split(":", 1)[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
