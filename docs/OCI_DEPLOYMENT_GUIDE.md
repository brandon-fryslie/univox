# Oracle Cloud Infrastructure (OCI) Deployment Guide

## Overview

This guide provides comprehensive instructions for deploying the Univox voice AI system on Oracle Cloud Infrastructure (OCI), including infrastructure-as-code templates, environment configuration, secrets management, and monitoring setup.

---

## 1. Architecture Overview

```mermaid
flowchart TB
    subgraph OCI["Oracle Cloud Infrastructure"]
        subgraph VCN["Virtual Cloud Network (10.0.0.0/16)"]
            IG[Internet Gateway]
            NG[NAT Gateway]
            
            subgraph PublicSubnet["Public Subnet (10.0.1.0/24)"]
                LB[Load Balancer<br/>OCI Load Balancer]
                Bastion[Bastion Host<br/>Jump Server]
            end
            
            subgraph PrivateSubnet["Private Subnet (10.0.2.0/24)"]
                TTS1[TTS Instance 1<br/>VM.Standard.A1.Flex]
                TTS2[TTS Instance 2<br/>VM.Standard.A1.Flex]
                STT1[STT Instance 1<br/>VM.Standard.A1.Flex]
                STT2[STT Instance 2<br/>VM.Standard.A1.Flex]
            end
        end
        
        subgraph Storage["Storage"]
            BV[Boot Volumes<br/>120GB each]
            BS[Block Storage<br/>Model Cache 100GB]
        end
        
        subgraph Identity["Identity & Access"]
            Compartment[Univox Compartment]
            Policies[ IAM Policies ]
            Groups[User Groups]
        end
    end
    
    Users -->|HTTPS| LB
    Admin -->|SSH| Bastion
    LB -->|HTTP/9001| TTS1
    LB -->|HTTP/9001| TTS2
    LB -->|WS/9000| STT1
    LB -->|WS/9000| STT2
    Bastion -->|Internal SSH| TTS1
    Bastion -->|Internal SSH| TTS2
    TTS1 --> BS
    TTS2 --> BS
```

---

## 2. Prerequisites

### 2.1 OCI Account Setup

