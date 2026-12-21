# Local Jenkins LTS image extended with the CLI tools required by jenkins/Jenkinsfile:
#   - python3 / python3-venv (sample-app pytest stage)
#   - terraform (AWS/private IaC validate, plan, apply, destroy)
#   - ansible + community.general collection (EC2 host config + UFW firewall)
#   - aws CLI v2 (Lambda deployment-notifier invocation)
#
# Deliberately does NOT mount /var/run/docker.sock (per agent.md section 3).
# On AWS EC2, Ansible copies sample-app/ and builds the image directly on the guest.
FROM jenkins/jenkins:lts-jdk17

USER root

ENV DEBIAN_FRONTEND=noninteractive

ARG TERRAFORM_VERSION=1.10.5

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      unzip \
      gnupg \
      python3 \
      python3-venv \
      python3-pip \
      openssh-client \
      jq \
    && rm -rf /var/lib/apt/lists/*

# Install Terraform (official HashiCorp release zip, arch-aware)
RUN ARCH="$(dpkg --print-architecture)" && \
    curl -fsSL "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_linux_${ARCH}.zip" -o /tmp/terraform.zip && \
    unzip -q /tmp/terraform.zip -d /usr/local/bin && \
    chmod 0755 /usr/local/bin/terraform && \
    rm -f /tmp/terraform.zip

# Install AWS CLI v2 (arch-aware)
RUN ARCH="$(uname -m)" && \
    curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-${ARCH}.zip" -o /tmp/awscliv2.zip && \
    unzip -q /tmp/awscliv2.zip -d /tmp && \
    /tmp/aws/install --update && \
    rm -rf /tmp/aws /tmp/awscliv2.zip

# Install ansible-core + community.general (for community.general.ufw) in /opt/ansible-venv
RUN python3 -m venv /opt/ansible-venv && \
    /opt/ansible-venv/bin/pip install --no-cache-dir --upgrade pip && \
    /opt/ansible-venv/bin/pip install --no-cache-dir ansible-core && \
    /opt/ansible-venv/bin/ansible-galaxy collection install community.general --collections-path /usr/share/ansible/collections && \
    ln -sf /opt/ansible-venv/bin/ansible /usr/local/bin/ansible && \
    ln -sf /opt/ansible-venv/bin/ansible-playbook /usr/local/bin/ansible-playbook && \
    ln -sf /opt/ansible-venv/bin/ansible-galaxy /usr/local/bin/ansible-galaxy

# Verify installed tools at build time
RUN python3 --version && terraform version && ansible-playbook --version | head -n 1 && aws --version

USER jenkins
