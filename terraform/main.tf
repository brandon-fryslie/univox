# ======================================================
# UNIVOX INFRASTRUCTURE - ORACLE CLOUD
# ======================================================
# Terraform configuration for Oracle Cloud Free Tier deployment
# with production-grade networking and security
# ======================================================

terraform {
  required_version = ">= 1.5.0"
  
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 5.0.0"
    }
  }
  
  backend "http" {
    # Configure for your Terraform Cloud or self-hosted backend
  }
}

# ======================================================
# PROVIDER CONFIGURATION
# ======================================================
provider "oci" {
  tenancy_ocid     = var.tenancy_ocid
  user_ocid        = var.user_ocid
  fingerprint      = var.fingerprint
  private_key_path = var.private_key_path
  region           = var.region
}

# ======================================================
# COMPARTMENT
# ======================================================
resource "oci_identity_compartment" "univox" {
  compartment_id = var.tenancy_ocid
  name           = "univox-${var.environment}"
  description    = "Univox Voice AI Platform - ${var.environment}"
  
  freeform_tags = {
    "Project"     = "Univox"
    "Environment" = var.environment
    "ManagedBy"   = "Terraform"
  }
}

# ======================================================
# VIRTUAL CLOUD NETWORK (VCN)
# ======================================================
resource "oci_core_vcn" "main" {
  compartment_id = oci_identity_compartment.univox.id
  cidr_block     = "10.0.0.0/16"
  display_name   = "univox-vcn-${var.environment}"
  dns_label      = "univox${var.environment}"
  
  freeform_tags = {
    "Name" = "univox-vcn"
  }
}

# ======================================================
# INTERNET GATEWAY
# ======================================================
resource "oci_core_internet_gateway" "main" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-igw-${var.environment}"
  enabled        = true
}

# ======================================================
# NAT GATEWAY (for private subnets)
# ======================================================
resource "oci_core_nat_gateway" "main" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-nat-${var.environment}"
}

# ======================================================
# ROUTE TABLES
# ======================================================
resource "oci_core_route_table" "public" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-public-rt-${var.environment}"
  
  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.main.id
  }
}

resource "oci_core_route_table" "private" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-private-rt-${var.environment}"
  
  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_nat_gateway.main.id
  }
}

# ======================================================
# SECURITY LISTS
# ======================================================
resource "oci_core_security_list" "public" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-public-sl-${var.environment}"
  
  # SSH access (restrict to your IP in production)
  ingress_security_rules {
    protocol  = "6"  # TCP
    source    = "0.0.0.0/0"
    stateless = false
    
    tcp_options {
      min = 22
      max = 22
    }
  }
  
  # HTTP
  ingress_security_rules {
    protocol  = "6"
    source    = "0.0.0.0/0"
    stateless = false
    
    tcp_options {
      min = 80
      max = 80
    }
  }
  
  # HTTPS
  ingress_security_rules {
    protocol  = "6"
    source    = "0.0.0.0/0"
    stateless = false
    
    tcp_options {
      min = 443
      max = 443
    }
  }
  
  # TTS Service
  ingress_security_rules {
    protocol  = "6"
    source    = "10.0.0.0/16"
    stateless = false
    
    tcp_options {
      min = 9090
      max = 9090
    }
  }
  
  # STT Service
  ingress_security_rules {
    protocol  = "6"
    source    = "10.0.0.0/16"
    stateless = false
    
    tcp_options {
      min = 9000
      max = 9000
    }
  }
  
  # Egress - allow all
  egress_security_rules {
    protocol    = "all"
    destination = "0.0.0.0/0"
    stateless   = false
  }
}

resource "oci_core_security_list" "private" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-private-sl-${var.environment}"
  
  # Internal traffic only
  ingress_security_rules {
    protocol  = "all"
    source    = "10.0.0.0/16"
    stateless = false
  }
  
  # Egress via NAT
  egress_security_rules {
    protocol    = "all"
    destination = "0.0.0.0/0"
    stateless   = false
  }
}

# ======================================================
# SUBNETS
# ======================================================
resource "oci_core_subnet" "public" {
  compartment_id    = oci_identity_compartment.univox.id
  vcn_id            = oci_core_vcn.main.id
  cidr_block        = "10.0.1.0/24"
  display_name      = "univox-public-subnet-${var.environment}"
  dns_label         = "public"
  route_table_id    = oci_core_route_table.public.id
  security_list_ids = [oci_core_security_list.public.id]
  
  prohibit_public_ip_on_vnic = false
}

resource "oci_core_subnet" "private" {
  compartment_id    = oci_identity_compartment.univox.id
  vcn_id            = oci_core_vcn.main.id
  cidr_block        = "10.0.2.0/24"
  display_name      = "univox-private-subnet-${var.environment}"
  dns_label         = "private"
  route_table_id    = oci_core_route_table.private.id
  security_list_ids = [oci_core_security_list.private.id]
  
  prohibit_public_ip_on_vnic = true
}