1. **Create Oracle Cloud Account**
   - Sign up at [cloud.oracle.com](https://cloud.oracle.com)
   - Verify email and complete registration
   - Access to Always Free tier resources

2. **Generate API Keys**
   ```bash
   # Generate RSA key pair
   openssl genrsa -out ~/.oci/oci_api_key.pem 2048
   chmod 600 ~/.oci/oci_api_key.pem
   
   # Generate public key
   openssl rsa -pubout -in ~/.oci/oci_api_key.pem -out ~/.oci/oci_api_key_public.pem
   
   # Get key fingerprint
   openssl rsa -pubout -outform DER -in ~/.oci/oci_api_key.pem | openssl md5 -c
   ```

3. **Upload Public Key to OCI**
   - Navigate to **Profile** → **API Keys**
   - Click **Add API Key**
   - Paste public key content
   - Note the fingerprint provided

4. **Gather Required OCIDs**
   ```bash
   # Tenancy OCID
   # User OCID
   # Compartment OCID
   # These are found in the OCI Console
   ```

### 2.2 Local Tools Installation

```bash
# Install OCI CLI
curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh | bash

# Configure OCI CLI
oci setup config

# Install Terraform
wget https://releases.hashicorp.com/terraform/1.5.0/terraform_1.5.0_linux_amd64.zip
unzip terraform_1.5.0_linux_amd64.zip
sudo mv terraform /usr/local/bin/

# Verify installations
oci --version
terraform --version
```

---

## 3. Infrastructure as Code (Terraform)

### 3.1 Directory Structure

```
terraform/
├── main.tf              # Main infrastructure resources
├── variables.tf         # Input variables
├── outputs.tf           # Output values
├── terraform.tfvars     # Variable values (gitignored)
├── providers.tf         # Provider configuration
├── network.tf           # VCN, subnets, security lists
├── compute.tf           # Compute instances
├── storage.tf           # Block volumes
├── iam.tf               # IAM policies and groups
└── cloud-init/          # Cloud-init scripts
    ├── tts-cloud-init.yaml
    └── stt-cloud-init.yaml
```

### 3.2 Complete Terraform Configuration

#### providers.tf

```hcl
terraform {
  required_version = ">= 1.5.0"
  
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 5.0.0"
    }
  }
  
  # Uncomment for remote state
  # backend "http" {
  #   address = "https://objectstorage..."
  # }
}

provider "oci" {
  tenancy_ocid     = var.tenancy_ocid
  user_ocid        = var.user_ocid
  fingerprint      = var.fingerprint
  private_key_path = var.private_key_path
  region           = var.region
}
```

#### variables.tf

```hcl
# Identity
variable "tenancy_ocid" {
  description = "The OCID of the Oracle Cloud tenancy"
  type        = string
}

variable "user_ocid" {
  description = "The OCID of the user calling the API"
  type        = string
}

variable "fingerprint" {
  description = "The fingerprint of the API key"
  type        = string
}

variable "private_key_path" {
  description = "The path to the private key file"
  type        = string
}

# Region and Environment
variable "region" {
  description = "The Oracle Cloud region"
  type        = string
  default     = "us-ashburn-1"
}

variable "environment" {
  description = "Environment name"
  type        = string
  default     = "production"
  
  validation {
    condition     = contains(["development", "staging", "production"], var.environment)
    error_message = "Environment must be development, staging, or production."
  }
}

# Compute Configuration
variable "vm_shape" {
  description = "The shape of the compute instance"
  type        = string
  default     = "VM.Standard.A1.Flex"  # Free tier ARM shape
}

variable "vm_count" {
  description = "Number of compute instances per service"
  type        = number
  default     = 2
}

variable "vm_ocpus" {
  description = "Number of OCPUs per instance"
  type        = number
  default     = 4  # Free tier: up to 4 OCPUs
}

variable "vm_memory" {
  description = "Amount of memory per instance in GB"
  type        = number
  default     = 24  # Free tier: up to 24 GB
}

# Storage
variable "boot_volume_size" {
  description = "Size of the boot volume in GB"
  type        = number
  default     = 120
}

variable "model_volume_size" {
  description = "Size of the model storage volume in GB"
  type        = number
  default     = 100
}

# Network
variable "vcn_cidr" {
  description = "CIDR block for VCN"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for public subnet"
  type        = string
  default     = "10.0.1.0/24"
}

variable "private_subnet_cidr" {
  description = "CIDR block for private subnet"
  type        = string
  default     = "10.0.2.0/24"
}

# Security
variable "ssh_public_key_path" {
  description = "Path to the SSH public key file"
  type        = string
}

variable "allowed_ssh_cidr" {
  description = "CIDR block allowed for SSH access"
  type        = string
  default     = "0.0.0.0/0"
}

variable "allowed_http_cidr" {
  description = "CIDR block allowed for HTTP/HTTPS"
  type        = string
  default     = "0.0.0.0/0"
}

# Load Balancer
variable "create_load_balancer" {
  description = "Whether to create a load balancer"
  type        = bool
  default     = true
}

# Tags
variable "freeform_tags" {
  description = "Freeform tags to apply to resources"
  type        = map(string)
  default = {
    Project     = "Univox"
    ManagedBy   = "Terraform"
  }
}
```

#### main.tf

```hcl
# Get availability domains
data "oci_identity_availability_domains" "ads" {
  compartment_id = var.tenancy_ocid
}

# Get latest Ubuntu image
data "oci_core_images" "ubuntu" {
  compartment_id           = var.tenancy_ocid
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "22.04"
  shape                    = var.vm_shape
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

# Compartment
resource "oci_identity_compartment" "univox" {
  compartment_id = var.tenancy_ocid
  name           = "univox-${var.environment}"
  description    = "Univox Voice AI Platform - ${var.environment}"
  
  freeform_tags = merge(var.freeform_tags, {
    Environment = var.environment
  })
}
```

#### network.tf

```hcl
# VCN
resource "oci_core_vcn" "main" {
  compartment_id = oci_identity_compartment.univox.id
  cidr_block     = var.vcn_cidr
  display_name   = "univox-vcn-${var.environment}"
  dns_label      = "univox${var.environment}"
  
  freeform_tags = var.freeform_tags
}

# Internet Gateway
resource "oci_core_internet_gateway" "main" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-igw-${var.environment}"
  enabled        = true
  
  freeform_tags = var.freeform_tags
}

# NAT Gateway
resource "oci_core_nat_gateway" "main" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-nat-${var.environment}"
  
  freeform_tags = var.freeform_tags
}

# Service Gateway
resource "oci_core_service_gateway" "main" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-sgw-${var.environment}"
  services {
    service_id = data.oci_core_services.all_oci_services.services[0].id
  }
  
  freeform_tags = var.freeform_tags
}

# Public Route Table
resource "oci_core_route_table" "public" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-public-rt-${var.environment}"
  
  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.main.id
  }
  
  freeform_tags = var.freeform_tags
}

# Private Route Table
resource "oci_core_route_table" "private" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-private-rt-${var.environment}"
  
  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_nat_gateway.main.id
  }
  
  freeform_tags = var.freeform_tags
}

# Public Security List
resource "oci_core_security_list" "public" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-public-sl-${var.environment}"
  
  # SSH
  ingress_security_rules {
    protocol  = "6"  # TCP
    source    = var.allowed_ssh_cidr
    stateless = false
    
    tcp_options {
      min = 22
      max = 22
    }
  }
  
  # HTTP
  ingress_security_rules {
    protocol  = "6"
    source    = var.allowed_http_cidr
    stateless = false
    
    tcp_options {
      min = 80
      max = 80
    }
  }
  
  # HTTPS
  ingress_security_rules {
    protocol  = "6"
    source    = var.allowed_http_cidr
    stateless = false
    
    tcp_options {
      min = 443
      max = 443
    }
  }
  
  # Egress - All traffic
  egress_security_rules {
    protocol    = "all"
    destination = "0.0.0.0/0"
    stateless   = false
  }
  
  freeform_tags = var.freeform_tags
}

# Private Security List
resource "oci_core_security_list" "private" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-private-sl-${var.environment}"
  
  # Internal traffic
  ingress_security_rules {
    protocol  = "all"
    source    = var.vcn_cidr
    stateless = false
  }
  
  # Egress - All traffic
  egress_security_rules {
    protocol    = "all"
    destination = "0.0.0.0/0"
    stateless   = false
  }
  
  freeform_tags = var.freeform_tags
}

# Public Subnet
resource "oci_core_subnet" "public" {
  compartment_id             = oci_identity_compartment.univox.id
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.public_subnet_cidr
  display_name               = "univox-public-subnet-${var.environment}"
  dns_label                  = "public${var.environment}"
  route_table_id             = oci_core_route_table.public.id
  security_list_ids          = [oci_core_security_list.public.id]
  prohibit_public_ip_on_vnic = false
  
  freeform_tags = var.freeform_tags
}

# Private Subnet
resource "oci_core_subnet" "private" {
  compartment_id             = oci_identity_compartment.univox.id
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.private_subnet_cidr
  display_name               = "univox-private-subnet-${var.environment}"
  dns_label                  = "private${var.environment}"
  route_table_id             = oci_core_route_table.private.id
  security_list_ids          = [oci_core_security_list.private.id]
  prohibit_public_ip_on_vnic = true
  
  freeform_tags = var.freeform_tags
}
```

#### compute.tf

```hcl
# Cloud-init template for TTS instances
data "template_file" "tts_cloud_init" {
  template = file("${path.module}/cloud-init/tts-cloud-init.yaml")
  
  vars = {
    environment = var.environment
    service     = "tts"
  }
}

# Cloud-init template for STT instances
data "template_file" "stt_cloud_init" {
  template = file("${path.module}/cloud-init/stt-cloud-init.yaml")
  
  vars = {
    environment = var.environment
    service     = "stt"
  }
}

# TTS Instances
resource "oci_core_instance" "tts" {
  count               = var.vm_count
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[count.index % length(data.oci_identity_availability_domains.ads.availability_domains)].name
  compartment_id      = oci_identity_compartment.univox.id
  display_name        = "univox-tts-${var.environment}-${count.index + 1}"
  shape               = var.vm_shape
  
  shape_config {
    ocpus         = var.vm_ocpus
    memory_in_gbs = var.vm_memory
  }
  
  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.ubuntu.images[0].id
    boot_volume_size_in_gbs = var.boot_volume_size
  }
  
  create_vnic_details {
    subnet_id        = oci_core_subnet.private.id
    assign_public_ip = false
    hostname_label   = "tts-${count.index + 1}"
  }
  
  metadata = {
    ssh_authorized_keys = file(var.ssh_public_key_path)
    user_data           = base64encode(data.template_file.tts_cloud_init.rendered)
  }
  
  freeform_tags = merge(var.freeform_tags, {
    Service     = "tts"
    Environment = var.environment
    Instance    = "${count.index + 1}"
  })
}

# STT Instances
resource "oci_core_instance" "stt" {
  count               = var.vm_count
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[count.index % length(data.oci_identity_availability_domains.ads.availability_domains)].name
  compartment_id      = oci_identity_compartment.univox.id
  display_name        = "univox-stt-${var.environment}-${count.index + 1}"
  shape               = var.vm_shape
  
  shape_config {
    ocpus         = var.vm_ocpus
    memory_in_gbs = var.vm_memory
  }
  
  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.ubuntu.images[0].id
    boot_volume_size_in_gbs = var.boot_volume_size
  }
  
  create_vnic_details {
    subnet_id        = oci_core_subnet.private.id
    assign_public_ip = false
    hostname_label   = "stt-${count.index + 1}"
  }
  
  metadata = {
    ssh_authorized_keys = file(var.ssh_public_key_path)
    user_data           = base64encode(data.template_file.stt_cloud_init.rendered)
  }
  
  freeform_tags = merge(var.freeform_tags, {
    Service     = "stt"
    Environment = var.environment
    Instance    = "${count.index + 1}"
  })
}

# Bastion Host
resource "oci_core_instance" "bastion" {
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[0].name
  compartment_id      = oci_identity_compartment.univox.id
  display_name        = "univox-bastion-${var.environment}"
  shape               = "VM.Standard.E2.1.Micro"  # Always Free
  
  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.ubuntu.images[0].id
    boot_volume_size_in_gbs = 50
  }
  
  create_vnic_details {
    subnet_id        = oci_core_subnet.public.id
    assign_public_ip = true
    hostname_label   = "bastion"
  }
  
  metadata = {
    ssh_authorized_keys = file(var.ssh_public_key_path)
  }
  
  freeform_tags = merge(var.freeform_tags, {
    Service     = "bastion"
    Environment = var.environment
  })
}
```

#### storage.tf

```hcl
# Block Volume for Model Cache
resource "oci_core_volume" "model_cache" {
  compartment_id      = oci_identity_compartment.univox.id
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[0].name
  display_name        = "univox-model-cache-${var.environment}"
  size_in_gbs         = var.model_volume_size
  
  freeform_tags = merge(var.freeform_tags, {
    Purpose = "model-cache"
  })
}

# Attach model cache to TTS instances
resource "oci_core_volume_attachment" "tts_model_cache" {
  count           = var.vm_count
  attachment_type = "iscsi"
  instance_id     = oci_core_instance.tts[count.index].id
  volume_id       = oci_core_volume.model_cache.id
  
  # Use CHAP authentication for security
  use_chap = true
}

# Attach model cache to STT instances
resource "oci_core_volume_attachment" "stt_model_cache" {
  count           = var.vm_count
  attachment_type = "iscsi"
  instance_id     = oci_core_instance.stt[count.index].id
  volume_id       = oci_core_volume.model_cache.id
  
  use_chap = true
}
```

#### outputs.tf

```hcl
output "compartment_id" {
  description = "The OCID of the created compartment"
  value       = oci_identity_compartment.univox.id
}

output "vcn_id" {
  description = "The OCID of the VCN"
  value       = oci_core_vcn.main.id
}

output "bastion_public_ip" {
  description = "Public IP of the bastion host"
  value       = oci_core_instance.bastion.public_ip
}

output "tts_private_ips" {
  description = "Private IPs of TTS instances"
  value       = oci_core_instance.tts[*].private_ip
}

output "stt_private_ips" {
  description = "Private IPs of STT instances"
  value       = oci_core_instance.stt[*].private_ip
}

output "model_cache_volume_id" {
  description = "OCID of the model cache volume"
  value       = oci_core_volume.model_cache.id
}

output "ssh_command" {
  description = "SSH command to connect to bastion"
  value       = "ssh -i ${var.ssh_public_key_path} ubuntu@${oci_core_instance.bastion.public_ip}"
}
```

### 3.3 Cloud-Init Scripts

#### cloud-init/tts-cloud-init.yaml

```yaml
#cloud-config
package_update: true
package_upgrade: true

packages:
  - docker.io
  - docker-compose
  - nginx
  - fail2ban
  - htop
  - iotop
  - nethogs
  - nvtop

runcmd:
  # Add ubuntu user to docker group
  - usermod -aG docker ubuntu
  
  # Enable and start Docker
  - systemctl enable docker
  - systemctl start docker
  
  # Create application directory
  - mkdir -p /opt/univox
  - chown ubuntu:ubuntu /opt/univox
  
  # Set up log rotation
  - |
    cat > /etc/logrotate.d/univox << 'EOF'
    /opt/univox/logs/*.log {
        daily
        rotate 7
        compress
        delaycompress
        missingok
        notifempty
        create 0644 ubuntu ubuntu
    }
    EOF
  
  # Configure sysctl for better network performance
  - |
    cat >> /etc/sysctl.conf << 'EOF'
    net.core.somaxconn = 65535
    net.ipv4.tcp_max_syn_backlog = 65535
    net.ipv4.ip_local_port_range = 1024 65535
    EOF
  - sysctl -p
  
  # Set up firewall
  - ufw default deny incoming
  - ufw default allow outgoing
  - ufw allow 22/tcp
  - ufw allow 9001/tcp
  - ufw --force enable
  
  # Create systemd service for Univox TTS
  - |
    cat > /etc/systemd/system/univox-tts.service << 'EOF'
    [Unit]
    Description=Univox TTS Service
    After=docker.service
    Requires=docker.service
    
    [Service]
    Type=oneshot
    RemainAfterExit=yes
    WorkingDirectory=/opt/univox
    ExecStart=/usr/bin/docker-compose up -d
    ExecStop=/usr/bin/docker-compose down
    User=ubuntu
    Group=ubuntu
    
    [Install]
    WantedBy=multi-user.target
    EOF
  
  - systemctl enable univox-tts
  
  # Mount model cache volume (iSCSI)
  - |
    iscsiadm -m discovery -t sendtargets -p ${model_cache_ip}:3260
    iscsiadm -m node -T ${model_cache_iqn} -p ${model_cache_ip}:3260 --login
    mkdir -p /models
    mount /dev/sdb1 /models || mount /dev/sdb /models
    echo '/dev/sdb1 /models ext4 defaults,_netdev 0 0' >> /etc/fstab
  
  # Install monitoring agent (optional)
  - |
    curl -sSL https://monitoring.oracle.com/agent.sh | bash

final_message: "Univox TTS instance setup complete!"
```

---

## 4. Secrets Management

### 4.1 OCI Vault Setup

```hcl
# vault.tf

# Create Vault
resource "oci_kms_vault" "univox" {
  compartment_id = oci_identity_compartment.univox.id
  display_name   = "univox-vault-${var.environment}"
  vault_type     = "DEFAULT"
  
  freeform_tags = var.freeform_tags
}

# Create Key
resource "oci_kms_key" "univox" {
  compartment_id = oci_identity_compartment.univox.id
  display_name   = "univox-key-${var.environment}"
  key_shape {
    algorithm = "AES"
    length    = 32
  }
  management_endpoint = oci_kms_vault.univox.management_endpoint
  
  freeform_tags = var.freeform_tags
}
```

### 4.2 Secrets Storage

```bash
# Store secrets in OCI Vault using CLI

# API Keys
oci secrets secret-bundle create \
  --compartment-id $COMPARTMENT_ID \
  --secret-name "univox-api-key-${ENVIRONMENT}" \
  --secret-content-content "$(cat api_key.pem | base64 -w0)"

# Database passwords
oci secrets secret-bundle create \
  --compartment-id $COMPARTMENT_ID \
  --secret-name "univox-db-password-${ENVIRONMENT}" \
  --secret-content-content "$(echo -n 'your-password' | base64)"

# JWT secrets
oci secrets secret-bundle create \
  --compartment-id $COMPARTMENT_ID \
  --secret-name "univox-jwt-secret-${ENVIRONMENT}" \
  --secret-content-content "$(openssl rand -base64 32 | base64 -w0)"
```

---

## 5. Deployment Scripts

### 5.1 Deploy Script

```bash
#!/bin/bash
# scripts/deploy-oci.sh

set -e

ENVIRONMENT=${1:-production}
ACTION=${2:-apply}

echo "================================"
echo "Deploying Univox to OCI"
echo "Environment: $ENVIRONMENT"
echo "Action: $ACTION"
echo "================================"

cd terraform

# Initialize Terraform
terraform init

# Validate configuration
terraform validate

# Plan deployment
if [ "$ACTION" == "plan" ] || [ "$ACTION" == "apply" ]; then
    terraform plan \
        -var-file="terraform.tfvars" \
        -var="environment=$ENVIRONMENT" \
        -out="tfplan"
fi

# Apply deployment
if [ "$ACTION" == "apply" ]; then
    terraform apply "tfplan"
    
    # Save outputs
    terraform output -json > ../deployment-outputs.json
    
    echo ""
    echo "Deployment complete!"
    echo "Bastion IP: $(terraform output -raw bastion_public_ip)"
    echo ""
    echo "To connect:"
    echo "  ssh -i ~/.ssh/oci_key ubuntu@$(terraform output -raw bastion_public_ip)"
fi

# Destroy deployment
if [ "$ACTION" == "destroy" ]; then
    read -p "Are you sure you want to destroy? (yes/no) " confirm
    if [ "$confirm" == "yes" ]; then
        terraform destroy \
            -var-file="terraform.tfvars" \
            -var="environment=$ENVIRONMENT"
    fi
fi
```

### 5.2 Model Sync Script

```bash
#!/bin/bash
# scripts/sync-models.sh

set -e

BASTION_IP=$1
LOCAL_MODEL_PATH=$2
REMOTE_PATH="/models"

if [ -z "$BASTION_IP" ] || [ -z "$LOCAL_MODEL_PATH" ]; then
    echo "Usage: $0 <bastion-ip> <local-model-path>"
    exit 1
fi

echo "Syncing models to OCI..."
echo "Bastion: $BASTION_IP"
echo "Local path: $LOCAL_MODEL_PATH"

# Sync via SCP through bastion
rsync -avz --progress \
    -e "ssh -A -o StrictHostKeyChecking=no" \
    "$LOCAL_MODEL_PATH/" \
    "ubuntu@$BASTION_IP:$REMOTE_PATH/"

echo "Model sync complete!"
```

---

## 6. Monitoring Setup

### 6.1 OCI Monitoring

```hcl
# monitoring.tf

# Alarm for high CPU
resource "oci_monitoring_alarm" "high_cpu" {
  compartment_id        = oci_identity_compartment.univox.id
  display_name          = "univox-high-cpu-${var.environment}"
  metric_compartment_id = oci_identity_compartment.univox.id
  namespace             = "oci_computeagent"
  query                 = "CpuUtilization[1m]{resourceId = \"ALL\"}.mean() > 80"
  severity              = "WARNING"
  destinations          = [oci_ons_notification_topic.alerts.id]
  
  message_format = "PRETTY_JSON"
  
  freeform_tags = var.freeform_tags
}

# Alarm for instance health
resource "oci_monitoring_alarm" "instance_health" {
  compartment_id        = oci_identity_compartment.univox.id
  display_name          = "univox-instance-health-${var.environment}"
  metric_compartment_id = oci_identity_compartment.univox.id
  namespace             = "oci_compute_infrastructure_health"
  query                 = "instance_health[1m]{resourceId = \"ALL\"}.count() < 1"
  severity              = "CRITICAL"
  destinations          = [oci_ons_notification_topic.alerts.id]
  
  freeform_tags = var.freeform_tags
}

# Notification Topic
resource "oci_ons_notification_topic" "alerts" {
  compartment_id = oci_identity_compartment.univox.id
  name           = "univox-alerts-${var.environment}"
  
  freeform_tags = var.freeform_tags
}

# Email subscription
resource "oci_ons_subscription" "email" {
  compartment_id = oci_identity_compartment.univox.id
  endpoint       = var.alert_email
  protocol       = "EMAIL"
  topic_id       = oci_ons_notification_topic.alerts.id
  
  freeform_tags = var.freeform_tags
}
```

### 6.2 Prometheus/Grafana (Optional)

```yaml
# docker-compose.monitoring.yml
version: '3.8'

services:
  prometheus:
    image: prom/prometheus:latest
    container_name: univox-prometheus
    ports:
      - "9090:9090"
    volumes:
      - ./monitoring/prometheus.yml:/etc/prometheus/prometheus.yml
      - prometheus-data:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
    restart: unless-stopped

  grafana:
    image: grafana/grafana:latest
    container_name: univox-grafana
    ports:
      - "3000:3000"
    volumes:
      - grafana-data:/var/lib/grafana
      - ./monitoring/grafana/dashboards:/etc/grafana/provisioning/dashboards
      - ./monitoring/grafana/datasources:/etc/grafana/provisioning/datasources
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=${GRAFANA_PASSWORD}
    restart: unless-stopped

volumes:
  prometheus-data:
  grafana-data:
```

---

## 7. Troubleshooting

### 7.1 Common Issues

| Issue | Cause | Solution |
|-------|-------|----------|
| Instance won't start | Shape not available | Try different availability domain |
| Volume won't attach | iSCSI issue | Check CHAP credentials, restart iscsid |
| Out of memory | Model too large | Use swap, upgrade shape, or use CPU |
| High latency | Network issues | Check security lists, use private subnet |

### 7.2 Debug Commands

```bash
# Check instance status
oci compute instance get --instance-id $INSTANCE_ID

# View console logs
oci compute console-history capture --instance-id $INSTANCE_ID
oci compute console-history get-content --instance-id $INSTANCE_ID

# Check volume attachments
oci compute volume-attachment list --compartment-id $COMPARTMENT_ID

# Monitor metrics
oci monitoring metric-data summarize-metrics-data \
  --namespace "oci_computeagent" \
  --query-text "CpuUtilization[5m]{resourceId=\"$INSTANCE_ID\"}.mean()"
```

---

*Document Version: 1.0*  
*Last Updated: 2026-01-31*