# ======================================================
# COMPUTE INSTANCE (VM)
# ======================================================
data "oci_core_images" "ubuntu" {
  compartment_id           = oci_identity_compartment.univox.id
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "22.04"
  shape                    = var.vm_shape
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

resource "oci_core_instance" "univox" {
  count = var.vm_count
  
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[count.index % length(data.oci_identity_availability_domains.ads.availability_domains)].name
  compartment_id      = oci_identity_compartment.univox.id
  shape               = var.vm_shape
  display_name        = "univox-vm-${count.index + 1}-${var.environment}"
  
  source_details {
    source_type = "image"
    source_id   = data.oci_core_images.ubuntu.images[0].id
    
    # Boot volume
    boot_volume_size_in_gbs = var.boot_volume_size
  }
  
  create_vnic_details {
    subnet_id        = oci_core_subnet.public.id
    display_name     = "univox-vnic-${count.index + 1}"
    assign_public_ip = true
    
    nsg_ids = [oci_core_network_security_group.univox.id]
  }
  
  metadata = {
    ssh_authorized_keys = file(var.ssh_public_key_path)
    user_data           = base64encode(templatefile("${path.module}/cloud-init.yaml", {
      environment = var.environment
    }))
  }
  
  shape_config {
    ocpus         = var.vm_ocpus
    memory_in_gbs = var.vm_memory
  }
  
  freeform_tags = {
    "Name"        = "univox-vm"
    "Environment" = var.environment
  }
}

# ======================================================
# BLOCK VOLUME (for model storage)
# ======================================================
resource "oci_core_volume" "models" {
  count = var.vm_count
  
  compartment_id      = oci_identity_compartment.univox.id
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[count.index % length(data.oci_identity_availability_domains.ads.availability_domains)].name
  display_name        = "univox-models-${count.index + 1}-${var.environment}"
  size_in_gbs         = var.model_volume_size
}

resource "oci_core_volume_attachment" "models" {
  count = var.vm_count
  
  attachment_type = "iscsi"
  instance_id     = oci_core_instance.univox[count.index].id
  volume_id       = oci_core_volume.models[count.index].id
  display_name    = "univox-models-attach-${count.index + 1}"
}

# ======================================================
# NETWORK SECURITY GROUP
# ======================================================
resource "oci_core_network_security_group" "univox" {
  compartment_id = oci_identity_compartment.univox.id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "univox-nsg-${var.environment}"
}

resource "oci_core_network_security_group_security_rule" "ssh" {
  network_security_group_id = oci_core_network_security_group.univox.id
  direction                 = "INGRESS"
  protocol                  = "6"  # TCP
  source                    = var.allowed_ssh_cidr
  source_type               = "CIDR_BLOCK"
  
  tcp_options {
    destination_port_range {
      min = 22
      max = 22
    }
  }
}

resource "oci_core_network_security_group_security_rule" "https" {
  network_security_group_id = oci_core_network_security_group.univox.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = "0.0.0.0/0"
  source_type               = "CIDR_BLOCK"
  
  tcp_options {
    destination_port_range {
      min = 443
      max = 443
    }
  }
}

# ======================================================
# LOAD BALANCER
# ======================================================
resource "oci_load_balancer" "univox" {
  count = var.create_load_balancer ? 1 : 0
  
  compartment_id = oci_identity_compartment.univox.id
  display_name   = "univox-lb-${var.environment}"
  shape          = "flexible"
  
  subnet_ids = [
    oci_core_subnet.public.id
  ]
  
  shape_details {
    minimum_bandwidth_in_mbps = 10
    maximum_bandwidth_in_mbps = 100
  }
  
  freeform_tags = {
    "Name" = "univox-lb"
  }
}

resource "oci_load_balancer_backend_set" "univox" {
  count = var.create_load_balancer ? 1 : 0
  
  name             = "univox-backend-set"
  load_balancer_id = oci_load_balancer.univox[0].id
  policy           = "ROUND_ROBIN"
  
  health_checker {
    protocol          = "HTTP"
    url_path          = "/health"
    port              = 9090
    retries           = 3
    interval_ms       = 10000
    timeout_in_millis = 3000
    return_code       = 200
  }
}

resource "oci_load_balancer_backend" "univox" {
  count = var.create_load_balancer ? var.vm_count : 0
  
  load_balancer_id = oci_load_balancer.univox[0].id
  backendset_name  = oci_load_balancer_backend_set.univox[0].name
  ip_address       = oci_core_instance.univox[count.index].private_ip
  port             = 9090
  backup           = false
  drain            = false
  offline          = false
  weight           = 1
}

resource "oci_load_balancer_listener" "univox" {
  count = var.create_load_balancer ? 1 : 0
  
  load_balancer_id         = oci_load_balancer.univox[0].id
  name                     = "univox-https-listener"
  default_backend_set_name = oci_load_balancer_backend_set.univox[0].name
  port                     = 443
  protocol                 = "HTTP"
  
  # SSL configuration would go here for HTTPS
}

# ======================================================
# DATA SOURCES
# ======================================================
data "oci_identity_availability_domains" "ads" {
  compartment_id = var.tenancy_ocid
}

# ======================================================
# OUTPUTS
# ======================================================
output "compartment_id" {
  description = "The OCID of the created compartment"
  value       = oci_identity_compartment.univox.id
}

output "vcn_id" {
  description = "The OCID of the created VCN"
  value       = oci_core_vcn.main.id
}

output "instance_public_ips" {
  description = "Public IP addresses of the compute instances"
  value       = oci_core_instance.univox[*].public_ip
}

output "instance_private_ips" {
  description = "Private IP addresses of the compute instances"
  value       = oci_core_instance.univox[*].private_ip
}

output "load_balancer_ip" {
  description = "IP address of the load balancer"
  value       = var.create_load_balancer ? oci_load_balancer.univox[0].ip_address : null
}
